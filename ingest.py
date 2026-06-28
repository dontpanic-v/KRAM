"""Process law PDF documents and ingest into the database.

    python ingest.py                    # all PDFs in manuals/
    python ingest.py document.pdf       # single file
    python ingest.py --process-only     # skip DB ingestion
    python ingest.py --report           # also write inspection report
"""

import re
import json
import sys
import argparse
import subprocess
from pathlib import Path

import fitz

sys.path.insert(0, str(Path(__file__).parent / "backend"))
from services.law_catalog import lookup_pdf

ROOT = Path(__file__).parent
MANUALS_DIR = ROOT / "manuals"
BUILD_DIR = ROOT / ".build"
OUTPUT_JSON = BUILD_DIR / "chunks.json"


# Detect section/chapter/article headings in legal documents.
HEADING_RE = re.compile(
    r"^(Chapter|Article|Section|Sub-section|Part|Title|Book|CHAPTER|ARTICLE|SECTION|PART|TITLE|BOOK)"
    r"\s+(\d+|[IVXLC]+)"
    r"[\s.:–\-]*\s*(.*)",
    re.IGNORECASE,
)

_WORD_NUM_PATTERN = "ONE|TWO|THREE|FOUR|FIVE|SIX|SEVEN|EIGHT|NINE|TEN|ELEVEN|TWELVE|THIRTEEN|FOURTEEN|FIFTEEN|SIXTEEN|SEVENTEEN|EIGHTEEN|NINETEEN|TWENTY"
WORD_NUMS = {
    "ONE": "1", "TWO": "2", "THREE": "3", "FOUR": "4", "FIVE": "5",
    "SIX": "6", "SEVEN": "7", "EIGHT": "8", "NINE": "9", "TEN": "10",
    "ELEVEN": "11", "TWELVE": "12", "THIRTEEN": "13", "FOURTEEN": "14",
    "FIFTEEN": "15", "SIXTEEN": "16", "SEVENTEEN": "17", "EIGHTEEN": "18",
    "NINETEEN": "19", "TWENTY": "20",
}
SECTION_WORD_RE = re.compile(
    r"^(Book|Chapter|BOOK|CHAPTER)\s+(" + _WORD_NUM_PATTERN + r")"
    r"[\s.:–\-\"\"]*\s*(.*)",
    re.IGNORECASE,
)

BARE_ARTICLE_PAREN_RE = re.compile(
    r"^(\d+)\.\s*\((.+?)\)"
)

BARE_ARTICLE_NEWLINE_RE = re.compile(
    r"^(\d+)\.\s*\n\s*(.+)"
)

# Khmer heading patterns (ជំពូក = Chapter, មាត្រា = Article, ផ្នែក = Section)
HEADING_KH_RE = re.compile(
    r"^(ជំពូក|មាត្រា|ផ្នែក|ភាគ|ក្រម)"
    r"\s*([\d០១២៣៤៥៦៧៨៩]+)"
    r"[\s.:–\-]*\s*(.*)",
)

PAGE_MARKER_RE = re.compile(r"^-\s*\d+\s*-$")


def match_heading(text):
    """Try to match a legal document heading. Returns (heading_type, title) or None."""
    text = text.strip()
    if not text or len(text) > 200:
        return None

    m = HEADING_RE.match(text)
    if m:
        return f"{m.group(1).title()} {m.group(2)}", m.group(3).strip()

    m = SECTION_WORD_RE.match(text)
    if m:
        kind = m.group(1).title()
        num = WORD_NUMS.get(m.group(2).upper(), m.group(2))
        title = m.group(3).strip().strip('""\'"')
        return f"{kind} {num}", title

    m = BARE_ARTICLE_PAREN_RE.match(text)
    if m:
        return f"Article {m.group(1)}", m.group(2).strip()

    m = BARE_ARTICLE_NEWLINE_RE.match(text)
    if m:
        title = m.group(2).split("\n")[0].strip()
        return f"Article {m.group(1)}", title

    m = HEADING_KH_RE.match(text)
    if m:
        return f"{m.group(1)} {m.group(2)}", m.group(3).strip()

    return None


def normalize_text(text):
    text = re.sub(r"  +", " ", text)
    return text.strip()


SPLIT_RE = re.compile(
    r"\n(?="
    r"(?:"
    r"(?:Chapter|Article|Section|Sub-section|Part|Title|Book|CHAPTER|ARTICLE|SECTION|PART|TITLE|BOOK)"
    r"\s+(?:\d+|[IVXLC]+)[\s.:–\-]"
    r"|(?:Book|Chapter|BOOK|CHAPTER)\s+(?:" + _WORD_NUM_PATTERN + r")\b"
    r"|\d+\.\s*\("
    r"|\d+\.\s*$"
    r")"
    r")",
    re.IGNORECASE | re.MULTILINE,
)


def extract_blocks(doc):
    """Extract text blocks from a PDF, page by page.

    PyMuPDF sometimes merges multiple headings into one text block.
    We split on lines that start with a heading pattern so each
    article/chapter/section becomes its own block for chunking.
    """
    all_blocks = []

    for page_num in range(len(doc)):
        page = doc[page_num]
        page_label = page_num + 1

        for block in page.get_text("blocks"):
            _, y0, _, _, text, _, block_type = block
            if block_type == 0:
                text = text.strip()
                if not text:
                    continue
                parts = SPLIT_RE.split(text)
                for part in parts:
                    part = part.strip()
                    if part:
                        all_blocks.append(
                            {
                                "y0": y0,
                                "type": "text",
                                "content": part,
                                "page": page_label,
                            }
                        )

        print(f"  page {page_label:03d}", end="\r")

    print()
    return all_blocks


