# 🎤 AI System Design Interviewer

An adversarial **AI System Design interviewer** that asks architectural questions
(e.g., *"Design a URL Shortener"*), drives a multi-phase interview, and produces
**structured feedback** (scalability, availability, bottlenecks, API design).

Runs **fully local** with **Ollama** — no OpenAI key needed.

## ✨ Features

- Phase-based state machine: `intro → requirements → high_level → deep_dive → evaluation`
- Adversarial Staff Engineer persona (forces trade-offs, no hand-waving)
- Live **Design Context** JSON that prevents context drift
- Structured evaluation via **Pydantic + JSON-mode + retry-on-invalid**
- Persistent sessions (resume any interview by ID)
- SQLite by default; PostgreSQL ready via `DATABASE_URL`
- Streamlit chat UI

## 🧱 Stack

| Layer    | Tech                                |
| -------- | ----------------------------------- |
| LLM      | **Ollama** (`llama3.1:8b` default)  |
| Backend  | FastAPI + SQLAlchemy 2 + Pydantic 2 |
| DB       | SQLite (dev) / PostgreSQL (prod)    |
| Frontend | Streamlit                           |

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

| Method | Path                              | Purpose                       |
| ------ | --------------------------------- | ----------------------------- |
| POST   | `/sessions`                       | Start a new interview         |
| GET    | `/sessions/{id}`                  | Fetch full session            |
| POST   | `/sessions/{id}/chat`             | Send candidate message        |
| POST   | `/sessions/{id}/evaluate`         | Generate structured scorecard |
| GET    | `/sessions`                       | List interviews               |
| GET    | `/health`                         | Health + active model         |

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
  main.py              FastAPI app + routes
  interview_engine.py  Orchestrates LLM calls per phase
  llm/
    ollama_client.py   Async Ollama client + JSON retry
    prompts.py         Interviewer / phase / evaluation prompts
  models.py            SQLAlchemy ORM (Session, Message, Evaluation)
  schemas.py           Pydantic request/response models
  database.py          Engine + session factory
  config.py            Settings via pydantic-settings
frontend/
  app.py               Streamlit chat UI
```
