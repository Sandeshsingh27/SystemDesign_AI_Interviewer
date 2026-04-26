# 📖 USAGE GUIDE — AI System Design Interviewer

A practical, step-by-step guide to actually **using** the project after it's installed.
For installation see [README.md](README.md).

---

## 🧩 What this app does

You play the role of a **candidate** in a system design interview.
The AI plays the role of a **Staff Software Engineer interviewer** that:

1. Gives you a vague problem (e.g. *"Design a URL Shortener"*).
2. Forces you to clarify requirements, scale, APIs, data model, trade-offs.
3. Drives the interview through 5 phases automatically.
4. At the end, produces a structured **scorecard** (0–100 + sub-scores + level estimate).

---

## 🚦 Prerequisites (one-time)

You need **at least one LLM provider** + the backend + the UI.

| # | Service     | Port  | How to start                                             |
| - | ----------- | ----- | -------------------------------------------------------- |
| 1 | **Ollama**  | 11434 | `ollama serve` *(skip if you only use GitHub Models)*    |
| 2 | **Backend** | 8000  | `uvicorn backend.main:app --reload --port 8000`          |
| 3 | **UI**      | 8501  | `streamlit run frontend/app.py`                          |

Open 3 terminals — one for each. The backend and UI terminals must have the venv activated.

> Make sure your `.env` `OLLAMA_MODEL` matches a model from `ollama list`.
> Recommended for this project: `gpt-oss:20b`, `gemma3:27b`, or `mistral:latest`.
> If you only want to use GitHub Models, set `GITHUB_TOKEN` in `.env` and pick
> the GitHub provider from the sidebar — Ollama is then optional.

---

## 🎬 Run an interview (UI walk-through)

### Step 1 — Open the UI
Go to <http://localhost:8501>.

### Step 2 — Choose a topic
In the **left sidebar**, type a topic. Examples:
- `Design a URL Shortener`
- `Design YouTube`
- `Design a Rate Limiter`
- `Design WhatsApp`
- `Design Twitter timeline`
- `Design a distributed cache`

### Step 3 — (Optional) Pick your LLM
The sidebar has two pickers under **🧠 LLM**:
- **Interview model** — used for every chat turn (streams tokens).
- **Evaluation model** — used for the final scorecard (returns JSON).

Provider options:
- **Ollama (local)** — free, private, slower JSON; great for streaming chat.
- **GitHub Models** — cloud, fast, free with rate limits; great for evaluation.

A common combo: **Ollama for interview** (fast streaming) + **GitHub Models for evaluation** (fast JSON).
Click **🔄 Refresh model list** if you've just installed a new Ollama model or accepted
a new GitHub Model in the marketplace.

### Step 4 — Start the interview
Click **🚀 Start new interview**.
The interviewer will open with a short problem statement and invite you to begin.

### Step 5 — Chat
Type in the chat box. Each turn, watch the sidebar:

- **Phase** moves through:
  `intro → requirements → high_level → deep_dive → evaluation`
- **Design Context (live)** JSON fills with everything you've agreed on so far —
  scale numbers, APIs, components, trade-offs. This is what stops the AI from "forgetting".

The AI will **not** give you the answer. It will keep poking holes — that's the point.

**Mid-stream controls** appear above the streaming bubble and on the last user message:
- **⏹ Stop** — ends the stream now and saves whatever tokens arrived (with a `(stopped by user)` marker).
- **✏️ Edit** — rewrite your last message; the assistant reply regenerates.
- **🔁 Retry** — appears after a hard error or a truncated reply; regenerates the last turn.

### Step 6 — Finish & evaluate
When you've covered the deep-dive, click **📝 Finish & Evaluate** in the sidebar.
You'll get a scorecard:

