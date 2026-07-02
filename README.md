# Kram (ក្រម)

A Cambodian legal information system. Citizens, businesses, and researchers query an AI assistant across Cambodian law documents, instead of navigating complex legal texts alone.

Answers are grounded in the actual legal texts (articles, chapters, provisions) with source citations, making Cambodian law accessible and understandable.

## Tech Stack

- **Frontend:** Vue 3 + Vite + Tailwind CSS v4 + vue-router
- **Backend:** Python + FastAPI + Pydantic + Uvicorn
- **Database:** PostgreSQL (structured storage + tsvector full-text search with GIN index)
- **LLM:** Claude Haiku 4.5 via AWS Bedrock (Singapore region, prompt caching with 1h TTL)
- **PDF processing:** PyMuPDF for text extraction

## Project Structure

```
kram/
  manuals/                           -- Drop law PDF documents here
  backend/
    main.py                        -- FastAPI app entry point (CORS, lifespan, Bedrock keepalive)
    routes/
      auth.py                      -- /api/login, /api/me, /api/logout
      chat.py                      -- /api/health, /api/chat, /api/chat/stream (background thread + incremental save)
    models/
      schemas.py                   -- Pydantic request/response models
    database/
      connection.py                -- PostgreSQL connection helper
      migrate.py                   -- Schema migration runner (safe, idempotent)
      create_user.py               -- CLI: create user accounts
      init_db.py                   -- CLI: run migrations (default) or --reset for dev
      ingest.py                    -- Load chunks into PostgreSQL (--json PATH supported)
    services/
      agent.py                     -- Agentic tool-use loop (non-streaming + streaming)
      llm.py                       -- AWS Bedrock client (invoke + streaming)
      auth.py                      -- Session cookies (itsdangerous) + password hashing (argon2)
      prompt.py                    -- System prompt (section functions, static layer pattern)
      law_catalog.py               -- Canonical law name mapping (code → name)
      tools/
        __init__.py                -- Tool registry (schemas + dispatch)
        search.py                  -- law_search + law_index + law_read (tsvector + synonym expansion)
        inventory.py               -- list_laws: list all laws in the corpus
    data/                          -- Per-law JSON files (tracked in git)
  frontend/
    src/
      App.vue                      -- Root component with router-view
      main.js                      -- Vue app bootstrap
      auth.js                      -- Reactive auth state, checkAuth(), logout()
      router/index.js              -- Vue Router config (auth guard)
      components/Sidebar.vue       -- Collapsible sidebar (conversations, user menu, usage)
      views/Login.vue              -- Login page
      views/Chat.vue               -- Main chat interface (welcome + conversation)
      components/PasteChips.vue    -- Composer chips for folded long pastes
      assets/main.css              -- Global styles
    index.html                     -- SPA entry point
    vite.config.js                 -- Vite config (Vue plugin, Tailwind, production minify)
  ingest.py                        -- PDF → chunks → database pipeline
```

## How It Works

Kram uses an **agentic tool-use loop**: the LLM receives the user's question and decides which tools to call. Each iteration can invoke one or more tools, and the loop runs up to 25 iterations per request.

The retrieval follows an **agent-driven hierarchical** pattern -- the same way a person researches: scan the index, pick what's relevant, read it.

**Available tools:**

| Tool | Description |
|------|-------------|
| `list_laws` | Lists all laws in the database (name + code) |
| `law_search` | Full-text keyword search across all law content with synonym expansion and relevance ranking |
| `law_index` | Lists available sections in a law document -- the table of contents |
| `law_read` | Fetches the full text of selected law sections |
| `legal_analysis` | Structured legal reasoning -- decomposes a provision into elements, tests each against the user's facts, checks exceptions and conflicts, and reaches a conclusion before the model writes its answer |

**Search pipeline:** `law_search` uses PostgreSQL tsvector with a GIN index for stemmed full-text search. A built-in synonym dictionary (~50 entries) translates citizen language into legal terms (e.g. "fired" -> termination, dismissal; "landlord" -> lessor). Multi-word queries use OR semantics with `ts_rank_cd` relevance ranking so partial matches surface with best results first.

