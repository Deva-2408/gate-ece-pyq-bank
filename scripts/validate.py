#!/usr/bin/env python3
"""Validate all GATE ECE PYQ JSON files against taxonomy and exam scoring rules."""

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TAXONOMY_PATH = ROOT / "taxonomy" / "gate2027-ec.json"
PAPERS_DIR = ROOT / "data" / "papers"

PAPER_ID_RE = re.compile(r"^EC-20(0[7-9]|[1-2][0-9])-S[1-3]$")
Q_ID_RE = re.compile(r"^EC-20(0[7-9]|[1-2][0-9])-S[1-3]-Q[0-9]{2}$")
VALID_CHOICES = {"A", "B", "C", "D"}
VALID_STATUS = {"in_syllabus", "partial", "out_of_syllabus"}


def load_valid_tags() -> tuple[set[str], set[str]]:
    data = json.loads(TAXONOMY_PATH.read_text(encoding="utf-8"))
    subjects = set(data["subjects"].keys())
    tags = set()
    for subj_code, subj in data["subjects"].items():
        for topic, subtopics in subj["topics"].items():
            for sub in subtopics:
                tags.add(f"{subj_code}.{topic}.{sub}")
    return subjects, tags


def validate_paper(path: Path, valid_subjects: set[str], valid_tags: set[str]) -> list[str]:
    errors = []
    try:
        paper = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        return [f"{path}: Invalid JSON ({exc})"]

    paper_id = paper.get("paper_id", "")
    if not PAPER_ID_RE.match(paper_id):
        errors.append(f"{path}: Invalid paper_id '{paper_id}'")
    if path.stem != paper_id:
        errors.append(f"{path}: Filename stem '{path.stem}' does not match paper_id '{paper_id}'")

    seen_ids = set()
    seen_qnums = set()

    for idx, q in enumerate(paper.get("questions", []), start=1):
        qid = q.get("id", f"<index {idx}>")
        if not Q_ID_RE.match(qid) or not qid.startswith(f"{paper_id}-Q"):
            errors.append(f"{path}: Invalid question id '{qid}'")
        if qid in seen_ids:
            errors.append(f"{path}: Duplicate question id '{qid}'")
        seen_ids.add(qid)

        q_num = q.get("q_num")
        if q_num in seen_qnums:
            errors.append(f"{path}: Duplicate q_num {q_num} in {qid}")
        seen_qnums.add(q_num)

        qtype = q.get("type")
        marks = q.get("marks")
        neg = q.get("negative_fraction")

        if qtype not in {"MCQ", "MSQ", "NAT"}:
            errors.append(f"{qid}: Invalid type '{qtype}'")
        if marks not in {1, 2}:
            errors.append(f"{qid}: Marks must be 1 or 2, got {marks}")

        expected_neg = "0" if qtype in {"MSQ", "NAT"} else ("1/3" if marks == 1 else "2/3")
        if neg != expected_neg:
            errors.append(f"{qid}: Expected negative_fraction '{expected_neg}', got '{neg}'")

        # Answer key checks
        ak = q.get("answer_key", {})
        mta = ak.get("marks_to_all")
        if not isinstance(mta, bool):
            errors.append(f"{qid}: answer_key.marks_to_all must be boolean")

        alt_choices = ak.get("alt_choices")
        if mta:
            if alt_choices is not None:
                errors.append(f"{qid}: alt_choices must be omitted/null when marks_to_all is true")
        else:
            if qtype in {"MCQ", "MSQ"}:
                choices = ak.get("choices")
                if not isinstance(choices, list) or not choices:
                    errors.append(f"{qid}: {qtype} requires non-empty choices list")
                elif any(c not in VALID_CHOICES for c in choices) or len(choices) != len(set(choices)):
                    errors.append(f"{qid}: Invalid or duplicate choices {choices}")
                elif qtype == "MCQ" and len(choices) != 1:
                    errors.append(f"{qid}: MCQ must have exactly 1 choice, got {choices}")

                if alt_choices is not None:
                    if not isinstance(alt_choices, list) or len(alt_choices) < 2:
                        errors.append(f"{qid}: alt_choices must be a list of at least 2 choice lists")
                    else:
                        seen_sets: set[tuple[str, ...]] = set()
                        for alt in alt_choices:
                            if not isinstance(alt, list) or not alt:
                                errors.append(f"{qid}: Each alt_choices entry must be a non-empty choice list, got {alt}")
                            elif any(c not in VALID_CHOICES for c in alt) or len(alt) != len(set(alt)):
                                errors.append(f"{qid}: Invalid or duplicate choice in alt_choices entry {alt}")
                            elif qtype == "MCQ" and len(alt) != 1:
                                errors.append(f"{qid}: MCQ alt_choices entry must have exactly 1 choice, got {alt}")
                            else:
                                key_tuple = tuple(sorted(alt))
                                if key_tuple in seen_sets:
                                    errors.append(f"{qid}: Duplicate choice set in alt_choices: {alt}")
                                seen_sets.add(key_tuple)
                        if isinstance(choices, list) and choices and all(isinstance(c, str) for c in choices):
                            if tuple(sorted(choices)) not in seen_sets:
                                errors.append(f"{qid}: choices {choices} must appear in alt_choices {alt_choices}")
                            elif tuple(sorted(choices)) != tuple(sorted(alt_choices[0])) if (alt_choices and isinstance(alt_choices[0], list)) else False:
                                errors.append(f"{qid}: choices {choices} should match alt_choices[0] {alt_choices[0]}")
            elif qtype == "NAT":
                if alt_choices is not None:
                    errors.append(f"{qid}: NAT questions must not specify alt_choices")
                ranges = ak.get("nat_ranges")
                if not isinstance(ranges, list) or not ranges:
                    errors.append(f"{qid}: NAT requires non-empty nat_ranges")
                else:
                    for r in ranges:
                        if "min" not in r or "max" not in r or r["min"] > r["max"]:
                            errors.append(f"{qid}: Invalid NAT range {r}")

        # Taxonomy checks
        tax = q.get("taxonomy", {})
        subj = tax.get("subject_code")
        ptag = tax.get("primary_tag")
        status = tax.get("gate_2027_status")

        if subj not in valid_subjects:
            errors.append(f"{qid}: Unknown subject_code '{subj}'")
        if ptag not in valid_tags:
            errors.append(f"{qid}: Unknown primary_tag '{ptag}' (add to taxonomy/gate2027-ec.json first)")
        elif subj and not ptag.startswith(f"{subj}."):
            errors.append(f"{qid}: primary_tag '{ptag}' does not start with subject_code '{subj}.'")

        for stag in tax.get("secondary_tags", []):
            if stag not in valid_tags:
                errors.append(f"{qid}: Unknown secondary_tag '{stag}'")

        if status not in VALID_STATUS:
            errors.append(f"{qid}: Invalid gate_2027_status '{status}'")

        # Asset checks
        for fig in q.get("figures", []):
            fig_path = ROOT / fig.get("path", "")
            if not fig_path.is_file():
                errors.append(f"{qid}: Missing figure file '{fig.get('path')}'")

    return errors


def main() -> int:
    valid_subjects, valid_tags = load_valid_tags()
    paper_files = sorted(PAPERS_DIR.rglob("*.json"))
    if not paper_files:
        print("No paper JSON files found under data/papers/.")
        return 1

    all_errors = []
    total_q = 0
    for pf in paper_files:
        data = json.loads(pf.read_text(encoding="utf-8"))
        total_q += len(data.get("questions", []))
        all_errors.extend(validate_paper(pf, valid_subjects, valid_tags))

    if all_errors:
        print(f"Validation FAILED with {len(all_errors)} error(s):")
        for err in all_errors:
            print(f"  - {err}")
        return 1

    print(f"Validation PASSED: {len(paper_files)} paper(s), {total_q} question(s), {len(valid_tags)} taxonomy tag(s).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
