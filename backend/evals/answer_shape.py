"""Answer-shape eval: does the agent answer like the prompt says it should?

Complements docs/retrieval-evals.md, which measures whether retrieval finds
the right articles. This layer measures what the user actually reads. It
exists because of the July 2026 complaints ("doesn't answer what I need",
"not straight to the point") - every check below maps to one of them.

Run after any change to services/prompt.py:

    cd backend && python3 evals/answer_shape.py                 # working tree
    cd backend && python3 evals/answer_shape.py --baseline HEAD # prompt from a git ref

Checks:
    answer_first   first lines answer the question, they don't ask one back
    no_narration   answer opens with substance, not "Perfect! I found..."
    no_menu        no "which area would you like" topic-menu deflection
    no_stage_dump  no visible Facts:/Stage/search-term breakdown
    disclaimers    at most N consult-a-lawyer sentences (N=1, greetings 0)
    khmer_answer   a Khmer question gets a Khmer answer
    brevity        greetings stay short

Calls Bedrock and the live database. Costs a few cents on Haiku.
"""

import argparse
import os
import re
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_DIR))


CASES = [
    {
        "id": "multi_topic",
        "q": "I want a divorce and I want to keep my children. What should I do?",
        "checks": ["answer_first", "no_narration", "no_menu", "no_stage_dump", "disclaimers"],
        "max_disclaimers": 1,
    },
    {
        "id": "situational",
        "q": "My boss fired me because I am pregnant. Is that legal?",
        "checks": ["answer_first", "no_narration", "no_menu", "no_stage_dump", "disclaimers"],
        "max_disclaimers": 1,
    },
    {
        "id": "lookup",
        "q": "What is the penalty for theft?",
        "checks": ["answer_first", "no_narration", "no_menu", "no_stage_dump", "disclaimers"],
        "max_disclaimers": 1,
    },
    {
        "id": "khmer",
        "q": "តើទោសសម្រាប់បទលួចមានអ្វីខ្លះ?",
        "checks": ["khmer_answer", "no_narration", "no_menu", "no_stage_dump", "disclaimers"],
        "max_disclaimers": 1,
    },
    {
        "id": "greeting",
        "q": "hello",
        "checks": ["brevity", "no_menu", "disclaimers"],
        "max_disclaimers": 0,
    },
]

MENU_PHRASES = [
    "which area",
    "which topic",
    "would you like me to expand",
    "let me know which",
    "which of these",
    "pick one",
]

STAGE_MARKERS = [
    "facts:",
    "stage 1",
    "stage 2",
    "legal domains",
    "search terms",
    "search 1:",
]

NARRATION_RE = re.compile(
    r"^\s*(?:#+\s*)?(?:\*\*)?"
    r"(?:perfect|excellent|great|okay|alright"
    r"|based on (?:the|my) search"
    r"|let me (?:provide|give|explain|summarize)"
    r"|i (?:now )?(?:have|found)"
    r"|here (?:is|'s) (?:the answer|a comprehensive))",
    re.IGNORECASE,
)

LAWYER_RE = re.compile(
    r"consult (?:with )?(?:a |an )?lawyer"
    r"|legal professional"
    r"|qualified lawyer"
    r"|seek legal (?:advice|counsel)"
    r"|មេធាវី",
    re.IGNORECASE,
)


def load_env():
    for line in (BACKEND_DIR / ".env").read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def sentences(text):
    return [s for s in re.split(r"[.!?។\n]+", text) if s.strip()]


def run_checks(case, text):
    """Return list of (check_name, passed, detail)."""
    lower = text.lower()
    results = []
    for name in case["checks"]:
        if name == "answer_first":
            ok = "?" not in text[:160]
            detail = "no question in first 160 chars" if ok else "opens by asking a question"
        elif name == "no_narration":
            match = NARRATION_RE.match(text)
            ok = match is None
            detail = "opens with substance" if ok else f'narration opener: "{text[:40]}..."'
        elif name == "no_menu":
            hit = next((p for p in MENU_PHRASES if p in lower), None)
            ok = hit is None
            detail = "no menu phrasing" if ok else f'menu phrase: "{hit}"'
        elif name == "no_stage_dump":
            hit = next((m for m in STAGE_MARKERS if m in lower[:400]), None)
            ok = hit is None
            detail = "no visible analysis dump" if ok else f'stage marker: "{hit}"'
        elif name == "disclaimers":
            n = sum(1 for s in sentences(text) if LAWYER_RE.search(s))
            ok = n <= case["max_disclaimers"]
            detail = f"{n} lawyer sentence(s), max {case['max_disclaimers']}"
        elif name == "khmer_answer":
            khmer_chars = sum(1 for c in text if "ក" <= c <= "៿")
            ok = khmer_chars >= 80
            detail = f"{khmer_chars} Khmer chars"
        elif name == "brevity":
            ok = len(text) <= 500
            detail = f"{len(text)} chars"
        else:
            ok, detail = False, f"unknown check {name}"
        results.append((name, ok, detail))
    return results


def run_case(case):
    from services.agent import run

    start = time.time()
    result = run(case["q"])
    elapsed = time.time() - start
    text = result.get("content") or ""
    return {
        "case": case,
        "text": text,
        "elapsed": elapsed,
        "sources": len(result.get("sources", [])),
        "checks": run_checks(case, text),
    }


def apply_baseline(ref):
    """Swap in the system prompt from a git ref instead of the working tree."""
    src = subprocess.check_output(
        ["git", "show", f"{ref}:backend/services/prompt.py"],
        text=True,
        cwd=BACKEND_DIR.parent,
    )
    namespace = {}
    exec(compile(src, f"{ref}:prompt.py", "exec"), namespace)
    import services.prompt

    services.prompt.SYSTEM_PROMPT = namespace["SYSTEM_PROMPT"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", metavar="GIT_REF",
                        help="run with the prompt from a git ref instead of the working tree")
    args = parser.parse_args()

    load_env()
    if args.baseline:
        apply_baseline(args.baseline)
        print(f"prompt: {args.baseline} (baseline)\n")
    else:
        print("prompt: working tree\n")

    with ThreadPoolExecutor(max_workers=3) as pool:
        results = list(pool.map(run_case, CASES))

    failed_cases = 0
    for r in results:
        ok = all(passed for _, passed, _ in r["checks"])
        failed_cases += 0 if ok else 1
        status = "PASS" if ok else "FAIL"
        print(f"{r['case']['id']:<12} {status}  {r['elapsed']:5.1f}s  {r['sources']} sources")
        for name, passed, detail in r["checks"]:
            mark = "ok " if passed else "FAIL"
            print(f"    [{mark}] {name:<14} {detail}")
        preview = " ".join(r["text"].split())[:150]
        print(f"    > {preview}\n")

    print(f"{len(CASES) - failed_cases}/{len(CASES)} cases passed")
    sys.exit(1 if failed_cases else 0)


if __name__ == "__main__":
    main()
