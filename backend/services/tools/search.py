"""Agent-driven hierarchical retrieval over the law corpus.

The agent scans the table of contents, picks the sections that matter, and
reads them. Postgres stays as structured storage; the model does the thinking.
"""

from collections import defaultdict
from database.connection import get_connection

MAX_RESULT_CHARS = 40_000
DEFAULT_LIMIT = 20


# ---------------------------------------------------------------------------
# law_index — table of contents with pagination
# ---------------------------------------------------------------------------

INDEX_SCHEMA = {
    "name": "law_index",
    "description": (
        "List the available sections (chapters, articles) in a law -- the "
        "table of contents. Call this first to see what sections exist, then "
        "call law_read to get the content of the ones you need. "
        "Pass a law name to narrow down, or leave it blank to see everything."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "law_name": {
                "type": "string",
                "description": (
                    "Law name to look up. Partial match is fine: "
                    "'criminal' will match 'Criminal Code'. Leave blank "
                    "to list sections across all laws."
                ),
            },
            "limit": {
                "type": "integer",
                "description": "Max sections to return (default 50).",
            },
            "offset": {
                "type": "integer",
                "description": "Skip this many sections for pagination (default 0).",
            },
        },
        "required": [],
    },
}


def law_index(law_name=None, limit=50, offset=0):
    conn = get_connection()
    try:
        cur = conn.cursor()
        if law_name:
            cur.execute(
                """
                SELECT DISTINCT law_name, law_code,
                       section_title, page_number
                FROM chunks
                WHERE law_name ILIKE '%%' || %s || '%%'
                ORDER BY law_name, page_number;
                """,
                (law_name,),
            )
        else:
            cur.execute(
                """
                SELECT DISTINCT law_name, law_code,
                       section_title, page_number
                FROM chunks
                ORDER BY law_name, page_number;
                """
            )
        rows = cur.fetchall()
        cur.close()
    finally:
        conn.close()

    if not rows:
        return {"text": "No matching sections found.", "sources": []}

    total = len(rows)
    page = rows[offset : offset + limit]

    lines = []
    for law, code, section, pg in page:
        lines.append(f"- [{law} | {code}] {section} (p.{pg})")

    header = f"Showing {len(page)} of {total} sections"
    if offset:
        header += f" (offset {offset})"
    if offset + limit < total:
        header += f" — call again with offset={offset + limit} for more"

    return {"text": header + "\n" + "\n".join(lines), "sources": []}


# ---------------------------------------------------------------------------
# law_read — full text with size cap and pagination
# ---------------------------------------------------------------------------

READ_SCHEMA = {
    "name": "law_read",
    "description": (
        "Read sections from a law document. Returns the full text of "
        "the matching sections. Use after law_index to get the "
        "content you identified as relevant."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "law_name": {
                "type": "string",
                "description": "Law name (partial match).",
            },
            "section_title": {
                "type": "string",
                "description": (
                    "Section or article title to read (partial match). Omit to "
                    "get all sections for the law."
                ),
            },
            "limit": {
                "type": "integer",
                "description": (
                    "Max chunks to return (default 20). Use a smaller number "
                    "if you only need a few sections."
                ),
            },
            "offset": {
                "type": "integer",
                "description": "Skip this many chunks for pagination (default 0).",
            },
        },
        "required": ["law_name"],
    },
}


def law_read(law_name, section_title=None, limit=DEFAULT_LIMIT, offset=0):
    conn = get_connection()
    try:
        cur = conn.cursor()
        if section_title:
            cur.execute(
                """
                SELECT c.id, c.law_name, c.law_code,
                       c.section_title, c.page_number
                FROM chunks c
                WHERE c.law_name ILIKE '%%' || %s || '%%'
                  AND c.section_title ILIKE '%%' || %s || '%%'
                ORDER BY c.page_number, c.chunk_index;
                """,
                (law_name, section_title),
            )
        else:
            cur.execute(
                """
                SELECT c.id, c.law_name, c.law_code,
                       c.section_title, c.page_number
                FROM chunks c
                WHERE c.law_name ILIKE '%%' || %s || '%%'
                ORDER BY c.page_number, c.chunk_index;
                """,
                (law_name,),
            )
        all_chunks = cur.fetchall()
        total = len(all_chunks)
        chunks = all_chunks[offset : offset + limit]

        chunk_ids = [row[0] for row in chunks]
        blocks_by_chunk = defaultdict(list)
        if chunk_ids:
            cur.execute(
                """
                SELECT chunk_id, content FROM chunk_blocks
                WHERE chunk_id = ANY(%s) AND block_type = 'text'
                ORDER BY chunk_id, block_order;
                """,
                (chunk_ids,),
            )
            for chunk_id, content in cur.fetchall():
                if content:
                    blocks_by_chunk[chunk_id].append(content)

        cur.close()
    finally:
        conn.close()

    if not chunks:
        return {"text": "No matching sections found.", "sources": []}

    sources = []
    blocks = []
    char_count = 0
    truncated = False

    for chunk_id, law, code, section, page in chunks:
        text = "\n".join(blocks_by_chunk[chunk_id])
        block = (
            f'<chunk law="{law}" code="{code}" '
            f'section="{section}" page="{page}">\n{text}\n</chunk>'
        )
        if blocks and char_count + len(block) > MAX_RESULT_CHARS:
            truncated = True
            break
        blocks.append(block)
        char_count += len(block)
        sources.append({
            "law_name": law,
            "law_code": code,
            "section_title": section,
            "page_number": page,
        })

    header = f"Showing {len(blocks)} of {total} chunks"
    if offset:
        header += f" (offset {offset})"
    if truncated:
        header += " — result truncated at size limit, narrow your section_title"
    elif offset + limit < total:
        header += f" — call again with offset={offset + limit} for more"

    return {"text": header + "\n\n" + "\n\n".join(blocks), "sources": sources}