| Metric              | Range  | What it measures                                    |
| ------------------- | ------ | --------------------------------------------------- |
| Overall Score       | 0–100  | Holistic interview performance                      |
| Scalability         | 0–10   | Sharding, replication, growth handling              |
| Availability        | 0–10   | Failover, redundancy, SLA reasoning                 |
| Bottlenecks         | 0–10   | Identification + mitigation of hotspots             |
| API Design          | 0–10   | Endpoint clarity, contracts, idempotency            |
| Strengths / Gaps    | lists  | What you nailed / what you missed                   |
| Suggested Level     | string | `Below L4 / L4 / L5 / L6` rough calibration         |
| Feedback            | text   | 2–4 sentences of actionable critique                |

### Step 7 — Resume later
Each session has a **Session ID** in the sidebar.
Copy it, paste into **Resume session ID**, click **Resume**. Picks up exactly where you left off.

---

## 🔑 Use GitHub Models (cloud LLM)

Faster than local Ollama for evaluation and you can mix-and-match per session.

### 1. Generate a token
Go to <https://github.com/settings/personal-access-tokens/new> and create a
**fine-grained PAT** with **Account permissions → Models → Read-only**.
(Or a classic PAT at <https://github.com/settings/tokens/new> with `read:user`.)

### 2. Accept the model's terms
Open the model's playground (e.g. <https://github.com/marketplace/models/azure-openai/gpt-4o-mini/playground>)
and send a test message. This unlocks the model for your token.

### 3. Configure `.env`
```dotenv
GITHUB_TOKEN=github_pat_xxxxxxxxxxxxxxxxxxxxxx
GITHUB_MODELS_MODEL=openai/gpt-4o-mini
# Optional defaults (only used when no llm is picked from the UI):
EVAL_PROVIDER=github
```
Restart uvicorn (`--reload` does not re-read `.env`), refresh the UI, and the
GitHub provider will appear in the sidebar with the model catalog your token can use.

### Behind a corporate proxy / antivirus
If the request fails with `CERTIFICATE_VERIFY_FAILED`, your network is doing
TLS interception. Two options:
```dotenv
# Proper fix: point at the corp root cert
GITHUB_CA_BUNDLE=C:\path\to\corp-root-ca.pem

# Local-dev escape hatch (insecure, do NOT ship)
GITHUB_SSL_VERIFY=false
```

---

## 🏆 How to score well

The evaluator is **adversarial** — it penalizes hand-waving. To score high:

1. **Lead with numbers** — DAU, RPS, read/write ratio, storage growth, latency budget.
2. **Define APIs concretely** — method, path, request body, response body, status codes.
3. **Specify a data model** — tables/collections, primary keys, indexes, relationships.
4. **Justify every choice**:
   - SQL vs NoSQL → why?
   - Cache eviction → LRU? TTL? Why?
   - Sharding key → why this key, not that one?
5. **Talk about failure modes** — what happens when a node dies, the cache is cold, the queue backs up?
6. **Discuss trade-offs explicitly** — consistency vs availability, latency vs throughput, cost vs complexity.

If you skip a phase, the interviewer will pull you back. Don't try to jump straight to "I'll use Kafka".

---

## 💻 Use the API directly (no UI)

Interactive docs: <http://localhost:8000/docs>

> Every endpoint that hits an LLM also accepts an optional `llm` field:
> `{"llm": {"provider": "github", "model": "openai/gpt-4o-mini"}}`.
> Omit it to use the server defaults from `.env`.

### List available providers & models
```powershell
Invoke-RestMethod http://localhost:8000/providers
```

### Start a session
```powershell
$body = '{"topic":"Design a URL Shortener"}'
Invoke-RestMethod -Uri http://localhost:8000/sessions -Method POST -ContentType "application/json" -Body $body
```

#### …with a specific provider/model
```powershell
$body = '{"topic":"Design a URL Shortener","llm":{"provider":"github","model":"openai/gpt-4o-mini"}}'
Invoke-RestMethod -Uri http://localhost:8000/sessions -Method POST -ContentType "application/json" -Body $body
```

### Send a message
```powershell
$id = "PASTE_SESSION_ID_HERE"
$body = '{"message":"Assume 500M URLs/year and 10K RPS reads, 100 RPS writes."}'
Invoke-RestMethod -Uri "http://localhost:8000/sessions/$id/chat" -Method POST -ContentType "application/json" -Body $body
```

### Get evaluation (with a fast cloud model)
```powershell
$body = '{"llm":{"provider":"github","model":"openai/gpt-4o-mini"}}'
Invoke-RestMethod -Uri "http://localhost:8000/sessions/$id/evaluate" -Method POST -ContentType "application/json" -Body $body
```

### List all past sessions
```powershell
Invoke-RestMethod -Uri http://localhost:8000/sessions
```

### Get full transcript of a session
```powershell
Invoke-RestMethod -Uri "http://localhost:8000/sessions/$id"
```

---

## ⚙️ Configuration (`.env`)

### Core
| Variable           | Purpose                                            | Example                                                                       |
| ------------------ | -------------------------------------------------- | ----------------------------------------------------------------------------- |
| `OLLAMA_BASE_URL`  | Where Ollama is running                            | `http://localhost:11434`                                                      |
| `OLLAMA_MODEL`     | Default local model for the interview              | `llama3.1:8b`                                                                 |
| `OLLAMA_TIMEOUT`   | Seconds to wait for a model reply                  | `120`                                                                         |
| `OLLAMA_EVAL_MODEL`| Override model for evaluation only (Ollama)        | `mistral:latest` *(blank = reuse `OLLAMA_MODEL`)*                             |
| `OLLAMA_EVAL_TIMEOUT`| Longer ceiling for evaluation                    | `600`                                                                         |
| `DATABASE_URL`     | SQLite (default) or Postgres                       | `sqlite:///./sdinterviewer.db` or `postgresql+psycopg2://user:pw@host:5432/db`|
| `API_HOST`         | Backend bind host                                  | `0.0.0.0`                                                                     |
| `API_PORT`         | Backend port                                       | `8000`                                                                        |

### GitHub Models (optional)
| Variable                | Purpose                                                              | Example                              |
| ----------------------- | -------------------------------------------------------------------- | ------------------------------------ |
| `EVAL_PROVIDER`         | Default eval provider when UI doesn't pick one                       | `ollama` or `github`                 |
| `GITHUB_TOKEN`          | PAT with **Models: Read** permission                                 | `github_pat_xxx`                     |
| `GITHUB_MODELS_BASE_URL`| API base                                                             | `https://models.github.ai/inference` |
| `GITHUB_MODELS_MODEL`   | Default GitHub model                                                 | `openai/gpt-4o-mini`                 |
| `GITHUB_MODELS_TIMEOUT` | Request timeout (s)                                                  | `120`                                |
| `GITHUB_CA_BUNDLE`      | Custom CA file (corp proxy)                                          | `C:\certs\corp-root.pem`            |
| `GITHUB_SSL_VERIFY`     | `false` to disable TLS verify (insecure, local dev only)             | `true`                               |

> ⚠️ After editing `.env`, **restart uvicorn**. `--reload` only watches Python files.
> Settings are also cached in-process, so a restart is required for any env change.

---

## 🐘 Switch to PostgreSQL (optional)

```powershell
docker compose up -d
```

Edit `.env`:
```
DATABASE_URL=postgresql+psycopg2://sdinterviewer:sdinterviewer@localhost:5432/sdinterviewer
```

Restart uvicorn. Tables are auto-created. Inspect data via pgAdmin at <http://localhost:5050>.

---

## �️ Database — what's stored & where

The backend persists every interview so you can resume, audit, or analyze sessions later.

### Where the data lives
| Mode (set via `DATABASE_URL`)                                                       | Storage location                                       |
| ----------------------------------------------------------------------------------- | ------------------------------------------------------ |
| `sqlite:///./sdinterviewer.db` *(default)*                                          | File `sdinterviewer.db` in project root                |
| `postgresql+psycopg2://sdinterviewer:sdinterviewer@localhost:5432/sdinterviewer`    | Postgres container, Docker volume `pgdata`             |

> ⚠️ After changing `DATABASE_URL`, **fully restart uvicorn** (`--reload` does NOT re-read `.env`).

### Tables (defined in [backend/models.py](backend/models.py))

#### `sessions` — one row per interview
| Column           | Type     | Description                                                                                       |
| ---------------- | -------- | ------------------------------------------------------------------------------------------------- |
| `id`             | string   | Session ID shown in the UI sidebar (16-char hex)                                                  |
| `topic`          | string   | e.g. `Design a URL Shortener`                                                                     |
| `phase`          | string   | `intro` / `requirements` / `high_level` / `deep_dive` / `evaluation` / `done`                     |
| `design_context` | JSON     | Live "anti-drift" object — agreed scale numbers, APIs, components, trade-offs                     |
| `created_at`    | datetime | Interview start                                                                                   |
| `updated_at`    | datetime | Last activity                                                                                     |

#### `messages` — every chat turn (1:N with `sessions`)
| Column       | Type     | Description                          |
| ------------ | -------- | ------------------------------------ |
| `id`         | int      | Auto-increment PK                    |
| `session_id` | FK       | → `sessions.id`                      |
| `role`       | string   | `user` or `assistant`                |
| `content`    | text     | Raw message text                     |
| `created_at` | datetime | When the turn occurred               |

#### `evaluations` — final scorecard (1:1 with `sessions`)
| Column       | Type     | Description                                                                                          |
| ------------ | -------- | ---------------------------------------------------------------------------------------------------- |
| `id`         | int      | Auto-increment PK                                                                                    |
| `session_id` | FK       | → `sessions.id` (unique — one eval per session; re-evaluating replaces the previous row)             |
| `score`      | int      | Overall 0–100                                                                                        |
| `data`       | JSON     | Full `EvaluationModel` (sub-scores, strengths, gaps, feedback, suggested level)                      |
| `created_at` | datetime | When the scorecard was generated                                                                     |

### Inspecting the data

#### Via the API (always works, both backends)
```powershell
Invoke-RestMethod http://localhost:8000/sessions             # list all
Invoke-RestMethod http://localhost:8000/sessions/<id>        # full transcript + design context
```

#### SQLite (file mode)
- VS Code: install the **SQLite Viewer** extension → click `sdinterviewer.db`.
- CLI:
  ```powershell
  sqlite3 .\sdinterviewer.db ".tables"
  sqlite3 .\sdinterviewer.db "SELECT id, topic, phase, updated_at FROM sessions ORDER BY updated_at DESC;"
  ```

#### Postgres (container mode) — pgAdmin
1. Open <http://localhost:5050> → login (`admin@admin.com` / `admin`).
2. *Add New Server*: Host `postgres`, Port `5432`, User `sdinterviewer`, Password `sdinterviewer`.
3. Browse: `Servers → sdinterviewer → Databases → sdinterviewer → Schemas → public → Tables`.

#### Postgres — psql one-liner
```powershell
docker exec -it sdinterviewer-postgres psql -U sdinterviewer -d sdinterviewer -c "SELECT id, topic, phase FROM sessions ORDER BY updated_at DESC;"
```

### Useful queries

```sql
-- Most recent interviews
SELECT id, topic, phase, updated_at FROM sessions ORDER BY updated_at DESC LIMIT 10;

-- Best scores
SELECT s.topic, e.score, e.created_at
FROM evaluations e JOIN sessions s ON s.id = e.session_id
ORDER BY e.score DESC LIMIT 10;

-- Average score per topic
SELECT s.topic, AVG(e.score)::int AS avg_score, COUNT(*) AS attempts
FROM evaluations e JOIN sessions s ON s.id = e.session_id
GROUP BY s.topic ORDER BY avg_score DESC;

-- Full transcript of a session
SELECT role, content, created_at FROM messages
WHERE session_id = '<paste_session_id>' ORDER BY id;
```

### Reset the database

```powershell
# SQLite
Remove-Item .\sdinterviewer.db

# Postgres (also wipes the named volume)
docker compose down -v
docker compose up -d
```

Restart uvicorn — empty tables are recreated automatically.

---

## �🛠️ Troubleshooting

| Symptom                                                | Cause                                            | Fix                                                                  |
| ------------------------------------------------------ | ------------------------------------------------ | -------------------------------------------------------------------- |
| `502 Bad Gateway` on **Start new interview**           | Ollama down OR `OLLAMA_MODEL` not pulled         | `ollama serve`; `ollama list`; update `.env`; restart uvicorn        |
| `Failed to start: Connection refused`                  | Backend not running                              | Start `uvicorn` in another terminal                                  |
| First reply is very slow (30s+)                        | Ollama loading model into RAM/VRAM               | Wait — subsequent turns are fast                                     |
| Streamlit shows `streamlit: command not found`         | venv not activated                               | Activate venv, then `pip install -r requirements.txt`                |
| Phase never advances past `requirements`               | You haven't actually clarified scale + functions | Give concrete numbers and a list of must-have features               |
| Evaluation returns weak / generic feedback             | Model too small for nuanced scoring              | Switch eval model to `gpt-oss:20b`, `gemma3:27b`, or GitHub Models   |
| `psycopg2` build error during `pip install`            | No prebuilt wheel for your Python version        | Already pinned to `2.9.10`; ensure that version is installed         |
| Can't connect from a remote machine                    | UI hardcoded to `localhost`                      | Set `$env:API_URL="http://<host>:8000"` before launching Streamlit   |
| `Ollama timed out after 120s` on **Finish & Evaluate** | Long transcript + slow model                     | Raise `OLLAMA_EVAL_TIMEOUT`, or pick a GitHub model in the UI        |
| `CERTIFICATE_VERIFY_FAILED` on GitHub Models           | Corporate TLS interception                       | Set `GITHUB_CA_BUNDLE` to corp root cert, or `GITHUB_SSL_VERIFY=false` (dev) |
| `403 No access to model` on GitHub Models              | Haven't accepted the model's terms               | Open the model's playground on the marketplace and send one message  |
| `401 Unauthorized` on GitHub Models                    | PAT missing **Models: Read**                     | Regenerate token with the right permission                           |
| Sidebar model dropdown is empty                        | Provider unavailable (no token / Ollama down)    | Fix the provider, click **🔄 Refresh model list**                     |

---

## 🧪 Quick smoke test (after setup)

```powershell
# 1. Backend healthy?
Invoke-RestMethod http://localhost:8000/health
# Expect: { status = "ok"; model = "<your default OLLAMA_MODEL>" }

# 2. Providers + model lists?
Invoke-RestMethod http://localhost:8000/providers
# Expect: ollama (with your local models) and github (available=true if token set)

# 3. Ollama healthy?
Invoke-RestMethod http://localhost:11434/api/tags
# Expect: list of models

# 4. UI healthy?
# Open http://localhost:8501 in browser
```

If all three pass, you're good. Start an interview.

---

## 📚 Suggested practice topics by level

| Target Level | Topics to practice                                                  |
| ------------ | ------------------------------------------------------------------- |
| **L4**       | URL Shortener, Pastebin, Rate Limiter, Key-Value Store              |
| **L5**       | Twitter Timeline, Instagram Feed, Uber, WhatsApp, Distributed Cache |
| **L6**       | YouTube, Google Drive, Search Autocomplete, Ad Click Aggregator     |

Run multiple interviews on the same topic — your scorecard should improve as you internalize the trade-offs.
