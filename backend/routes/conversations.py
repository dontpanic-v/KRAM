from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from database.connection import get_connection
from services.auth import require_user

router = APIRouter()


class RenameRequest(BaseModel):
    title: str


@router.get("/conversations")
def list_conversations(_user=Depends(require_user)):
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute(
            "SELECT hash_id, title, updated_at FROM conversations "
            "WHERE user_id = %s ORDER BY updated_at DESC, id DESC;",
            (_user["id"],),
        )
        rows = cur.fetchall()
        cur.close()
        return [
            {"id": r[0], "title": r[1], "updated_at": r[2].isoformat()}
            for r in rows
        ]
    finally:
        conn.close()


@router.get("/conversations/{conv_id}")
def get_conversation(conv_id: str, _user=Depends(require_user)):
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute(
            "SELECT id, title FROM conversations WHERE hash_id = %s AND user_id = %s;",
            (conv_id, _user["id"]),
        )
        conv = cur.fetchone()
        if not conv:
            raise HTTPException(status_code=404, detail="Conversation not found")

        cur.execute(
            "SELECT id, role, content, sources, usage FROM messages "
            "WHERE conversation_id = %s ORDER BY created_at, id;",
            (conv[0],),
        )
        msgs = [
            {
                "id": r[0],
                "role": r[1],
                "content": r[2],
                "sources": r[3] or [],
                "usage": r[4],
            }
            for r in cur.fetchall()
        ]
        cur.close()
        return {"id": conv_id, "title": conv[1], "messages": msgs}
    finally:
        conn.close()


@router.delete("/conversations/{conv_id}")
def delete_conversation(conv_id: str, _user=Depends(require_user)):
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute(
            "DELETE FROM conversations WHERE hash_id = %s AND user_id = %s;",
            (conv_id, _user["id"]),
        )
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Conversation not found")
        conn.commit()
        cur.close()
        return {"ok": True}
    finally:
        conn.close()


@router.patch("/conversations/{conv_id}")
def rename_conversation(
    conv_id: str, req: RenameRequest, _user=Depends(require_user)
):
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute(
            "UPDATE conversations SET title = %s WHERE hash_id = %s AND user_id = %s;",
            (req.title, conv_id, _user["id"]),
        )
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Conversation not found")
        conn.commit()
        cur.close()
        return {"ok": True}
    finally:
        conn.close()