def detect_law_name(doc):
    """Try to extract the law name from the first few pages of the PDF."""
    for page_num in range(min(3, len(doc))):
        page = doc[page_num]
        blocks = page.get_text("dict")["blocks"]
        for block in blocks:
            if "lines" not in block:
                continue
            for line in block["lines"]:
                text = "".join(span["text"] for span in line["spans"]).strip()
                max_size = max((span["size"] for span in line["spans"]), default=0)
                if max_size > 14 and 10 < len(text) < 200:
                    return text
    return None


def chunk_blocks(all_blocks, law_name, law_code):
    """Group blocks into chunks by section headings."""
    chunks = []
    current_section = "General"
    current_page = None
    current_blocks = []

    def save_chunk():
        if current_blocks:
            chunks.append(
                {
                    "chunk_index": len(chunks),
                    "law_name": law_name,
                    "law_code": law_code,
                    "section_title": current_section,
                    "page_number": current_page,
                    "blocks": list(current_blocks),
                }
            )

    for block in all_blocks:
        if block["type"] != "text":
            continue

        text = normalize_text(block["content"])

        if PAGE_MARKER_RE.match(text):
            continue

        heading = match_heading(text)
        if heading:
            save_chunk()
            heading_label, heading_title = heading
            current_section = f"{heading_label}: {heading_title}" if heading_title else heading_label
            current_page = block["page"]
            current_blocks = [{"type": "text", "content": text}]
            continue

        if current_page is None:
            current_page = block["page"]

        current_blocks.append({"type": "text", "content": text})

    save_chunk()
    return chunks


def main():
    parser = argparse.ArgumentParser(
        description="Process law PDF documents and ingest into the database.",
    )
    parser.add_argument(
        "pdf",
        nargs="?",
        help="Path to a single PDF. If omitted, processes all PDFs in manuals/.",
    )
    parser.add_argument(
        "--process-only", action="store_true",
        help="Process PDFs into JSON but skip database ingestion.",
    )
    parser.add_argument(
        "--report", action="store_true",
        help="Also write a markdown inspection report.",
    )
    parser.add_argument(
        "--law-name",
        help="Override the law name (otherwise auto-detected from PDF).",
    )
    parser.add_argument(
        "--law-code",
        default="",
        help="Law code identifier (e.g. 'CC-2007' for Civil Code 2007).",
    )
    args = parser.parse_args()

    if args.pdf:
        pdf_paths = [Path(args.pdf)]
    else:
        pdf_paths = sorted(MANUALS_DIR.glob("*.pdf"))

    if not pdf_paths:
        print(f"No PDFs found in {MANUALS_DIR}/")
        return

    BUILD_DIR.mkdir(parents=True, exist_ok=True)

    all_chunks = []
    for pdf_path in pdf_paths:
        print(f"\nProcessing: {pdf_path.name}")
        doc = fitz.open(str(pdf_path))

        catalog_entry = lookup_pdf(pdf_path.name)
        if catalog_entry:
            law_name = args.law_name or catalog_entry[0]
            law_code = args.law_code or catalog_entry[1]
        else:
            law_name = args.law_name or detect_law_name(doc) or pdf_path.stem
            law_code = args.law_code

        print(f"  Law: {law_name}")
        blocks = extract_blocks(doc)
        chunks = chunk_blocks(blocks, law_name, law_code)
        all_chunks.extend(chunks)
        print(f"  {len(chunks)} chunks from {pdf_path.name}")

    for i, chunk in enumerate(all_chunks):
        chunk["chunk_index"] = i

    OUTPUT_JSON.write_text(
        json.dumps(all_chunks, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"\nSaved: {OUTPUT_JSON}")
    print(
        f"Total: {len(all_chunks)} chunks, "
        f"{sum(len(c['blocks']) for c in all_chunks)} blocks"
    )

    if args.report:
        report_path = BUILD_DIR / "chunk_report.md"
        lines = [f"# Chunk Report\n\nTotal: {len(all_chunks)} chunks\n"]
        for i, chunk in enumerate(all_chunks):
            lines.append(
                f"---\n## Chunk {i:03d} -- {chunk['law_name']} / "
                f"{chunk['section_title']}\n"
            )
            lines.append(f"Law: {chunk['law_name']}  ")
            lines.append(f"Code: {chunk['law_code']}  ")
            lines.append(f"Page: {chunk['page_number']}  ")
            lines.append(f"Blocks: {len(chunk['blocks'])}\n")
            for b in chunk["blocks"]:
                if b["type"] == "text":
                    lines.append(f"> {b['content'][:120]}\n")
        report_path.write_text("\n".join(lines), encoding="utf-8")
        print(f"Report: {report_path}")

    if not args.process_only:
        print("\nIngesting into database...")
        subprocess.run(
            [sys.executable, "-m", "database.ingest",
             "--json", str(OUTPUT_JSON)],
            cwd=str(ROOT / "backend"),
            check=True,
        )


if __name__ == "__main__":
    main()
