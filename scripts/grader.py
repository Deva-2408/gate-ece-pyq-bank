#!/usr/bin/env python3
"""Exact GATE EC question grader and local mistake-log appender (stdlib only)."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from fractions import Fraction
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_MISTAKE_LOG = ROOT / "user-state" / "mistake-log.json"

VALID_CHOICES = {"A", "B", "C", "D"}
VALID_ERROR_TYPES = {
    "conceptual_gap",
    "formula_slip",
    "msq_partial_trap",
    "nat_rounding_or_unit",
    "sign_or_algebra",
    "misread_stem",
    "time_pressure",
    "calc_tool_error",
}
VALID_SEVERITIES = {"low", "medium", "high"}


def _accepted_choice_sets(answer_key: dict[str, Any]) -> list[frozenset[str]]:
    """Return all official accepted choice sets from choices + optional alt_choices."""
    sets: list[frozenset[str]] = []
    seen: set[frozenset[str]] = set()

    raw_alts = answer_key.get("alt_choices")
    candidates: list[list[str]] = []
    if isinstance(raw_alts, list) and raw_alts:
        candidates.extend(raw_alts)
    primary = answer_key.get("choices")
    if isinstance(primary, list) and primary:
        candidates.append(primary)

    for cand in candidates:
        fs = frozenset(c.strip().upper() for c in cand)
        if fs and fs not in seen:
            seen.add(fs)
            sets.append(fs)
    return sets


def _negative_penalty(question: dict[str, Any], marks: int) -> Fraction:
    raw = question.get("negative_fraction")
    if isinstance(raw, str) and raw.strip():
        return -Fraction(raw.strip())
    return -Fraction(1, 3) if marks == 1 else -Fraction(2, 3)


def _is_unattempted(qtype: str, user_answer: Any) -> bool:
    if user_answer is None:
        return True
    if isinstance(user_answer, dict):
        if qtype in {"MCQ", "MSQ"}:
            return _is_unattempted(qtype, user_answer.get("choices"))
        if qtype == "NAT":
            return _is_unattempted(qtype, user_answer.get("value"))
        return len(user_answer) == 0
    if isinstance(user_answer, str):
        return user_answer.strip() == ""
    if isinstance(user_answer, (list, tuple, set, frozenset)):
        return len(user_answer) == 0
    return False


def _normalize_choices(user_answer: Any) -> list[str]:
    """Normalize MCQ/MSQ answer input to a sorted list of unique valid choice letters."""
    if isinstance(user_answer, dict):
        user_answer = user_answer.get("choices")

    tokens: list[str]
    if isinstance(user_answer, str):
        cleaned = user_answer.strip()
        if "," in cleaned or ";" in cleaned:
            sep = "," if "," in cleaned else ";"
            tokens = [t.strip().upper() for t in cleaned.split(sep) if t.strip()]
        else:
            tokens = [cleaned.upper()] if cleaned else []
    elif isinstance(user_answer, (list, tuple, set, frozenset)):
        tokens = []
        for item in user_answer:
            if not isinstance(item, str):
                raise ValueError(f"Choice values must be strings, got {type(item).__name__}")
            tok = item.strip().upper()
            if tok:
                tokens.append(tok)
    else:
        raise ValueError(f"Unsupported choice answer type: {type(user_answer).__name__}")

    for tok in tokens:
        if tok not in VALID_CHOICES:
            raise ValueError(f"Invalid choice '{tok}'; expected one of {sorted(VALID_CHOICES)}")
    return sorted(set(tokens))


def _normalize_nat(user_answer: Any) -> Decimal:
    """Parse NAT answer as finite Decimal, stripping whitespace on string inputs."""
    if isinstance(user_answer, dict):
        user_answer = user_answer.get("value")
    if isinstance(user_answer, bool):
        raise ValueError("Boolean value is not a valid NAT answer")
    if isinstance(user_answer, Decimal):
        val = user_answer
    elif isinstance(user_answer, int):
        val = Decimal(user_answer)
    elif isinstance(user_answer, float):
        val = Decimal(str(user_answer))
    elif isinstance(user_answer, str):
        stripped = user_answer.strip()
        if not stripped:
            raise ValueError("Empty string is not a valid NAT answer")
        try:
            val = Decimal(stripped)
        except InvalidOperation as exc:
            raise ValueError(f"Invalid numeric NAT answer '{user_answer}'") from exc
    else:
        raise ValueError(f"Unsupported NAT answer type: {type(user_answer).__name__}")

    if not val.is_finite():
        raise ValueError(f"NAT answer must be finite, got {val}")
    return val


def _expected_summary(question: dict[str, Any]) -> dict[str, Any]:
    ak = question.get("answer_key", {})
    if ak.get("marks_to_all"):
        return {"marks_to_all": True}
    qtype = question.get("type")
    if qtype in {"MCQ", "MSQ"}:
        out: dict[str, Any] = {"choices": ak.get("choices")}
        if ak.get("alt_choices"):
            out["alt_choices"] = ak["alt_choices"]
        return out
    return {"nat_ranges": ak.get("nat_ranges"), "unit": ak.get("unit")}


def _result(
    question: dict[str, Any],
    status: str,
    is_correct: bool,
    exact_marks: Fraction,
) -> dict[str, Any]:
    return {
        "question_id": question["id"],
        "type": question["type"],
        "status": status,
        "is_correct": is_correct,
        "max_marks": question["marks"],
        "marks_awarded_exact": exact_marks,
        "marks_awarded": round(float(exact_marks), 4),
        "expected": _expected_summary(question),
    }


def grade_question(question: dict[str, Any], user_answer: Any) -> dict[str, Any]:
    """Grade a single GATE EC question dict using official scoring rules.

    Precedence:
    1. marks_to_all == True -> full marks, status "mta" (even if unattempted).
    2. Unattempted (None / empty string / empty choice container) -> 0, status "unattempted".
    3. MCQ -> exact match vs choices/alt_choices (+marks); wrong gets -1/3 (1m) or -2/3 (2m).
    4. MSQ -> order-insensitive exact set match (+marks); strict non-empty subset ("partial")
              or wrong set ("incorrect") gets 0.
    5. NAT -> inclusive numeric match inside any {min, max} in nat_ranges (+marks); else 0.
    """
    qtype = question.get("type")
    marks = question.get("marks")
    if qtype not in {"MCQ", "MSQ", "NAT"}:
        raise ValueError(f"Unsupported question type '{qtype}'")
    if marks not in {1, 2}:
        raise ValueError(f"Invalid marks value {marks!r}; expected 1 or 2")

    ak = question.get("answer_key", {})

    # 1. Official Marks-to-All awards full marks regardless of attempt
    if ak.get("marks_to_all") is True:
        return _result(question, "mta", True, Fraction(marks, 1))

    # 2. Unattempted
    if _is_unattempted(qtype, user_answer):
        return _result(question, "unattempted", False, Fraction(0, 1))

    # 3. MCQ / MSQ
    if qtype in {"MCQ", "MSQ"}:
        selected = frozenset(_normalize_choices(user_answer))
        accepted = _accepted_choice_sets(ak)
        if not accepted:
            raise ValueError(f"Question {question.get('id')} has no accepted choices in answer_key")

        if qtype == "MCQ":
            if len(selected) == 1 and selected in accepted:
                return _result(question, "correct", True, Fraction(marks, 1))
            return _result(question, "incorrect", False, _negative_penalty(question, marks))

        # MSQ
        if selected in accepted:
            return _result(question, "correct", True, Fraction(marks, 1))
        if any(selected < acc for acc in accepted):
            return _result(question, "partial", False, Fraction(0, 1))
        return _result(question, "incorrect", False, Fraction(0, 1))

    # 4. NAT
    value = _normalize_nat(user_answer)
    ranges = ak.get("nat_ranges")
    if not isinstance(ranges, list) or not ranges:
        raise ValueError(f"NAT question {question.get('id')} has no nat_ranges in answer_key")

    for r in ranges:
        lo = Decimal(str(r["min"]))
        hi = Decimal(str(r["max"]))
        if lo <= value <= hi:
            return _result(question, "correct", True, Fraction(marks, 1))
    return _result(question, "incorrect", False, Fraction(0, 1))


def _format_user_answer_for_log(qtype: str, user_answer: Any) -> dict[str, Any] | None:
    if _is_unattempted(qtype, user_answer):
        return None
    if qtype in {"MCQ", "MSQ"}:
        return {"choices": _normalize_choices(user_answer)}
    val = _normalize_nat(user_answer)
    return {"value": int(val) if val == int(val) and "." not in str(val) else float(val)}


def _validate_mistake_obj(mistake: dict[str, Any]) -> None:
    et = mistake.get("error_type")
    if et is not None and et not in VALID_ERROR_TYPES:
        raise ValueError(f"Invalid mistake.error_type '{et}'")
    sev = mistake.get("severity")
    if sev is not None and sev not in VALID_SEVERITIES:
        raise ValueError(f"Invalid mistake.severity '{sev}'")


def append_attempt_to_mistake_log(
    question: dict[str, Any],
    grade_result: dict[str, Any],
    user_answer: Any,
    *,
    log_path: Path = DEFAULT_MISTAKE_LOG,
    mode: str = "practice",
    time_sec: int | None = None,
    confidence: int | None = None,
    mistake: dict[str, Any] | None = None,
    timestamp: str | None = None,
) -> dict[str, Any]:
    """Append a graded attempt to local user-state/mistake-log.json matching schema."""
    if mistake is not None:
        _validate_mistake_obj(mistake)

    now_iso = timestamp or datetime.now(timezone.utc).isoformat()
    if log_path.is_file():
        data = json.loads(log_path.read_text(encoding="utf-8"))
    else:
        data = {
            "schema_version": "1.0.0",
            "updated_at": now_iso,
            "records": {},
        }

    qid = question["id"]
    records = data.setdefault("records", {})
    rec = records.setdefault(
        qid,
        {
            "attempts": [],
            "mistake": None,
            "srs": {
                "state": "new",
                "repetitions": 0,
                "interval_days": 0,
                "ease_factor": 2.5,
                "next_review_at": now_iso,
            },
        },
    )

    attempt_num = len(rec["attempts"]) + 1
    date_tag = now_iso[:10].replace("-", "")
    attempt = {
        "attempt_id": f"att_{date_tag}_{attempt_num:02d}",
        "timestamp": now_iso,
        "mode": mode,
        "user_answer": _format_user_answer_for_log(question["type"], user_answer),
        "is_correct": bool(grade_result["is_correct"]),
        "marks_awarded": grade_result["marks_awarded"],
        "time_sec": time_sec,
        "confidence": confidence,
    }
    rec["attempts"].append(attempt)

    if mistake is not None:
        rec["mistake"] = mistake

    data["updated_at"] = now_iso
    log_path.parent.mkdir(parents=True, exist_ok=True)
    log_path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return attempt
