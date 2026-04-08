from database.connection import get_connection


SCHEMA = {
    "name": "list_laws",
    "description": (
        "List every law in Kram's database with its name and code. "
        "Call this whenever a question might involve a law you have "
        "-- even if the user does not name one specifically. This "
        "includes questions about land, property, contracts, criminal "
        "offenses, business registration, family law, labor, or any "
        "legal topic."
    ),
    "input_schema": {
        "type": "object",
        "properties": {},
        "required": [],
    },
}


def list_laws():
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute(
            """
            SELECT DISTINCT ON (law_code) law_name, law_code FROM chunks
            WHERE law_code IS NOT NULL AND law_code != ''
            ORDER BY law_code, law_name;
            """
        )
        rows = cur.fetchall()
        cur.close()
    finally:
        conn.close()

    if not rows:
        return {"text": "No laws found in the database.", "sources": []}

    lines = [f"- {name} ({code})" for name, code in rows]
    text = (
        f"Kram has {len(rows)} laws in the database:\n"
        + "\n".join(lines)
    )
    return {"text": text, "sources": []}
