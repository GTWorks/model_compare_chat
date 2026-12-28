import asyncio
import os
import sys

from datetime import datetime, timezone
import uuid
import httpx
from openai import AsyncOpenAI, OpenAI
from pydantic import BaseModel, Field
from dotenv import load_dotenv

load_dotenv()

# Get the api key. If not present exit
api_key = os.getenv("GROQ_KEY")
if api_key is None or api_key == "":
    sys.exit("GROQ_KEY is missing. Add it to the .env file.")
client = AsyncOpenAI(api_key=os.getenv("GROQ_KEY"),
                     base_url="https://api.groq.com/openai/v1",
                     timeout=60)

# Get the url to which the agent is called from
AGENT_URL = os.getenv("AGENT_URL","")
if AGENT_URL == "":
    sys.exit("AGENT_URL is missing. Add it to the .env file.")

NOT_CHAT_MODELS = ["whisper", "orpheus", "guard", "safeguard"]
def list_models_available()-> list[str]:
    """Return the list of models available for the groq api key
    :return: list of models available for the groq api key"""
    client_obj = OpenAI(api_key=api_key,
                    base_url="https://api.groq.com/openai/v1/")
    return sorted([
        m.id for m in client_obj.models.list()
        if not any(model in m.id.lower() for model in NOT_CHAT_MODELS)
    ])

def generate_session_id() -> str:
    """Generate a session id using timestamp and 6 random trailing integers"""
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    random_part = f"{uuid.uuid4().int % 10**6:06d}"
    return f"{timestamp}-{random_part}"

class CompareInput(BaseModel):
    models: list[str] = Field(min_length=1, max_length=4)
    prompt: str = Field(min_length=1)
    session_id: str = Field(default="demo")

async def ask(http:httpx.AsyncClient, session_id:str, model: str, prompt: str) -> str:
    """Send the prompt to the llm
    :param http: httpx.AsyncClient used to send post call to agent
    :param session_id: session id generated when the chat is started
    :param model: model name of the llm
    :param prompt: prompt used for comparison
    :return: response as a string"""
    try:
        r = await http.post(
            "/chat",
            json= {"session_id":session_id, "model": model, "prompt": prompt},
            timeout=120)
        if r.is_error:
            return f"Error {r.status_code}: {r.text}"
        return r.json()["answer"] or ""
    except Exception as e:
        return f"Error: {e}"

async def compare(compare_input: CompareInput):
    """Send the compare input to the llm
    :param compare_input: inputs that include list of models and a prompt that is passed to each model
    :return: response as a string in the order in which models are passed"""
    models = compare_input.models
    prompt = compare_input.prompt
    session_id = compare_input.session_id
    async with httpx.AsyncClient(base_url=AGENT_URL, timeout=130) as http:
        return await asyncio.gather(*(
        ask(http=http, session_id=session_id, model=model, prompt=prompt)
        for model in models)
        )

async def main() -> None:
    comp_input = CompareInput(
        models=["openai/gpt-oss-120b","openai/gpt-oss-20b"],
        prompt = "Tell the one thing you would suggest about Banglore",
        session_id = generate_session_id()
    )

    responses = await compare(comp_input)
    for model, answer in zip(comp_input.models,responses):
        print(f"\n--- {model} ---\n{answer}")

if __name__ == "__main__":
    asyncio.run(main())