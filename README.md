# 🎤 AI System Design Interviewer

An adversarial **AI System Design interviewer** that asks architectural questions
(e.g., *"Design a URL Shortener"*), drives a multi-phase interview, and produces
**structured feedback** (scalability, availability, bottlenecks, API design).

Runs **fully local** with **Ollama** — or switch to **GitHub Models** (cloud) per
request from the UI. No OpenAI key needed.

## ✨ Features

- **Pluggable LLM providers** — pick provider + model from the sidebar per session
  (interview model and evaluation model can be different).
  - **Ollama** (local, free, streams tokens)
  - **GitHub Models** (cloud, OpenAI-compatible, fast, free with rate limits)
- Phase-based state machine: `intro → requirements → high_level → deep_dive → evaluation`
- Adversarial Staff Engineer persona (forces trade-offs, no hand-waving)
- Live **Design Context** JSON that prevents context drift
- **SSE token streaming** with mid-stream **Stop**, **Retry**, and **Edit-last** controls
- Partial-output preservation if the stream is cut short (timeout / OOM)
- Structured evaluation via **Pydantic + JSON-mode + retry-on-invalid**
- Persistent sessions (resume any interview by ID)
- SQLite by default; PostgreSQL ready via `DATABASE_URL`
- Streamlit chat UI

## 🧱 Stack

| Layer    | Tech                                                         |
| -------- | ------------------------------------------------------------ |
| LLM      | **Ollama** (local) and/or **GitHub Models** (cloud)          |
| Backend  | FastAPI + SQLAlchemy 2 + Pydantic 2 + httpx                  |
| DB       | SQLite (dev) / PostgreSQL (prod)                             |
| Frontend | Streamlit                                                    |

## 🚀 Quick start

### 1. Install Ollama and pull a model
```powershell
# Install from https://ollama.com
ollama pull llama3.1:8b
ollama serve   # if not already running on :11434
```

> For better quality use `qwen2.5:14b` or `llama3.1:70b` (needs strong GPU).

### 2. Setup Python env
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
```

### 3. Run the backend
```powershell
uvicorn backend.main:app --reload --port 8000
```

API docs: http://localhost:8000/docs

### 4. Run the frontend (Streamlit)

Open a **second terminal**, activate the same venv, and start Streamlit.

**PowerShell:**
```powershell
cd C:\Users\ssi51\Documents\Project\SystemDesignInterviewerAI
.\.venv\Scripts\Activate.ps1
streamlit run frontend/app.py
```

**Git Bash:**
```bash
cd /c/Users/ssi51/Documents/Project/SystemDesignInterviewerAI
source .venv/Scripts/activate
streamlit run frontend/app.py
```

**CMD:**
```cmd
cd C:\Users\ssi51\Documents\Project\SystemDesignInterviewerAI
.venv\Scripts\activate.bat
streamlit run frontend/app.py
```

Streamlit auto-opens http://localhost:8501. If it doesn't, open it manually.

#### Optional: point the UI to a non-default backend
If your FastAPI is not on `http://localhost:8000`, set `API_URL` **before** launching Streamlit.

```powershell
# PowerShell
$env:API_URL = "http://localhost:8000"
streamlit run frontend/app.py
```
```bash
# Git Bash
export API_URL=http://localhost:8000
streamlit run frontend/app.py
```

#### Run on a different port
```powershell
streamlit run frontend/app.py --server.port 8600
```

#### Troubleshooting
| Symptom | Fix |
| ------- | --- |
| `streamlit: command not found` | Activate the venv, then `pip install -r requirements.txt`. |
| UI loads but "Failed to start" | Backend isn't running. Start `uvicorn` in the other terminal. |
| `ConnectionError` to Ollama | Run `ollama serve` and confirm the model is pulled (`ollama list`). |
| First reply is very slow | Local model warm-up — subsequent turns are faster. |

#### Using the app
1. In the left sidebar, set the **Topic** (e.g. *Design a Rate Limiter*).
2. Click **🚀 Start new interview** — the interviewer opens with a problem statement.
3. Chat in the input box. The **Phase** and **Design Context** in the sidebar update live.
4. When done, click **📝 Finish & Evaluate** for the structured scorecard.
5. To resume later, copy the **Session ID** from the sidebar and paste it into **Resume session ID**.

## 🧠 How the state machine works

Every chat turn:
1. User message is stored.
2. Interviewer LLM reply is generated using:
   - System persona prompt
   - `topic`, current `phase`, and live `design_context`
   - Full message history
3. A second classifier call updates `phase` and `design_context`
   (with strict JSON-mode + Pydantic validation + auto-retry).

This keeps the interview on rails and stops the model from forgetting earlier
agreed scale numbers, APIs, or data models.

## 🔌 API

