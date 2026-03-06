"""Database initialisation.

Default: run the migration system (safe, idempotent).
--reset: drop everything and start fresh (development only).
"""

import sys

from database.connection import get_connection
from database.migrate import run_migrations


def reset():
    answer = input("This will DROP and recreate all tables. Continue? [y/N] ")
    if answer.lower() != "y":
        print("Aborted.")
        return

    conn = get_connection()
    cur = conn.cursor()
    cur.execute("DROP TABLE IF EXISTS chunk_blocks CASCADE;")
    cur.execute("DROP TABLE IF EXISTS chunks CASCADE;")
    cur.execute("DROP TABLE IF EXISTS schema_version CASCADE;")
    conn.commit()
    cur.close()
    conn.close()
    print("All tables dropped.")

    run_migrations()


if __name__ == "__main__":
    if "--reset" in sys.argv:
        reset()
    else:
        run_migrations()
