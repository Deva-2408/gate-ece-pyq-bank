import { timingSafeEqual } from "node:crypto";
import { waitUntil } from "@vercel/functions";
import { handleTelegramUpdate } from "../src/bot.js";
import type { TelegramUpdate } from "../src/types.js";

function verifySecretToken(headerValue: string | null, expected: string): boolean {
  if (!headerValue) return false;
  const a = Buffer.from(headerValue, "utf8");
  const b = Buffer.from(expected, "utf8");
  if (a.length !== b.length) return false;
  return timingSafeEqual(a, b);
}

async function processUpdateSafely(update: TelegramUpdate): Promise<void> {
  try {
    await handleTelegramUpdate(update);
  } catch (err) {
    console.error("Error handling Telegram update:", update.update_id, err);
  }
}

export async function POST(request: Request): Promise<Response> {
  const expectedSecret = process.env.TELEGRAM_WEBHOOK_SECRET?.trim();
  if (!expectedSecret) {
    console.error("TELEGRAM_WEBHOOK_SECRET is missing — refusing unauthenticated webhook calls.");
    return Response.json({ ok: false, error: "Webhook secret not configured" }, { status: 500 });
  }

  const providedSecret = request.headers.get("x-telegram-bot-api-secret-token");
  if (!verifySecretToken(providedSecret, expectedSecret)) {
    console.error("Rejected webhook request with invalid secret token.");
    return Response.json({ ok: false, error: "Unauthorized" }, { status: 401 });
  }

  let update: TelegramUpdate;
  try {
    update = (await request.json()) as TelegramUpdate;
  } catch (err) {
    console.error("Invalid JSON payload in Telegram webhook:", err);
    return Response.json({ ok: false, error: "Invalid JSON" }, { status: 400 });
  }

  // Acknowledge Telegram immediately so slow PDF builds or Gemini calls never trigger retries.
  waitUntil(processUpdateSafely(update));
  return Response.json({ ok: true });
}
