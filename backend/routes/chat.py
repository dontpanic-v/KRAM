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
from models.schemas import ChatRequest, Turn
import services.live as live
from services.agent import run_stream
from services.auth import require_user

router = APIRouter()

INPUT_COST_PER_M = 1.00
OUTPUT_COST_PER_M = 5.00
_limit_env = os.getenv("BUDGET_LIMIT")
BUDGET_LIMIT = float(_limit_env) if _limit_env else None


def _check_budget(cur, user_id):
    if BUDGET_LIMIT is None:
        return
    # Per-user budget: one user can no longer exhaust everyone else's allowance,
    # and each user is limited only by their own spend. NOTE: BUDGET_LIMIT now
    # applies per user rather than as a single global cap.
    cur.execute("""
        SELECT COALESCE(
            SUM(input_tokens::float * %s + output_tokens::float * %s) / 1000000, 0
        ) FROM usage_log WHERE user_id = %s;
    """, (INPUT_COST_PER_M, OUTPUT_COST_PER_M, user_id))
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
        "WHERE conversation_id = %s AND content <> '' "
        "ORDER BY created_at, id;",
        (conv_id,),
    )
    turns = [Turn(role=r[0], content=r[1]) for r in cur.fetchall()]
    # Drop trailing user turn(s) with no completed assistant reply. A
    # concurrent request to the same conversation commits its user message and
    # an empty assistant placeholder *before* generating; without this guard,
    # a second request would feed the model an empty assistant message or two
    # user messages in a row — both of which Bedrock rejects. The empty
    # placeholder is already excluded by the content filter above; this removes
    # the now-dangling user turn so history stays well-formed and alternating.
    while turns and turns[-1].role == "user":
        turns.pop()
    return turns


@router.post("/chat/stream")
async def chat_stream(req: ChatRequest, _user=Depends(require_user)):
    user_id = _user["id"]

    conn = get_connection()
    try:
        cur = conn.cursor()

        _check_budget(cur, user_id)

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

        # The conversation (if new), the user message, and the assistant
        # placeholder all commit together below. Committing them atomically
        # means a failure mid-setup can't leave a phantom empty conversation.
        cur.execute(
            "INSERT INTO messages(conversation_id, role, content) "
            "VALUES(%s, 'user', %s) RETURNING id;",
            (conv_id, req.message),
        )
        row = cur.fetchone()
        user_msg_id = row[0] if row else None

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

    loop = asyncio.get_running_loop()
    # Register this generation so a refreshed/returning client can reconnect
    # and resume the stream (see GET /chat/stream/{id}/live).
    gen = live.start(hash_id, loop)

    def _flush(mid, content):
        c = get_connection()
        try:
            cr = c.cursor()
            cr.execute("UPDATE messages SET content = %s WHERE id = %s;", (content, mid))
            c.commit()
            cr.close()
        finally:
            c.close()

    def _finalize(mid, umid, cid, uid, content, sources, usage):
        c = get_connection()
        try:
            cr = c.cursor()
            if not content:
                # No answer was produced (error or empty generation). Drop the
                # whole turn — the empty assistant placeholder AND its user
                # message — so a reload shows a clean state and the dangling
                # user turn can't poison the next request's history.
                cr.execute(
                    "DELETE FROM messages WHERE id IN (%s, %s);", (mid, umid)
                )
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
                gen.publish(event)

                now = time.monotonic()
                if full_content and now - last_flush >= 2:
                    _flush(msg_id, full_content)
                    last_flush = now
        except Exception as e:
            gen.publish({"type": "error", "message": str(e)})
        finally:
            _finalize(msg_id, user_msg_id, conv_id, user_id, full_content, sources_data, usage_data)
            gen.finish()
            live.end(hash_id, gen)

    threading.Thread(target=_generate_and_save, daemon=True).start()

    async def stream():
        yield f"data: {json.dumps({'type': 'conversation_id', 'conversation_id': hash_id})}\n\n"
        q = gen.subscribe()
        try:
            while True:
                event = await q.get()
                if event is None:
                    break
                yield f"data: {json.dumps(event)}\n\n"
        finally:
            gen.unsubscribe(q)

    return StreamingResponse(stream(), media_type="text/event-stream")


@router.get("/chat/stream/{conversation_id}/live")
async def chat_stream_live(conversation_id: str, _user=Depends(require_user)):
    """Reconnect to an in-progress generation and stream its remaining tokens.

    Lets a refreshed or returning client resume a live answer smoothly instead
    of polling the database. If nothing is generating for this conversation
    (already finished, or running in another worker), emit a single 'idle'
    event so the client falls back to loading the saved answer.
    """
    user_id = _user["id"]

    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute(
            "SELECT id FROM conversations WHERE hash_id = %s AND user_id = %s;",
            (conversation_id, user_id),
        )
        if not cur.fetchone():
            raise HTTPException(status_code=404, detail="Conversation not found")
        cur.close()
    finally:
        conn.close()

    gen = live.get(conversation_id)

    async def stream():
        if gen is None:
            yield f"data: {json.dumps({'type': 'idle'})}\n\n"
            return
        q = gen.subscribe()
        try:
            while True:
                event = await q.get()
                if event is None:
                    break
                yield f"data: {json.dumps(event)}\n\n"
        finally:
            gen.unsubscribe(q)

    return StreamingResponse(stream(), media_type="text/event-stream")