| Method | Path                                       | Purpose                                      |
| ------ | ------------------------------------------ | -------------------------------------------- |
| GET    | `/health`                                  | Health + active default model                |
| GET    | `/providers`                               | Available providers + models (UI discovery)  |
| POST   | `/sessions`                                | Start a new interview                        |
| GET    | `/sessions`                                | List interviews                              |
| GET    | `/sessions/{id}`                           | Fetch full session                           |
| POST   | `/sessions/{id}/chat`                      | Send candidate message (sync)                |
| POST   | `/sessions/{id}/chat/stream`               | Stream interviewer reply (SSE)               |
| POST   | `/sessions/{id}/retry/stream`              | Re-stream the last reply                     |
| POST   | `/sessions/{id}/edit_last/stream`          | Edit last user message + re-stream reply     |
| POST   | `/sessions/{id}/save_partial`              | Persist a stopped/truncated reply            |
| POST   | `/sessions/{id}/evaluate`                  | Generate structured scorecard                |

All request bodies that hit an LLM accept an optional `llm` field:
```json
{ "message": "...", "llm": { "provider": "github", "model": "openai/gpt-4o-mini" } }
```
Omit it to use the server-side defaults from `.env`.

## 🧠 Multi-provider LLM

The sidebar exposes two independent pickers:
- **Interview model** — drives every chat turn (streaming)
- **Evaluation model** — drives the final scorecard (JSON-mode)

Both dropdowns are populated live from `GET /providers`, which lists:
- All locally-installed Ollama models (`ollama list`)
- All GitHub Models your token has access to

### Use GitHub Models

1. Create a PAT with **Models: Read** at <https://github.com/settings/personal-access-tokens/new>.
2. Set in `.env`:
   ```dotenv
   GITHUB_TOKEN=github_pat_xxx
   # Optional: change the default model
   GITHUB_MODELS_MODEL=openai/gpt-4o-mini
   ```
3. Restart uvicorn, refresh the UI, pick `GitHub Models` in the sidebar.

#### TLS behind a corporate proxy / antivirus
If you see `CERTIFICATE_VERIFY_FAILED`, your network is intercepting TLS. Either:
- Point at your corporate root cert: `GITHUB_CA_BUNDLE=C:\path\to\corp-root.pem`
- Or (local dev only) `GITHUB_SSL_VERIFY=false`

### Add a new provider
Implement a class with the same async interface as `OllamaClient`
(`chat`, `chat_stream`, `chat_structured`), then register it in
[backend/llm/factory.py](backend/llm/factory.py). It will appear in the
sidebar dropdown automatically.

## 🐘 Use PostgreSQL (Docker Desktop)

A ready-to-go [docker-compose.yml](docker-compose.yml) is included with **Postgres 16** + **pgAdmin**.

### 1. Start the database
```powershell
docker compose up -d
```

This starts:
| Service  | URL / Port                  | Default creds                    |
| -------- | --------------------------- | -------------------------------- |
| Postgres | `localhost:5432`            | `sdinterviewer / sdinterviewer`  |
| pgAdmin  | http://localhost:5050       | `admin@admin.com / admin`        |

Data is persisted in the named volume `pgdata` (survives container restarts).

### 2. Point the backend at Postgres
In `.env`, comment out the SQLite line and use:
```
DATABASE_URL=postgresql+psycopg2://sdinterviewer:sdinterviewer@localhost:5432/sdinterviewer
```

### 3. Run the backend
```powershell
uvicorn backend.main:app --reload --port 8000
```
Tables are auto-created on startup.

### Useful commands
```powershell
docker compose ps              # status
docker compose logs -f postgres
docker compose down            # stop (keeps data)
docker compose down -v         # stop AND wipe data
```

### Connect from pgAdmin
In pgAdmin (http://localhost:5050) → *Add New Server*:
- **Host**: `postgres` (container name)
- **Port**: `5432`
- **User**: `sdinterviewer`
- **Password**: `sdinterviewer`

## 🛣️ Roadmap

- Whiteboard (Excalidraw) + vision model for diagram critique
- Voice mode (Whisper STT + TTS)
- Leaderboard vs. L4/L5/L6 reference scores
- Streaming responses (Ollama supports it; FastAPI SSE)

## 📁 Layout

```
backend/
  main.py              FastAPI app + routes (incl. /providers, SSE endpoints)
  interview_engine.py  Stateless orchestrator; takes an LLM client per call
  llm/
    ollama_client.py        Async Ollama client + JSON retry
    github_models_client.py Async GitHub Models (OpenAI-compatible) client
    factory.py              Provider registry + discovery (make_client / discover)
    prompts.py              Interviewer / phase / evaluation prompts
  models.py            SQLAlchemy ORM (Session, Message, Evaluation)
  schemas.py           Pydantic request/response models (incl. LLMSelection)
  database.py          Engine + session factory
  config.py            Settings via pydantic-settings
frontend/
  app.py               Streamlit chat UI (LLM picker, streaming, stop/retry/edit)
```
