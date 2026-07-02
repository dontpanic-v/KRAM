import os

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel

from database.connection import get_connection
from routes.chat import INPUT_COST_PER_M, OUTPUT_COST_PER_M
from services.auth import (
    COOKIE_NAME,
    COOKIE_SECURE,
    SESSION_MAX_AGE,
    create_session_cookie,
    get_current_user,
    require_user,
    verify_password,
)
from services.ratelimit import rate_limit_login

_limit_env = os.getenv("BUDGET_LIMIT")
BUDGET_LIMIT = float(_limit_env) if _limit_env else None

router = APIRouter()


class LoginRequest(BaseModel):
    username: str
    password: str


@router.post("/login")
def login(req: LoginRequest, response: Response, _rl=Depends(rate_limit_login)):
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute(
            "SELECT id, username, hashed_password, role FROM users WHERE username = %s;",
            (req.username,),
        )
        row = cur.fetchone()
        cur.close()
    finally:
        conn.close()

    if not row or not verify_password(req.password, row[2]):
        raise HTTPException(status_code=401, detail="Invalid credentials")

    user_id, username, _, role = row
    token = create_session_cookie(user_id, username, role)

    response.set_cookie(
        key=COOKIE_NAME,
        value=token,
        max_age=SESSION_MAX_AGE,
        httponly=True,
        samesite="lax",
        secure=COOKIE_SECURE,
        path="/",
    )

    return {"id": user_id, "username": username, "role": role}


@router.post("/logout")
def logout(response: Response):
    response.delete_cookie(key=COOKIE_NAME, path="/")
    return {"ok": True}


@router.get("/me")
def me(request: Request):
    user = get_current_user(request)
    if not user:
        raise HTTPException(status_code=401, detail="Not authenticated")
    return user


@router.get("/usage")
def usage(_user=Depends(require_user)):
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute("""
            SELECT COALESCE(
                SUM(input_tokens::float * %s + output_tokens::float * %s)
                / 1000000, 0
            ) FROM usage_log WHERE user_id = %s;
        """, (INPUT_COST_PER_M, OUTPUT_COST_PER_M, _user["id"]))
        row = cur.fetchone()
        spent = row[0] if row else 0
        cur.close()
        return {"spent": round(spent, 4), "limit": BUDGET_LIMIT}
    finally:
        conn.close()
