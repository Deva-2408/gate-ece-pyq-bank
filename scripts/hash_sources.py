#!/usr/bin/env python3
"""Compute SHA-256 checksums for local official PDFs in raw-pdfs/ and update sources/official-manifests.json."""

from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RAW_DIR = ROOT / "raw-pdfs"
MANIFEST_PATH = ROOT / "sources" / "official-manifests.json"
DEFAULT_ARCHIVE_URL = "https://gate2027.iitm.ac.in/download"
CHUNK_SIZE = 1024 * 1024

# Supported filename patterns in raw-pdfs/
PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"^EC(?P<year>20\d{2})_Q\.pdf$", re.IGNORECASE), "question"),
    (re.compile(r"^EC(?P<year>20\d{2})_Keys\.pdf$", re.IGNORECASE), "key"),
    (re.compile(r"^EC(?P<year>20\d{2})_(?P<set>[1-3])\.pdf$", re.IGNORECASE), "question"),
    (re.compile(r"^EC(?P<year>20\d{2})\.pdf$", re.IGNORECASE), "question"),
]
PAPER_ID_RE = re.compile(r"^EC-(\d{4})-S([1-3])$")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        while chunk := fh.read(CHUNK_SIZE):
            digest.update(chunk)
    return digest.hexdigest()


def classify_pdf(filename: str) -> tuple[str, str] | None:
    """Return (paper_id, 'question'|'key') for supported filename patterns, else None."""
    for regex, kind in PATTERNS:
        match = regex.match(filename)
        if match:
            year = match.group("year")
            set_num = match.groupdict().get("set") or "1"
            return f"EC-{year}-S{set_num}", kind
    return None


def paper_sort_key(paper: dict) -> tuple[int, int, str]:
    pid = paper.get("paper_id", "")
    match = PAPER_ID_RE.match(pid)
    if match:
        return (-int(match.group(1)), int(match.group(2)), pid)
    return (0, 0, pid)


def main() -> int:
    if not RAW_DIR.is_dir():
        print(f"ERROR: raw-pdfs directory not found at {RAW_DIR}", file=sys.stderr)
        return 1

    if not MANIFEST_PATH.is_file():
        print(f"ERROR: manifest not found at {MANIFEST_PATH}", file=sys.stderr)
        return 1

    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    by_paper_id: dict[str, dict] = {
        entry["paper_id"]: dict(entry) for entry in manifest.get("papers", [])
    }

    pdfs = sorted(p for p in RAW_DIR.iterdir() if p.is_file() and p.suffix.lower() == ".pdf")
    hashed_count = 0
    unrecognized: list[str] = []
    seen_key_pdfs: set[str] = set()
    touched_papers: set[str] = set()

    for pdf_path in pdfs:
        classified = classify_pdf(pdf_path.name)
        if classified is None:
            unrecognized.append(pdf_path.name)
            print(f"WARNING: Skipping unrecognized filename: {pdf_path.name}", file=sys.stderr)
            continue

        paper_id, kind = classified
        checksum = sha256_file(pdf_path)
        hashed_count += 1
        touched_papers.add(paper_id)

        entry = by_paper_id.get(paper_id)
        if entry is None:
            entry = {
                "paper_id": paper_id,
                "organizing_institute": None,
                "question_pdf_url": DEFAULT_ARCHIVE_URL,
                "answer_key_pdf_url": None,
                "sha256_question_pdf": None,
                "sha256_answer_key_pdf": None,
            }
            by_paper_id[paper_id] = entry

        if kind == "question":
            entry["sha256_question_pdf"] = checksum
            if not entry.get("question_pdf_url"):
                entry["question_pdf_url"] = DEFAULT_ARCHIVE_URL
        else:
            entry["sha256_answer_key_pdf"] = checksum
            seen_key_pdfs.add(paper_id)
            if not entry.get("answer_key_pdf_url"):
                entry["answer_key_pdf_url"] = DEFAULT_ARCHIVE_URL

        print(f"  {pdf_path.name:<18} -> {paper_id} ({kind:<8}) sha256={checksum[:12]}...")

    # Ensure papers without a local key PDF keep sha256_answer_key_pdf explicitly null
    for entry in by_paper_id.values():
        entry.setdefault("sha256_question_pdf", None)
        entry.setdefault("sha256_answer_key_pdf", None)

    manifest["papers"] = sorted(by_paper_id.values(), key=paper_sort_key)
    MANIFEST_PATH.write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )

    with_keys = sum(1 for p in manifest["papers"] if p.get("sha256_answer_key_pdf"))
    without_keys = len(manifest["papers"]) - with_keys
    print(
        f"\nUpdated {MANIFEST_PATH.relative_to(ROOT)}: "
        f"{hashed_count} PDF(s) hashed across {len(touched_papers)} paper(s) "
        f"({len(manifest['papers'])} total manifest entries; {with_keys} with key hash, {without_keys} pending keys)."
    )
    if unrecognized:
        print(f"Unrecognized PDFs skipped ({len(unrecognized)}): {', '.join(unrecognized)}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
