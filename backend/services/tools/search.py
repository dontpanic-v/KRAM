"""Agent-driven hierarchical retrieval over the law corpus.

The agent scans the table of contents, picks the sections that matter, and
reads them. Postgres stays as structured storage; the model does the thinking.
"""

from collections import defaultdict
from database.connection import get_connection

import re

MAX_RESULT_CHARS = 40_000
DEFAULT_LIMIT = 20

_WORD_RE = re.compile(r"[a-zA-Zក-៿]+")

# Citizen language → legal language. Built from test_raw.py findings.
# Each key is lowercased; values are alternative search terms.
_SYNONYMS = {
    "landlord":     ["lessor"],
    "tenant":       ["lessee"],
    "rent":         ["lease", "lessor", "lessee"],
    "fired":        ["termination", "dismissal"],
    "sacked":       ["termination", "dismissal"],
    "robbery":      ["extortion", "theft", "violence"],
    "robbed":       ["extortion", "theft", "violence"],
    "mugged":       ["extortion", "theft", "violence"],
    "drunk":        ["intoxication", "alcohol"],
    "cheated":      ["fraud", "swindling"],
    "scammed":      ["fraud", "swindling"],
    "adultery":     ["conjugal", "marital"],
    "protest":      ["demonstration", "assembly"],
    "march":        ["demonstration", "assembly"],
    "beat":         ["violence", "assault"],
    "beaten":       ["violence", "assault"],
    "punched":      ["violence", "assault"],
    "kicked":       ["violence", "assault"],
    "attacked":     ["violence", "assault"],
    "stabbed":      ["violence", "wound"],
    "killed":       ["homicide", "murder"],
    "murder":       ["homicide"],
    "kidnapped":    ["abduction", "confinement"],
    "raped":        ["sexual assault", "rape"],
    "bribe":        ["corruption"],
    "bribery":      ["corruption"],
    "evict":        ["eviction", "lease"],
    "evicted":      ["eviction", "lease"],
    "wage":         ["remuneration", "salary"],
    "salary":       ["remuneration", "wage"],
    "overtime":     ["hours of work", "working hours"],
    "deposit":      ["security", "lease"],
    "harass":       ["harassment"],
    "stole":        ["theft", "stealing"],
    "stolen":       ["theft", "stealing"],
    "custody":      ["guardianship", "parental"],
    "will":         ["testament", "succession"],
    "inherit":      ["succession", "heir"],
    "inheritance":  ["succession", "heir"],
    "sue":          ["action", "complaint", "claim"],
    "lawsuit":      ["action", "complaint", "claim"],
    "warrant":      ["search", "seizure"],
    "bail":         ["release", "detention"],
    "prison":       ["imprisonment", "detention"],
    "jail":         ["imprisonment", "detention"],
    "fine":         ["penalty", "sanction"],
    "tax":          ["taxation", "duty"],
    "deport":       ["expulsion", "removal"],
    "mortgage":     ["hypothec", "security interest"],
}


def _to_tsquery(cur, query):
    """Convert a user query string into a tsquery with synonym expansion.

    Each word is stemmed via plainto_tsquery. If a word has synonyms,
    they are OR'd together: (original | syn1 | syn2).
    Words are OR'd so multi-word queries find blocks matching ANY term.
    Ranking (ts_rank_cd) ensures blocks matching MORE terms score higher.
    Falls back to ILIKE when no words produce valid stems.
    """
    words = _WORD_RE.findall(query)
    if not words:
        return None, False

    groups = []
    for w in words:
        cur.execute("SELECT plainto_tsquery('english', %s)::text", (w,))
        ts = cur.fetchone()[0]
        alternatives = [ts] if ts and ts != "''" else []

        for syn in _SYNONYMS.get(w.lower(), []):
            cur.execute("SELECT plainto_tsquery('english', %s)::text", (syn,))
            syn_ts = cur.fetchone()[0]
            if syn_ts and syn_ts != "''" and syn_ts not in alternatives:
                alternatives.append(syn_ts)

        if alternatives:
            groups.extend(alternatives)

    if not groups:
        return None, False

    seen = set()
    unique = []
    for g in groups:
        if g not in seen:
            seen.add(g)
            unique.append(g)

    return " | ".join(unique), True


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


# ---------------------------------------------------------------------------
# law_search — keyword grep across all content
# ---------------------------------------------------------------------------

