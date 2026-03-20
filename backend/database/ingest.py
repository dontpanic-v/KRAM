import json
from pathlib import Path
from database.connection import get_connection
from services.law_catalog import canonical_name

DATA_DIR = Path(__file__).parent.parent / "data"


def _load_chunks(json_path=None):
    """Load chunks from a single file or all per-law JSON files in data/."""
    if json_path:
        path = Path(json_path)
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)

    all_chunks = []
    for p in sorted(DATA_DIR.glob("*.json")):
        with open(p, "r", encoding="utf-8") as f:
            all_chunks.extend(json.load(f))
    return all_chunks


def ingest(json_path=None):
    chunks = _load_chunks(json_path)

    conn = get_connection()
    cur = conn.cursor()

    chunk_count = 0
    block_count = 0

    for chunk in chunks:
        cur.execute(
            """
            INSERT INTO chunks (law_name, law_code, section_title, page_number, chunk_index)
            VALUES (%s, %s, %s, %s, %s)
            RETURNING id;
        """,
            (
                canonical_name(chunk.get("law_code", ""), chunk.get("law_name", "")),
                chunk.get("law_code", ""),
                chunk["section_title"],
                chunk["page_number"],
                chunk["chunk_index"],
            ),
        )
        chunk_id = cur.fetchone()[0]
        chunk_count += 1

        for i, block in enumerate(chunk["blocks"]):
            cur.execute(
                """
                INSERT INTO chunk_blocks (chunk_id, block_order, block_type, content, image_path)
                VALUES (%s, %s, %s, %s, %s);
            """,
                (
                    chunk_id,
                    i,
                    block["type"],
                    block.get("content"),
                    block.get("image_path"),
                ),
            )
            block_count += 1

    conn.commit()
    cur.close()
    conn.close()
    print(f"Ingested {chunk_count} chunks, {block_count} blocks")


def reconcile_law_names():
    """Repair an already-populated chunks table in place: set law_name to
    the catalog's canonical value for every law_code."""
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("SELECT DISTINCT law_code FROM chunks WHERE law_code IS NOT NULL;")
    law_codes = [row[0] for row in cur.fetchall()]

    updated = 0
    for code in law_codes:
        name = canonical_name(code)
        cur.execute(
            "UPDATE chunks SET law_name = %s WHERE law_code = %s AND law_name IS DISTINCT FROM %s;",
            (name, code, name),
        )
        updated += cur.rowcount

    conn.commit()
    cur.close()
    conn.close()
    print(f"Reconciled {updated} chunk rows across {len(law_codes)} laws")


if __name__ == "__main__":
    import sys

    if "--reconcile" in sys.argv:
        reconcile_law_names()
    else:
        json_path = None
        if "--json" in sys.argv:
            idx = sys.argv.index("--json")
            if idx + 1 < len(sys.argv):
                json_path = sys.argv[idx + 1]
        ingest(json_path)
