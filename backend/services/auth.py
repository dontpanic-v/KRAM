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

# The signed cookie IS the identity — there is no server-side session store —
# so a weak, empty, or default signing key lets anyone forge a logged-in
# session for any user (and any role). Refuse to boot without a strong secret,
# the same fail-fast stance connection.py takes on DATABASE_URL.
_INSECURE_DEFAULTS = {
    "change-me-in-production",
    "change-me-use-a-random-string",
}
_MIN_SECRET_LENGTH = 32
_GENERATE_HINT = (
    'generate one with: python -c "import secrets; print(secrets.token_urlsafe(48))"'
)


def _load_secret() -> str:
    secret = os.getenv("SESSION_SECRET")
    if not secret:
        raise RuntimeError(
            "SESSION_SECRET is unset or empty; session cookies would be "
            f"forgeable by anyone. Set it in the environment — {_GENERATE_HINT}"
        )
    if secret in _INSECURE_DEFAULTS:
        raise RuntimeError(
            "SESSION_SECRET is still a placeholder value and must be replaced "
            f"with a real random secret — {_GENERATE_HINT}"
        )
    if len(secret) < _MIN_SECRET_LENGTH:
        raise RuntimeError(
            f"SESSION_SECRET is too short ({len(secret)} chars); use at least "
            f"{_MIN_SECRET_LENGTH} characters — {_GENERATE_HINT}"
        )
    return secret


SECRET = _load_secret()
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