SEARCH_SCHEMA = {
    "name": "law_search",
    "description": (
        "Search across all law content for a keyword or phrase. "
        "Use this when you need to find which law or article covers a "
        "specific topic, term, or concept -- like 'theft', 'lease', "
        "'minimum wage', or 'land concession'. "
        "Returns matching sections with the relevant text highlighted."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "query": {
                "type": "string",
                "description": "Keyword or phrase to search for (case-insensitive).",
            },
            "law_name": {
                "type": "string",
                "description": "Optional: narrow search to a specific law (partial match).",
            },
            "mode": {
                "type": "string",
                "enum": ["sections", "content", "count"],
                "description": (
                    "sections: list matching section titles (default). "
                    "content: include the matching text. "
                    "count: just return the number of matches per law."
                ),
            },
            "limit": {
                "type": "integer",
                "description": "Max results to return (default 10).",
            },
            "offset": {
                "type": "integer",
                "description": "Skip this many results for pagination (default 0).",
            },
        },
        "required": ["query"],
    },
}


def law_search(query, law_name=None, mode="sections", limit=10, offset=0):
    conn = get_connection()
    try:
        cur = conn.cursor()
        tsq, use_fts = _to_tsquery(cur, query)

        if use_fts:
            content_filter = "cb.tsv @@ %s::tsquery"
            rank_expr = "ts_rank_cd(cb.tsv, %s::tsquery)"
            search_param = tsq
        else:
            content_filter = "cb.content ILIKE '%%' || %s || '%%'"
            rank_expr = "1"
            search_param = query

        # Count mode — matches per law
        if mode == "count":
            law_filter = ""
            params = [search_param]
            if law_name:
                law_filter = "AND c.law_name ILIKE '%%' || %s || '%%'"
                params.append(law_name)

            cur.execute(
                f"""
                SELECT c.law_name, c.law_code, COUNT(DISTINCT c.id)
                FROM chunks c
                JOIN chunk_blocks cb ON cb.chunk_id = c.id
                WHERE {content_filter} {law_filter}
                GROUP BY c.law_name, c.law_code
                ORDER BY COUNT(DISTINCT c.id) DESC;
                """,
                params,
            )
            rows = cur.fetchall()
            cur.close()
            if not rows:
                return {"text": f'No matches for "{query}".', "sources": []}
            total = sum(r[2] for r in rows)
            lines = [f"- {law} ({code}): {cnt} sections" for law, code, cnt in rows]
            return {
                "text": f'Found "{query}" in {total} sections across {len(rows)} laws:\n'
                + "\n".join(lines),
                "sources": [],
            }

        # Sections and content modes — find matching chunks ranked by relevance
        law_filter = ""
        params = [search_param]
        if use_fts:
            params.append(search_param)
        if law_name:
            law_filter = "AND c.law_name ILIKE '%%' || %s || '%%'"
            params.append(law_name)

        cur.execute(
            f"""
            SELECT c.id, c.law_name, c.law_code,
                   c.section_title, c.page_number,
                   SUM({rank_expr}) AS relevance
            FROM chunks c
            JOIN chunk_blocks cb ON cb.chunk_id = c.id
            WHERE {content_filter} {law_filter}
            GROUP BY c.id, c.law_name, c.law_code,
                     c.section_title, c.page_number
            ORDER BY relevance DESC, c.law_name, c.page_number;
            """,
            params,
        )
        all_rows = cur.fetchall()
        total = len(all_rows)
        rows = all_rows[offset : offset + limit]

        if not rows:
            cur.close()
            return {"text": f'No matches for "{query}".', "sources": []}

        # Sections mode — just list what matched
        if mode == "sections":
            cur.close()
            lines = []
            for _, law, code, section, pg, *_ in rows:
                lines.append(f"- [{law} | {code}] {section} (p.{pg})")
            header = f'"{query}" found in {total} sections'
            if offset:
                header += f" (offset {offset})"
            if offset + limit < total:
                header += f" — call again with offset={offset + limit} for more"
            return {"text": header + "\n" + "\n".join(lines), "sources": []}

        # Content mode — include the matching text
        chunk_ids = [row[0] for row in rows]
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

        sources = []
        blocks = []
        char_count = 0

        for chunk_id, law, code, section, page, *_ in rows:
            text = "\n".join(blocks_by_chunk[chunk_id])
            block = (
                f'<chunk law="{law}" code="{code}" '
                f'section="{section}" page="{page}">\n{text}\n</chunk>'
            )
            if blocks and char_count + len(block) > MAX_RESULT_CHARS:
                break
            blocks.append(block)
            char_count += len(block)
            sources.append({
                "law_name": law,
                "law_code": code,
                "section_title": section,
                "page_number": page,
            })

        header = f'"{query}" — showing {len(blocks)} of {total} matching sections'
        if offset:
            header += f" (offset {offset})"
        if offset + limit < total:
            header += f" — call again with offset={offset + limit} for more"

        return {"text": header + "\n\n" + "\n\n".join(blocks), "sources": sources}

    finally:
        conn.close()
