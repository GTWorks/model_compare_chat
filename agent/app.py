"""
DeskBuddy Agent - an LLM with hands.

The agent loop:
  1. Show the LLM the conversation + a menu of available tools
  2. If the LLM answers in words -> done
  3. If the LLM says "run tool X with these arguments" -> we call the
     tools service over HTTP, paste the result back, and loop again
  4. Max 5 laps (a safety fuse so a confused model can't loop forever)

Memory:
  Conversation history is stored in Redis per session_id, so the agent
  remembers context across requests - and across container restarts,
  because Redis has a volume.
"""
import json
import os
import sys
import time

import httpx
import redis
from fastapi import FastAPI, HTTPException
from openai import OpenAI
from pydantic import BaseModel

app = FastAPI(title="DeskBuddy Agent")

# --- Fail loudly and clearly if the key is missing --------------------------
API_KEY = os.getenv("GROQ_KEY", "").strip()
if not API_KEY or API_KEY.startswith("sk-paste"):
    sys.exit(
        "\n[DeskBuddy] OPENAI_API_KEY is missing.\n"
        "  Fix: cp .env .env, put your real key in it, then\n"
        "       docker compose up -d --force-recreate\n"
    )
llm = OpenAI(api_key=API_KEY,
             base_url="https://api.groq.com/openai/v1",
             timeout=60)

# --- Service addresses: SERVICE NAMES, not IPs (Compose networking) ---------
# redis-py connects lazily (only on first command), so no retry loop needed:
# by the time the first /chat request arrives, Redis is long since ready.
r = redis.Redis(
    host=os.getenv("REDIS_HOST", "redis"),
    port=6379,
    decode_responses=True,
)
TOOLS_URL = os.getenv("TOOLS_URL", "http://tools:7000")

MAX_ROUNDS = 5
MAX_HISTORY = 30

# --- The tool menu we show the LLM ------------------------------------------
# Each entry describes one tool: its name, what it does, and what inputs
# it expects. The LLM reads these descriptions to decide when to use them.
TOOL_DEFS = [
    {
        "type": "function",
        "function": {
            "name": "calculator",
            "description": "Evaluate a math expression, e.g. '23*47' or '(100-8)/4'",
            "parameters": {
                "type": "object",
                "properties": {"expression": {"type": "string"}},
                "required": ["expression"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_datetime",
            "description": "Get the current date and time",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type":"function",
        "function":{
            "name": "randomnumber",
            "description": "Create random number between start and end, if given nothing generates value between 0 and 100",
            "parameters": {"type": "object",
                           "properties": {
                               "start": {"type": "integer", "default":0},
                               "end": {"type": "integer", "default":100},
                               }
                           },
        }
    },
    {
        "type": "function",
        "function":{
            "name": "history",
            "description": "Get history of the session id provided from redis",
            "parameters": {
                "type": "object",
                "properties": {
                    "session_id": {"type": "string", "description": "Only when the user asks about a different session. Omit for the current conversation."},
                    "upto_msg": {"type": "integer","description":"This is the last n number of messages to retrieve it cannot be more than 100 not can it be 0 or negative"},
                              },
                "required": ["session_id"],
                         }
                  }
    },
    {
        "type": "function",
        "function":{
            "name": "weather",
            "description": "Get weather data for a city",
            "parameters": {
                "type": "object",
                "properties": {
                    "city": {"type": "string", "description":"City name only, eg: 'Mumbai'"},
                    "country": {"type": "string", "description":"Two-letter Country code (eg: 'US', 'IN' for India), Include it whenever the user's place implies a country. If there is any hint of which country the city might belong to then pass the two-letter county code"},
                },
                "required": ["city"],
            }
        }
    }
]


def call_tool(name: str, args: dict) -> dict:
    """Actually execute a tool by calling the tools microservice over HTTP."""
    try:
        if name == "calculator":
            return httpx.post(f"{TOOLS_URL}/calculator", json=args, timeout=10).json()
        if name == "get_datetime":
            return httpx.get(f"{TOOLS_URL}/datetime", timeout=10).json()
        if name == "randomnumber":
            params = {k:v for k, v in args. items() if v is not None}
            return httpx.post(f"{TOOLS_URL}/randomnumber", json=params, timeout=10).json()
        if name == "history":
            params = {k:v for k, v in args. items() if v is not None}
            return httpx.post(f"{TOOLS_URL}/history", json=params, timeout=10).json()
        if name == "weather":
            return httpx.get(f"{TOOLS_URL}/weather",params=args, timeout=10).json()
        return {"error": f"unknown tool: {name}"}
    except Exception as e:
        return {"error": f"tool call failed: {e}"}


class Chat(BaseModel):
    session_id: str
    model: str
    prompt: str

@app.get("/")
def health():
    return {
        "status": "DeskBuddy Agent is live 🤖",
        "tools_url": TOOLS_URL,
        "redis_host": os.getenv("REDIS_HOST", "redis"),
    }

@app.post("/chat")
def chat(req: Chat):
    started = time.perf_counter()
    system = {"role": "system", "content": f"You are a helpful assistant. Use tools when required"}
    # --- 1. Load this session's memory from Redis ---------------------------
    memory_id = f"{req.session_id}:{req.model}"
    key = f"history:{memory_id}"
    history = [json.loads(m) for m in r.lrange(key, 0, -1)]
    history.append({"role": "user", "content": req.prompt})

    # --- 2. The agent loop: think -> act -> observe -> repeat ---------------
    answer, trace, rounds = None, [], 0
    for rounds in range(1, MAX_ROUNDS + 1):  # safety fuse: max 5 laps
        try:
            messages = [system] + history  # use [system] + history if you have no `past`
            for m in messages:
                print(m["role"], len(json.dumps(m)), "chars", flush=True)
            resp = llm.chat.completions.create(
                model=req.model,
                messages=messages,
                tools=TOOL_DEFS,
            )
        except Exception as e:
            raise HTTPException(status_code=502, detail=F"Model call failed: {str(e)}")

        msg = resp.choices[0].message

        if not msg.tool_calls:
            answer = msg.content
            break  # the LLM answered in words - we're done

        # The LLM asked to run one or more tools
        history.append({
            "role": "assistant",
            "content": msg.content or "",
            "tool_calls":[
                {
                    "id": tc.id,
                    "type": "function",
                    "function": {"name":tc.function.name, "arguments":tc.function.arguments},
                }
                for tc in msg.tool_calls
            ]
        })
        for tc in msg.tool_calls:
            try:
                args = json.loads(tc.function.arguments or "{}") or {}
                result = call_tool(tc.function.name, args)
            except Exception as e:
                result = {"error": f"tool call failed: {e}"}
            trace.append({"tool": tc.function.name, "arguments": tc.function.arguments, "result": result})
            history.append(
                {
                    "role": "tool",
                    "tool_call_id": tc.id,
                    "content": json.dumps(result)
                }
            )

    # --- 3. Save memory back to Redis and return the answer -----------------
    answer = answer or "No final answer (empty reply or tool round limit reached)."
    history.append({"role": "assistant", "content": answer})
    r.rpush(key, *[json.dumps(m) for m in history])
    return {"answer": answer, "tools": trace, "rounds": rounds, "seconds": round(time.perf_counter() - started, 2)}
