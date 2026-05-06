import asyncio
import json
import os
import secrets
import threading
import time

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from psycopg2.extras import Json

from database.connection import get_connection
from models.schemas import ChatRequest, ChatResponse, Turn
from services.agent import run, run_stream
from services.auth import require_user

router = APIRouter()

INPUT_COST_PER_M = 1.00
OUTPUT_COST_PER_M = 5.00
_limit_env = os.getenv("BUDGET_LIMIT")
BUDGET_LIMIT = float(_limit_env) if _limit_env else None


def _check_budget(cur):
    if BUDGET_LIMIT is None:
        return
    cur.execute("""
        SELECT COALESCE(
            SUM(input_tokens::float * %s + output_tokens::float * %s) / 1000000, 0
        ) FROM usage_log;
    """, (INPUT_COST_PER_M, OUTPUT_COST_PER_M))
    row = cur.fetchone()
    spent = row[0] if row else 0
    if spent >= BUDGET_LIMIT:
        raise HTTPException(status_code=403, detail="Budget exhausted")


@router.get("/health")
async def health_check():
    return {"status": "ok"}


def _load_history(cur, conv_id):
    cur.execute(
        "SELECT role, content FROM messages "
        "WHERE conversation_id = %s ORDER BY created_at;",
        (conv_id,),
    )
    return [Turn(role=r[0], content=r[1]) for r in cur.fetchall()]


@router.post("/chat", response_model=ChatResponse)
def chat(request: ChatRequest, _user=Depends(require_user)):
    return run(request.message, request.history)


@router.post("/chat/stream")
async def chat_stream(req: ChatRequest, _user=Depends(require_user)):
    user_id = _user["id"]

    conn = get_connection()
    try:
        cur = conn.cursor()

        _check_budget(cur)

        if req.conversation_id:
            cur.execute(
                "SELECT id FROM conversations WHERE hash_id = %s AND user_id = %s;",
                (req.conversation_id, user_id),
            )
            row = cur.fetchone()
            if not row:
                raise HTTPException(status_code=404, detail="Conversation not found")
            conv_id = row[0]
            hash_id = req.conversation_id
            history = _load_history(cur, conv_id)
        else:
            hash_id = secrets.token_hex(8)
            title = req.message[:60].strip() or "New chat"
            cur.execute(
                "INSERT INTO conversations(user_id, title, hash_id) "
                "VALUES(%s, %s, %s) RETURNING id;",
                (user_id, title, hash_id),
            )
            row = cur.fetchone()
            conv_id = row[0] if row else None
            if not conv_id:
                raise HTTPException(status_code=500, detail="Could not create conversation")
            history = []
            conn.commit()

        cur.execute(
            "INSERT INTO messages(conversation_id, role, content) VALUES(%s, %s, %s);",
            (conv_id, "user", req.message),
        )

        # Pre-insert assistant placeholder so partial content can be flushed
        cur.execute(
            "INSERT INTO messages(conversation_id, role, content) "
            "VALUES(%s, 'assistant', '') RETURNING id;",
            (conv_id,),
        )
        row = cur.fetchone()
        msg_id = row[0] if row else None
        if not msg_id:
            raise HTTPException(status_code=500, detail="Could not create message")

        conn.commit()
        cur.close()
    finally:
        conn.close()

    event_queue = asyncio.Queue()
    loop = asyncio.get_running_loop()

    def _flush(mid, content):
        c = get_connection()
        try:
            cr = c.cursor()
            cr.execute("UPDATE messages SET content = %s WHERE id = %s;", (content, mid))
            c.commit()
            cr.close()
        finally:
            c.close()

    def _finalize(mid, cid, uid, content, sources, usage):
        c = get_connection()
        try:
            cr = c.cursor()
            if not content:
                cr.execute("DELETE FROM messages WHERE id = %s;", (mid,))
            else:
                cr.execute(
                    "UPDATE messages SET content = %s, sources = %s, usage = %s "
                    "WHERE id = %s;",
                    (
                        content,
                        Json(sources) if sources else None,
                        Json(usage) if usage else None,
                        mid,
                    ),
                )
                if usage:
                    cr.execute(
                        "INSERT INTO usage_log(user_id, input_tokens, output_tokens) "
                        "VALUES(%s, %s, %s);",
                        (uid, usage.get("input_tokens", 0), usage.get("output_tokens", 0)),
                    )
            cr.execute(
                "UPDATE conversations SET updated_at = NOW() WHERE id = %s;",
                (cid,),
            )
            c.commit()
            cr.close()
        finally:
            c.close()

    def _generate_and_save():
        full_content = ""
        sources_data = []
        usage_data = None
        last_flush = time.monotonic()

        try:
            for event in run_stream(req.message, history):
                event_type = event.get("type")
                if event_type == "content":
                    full_content += event.get("text", "")
                elif event_type == "tool_start":
                    full_content = ""
                elif event_type == "sources":
                    sources_data = event.get("sources", [])
                elif event_type == "usage":
                    usage_data = {
                        "input_tokens": event.get("input_tokens"),
                        "output_tokens": event.get("output_tokens"),
                        "cache_read_input_tokens": event.get("cache_read_input_tokens", 0),
                        "cache_creation_input_tokens": event.get("cache_creation_input_tokens", 0),
                    }
                loop.call_soon_threadsafe(event_queue.put_nowait, event)

                now = time.monotonic()
                if full_content and now - last_flush >= 2:
                    _flush(msg_id, full_content)
                    last_flush = now
        except Exception as e:
            loop.call_soon_threadsafe(
                event_queue.put_nowait,
                {"type": "error", "message": str(e)},
            )
        finally:
            _finalize(msg_id, conv_id, user_id, full_content, sources_data, usage_data)
            loop.call_soon_threadsafe(event_queue.put_nowait, None)

    threading.Thread(target=_generate_and_save, daemon=True).start()

    async def stream():
        yield f"data: {json.dumps({'type': 'conversation_id', 'conversation_id': hash_id})}\n\n"
        while True:
            event = await event_queue.get()
            if event is None:
                break
            yield f"data: {json.dumps(event)}\n\n"

    return StreamingResponse(stream(), media_type="text/event-stream")
