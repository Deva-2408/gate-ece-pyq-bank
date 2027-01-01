# GATE ECE Daily PYQ Bot (`@ec_qmania_bot`)

TypeScript serverless Telegram bot deployed on **Vercel** that delivers crisp, official GATE ECE previous-year question PDFs straight from [`Deva-2408/gate-ece-pyq-bank`](https://github.com/Deva-2408/gate-ece-pyq-bank) (zero login walls, zero hallucinated questions).

- **Try it on Telegram:** [https://t.me/ec_qmania_bot](https://t.me/ec_qmania_bot)
- **Source PYQ Bank:** [https://github.com/Deva-2408/gate-ece-pyq-bank](https://github.com/Deva-2408/gate-ece-pyq-bank)

## Features

- **`/start`** — Welcome menu with inline buttons & link to star the repo
- **`/subscribe` / `/unsubscribe`** — Opt-in daily **6:00 AM IST** PDF (18 Qs: 2 per subject across all 9 ECE subjects)
- **`/today`** — Download today's shared 18-question practice PDF anytime
- **`/answers`** — Verified official IIT final answer keys + optional **Gemini** step-by-step explanations (clearly labeled *AI-assisted, not official*)
- **`/subject`** — Inline menu of all 9 ECE subjects → 5-question unseen mini-PDF (tracked **per user**, auto-reshuffles when exhausted)
- **Modular Delivery Layer** — `src/delivery/telegram.ts` implements `DeliveryChannel`, with `src/delivery/whatsapp.ts` stubbed for Phase 2 Meta WhatsApp Business Cloud API delivery.

## Architecture

- **Runtime:** Node.js (`>=22`) Vercel Functions (`api/telegram.ts`, `api/health.ts`)
- **Scheduler:** Private Vercel Schedule (`api/daily-push.ts` via `@vercel/schedules`, `0 6 * * *` in `Asia/Kolkata`)
- **Persistence:** Upstash Redis (`@upstash/redis` via Vercel Marketplace) — subscribers, daily paper snapshot, shared daily seen pool, per-user `/subject` seen pools, `executionId` idempotency, and cached AI explanations
- **PDF Engine:** `pdf-lib` embedding the repo's 200 DPI PNG question cards & diagrams directly from Raw GitHub URLs (~2.7 MB per 18-Q PDF) + crash-proof WinAnsi sanitizer for text-only questions

## Setup & Deployment

1. **Install dependencies:**
   ```bash
   cd gate-ece-bot
   npm install
   ```
2. **Environment variables** (copy `.env.example` → `.env.local`, and add as **Secrets** in Vercel Project Settings):
   - `TELEGRAM_BOT_TOKEN` — Token from `@BotFather`
   - `TELEGRAM_WEBHOOK_SECRET` — Random secret string (`>= 16` chars)
   - `UPSTASH_REDIS_REST_URL` & `UPSTASH_REDIS_REST_TOKEN` — Provisioned via Vercel Marketplace → **Upstash Redis**
   - `GEMINI_API_KEY` *(optional)* — Enables the `✨ Explain` buttons with `gemini-helium`
3. **Deploy to Vercel:**
   - Import `Deva-2408/gate-ece-pyq-bank` with **Root Directory** set to `gate-ece-bot`.
4. **Register the Telegram webhook:**
   ```bash
   $env:WEBHOOK_URL="https://<your-project>.vercel.app/api/telegram"
   npx tsx --env-file=.env.local scripts/set-webhook.ts
   ```
5. **Verify:**
   ```bash
   npm run typecheck
   npm test
   npm run smoke:pdf
   ```
