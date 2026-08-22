# Kram (ក្រម)

AI-powered Cambodian legal information system. Ask questions about Cambodian law in plain language and get answers grounded in the actual legal texts, with article-level citations.

Built on a retrieval-augmented generation (RAG) architecture — forked from a general-purpose RAG project and adapted for Cambodian law. Designed for citizens, businesses, and researchers.

## Tech Stack

- **Frontend:** Vue 3 + Vite + Tailwind CSS v4
- **Backend:** Python + FastAPI + Uvicorn
- **Database:** PostgreSQL 16 (tsvector full-text search with GIN index)
- **LLM:** Claude Haiku 4.5 via AWS Bedrock (prompt caching, 1h TTL)
- **PDF Processing:** PyMuPDF

## How It Works

Kram uses an **agentic tool-use loop**: the LLM receives a question and autonomously decides which tools to call, up to 25 iterations per request.

| Tool | Description |
|------|-------------|
| `list_laws` | Lists all laws in the database |
| `law_search` | Full-text keyword search with synonym expansion and relevance ranking |
| `law_index` | Table of contents for a specific law |
| `law_read` | Full text of selected law sections |
| `legal_analysis` | Structured subsumption reasoning — decomposes provisions into elements, tests each against the user's facts, checks exceptions, reaches a conclusion |

Search uses PostgreSQL tsvector with a synonym dictionary (~50 entries) that translates citizen language into legal terms (e.g. "fired" -> termination, dismissal).

Responses stream via SSE with a live research timeline. Generation runs in a background thread — survives client disconnects, flushes partial content every 2 seconds, and conversations are URL-addressable.

## Project Structure

```
kram/
  manuals/                         Source law PDFs
  ingest.py                        PDF -> chunks -> database pipeline
  backend/
    main.py                        FastAPI entry point
    routes/
      auth.py                      Login, logout, session management
      chat.py                      Streaming chat via SSE
    services/
      agent.py                     Agentic tool-use loop
      llm.py                       AWS Bedrock client (streaming + retry)
      prompt.py                    System prompt with reasoning framework
      law_catalog.py               Canonical law name mapping
      tools/                       Tool implementations
    database/
      migrate.py                   Schema migrations (idempotent)
      create_user.py               CLI user creation
      ingest.py                    Load JSON chunks into PostgreSQL
    data/                          Per-law JSON files
  frontend/
    src/
      views/Chat.vue               Main chat interface
      views/Login.vue              Login page
      components/Sidebar.vue       Conversations and user menu
```

## Setup

### Prerequisites

- Python 3.12+, Node.js 20.19+, PostgreSQL 16+
- AWS account with Bedrock access (Claude Haiku 4.5 in `ap-southeast-1`)

### Database

```sh
sudo -u postgres psql
CREATE DATABASE kram;
CREATE USER kram_user WITH PASSWORD '...';
GRANT ALL PRIVILEGES ON DATABASE kram TO kram_user;
```

### Backend

```sh
cd backend
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
```

Create `backend/.env`:

```
DATABASE_URL=postgresql://kram_user:...@127.0.0.1:5432/kram
AWS_ACCESS_KEY_ID=...
AWS_SECRET_ACCESS_KEY=...
AWS_REGION=ap-southeast-1
LLM_MODEL_ID=global.anthropic.claude-haiku-4-5-20251001-v1:0
SESSION_SECRET=<generate-with-secrets.token_urlsafe(48)>
BUDGET_LIMIT=100
ALLOWED_ORIGINS=http://localhost:5173
```

```sh
python -m database.init_db
python -m database.ingest
uvicorn main:app --reload
```

### Frontend

```sh
cd frontend
echo "VITE_API_URL=http://localhost:8000" > .env
npm install && npm run dev
```

## Production (Docker)

```sh
# Root .env: DB_PASSWORD, SESSION_SECRET
docker compose up --build -d
docker compose exec backend python -m database.create_user
```

Backend auto-runs migrations and seeds law data on first startup. AWS credentials come from the EC2 instance IAM role.

## Adding New Laws

```sh
python ingest.py                          # all PDFs in manuals/
python ingest.py document.pdf             # single file
python ingest.py --law-name "Civil Code"  # override auto-detected name
python ingest.py --process-only           # JSON only, no DB write
```

## Managing Users

```sh
cd backend
python -m database.create_user    # prompted for username, password, role
```

## Database

| Table | Purpose |
|-------|---------|
| `chunks` | Law text chunks (law_name, law_code, section, page) |
| `chunk_blocks` | Text blocks with tsvector column and GIN index |
| `users` | Accounts (username, argon2 hash, role) |
| `conversations` | Per-user chat threads |
| `messages` | Messages with sources (JSONB) and usage (JSONB) |
| `usage_log` | Permanent token usage record |

Usage tracking: each response logs tokens to `usage_log`. Set `BUDGET_LIMIT` (dollars) to enforce a spending cap.

## API

| Method | Endpoint | Description |
|--------|----------|-------------|
| `POST` | `/api/login` | Sign in, sets session cookie |
| `GET` | `/api/me` | Current user or 401 |
| `POST` | `/api/logout` | Clear session |
| `GET` | `/api/usage` | Global spend `{ spent, limit }` |
| `GET` | `/api/conversations` | List conversations |
| `GET` | `/api/conversations/:id` | Load conversation with messages |
| `DELETE` | `/api/conversations/:id` | Delete conversation |
| `PATCH` | `/api/conversations/:id` | Rename conversation |
| `POST` | `/api/chat/stream` | Streaming chat via SSE |

Auto-generated docs at `http://localhost:8000/docs`.

## Current Corpus

10 laws, ~3,200 chunks, ~930 indexed pages.

| Law | Code | Pages |
|-----|------|-------|
| Civil Code | CC | 300 |
| Code of Civil Procedure | CCP | 151 |
| Code of Criminal Procedure | CCRP | 169 |
| Constitution | CONST | 29 |
| Criminal Code | CRIM | 156 |
| Labour Law | LAB | 105 |
| Land Law | LAND | 57 |
| Law on Investment | INV | 12 |
| Law on Marriage and Family | MAR | 27 |
| Law on Taxation | TAX | 37 |

## Vision

Make Cambodian law accessible to every citizen. Current focus is legal texts, with plans to expand to government procedures (land registration, business licensing, permits).

## License

GPL-3.0 — see [LICENSE](LICENSE).
