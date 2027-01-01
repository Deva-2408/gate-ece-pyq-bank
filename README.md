# GATE ECE PYQ Bank (2021–2026)

Open, structured JSON question bank and GATE 2027 EC syllabus tag taxonomy designed to power study apps, spaced-repetition mistake vaults, and daily practice bots (Telegram / WhatsApp) with zero login walls.

## Use on Telegram (`@ec_qmania_bot`)

Don't want to write code? Practice directly in Telegram with **[`@ec_qmania_bot`](https://t.me/ec_qmania_bot)**:

- **`/subscribe`** — Daily **6:00 AM IST** questions-only PDF (18 verified official PYQs: 2 per subject across all 9 ECE subjects)
- **`/today`** — Grab today's practice PDF anytime
- **`/answers`** — Verified official IIT final answer keys + optional Gemini AI-assisted step-by-step explanations
- **`/subject`** — 5-question unseen mini-PDF for any subject (tracked per user)

Bot source code lives in [`gate-ece-bot/`](./gate-ece-bot/).

## Repository Structure

```text
gate-ece-pyq-bank/
├── .github/workflows/validate-and-build.yml   # Automated CI validation, tests & dist rebuild
├── data/papers/<YEAR>/EC-<YEAR>-S<SET>.json   # Year-wise official PYQ files (2021–2026)
├── taxonomy/gate2027-ec.json                  # Canonical GATE 2027 EC syllabus tags (158 tags)
├── schemas/                                   # JSON Schema definitions (paper & mistake-log)
├── sources/official-manifests.json            # Links & SHA-256 hashes for official IIT PDFs
├── assets/figures/                            # Crisp 200 DPI PNG diagrams & question cards
├── scripts/
│   ├── validate.py                            # Zero-dependency schema & taxonomy validator
│   ├── build_index.py                         # Compiles dist/bank.min.json, stats & subject splits
│   ├── parse_gate_pdf.py                      # Official IIT PDF parser (bordered + borderless)
│   ├── hash_sources.py                        # SHA-256 manifest updater for local PDFs
│   └── grader.py                              # Exact GATE EC scorer & mistake-log helper
├── tests/test_grader.py                       # Stdlib unittest suite (incl. live bank fixtures)
├── examples/fetch_daily_pyq.py                # Standalone Telegram-ready daily PYQ fetcher
├── dist/                                      # Compiled indexes for apps and bots
│   ├── bank.min.json                          # Flattened 390-question bank
│   ├── stats.json                             # Totals, type, year & syllabus status counts
│   └── by-subject/<CODE>.json                 # Per-subject split files (9 subjects)
└── user-state/                                # Git-ignored personal mistake log & served IDs
```

## Live Coverage (390 Questions · 600 Marks)

| Paper ID | Organizing Institute | Questions | Marks | Verified Keys | In Syllabus | Out of Syllabus |
|---|---|---:|---:|---:|---:|---:|
| `EC-2021-S1` | IIT Bombay | 65 | 100 | 65 / 65 | 64 | 1 (`Q12`*) |
| `EC-2022-S1` | IIT Kharagpur | 65 | 100 | 65 / 65 | 65 | 0 |
| `EC-2023-S1` | IIT Kanpur | 65 | 100 | 65 / 65 | 65 | 0 |
| `EC-2024-S1` | IISc, Bengaluru | 65 | 100 | 65 / 65 | 65 | 0 |
| `EC-2025-S1` | IIT Roorkee | 65 | 100 | 65 / 65 | 65 | 0 |
| `EC-2026-S1` | IIT Guwahati | 65 | 100 | 65 / 65 | 65 | 0 |
| **Total** | **6 papers** | **390** | **600** | **390 / 390** | **389** | **1** |

- **By type:** `MCQ`: 233 · `MSQ`: 50 · `NAT`: 107
- **By subject:** `NS`: 78 · `GA`: 60 · `EM`: 56 · `CM`: 37 · `DC`: 36 · `AC`: 35 · `ED`: 32 · `CS`: 28 · `EMAG`: 28
- **`*`** `EC-2021-S1-Q12` (`EM.ode-pde.legacy-nonlinear-first-order`): First-order nonlinear (Bernoulli) ODE removed from the GATE 2027 EC syllabus.

## Raw GitHub URLs (Zero Auth)

- **Full bank (390 Q):** `https://raw.githubusercontent.com/Deva-2408/gate-ece-pyq-bank/main/dist/bank.min.json`
- **Stats summary:** `https://raw.githubusercontent.com/Deva-2408/gate-ece-pyq-bank/main/dist/stats.json`
- **Per-subject splits:** `https://raw.githubusercontent.com/Deva-2408/gate-ece-pyq-bank/main/dist/by-subject/<CODE>.json`
  - Available `<CODE>` values: `GA`, `EM`, `NS`, `ED`, `AC`, `DC`, `CS`, `CM`, `EMAG`

## Quick Commands (`uv run`)

```bash
# 1. Validate all JSON papers, answer keys, NAT ranges, and GATE 2027 tags
uv run scripts/validate.py

# 2. Rebuild dist/bank.min.json, dist/stats.json, and dist/by-subject/*.json
uv run scripts/build_index.py

# 3. Run exact GATE EC grader unit tests (including live dist/bank.min.json edge cases)
uv run python -m unittest discover -s tests -v
```

### Exact Grading & Mistake Log (`scripts/grader.py`)

```python
import json
from pathlib import Path
from scripts.grader import append_attempt_to_mistake_log, grade_question

bank = json.loads(Path("dist/bank.min.json").read_text(encoding="utf-8"))
q = next(item for item in bank["questions"] if item["id"] == "EC-2024-S1-Q56")

result = grade_question(q, ["A", "C", "D"])
print(result["status"], result["marks_awarded_exact"], result["marks_awarded"])
# -> correct 2 2.0

# Append attempt to git-ignored local user-state/mistake-log.json
append_attempt_to_mistake_log(q, result, ["A", "C", "D"], mode="topic_drill", time_sec=75)
```

### Daily PYQ Fetcher (`examples/fetch_daily_pyq.py`)

```bash
# Fetch 1 unserved in-syllabus Networks/Signals question (Telegram-ready text + spoiler)
uv run examples/fetch_daily_pyq.py --subject NS --count 1

# Filter by year/type and emit structured JSON for bot piping
uv run examples/fetch_daily_pyq.py --year 2025 --type MSQ --count 2 --json

# Clear local git-ignored served-ID history (user-state/served-ids.json)
uv run examples/fetch_daily_pyq.py --reset-state --count 0
```