**Reasoning framework:** The system prompt guides the model through 7 stages: extract facts, map to legal domains, generate search terms, search with law filters, cross-check secondary legal angles, analyze provisions using the subsumption method, and write the answer. The analysis stage (Stage 6) uses the `legal_analysis` tool to force structured reasoning -- the model must break each provision into its conditions/elements, verify each element against the user's facts (met/not met/unclear), check for exceptions and legal hierarchy conflicts, and reach an explicit conclusion before writing the response. This follows the civil law subsumption method used by courts in Cambodia's French-influenced legal system.

The frontend streams responses via SSE (`/api/chat/stream`), showing a live research timeline while the agent works and rendering the final markdown answer with collapsible source citations and per-message token cost breakdown. Pastes longer than 1000 characters fold into removable chips instead of flooding the composer; the full text still reaches the model.

LLM generation runs in a background thread decoupled from the SSE connection. If the client disconnects (refresh, tab close), the thread continues and saves the result to the database. Partial content is flushed every 2 seconds so reloads pick up progress. Conversations are URL-addressable (`/chat/:id`) — refresh lands on the same conversation.

## Setup

### Prerequisites

- Python 3.12+
- Node.js 20.19+ (or 22.12+)
- PostgreSQL 16+
- AWS account with Bedrock access (Claude Haiku 4.5 in `ap-southeast-1`)

### 1. Database

```sh
sudo dnf install postgresql-server postgresql-contrib
sudo postgresql-setup --initdb
sudo systemctl enable --now postgresql

sudo -u postgres psql
postgres=# CREATE DATABASE kram;
postgres=# \c kram
postgres=# CREATE USER kram_user WITH PASSWORD '...';
postgres=# GRANT ALL PRIVILEGES ON DATABASE kram TO kram_user;
```

If you hit `Ident authentication failed`, use `127.0.0.1` instead of `localhost` in `DATABASE_URL` (forces IPv4 → password auth).

### 2. Backend

