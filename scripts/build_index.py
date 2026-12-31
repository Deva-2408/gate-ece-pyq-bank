#!/usr/bin/env python3
"""Compile all year-wise paper files into dist/bank.min.json and dist/stats.json."""

import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PAPERS_DIR = ROOT / "data" / "papers"
DIST_DIR = ROOT / "dist"


def main() -> None:
    DIST_DIR.mkdir(parents=True, exist_ok=True)
    paper_files = sorted(PAPERS_DIR.rglob("*.json"))

    flat_questions = []
    by_subject = Counter()
    by_type = Counter()
    by_year = Counter()
    by_status = Counter()

    for pf in paper_files:
        paper = json.loads(pf.read_text(encoding="utf-8"))
        for q in paper.get("questions", []):
            item = {
                "paper_id": paper["paper_id"],
                "year": paper["year"],
                "set": paper["set"],
                **q,
            }
            flat_questions.append(item)
            by_subject[q["taxonomy"]["subject_code"]] += 1
            by_type[q["type"]] += 1
            by_year[str(paper["year"])] += 1
            by_status[q["taxonomy"]["gate_2027_status"]] += 1

    built_at = datetime.now(timezone.utc).isoformat()

    bank = {
        "schema_version": "1.0.0",
        "built_at": built_at,
        "total_questions": len(flat_questions),
        "questions": flat_questions,
    }
    stats = {
        "built_at": built_at,
        "total_papers": len(paper_files),
        "total_questions": len(flat_questions),
        "by_subject": dict(sorted(by_subject.items())),
        "by_type": dict(sorted(by_type.items())),
        "by_year": dict(sorted(by_year.items())),
        "by_gate_2027_status": dict(sorted(by_status.items())),
    }

    (DIST_DIR / "bank.min.json").write_text(
        json.dumps(bank, separators=(",", ":"), ensure_ascii=False), encoding="utf-8"
    )
    (DIST_DIR / "stats.json").write_text(
        json.dumps(stats, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    print(f"Built dist/bank.min.json ({len(flat_questions)} questions) and dist/stats.json.")


if __name__ == "__main__":
    main()
