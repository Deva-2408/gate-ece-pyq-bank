#!/usr/bin/env python3
"""Fetch daily in-syllabus GATE ECE PYQs from GitHub Raw URLs (stdlib only)."""

from __future__ import annotations

import argparse
import json
import random
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

RAW_BASE = "https://raw.githubusercontent.com/Deva-2408/gate-ece-pyq-bank/main"
BANK_URL = f"{RAW_BASE}/dist/bank.min.json"
SUBJECT_URL_TMPL = f"{RAW_BASE}/dist/by-subject/{{subject}}.json"
VALID_SUBJECTS = ("GA", "EM", "NS", "ED", "AC", "DC", "CS", "CM", "EMAG")
DEFAULT_STATE_PATH = Path(__file__).resolve().parent.parent / "user-state" / "served-ids.json"


def _ensure_utf8_stdout() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def fetch_json(url: str, timeout: int = 20) -> dict[str, Any]:
    req = urllib.request.Request(url, headers={"User-Agent": "gate-ece-pyq-fetcher/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def load_served_ids(state_path: Path) -> list[str]:
    if not state_path.is_file():
        return []
    data = json.loads(state_path.read_text(encoding="utf-8"))
    if isinstance(data, dict) and isinstance(data.get("served_ids"), list):
        return [str(x) for x in data["served_ids"]]
    if isinstance(data, list):
        return [str(x) for x in data]
    return []


def save_served_ids(state_path: Path, served_ids: list[str]) -> None:
    state_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {"served_ids": sorted(set(served_ids))}
    state_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def format_answer_summary(question: dict[str, Any]) -> str:
    ak = question.get("answer_key", {})
    if ak.get("marks_to_all"):
        return f"MTA (Marks to All — full {question['marks']} mark{'s' if question['marks'] != 1 else ''})"
    if question["type"] in {"MCQ", "MSQ"}:
        alt_choices = ak.get("alt_choices")
        if isinstance(alt_choices, list) and alt_choices:
            return " OR ".join(",".join(grp) for grp in alt_choices)
        choices = ak.get("choices") or []
        return ",".join(choices)
    ranges = ak.get("nat_ranges") or []
    parts = []
    for r in ranges:
        lo, hi = r["min"], r["max"]
        parts.append(str(lo) if lo == hi else f"{lo} to {hi}")
    summary = " OR ".join(parts)
    unit = ak.get("unit")
    return f"{summary} {unit}" if unit else summary


def build_item_payload(question: dict[str, Any]) -> dict[str, Any]:
    tax = question["taxonomy"]
    neg = question["negative_fraction"]
    neg_label = "0" if neg == "0" else f"-{neg}"
    mark_label = f"{question['marks']} mark" if question["marks"] == 1 else f"{question['marks']} marks"
    header = (
        f"📘 GATE EC {question['year']} · Q.{question['q_num']:02d} ({question['id']})\n"
        f"{question['type']} · {mark_label} · Neg: {neg_label} | "
        f"[{tax['subject_code']}] {tax['primary_tag']}"
    )

    lines = [header, "", question["stem_md"].strip()]

    options = question.get("options")
    if isinstance(options, list) and options:
        lines.append("")
        for opt in options:
            lines.append(f"({opt['key']}) {opt['text_md'].strip()}")

    figure_urls = [f"{RAW_BASE}/{fig['path'].lstrip('/')}" for fig in question.get("figures", [])]
    if figure_urls:
        lines.append("")
        lines.append("Figures:")
        for url in figure_urls:
            lines.append(url)

    ans = format_answer_summary(question)
    spoiler = f"||Answer: {ans}||"
    return {
        "id": question["id"],
        "paper_id": question["paper_id"],
        "year": question["year"],
        "set": question["set"],
        "q_num": question["q_num"],
        "section": question["section"],
        "type": question["type"],
        "marks": question["marks"],
        "negative_fraction": neg,
        "subject_code": tax["subject_code"],
        "primary_tag": tax["primary_tag"],
        "secondary_tags": tax.get("secondary_tags", []),
        "gate_2027_status": tax["gate_2027_status"],
        "stem_md": question["stem_md"],
        "options": options,
        "figure_urls": figure_urls,
        "answer_summary": ans,
        "telegram_text": "\n".join(lines),
        "answer_spoiler": spoiler,
    }


def main() -> int:
    _ensure_utf8_stdout()
    parser = argparse.ArgumentParser(
        description="Fetch daily GATE 2027 in-syllabus EC PYQs from GitHub Raw URLs."
    )
    parser.add_argument(
        "--subject",
        choices=VALID_SUBJECTS,
        type=str.upper,
        default=None,
        help="Filter by subject code (fetches dist/by-subject/<CODE>.json directly).",
    )
    parser.add_argument("--year", type=int, default=None, help="Filter by exam year (e.g. 2025).")
    parser.add_argument(
        "--type",
        dest="qtype",
        choices=("MCQ", "MSQ", "NAT"),
        type=str.upper,
        default=None,
        help="Filter by question type.",
    )
    parser.add_argument("--count", type=int, default=1, help="Number of questions to fetch (default: 1).")
    parser.add_argument("--seed", type=int, default=None, help="Optional RNG seed for reproducible selection.")
    parser.add_argument(
        "--state-file",
        type=Path,
        default=DEFAULT_STATE_PATH,
        help=f"Path to local served-IDs state file (default: {DEFAULT_STATE_PATH}).",
    )
    parser.add_argument("--no-save", action="store_true", help="Do not update served-IDs state file.")
    parser.add_argument(
        "--reset-state",
        action="store_true",
        help="Clear served-IDs state file before fetching (or alone with --count 0).",
    )
    parser.add_argument("--json", action="store_true", help="Emit structured JSON payload for bot piping.")
    args = parser.parse_args()

    if args.count < 0:
        print("ERROR: --count must be >= 0", file=sys.stderr)
        return 2

    if args.reset_state:
        save_served_ids(args.state_file, [])
        if args.count == 0:
            if args.json:
                print(json.dumps({"reset": True, "count": 0, "questions": []}, indent=2))
            else:
                print(f"Cleared served IDs in {args.state_file}.")
            return 0

    if args.count == 0:
        if args.json:
            print(json.dumps({"count": 0, "questions": []}, indent=2))
        return 0

    url = SUBJECT_URL_TMPL.format(subject=args.subject) if args.subject else BANK_URL
    try:
        payload = fetch_json(url)
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        print(f"ERROR: Failed to fetch {url}: {exc}", file=sys.stderr)
        return 1

    served_ids = [] if args.reset_state else load_served_ids(args.state_file)
    served_set = set(served_ids)

    pool = [
        q
        for q in payload.get("questions", [])
        if q.get("taxonomy", {}).get("gate_2027_status") == "in_syllabus"
        and (args.subject is None or q["taxonomy"]["subject_code"] == args.subject)
        and (args.year is None or q.get("year") == args.year)
        and (args.qtype is None or q.get("type") == args.qtype)
        and q.get("id") not in served_set
    ]

    if not pool:
        msg = "No unserved in-syllabus questions remain for the given filters. Use --reset-state to start a new cycle."
        if args.json:
            print(json.dumps({"source_url": url, "count": 0, "remaining_unserved": 0, "message": msg, "questions": []}, indent=2))
        else:
            print(msg)
        return 1

    rng = random.Random(args.seed)
    k = min(args.count, len(pool))
    picked = rng.sample(pool, k)
    items = [build_item_payload(q) for q in picked]

    if not args.no_save:
        save_served_ids(args.state_file, served_ids + [it["id"] for it in items])

    remaining = len(pool) - len(items)
    if args.json:
        out = {
            "source_url": url,
            "count": len(items),
            "remaining_unserved": remaining,
            "questions": items,
        }
        print(json.dumps(out, indent=2, ensure_ascii=False))
        return 0

    for idx, it in enumerate(items, start=1):
        if idx > 1:
            print("\n" + "=" * 60 + "\n")
        print(it["telegram_text"])
        print("\n--- ANSWER SPOILER ---")
        print(it["answer_spoiler"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
