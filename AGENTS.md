# AGENTS.md — GATE ECE PYQ Bank Guardrails

## Hard Rules (Never Violate)
1. **Zero Hallucinated Questions:** Never generate, rewrite, or guess GATE questions, options, or answer keys from model memory. Only ingest from official IIT PDFs placed in `raw-pdfs/`.
2. **Copyright & Privacy Boundary:** Never stage or commit anything inside `raw-pdfs/`, `*.pdf`, `user-state/mistake-log.json`, or `.env` files. Keep `.gitignore` strictly enforced.
3. **Immutable Official vs Mutable Personal:** Never store personal attempts, notes, or SRS dates inside `data/papers/`. Personal state belongs strictly in `user-state/`.
4. **Schema & Taxonomy Integrity:** Every change to `data/papers/` or `taxonomy/` MUST pass both:
   - `python scripts/validate.py`
   - `python scripts/build_index.py`
   before creating any Git commit.
5. **No Silent Tag Invention:** Use only tags defined in `taxonomy/gate2027-ec.json`. If a legitimate subtopic is missing, add it to `taxonomy/gate2027-ec.json` first in a dedicated commit.
6. **Verify Before Marking Verified:** Keep `"official_key_verified": false` on any parsed question until its answer key is programmatically matched against the official IIT final key PDF.

## Git Workflow
- Branch `main` must always stay build-clean.
- Commit format: `feat(m1): ...`, `feat(parser): ...`, `data(ec-2025): ...`, `ci: ...`.
- Never force-push `main`.