```sh
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Create `backend/.env`:

```
DATABASE_URL=postgresql://kram_user:...@127.0.0.1:5432/kram
AWS_ACCESS_KEY_ID=...
AWS_SECRET_ACCESS_KEY=...
AWS_REGION=ap-southeast-1
LLM_MODEL_ID=global.anthropic.claude-haiku-4-5-20251001-v1:0
LLM_TIMEOUT=60
LLM_TEMPERATURE=0.3
LLM_MAX_TOKENS=8192
ALLOWED_ORIGINS=http://localhost:5173
BEDROCK_KEEPALIVE_SECONDS=240
# Required. Generate: python -c "import secrets; print(secrets.token_urlsafe(48))"
SESSION_SECRET=<paste-a-generated-secret-at-least-32-chars>
BUDGET_LIMIT=100
```

Initialize schema and load data:

```sh
python -m database.init_db        # create tables (safe — skips existing)
python -m database.ingest         # load per-law JSON files into PostgreSQL
```

Note: on first startup, the server auto-seeds from `backend/data/*.json` if the database is empty, so manual ingestion is only needed for development.

Run:

```sh
uvicorn main:app --reload
```

### 3. Frontend

Create `frontend/.env` (baked in at build time -- rebuild after changing it):

```
VITE_API_URL=http://localhost:8000
```

```sh
cd frontend
npm install
npm run dev
```

Open <http://localhost:5173>.

## Production (Docker)

```sh
# Create .env at project root with:
#   DB_PASSWORD=...
#   SESSION_SECRET=...

docker compose up --build -d
docker compose exec backend python -m database.create_user
```

The backend auto-runs migrations and seeds law data on first startup. AWS credentials come from the EC2 instance IAM role (ensure IMDS hop limit is 2: `aws ec2 modify-instance-metadata-options --instance-id <id> --http-put-response-hop-limit 2`).

## Adding New Laws

Drop the PDF into `manuals/` and run:

```sh
python ingest.py                              # all PDFs in manuals/
python ingest.py document.pdf                 # single file
python ingest.py --law-name "Civil Code"      # override auto-detected name
python ingest.py --law-code "CC-2007"         # set a law code identifier
```

This extracts text, chunks by chapter/article, and ingests into Postgres.

Other options:

```sh
python ingest.py --process-only     # produce JSON in .build/ without touching the DB
python ingest.py --report           # also write a markdown inspection report
python -m database.ingest --reconcile   # fix law names without re-ingesting (from backend/)
```

## Managing Users

Kram requires authentication. Create accounts from the backend directory:

```sh
cd backend
python -m database.create_user
```

You'll be prompted for username, password (min 8 chars), and role. Passwords are hashed with Argon2 before storage.

For production (inside the Docker container):

```sh
docker compose exec backend python -m database.create_user
```

## Database

Schema is managed by `backend/database/migrate.py` — migrations run automatically on each server startup and are safe to repeat.

| Table | Purpose |
|-------|---------|
| `chunks` | Law text chunks (law_name, law_code, section, page) |
| `chunk_blocks` | Text blocks within each chunk (includes `tsv` tsvector column with GIN index) |
| `users` | Accounts — username, argon2 password hash, role |
| `conversations` | Per-user chat threads — title, timestamps |
| `messages` | Messages within conversations — role, content, sources (JSONB), usage (JSONB) |
| `usage_log` | Permanent token usage record — survives conversation deletes |
| `schema_version` | Migration version counter |

Usage tracking: each Bedrock response logs `input_tokens` and `output_tokens` to `usage_log`. The `/api/usage` endpoint sums this across all users. Set `BUDGET_LIMIT` (in dollars) to enforce a spending cap — the server returns 403 before calling Bedrock when the limit is reached.

To reset everything in development:

```sh
cd backend
python -m database.init_db --reset
```

## API

| Method | Endpoint | Description |
|--------|----------|-------------|
| `GET` | `/api/health` | Health check |
| `POST` | `/api/login` | Sign in — body `{ username, password }`, sets session cookie |
| `GET` | `/api/me` | Current user (from cookie) or 401 |
| `POST` | `/api/logout` | Clear session cookie |
| `GET` | `/api/usage` | Global spend — `{ spent, limit }` in dollars |
| `GET` | `/api/conversations` | List user's conversations (newest first) |
| `GET` | `/api/conversations/:id` | Load conversation with all messages |
| `DELETE` | `/api/conversations/:id` | Delete conversation (usage log preserved) |
| `PATCH` | `/api/conversations/:id` | Rename — body `{ title }` |
| `POST` | `/api/chat/stream` | Streaming chat via SSE (requires auth) |

Auto-generated docs at <http://localhost:8000/docs>.

## Vision

Kram aims to make Cambodian law accessible to every citizen. The current focus is on legal texts, with plans to expand to government procedures (land registration, business licensing, permits, certificates) so that citizens can easily find answers to questions about law and administrative processes in one place.

## Current Corpus

10 laws, ~3,200 chunks, ~930 indexed pages of legal text.

| Law | Code | Pages | Sections | Coverage |
|-----|------|-------|----------|----------|
| Civil Code | CC | 300 | 547 | Persons, real rights, obligations, contracts, torts, security, family, succession |
| Code of Civil Procedure | CCP | 151 | 278 | Filing lawsuits, jurisdiction, evidence, enforcement of judgments |
| Code of Criminal Procedure | CCRP | 169 | 509 | Investigation, arrest, detention, trial, appeals, execution |
| Constitution | CONST | 29 | 81 | Citizen rights, government structure, monarchy, economy |
| Criminal Code | CRIM | 156 | 436 | Offenses and penalties: property crimes, violent crimes, sexual offenses, public order |
| Labour Law | LAB | 105 | 429 | Wages, working hours, leave, termination, severance, unions, strikes, workplace safety |
| Land Law | LAND | 57 | 320 | Ownership, title, registration, land concessions, co-ownership, mortgages |
| Law on Investment | INV | 12 | 55 | Investment incentives, registration, guarantees |
| Law on Marriage and Family | MAR | 27 | 140 | Marriage conditions, divorce, custody, matrimonial property |
| Law on Taxation | TAX | 37 | 188 | Tax on profit, salary, VAT |

## License

Internal project — not for redistribution.
