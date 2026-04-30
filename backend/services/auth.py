"""Session and password utilities.

Signing uses itsdangerous; hashing uses argon2.  Both are stateless —
no session table, no token store.  The signed cookie carries the user
identity; the server verifies the signature on each request.
"""

import os

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from fastapi import HTTPException, Request
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

SECRET = os.getenv("SESSION_SECRET", "change-me-in-production")
SESSION_MAX_AGE = int(os.getenv("SESSION_MAX_AGE", str(7 * 24 * 3600)))
COOKIE_NAME = "kram_session"

_origins = os.getenv("ALLOWED_ORIGINS", "")
COOKIE_SECURE = any(
    o.strip().startswith("https://") for o in _origins.split(",")
)

serializer = URLSafeTimedSerializer(SECRET)
hasher = PasswordHasher()


def hash_password(password: str) -> str:
    return hasher.hash(password)


def verify_password(password: str, hashed: str) -> bool:
    try:
        return hasher.verify(hashed, password)
    except VerifyMismatchError:
        return False


def create_session_cookie(user_id: int, username: str, role: str) -> str:
    return serializer.dumps({"id": user_id, "username": username, "role": role})


def read_session_cookie(token: str):
    try:
        return serializer.loads(token, max_age=SESSION_MAX_AGE)
    except (BadSignature, SignatureExpired):
        return None


def get_current_user(request: Request):
    cookie = request.cookies.get(COOKIE_NAME)
    if not cookie:
        return None
    return read_session_cookie(cookie)


def require_user(request: Request):
    user = get_current_user(request)
    if not user:
        raise HTTPException(status_code=401, detail="Not authenticated")
    return user
