# Model Compare Chat

Send one prompt to up to four LLMs in parallel and compare their answers side by side.
Each model can call tools and keeps its own conversation memory.

## Features

- Pick up to 4 models from those available on Groq
- One shared prompt, one answer box per model
- Models run in parallel
- Tool calling through a separate tools service
- Memory stored in Redis, separately for each session and model

## Architecture

```
Browser -> frontend (Gradio) -> agents (FastAPI) -> Groq API
                                   |      |
                                   |      +-> tools (FastAPI) -> weather API
                                   +-> redis (memory) <- tools (history)
```

| Service    | Folder   | Role                               | Port                      |
|------------|----------|------------------------------------|---------------------------|
| `frontend` | `ui/`    | Web page; calls the agent per model | 8080 (host) -> 7860      |
| `agents`   | `agent/` | LLM loop: model, tools, memory     | 9000 (inside Compose)     |
| `tools`    | `tools/` | Runs the tools                     | 7000 (inside Compose)     |
| `redis`    | image    | Conversation memory                | 6379 (inside Compose)     |

## Tools

| Tool           | What it does                                        |
|----------------|-----------------------------------------------------|
| `randomnumber` | Generates a random number between two given numbers |
| `weather`      | Gets the weather for a city from a weather API      |
| `history`      | Retrieves the recent messages of a given session    |
| `get_datetime` | Returns the current date and time                   |
| `calculator`   | Evaluates a math expression using Python `eval`     |

## Setup

You need Docker Desktop and a [Groq API key](https://console.groq.com/keys).

1. Create a `.env` file next to `docker-compose.yml`:

   ```
   GROQ_KEY=your_key_here
   ```

2. Start the app:

   ```bash
   docker compose up -d --build
   ```

3. Open http://localhost:8080

Stop it with `docker compose down`.

## Memory

Each conversation is a Redis list named `history:<session_id>:<model>`.
Reloading the page starts a new session.

```bash
# List conversations
docker compose exec redis redis-cli --scan --pattern 'history:*'

# Delete one
docker compose exec redis redis-cli DEL "history:<session_id>:<model>"

# Delete everything (cannot be undone)
docker compose exec redis redis-cli FLUSHDB
```

## Troubleshooting

```bash
docker compose ps                  # are all services running?
docker compose logs -f agents      # watch the agent's logs
```

- **413 "Request too large"**: the request exceeds your Groq tokens-per-minute limit.
  Lower `max_completion_tokens` or `MAX_HISTORY` in `agent/app.py`.
- **Code changes not showing**: rebuild with `docker compose up -d --build`.

## Security

- Keep `.env` out of Git and Docker images (`.gitignore`, `.dockerignore`).
- **`calculator` uses `eval`, which can run any Python code, not only math.**
  Use this app locally only. Replace `eval` with a safe expression parser before deploying or sharing it.

## Planned

- Show the tool calls, rounds and time under each answer
- Sidebar listing past sessions