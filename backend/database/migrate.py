"""Schema migration runner.

Tracks a version counter in Postgres and applies pending migrations on
each call.  Safe to run on every server startup — already-applied
migrations are skipped, and IF NOT EXISTS guards tolerate tables that
predate the migration system.  An advisory lock prevents two uvicorn
workers from racing each other.
"""

from database.connection import get_connection


# --- migrations ---------------------------------------------------------
# Each function takes a cursor.  Append new entries to MIGRATIONS below;
# the runner applies them in order and bumps the version counter.

def _001_base_schema(cur):
    """Manual corpus tables — the original schema."""
    cur.execute("""
        CREATE TABLE IF NOT EXISTS chunks(
            id              SERIAL PRIMARY KEY,
            machine_name    TEXT NOT NULL,
            pp_number       TEXT NOT NULL,
            section_title   TEXT NOT NULL,
            page_number     INTEGER NOT NULL,
            chunk_index     INTEGER NOT NULL,
            created_at      TIMESTAMP DEFAULT NOW()
        );
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS chunk_blocks(
            id              SERIAL PRIMARY KEY,
            chunk_id        INTEGER NOT NULL REFERENCES chunks(id) ON DELETE CASCADE,
            block_order     INTEGER NOT NULL,
            block_type      TEXT NOT NULL,
            content         TEXT,
            image_path      TEXT
        );
    """)


def _002_auth(cur):
    """User authentication."""
    cur.execute("""
        CREATE TABLE IF NOT EXISTS users(
            id              SERIAL PRIMARY KEY,
            username        TEXT NOT NULL UNIQUE,
            hashed_password TEXT NOT NULL,
            role            TEXT NOT NULL DEFAULT 'user',
            created_at      TIMESTAMP DEFAULT NOW()
        );
    """)


def _003_chat_history(cur):
    """Conversation and message storage."""
    cur.execute("""
        CREATE TABLE IF NOT EXISTS conversations(
            id         SERIAL PRIMARY KEY,
            user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            title      TEXT NOT NULL DEFAULT '',
            created_at TIMESTAMP DEFAULT NOW(),
            updated_at TIMESTAMP DEFAULT NOW()
        );
        CREATE INDEX IF NOT EXISTS idx_conversations_user
            ON conversations(user_id, updated_at DESC);

        CREATE TABLE IF NOT EXISTS messages(
            id              SERIAL PRIMARY KEY,
            conversation_id INTEGER NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
            role            TEXT NOT NULL,
            content         TEXT NOT NULL DEFAULT '',
            sources         JSONB,
            usage           JSONB,
            created_at      TIMESTAMP DEFAULT NOW()
        );
        CREATE INDEX IF NOT EXISTS idx_messages_conversation
            ON messages(conversation_id, created_at);
    """)


def _004_usage_log(cur):
    """Permanent usage tracking — survives conversation deletes."""
    cur.execute("""
        CREATE TABLE IF NOT EXISTS usage_log(
            id            SERIAL PRIMARY KEY,
            user_id       INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            input_tokens  INTEGER NOT NULL DEFAULT 0,
            output_tokens INTEGER NOT NULL DEFAULT 0,
            created_at    TIMESTAMP DEFAULT NOW()
        );
        CREATE INDEX IF NOT EXISTS idx_usage_log_created
            ON usage_log(created_at);
    """)


def _005_conversation_hash_id(cur):
    """URL-safe public identifiers for conversations."""
    cur.execute("""
        ALTER TABLE conversations
        ADD COLUMN IF NOT EXISTS hash_id TEXT;
    """)
    cur.execute("""
        UPDATE conversations
        SET hash_id = substr(md5(random()::text), 1, 16)
        WHERE hash_id IS NULL;
    """)
    cur.execute("""
        ALTER TABLE conversations
        ALTER COLUMN hash_id SET NOT NULL;
    """)
    cur.execute("""
        CREATE UNIQUE INDEX IF NOT EXISTS idx_conversations_hash_id
        ON conversations(hash_id);
    """)


def _006_law_schema(cur):
    """Rename machine-oriented columns to law-oriented columns."""
    cur.execute("""
        ALTER TABLE chunks
        RENAME COLUMN machine_name TO law_name;
    """)
    cur.execute("""
        ALTER TABLE chunks
        RENAME COLUMN pp_number TO law_code;
    """)


def _007_full_text_search(cur):
    """Add tsvector column and indexes for full-text search."""
    cur.execute("""
        ALTER TABLE chunk_blocks
        ADD COLUMN IF NOT EXISTS tsv tsvector
        GENERATED ALWAYS AS (to_tsvector('english', COALESCE(content, ''))) STORED;
    """)
    cur.execute("""
        CREATE INDEX IF NOT EXISTS idx_chunk_blocks_tsv
        ON chunk_blocks USING GIN (tsv);
    """)
    cur.execute("""
        CREATE INDEX IF NOT EXISTS idx_chunk_blocks_chunk_id
        ON chunk_blocks (chunk_id);
    """)


MIGRATIONS = [
    ("base_schema", _001_base_schema),
    ("auth", _002_auth),
    ("chat_history", _003_chat_history),
    ("usage_log", _004_usage_log),
    ("conversation_hash_id", _005_conversation_hash_id),
    ("law_schema", _006_law_schema),
    ("full_text_search", _007_full_text_search),
]


# --- runner -------------------------------------------------------------

def run_migrations():
    """Apply pending migrations.  Idempotent — call on every startup."""
    conn = get_connection()
    try:
        cur = conn.cursor()
        # Serialise across workers so only one runs migrations at a time.
        cur.execute("SELECT pg_advisory_lock(1);")

        try:
            cur.execute("""
                CREATE TABLE IF NOT EXISTS schema_version(
                    version INTEGER NOT NULL
                );
            """)
            conn.commit()

            cur.execute("SELECT version FROM schema_version;")
            row = cur.fetchone()

            if row is None:
                # First run.  If chunks already exists the DB predates
                # migrations — start past the base-schema migration.
                cur.execute("""
                    SELECT EXISTS(
                        SELECT FROM information_schema.tables
                        WHERE table_schema = 'public'
                          AND table_name   = 'chunks'
                    );
                """)
                result = cur.fetchone()
                has_chunks = result[0] if result else False
                start = 1 if has_chunks else 0
                cur.execute(
                    "INSERT INTO schema_version(version) VALUES(%s);",
                    (start,),
                )
                conn.commit()
                version = start
            else:
                version = row[0]

            applied = 0
            for i, (name, func) in enumerate(MIGRATIONS):
                num = i + 1
                if num <= version:
                    continue
                print(f"  migration {num:03d}: {name}")
                func(cur)
                cur.execute(
                    "UPDATE schema_version SET version = %s;", (num,)
                )
                conn.commit()
                applied += 1

            if applied:
                print(
                    f"  {applied} migration(s) applied"
                    f" — now at version {version + applied}"
                )
            else:
                print(f"  schema up to date (version {version})")

        except Exception:
            conn.rollback()
            raise
        finally:
            cur.execute("SELECT pg_advisory_unlock(1);")

        cur.close()
    finally:
        conn.close()


if __name__ == "__main__":
    run_migrations()
