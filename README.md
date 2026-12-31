# GATE ECE PYQ Bank (2007–2026)

Open, structured JSON question bank and GATE 2027 EC syllabus tag taxonomy designed to power study apps, spaced-repetition mistake vaults, and daily practice bots (Telegram / WhatsApp) with zero login walls.

## Repository Structure

```text
gate-ece-pyq-bank/
├── .github/workflows/validate-and-build.yml   # Automated CI validation
├── data/papers/<YEAR>/EC-<YEAR>-S<SET>.json   # Year-wise PYQ files
├── taxonomy/gate2027-ec.json                  # Canonical GATE 2027 EC tags
├── schemas/                                   # JSON Schema definitions
├── sources/official-manifests.json            # Links & hashes for official IIT PDFs
├── assets/figures/                            # Crisp SVG/PNG circuit schematics
├── scripts/validate.py                        # Zero-dependency validator
├── scripts/build_index.py                     # Compiles dist/bank.min.json
├── dist/                                      # Flattened JSON index for apps/bots
└── user-state/                                # Git-ignored personal mistake log
```

## Quick Commands (Local)

```bash
# 1. Validate all JSON papers, answer keys, NAT ranges, and GATE 2027 tags
python scripts/validate.py

# 2. Rebuild the single-file index for bots and web apps
python scripts/build_index.py
```

## Consuming the Bank from a Bot or Web App

Once pushed to a public GitHub repo, fetch the compiled bank directly via GitHub Raw URL (no API key or login needed):

```text
https://raw.githubusercontent.com/Deva-2408/gate-ece-pyq-bank/main/dist/bank.min.json
```

## Starter Note

`data/papers/2025/EC-2025-S1.json` ships with **3 clearly marked `[TEMPLATE SAMPLE]` questions** (1 MCQ, 1 MSQ, 1 NAT) so validation, index building, and bot integration work immediately. Replace them with verified questions from the official IIT Madras GATE 2027 download archive.
