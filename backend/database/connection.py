import os
import psycopg2


def get_connection():
    url = os.environ.get("DATABASE_URL")
    if not url:
        raise RuntimeError("DATABASE_URL is not set. Add it to backend/.env")
    return psycopg2.connect(url)
