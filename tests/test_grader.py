"""Unit tests for scripts/grader.py (stdlib unittest)."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from decimal import Decimal
from fractions import Fraction
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import grader  # noqa: E402

BANK_PATH = ROOT / "dist" / "bank.min.json"
MISTAKE_SCHEMA_PATH = ROOT / "schemas" / "mistake-log.schema.json"


def _make_q(
    qid: str,
    qtype: str,
    marks: int,
    answer_key: dict,
) -> dict:
    neg = "0" if qtype in {"MSQ", "NAT"} else ("1/3" if marks == 1 else "2/3")
    return {
        "id": qid,
        "q_num": 1,
        "section": "EC",
        "type": qtype,
        "marks": marks,
        "negative_fraction": neg,
        "stem_md": "Synthetic test question.",
        "answer_key": {"official_key_verified": True, **answer_key},
        "taxonomy": {
            "subject_code": "NS",
            "primary_tag": "NS.circuits.node-mesh",
            "gate_2027_status": "in_syllabus",
        },
    }


class TestSyntheticGrading(unittest.TestCase):
    def test_unattempted_returns_zero(self) -> None:
        mcq = _make_q("EC-2026-S1-Q01", "MCQ", 1, {"marks_to_all": False, "choices": ["A"]})
        msq = _make_q("EC-2026-S1-Q02", "MSQ", 2, {"marks_to_all": False, "choices": ["A", "C"]})
        nat = _make_q(
            "EC-2026-S1-Q03", "NAT", 2, {"marks_to_all": False, "nat_ranges": [{"min": 1, "max": 2}]}
        )
        for q, ans in [
            (mcq, None),
            (mcq, ""),
            (mcq, "   "),
            (mcq, []),
            (mcq, {"choices": []}),
            (msq, []),
            (msq, set()),
            (msq, None),
            (nat, None),
            (nat, ""),
            (nat, "  "),
            (nat, {"value": None}),
        ]:
            res = grader.grade_question(q, ans)
            self.assertEqual(res["status"], "unattempted")
            self.assertFalse(res["is_correct"])
            self.assertEqual(res["marks_awarded_exact"], Fraction(0))
            self.assertEqual(res["marks_awarded"], 0.0)

    def test_mta_precedence_and_scoring(self) -> None:
        mta_1m = _make_q("EC-2024-S1-Q14", "MCQ", 1, {"marks_to_all": True})
        mta_2m = _make_q("EC-2025-S1-Q08", "MCQ", 2, {"marks_to_all": True})
        for q, marks in [(mta_1m, 1), (mta_2m, 2)]:
            for ans in [None, "", "A", "D"]:
                res = grader.grade_question(q, ans)
                self.assertEqual(res["status"], "mta")
                self.assertTrue(res["is_correct"])
                self.assertEqual(res["marks_awarded_exact"], Fraction(marks))
                self.assertEqual(res["marks_awarded"], float(marks))

    def test_mcq_1m_and_2m(self) -> None:
        q1 = _make_q("EC-2026-S1-Q11", "MCQ", 1, {"marks_to_all": False, "choices": ["B"]})
        q2 = _make_q(
            "EC-2026-S1-Q36",
            "MCQ",
            2,
            {"marks_to_all": False, "choices": ["A"], "alt_choices": [["A"], ["C"]]},
        )

        # Correct (case-insensitive, list, dict)
        for ans in ["B", "b", " B ", ["B"], {"choices": ["b"]}]:
            res = grader.grade_question(q1, ans)
            self.assertEqual(res["status"], "correct")
            self.assertTrue(res["is_correct"])
            self.assertEqual(res["marks_awarded_exact"], Fraction(1))

        # Wrong 1m -> -1/3
        res1_wrong = grader.grade_question(q1, "A")
        self.assertEqual(res1_wrong["status"], "incorrect")
        self.assertFalse(res1_wrong["is_correct"])
        self.assertEqual(res1_wrong["marks_awarded_exact"], Fraction(-1, 3))
        self.assertEqual(res1_wrong["marks_awarded"], -0.3333)

        # Multi-choice on MCQ -> incorrect negative mark
        res1_multi = grader.grade_question(q1, ["A", "B"])
        self.assertEqual(res1_multi["status"], "incorrect")
        self.assertEqual(res1_multi["marks_awarded_exact"], Fraction(-1, 3))

        # 2m alt_choices MCQ
        self.assertEqual(grader.grade_question(q2, "C")["marks_awarded_exact"], Fraction(2))
        res2_wrong = grader.grade_question(q2, "D")
        self.assertEqual(res2_wrong["marks_awarded_exact"], Fraction(-2, 3))
        self.assertEqual(res2_wrong["marks_awarded"], -0.6667)

        # Invalid choice raises ValueError
        with self.assertRaises(ValueError):
            grader.grade_question(q1, "E")

    def test_msq_exact_alt_partial_and_wrong(self) -> None:
        q = _make_q(
            "EC-2024-S1-Q56",
            "MSQ",
            2,
            {
                "marks_to_all": False,
                "choices": ["A", "D"],
                "alt_choices": [["A", "D"], ["A", "C", "D"]],
            },
        )
        for good in [["A", "D"], ["d", "a"], "D, A", "A;C;D", {"C", "D", "A"}]:
            res = grader.grade_question(q, good)
            self.assertEqual(res["status"], "correct")
            self.assertEqual(res["marks_awarded_exact"], Fraction(2))

        for part in [["A"], ["C", "D"]]:
            res = grader.grade_question(q, part)
            self.assertEqual(res["status"], "partial")
            self.assertFalse(res["is_correct"])
            self.assertEqual(res["marks_awarded_exact"], Fraction(0))

        for bad in [["A", "B"], ["A", "B", "D"], ["A", "B", "C", "D"]]:
            res = grader.grade_question(q, bad)
            self.assertEqual(res["status"], "incorrect")
            self.assertFalse(res["is_correct"])
            self.assertEqual(res["marks_awarded_exact"], Fraction(0))

        with self.assertRaises(ValueError):
            grader.grade_question(q, ["A", "Z"])

    def test_nat_whitespace_decimal_and_validation(self) -> None:
        q = _make_q(
            "EC-2026-S1-Q65",
            "NAT",
            2,
            {"marks_to_all": False, "nat_ranges": [{"min": 0.1, "max": 0.3}]},
        )
        for good in [0.1, 0.3, "  0.200  ", Decimal("0.1"), {"value": " 0.30 "}]:
            res = grader.grade_question(q, good)
            self.assertEqual(res["status"], "correct")
            self.assertEqual(res["marks_awarded_exact"], Fraction(2))

        for bad in [0.0999, 0.3001, " -0.2 "]:
            res = grader.grade_question(q, bad)
            self.assertEqual(res["status"], "incorrect")
            self.assertEqual(res["marks_awarded_exact"], Fraction(0))

        for invalid in [True, False, float("nan"), float("inf"), "abc"]:
            with self.assertRaises(ValueError):
                grader.grade_question(q, invalid)


class TestLiveBankFixtures(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        bank = json.loads(BANK_PATH.read_text(encoding="utf-8"))
        cls.qmap = {q["id"]: q for q in bank["questions"]}

    def test_ec2024_q56_multi_alt_msq(self) -> None:
        q = self.qmap["EC-2024-S1-Q56"]
        self.assertEqual(grader.grade_question(q, ["D", "A"])["status"], "correct")
        self.assertEqual(grader.grade_question(q, ["D", "A"])["marks_awarded"], 2.0)
        self.assertEqual(grader.grade_question(q, ["C", "A", "D"])["status"], "correct")
        self.assertEqual(grader.grade_question(q, ["C", "A", "D"])["marks_awarded"], 2.0)
        self.assertEqual(grader.grade_question(q, ["A"])["status"], "partial")
        self.assertEqual(grader.grade_question(q, ["A"])["marks_awarded"], 0.0)
        self.assertEqual(grader.grade_question(q, ["A", "B", "D"])["status"], "incorrect")
        self.assertEqual(grader.grade_question(q, ["A", "B", "D"])["marks_awarded"], 0.0)

    def test_ec2026_q64_disjoint_signed_nat(self) -> None:
        q = self.qmap["EC-2026-S1-Q64"]
        for val in [-36.5, "-35.0", " -34.50 ", 34.5, 35.5, 36.5]:
            res = grader.grade_question(q, val)
            self.assertEqual(res["status"], "correct", f"expected correct for {val!r}")
            self.assertEqual(res["marks_awarded_exact"], Fraction(2))
        for val in [0, -36.51, -34.49, 34.49, 36.51]:
            res = grader.grade_question(q, val)
            self.assertEqual(res["status"], "incorrect", f"expected incorrect for {val!r}")
            self.assertEqual(res["marks_awarded_exact"], Fraction(0))

    def test_ec2023_q63_exact_point_nat(self) -> None:
        q = self.qmap["EC-2023-S1-Q63"]
        for val in [250, " 250.0 ", 500, Decimal("500.00")]:
            res = grader.grade_question(q, val)
            self.assertEqual(res["status"], "correct", f"expected correct for {val!r}")
            self.assertEqual(res["marks_awarded_exact"], Fraction(2))
        for val in [249.99, 250.01, 375, 500.01]:
            res = grader.grade_question(q, val)
            self.assertEqual(res["status"], "incorrect", f"expected incorrect for {val!r}")
            self.assertEqual(res["marks_awarded_exact"], Fraction(0))

    def test_ec2025_q08_mta(self) -> None:
        q = self.qmap["EC-2025-S1-Q08"]
        for ans in [None, "A", "D"]:
            res = grader.grade_question(q, ans)
            self.assertEqual(res["status"], "mta")
            self.assertTrue(res["is_correct"])
            self.assertEqual(res["marks_awarded_exact"], Fraction(2))

    def test_append_attempt_to_mistake_log(self) -> None:
        q = self.qmap["EC-2024-S1-Q56"]
        schema = json.loads(MISTAKE_SCHEMA_PATH.read_text(encoding="utf-8"))
        err_enum = set(
            schema["properties"]["records"]["additionalProperties"]["properties"]["mistake"]["properties"]["error_type"]["enum"]
        )
        with tempfile.TemporaryDirectory() as tmpdir:
            log_path = Path(tmpdir) / "mistake-log.json"
            res1 = grader.grade_question(q, ["A"])
            att1 = grader.append_attempt_to_mistake_log(
                q,
                res1,
                ["A"],
                log_path=log_path,
                mode="topic_drill",
                time_sec=80,
                confidence=3,
                mistake={
                    "error_type": "msq_partial_trap",
                    "sub_flags": ["stopped_early"],
                    "root_cause": "Missed D.",
                    "fix_rule": "Verify all options A-D.",
                    "severity": "medium",
                },
                timestamp="2027-01-01T10:00:00+00:00",
            )
            self.assertEqual(att1["attempt_id"], "att_20270101_01")
            self.assertEqual(att1["user_answer"], {"choices": ["A"]})
            self.assertFalse(att1["is_correct"])

            res2 = grader.grade_question(q, ["A", "D"])
            att2 = grader.append_attempt_to_mistake_log(
                q,
                res2,
                ["A", "D"],
                log_path=log_path,
                mode="review",
                time_sec=45,
                confidence=5,
                timestamp="2027-01-02T10:00:00+00:00",
            )
            self.assertEqual(att2["attempt_id"], "att_20270102_02")

            data = json.loads(log_path.read_text(encoding="utf-8"))
            for req in schema["required"]:
                self.assertIn(req, data)
            rec = data["records"]["EC-2024-S1-Q56"]
            self.assertEqual(len(rec["attempts"]), 2)
            self.assertIn(rec["mistake"]["error_type"], err_enum)
            for sreq in ("state", "repetitions", "interval_days", "ease_factor", "next_review_at"):
                self.assertIn(sreq, rec["srs"])

            with self.assertRaises(ValueError):
                grader.append_attempt_to_mistake_log(
                    q,
                    res1,
                    ["A"],
                    log_path=log_path,
                    mistake={"error_type": "bogus_error"},
                )


if __name__ == "__main__":
    unittest.main()
