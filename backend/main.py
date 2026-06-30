import asyncio
import os

from contextlib import asynccontextmanager

from dotenv import load_dotenv

load_dotenv()

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from database.migrate import run_migrations
from database.ingest import ingest as seed_data
from database.connection import get_connection
from routes.auth import router as auth_router
from routes.chat import router as chat_router
from routes.conversations import router as conv_router
from services.llm import health_check

# Home-router NAT drops idle TCP mappings after a few minutes, leaving
# boto3's pooled Bedrock connection dead and the first request after a
# pause hanging. A one-token ping under the NAT timeout keeps it alive.
KEEPALIVE_SECONDS = int(os.getenv("BEDROCK_KEEPALIVE_SECONDS", "240"))


async def bedrock_keepalive():
    while True:
        await asyncio.sleep(KEEPALIVE_SECONDS)
        err = await asyncio.to_thread(health_check)
        if err:
            print(f"Bedrock keepalive: {err}")


@asynccontextmanager
async def lifespan(app):
    print("Running database migrations...")
    run_migrations()

    conn = get_connection()
    cur = conn.cursor()

    # A prior process may have died mid-stream (generation runs in daemon
    # threads), leaving committed-but-empty assistant placeholders
    # (content=''). Nothing is writing them now, so sweep them — otherwise
    # they render as blank bubbles and a reload polls them for ~60s waiting on
    # an answer that will never arrive.
    cur.execute("DELETE FROM messages WHERE role = 'assistant' AND content = '';")
    if cur.rowcount:
        print(f"Swept {cur.rowcount} orphaned empty assistant placeholder(s).")
    conn.commit()

    cur.execute("SELECT count(*) FROM chunks;")
    row_count = cur.fetchone()[0]
    cur.close()
    conn.close()
    if row_count == 0:
        print("Database empty — seeding law data...")
        seed_data()
    else:
        print(f"Database has {row_count} chunks — skipping seed.")

    print("Checking Bedrock connectivity...")
    err = health_check()
    if err:
        print(f"WARNING: {err}")
        print("Server will start but Bedrock calls will fail until this is fixed.")
    else:
        print("Bedrock reachable.")

    keepalive = asyncio.create_task(bedrock_keepalive())
    yield
    keepalive.cancel()


app = FastAPI(lifespan=lifespan)

# comma-separated list of frontend origins; differs per deployment
allowed_origins = [
    o.strip()
    for o in os.getenv("ALLOWED_ORIGINS", "http://localhost:5173").split(",")
    if o.strip()
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth_router, prefix="/api")
app.include_router(conv_router, prefix="/api")
app.include_router(chat_router, prefix="/api")
