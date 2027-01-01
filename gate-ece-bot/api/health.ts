import { BOT_USERNAME, DAILY_TIME_LABEL, GITHUB_REPO_URL } from "../src/config.js";
import { isGeminiConfigured } from "../src/gemini.js";
import { isStorageConfigured } from "../src/storage.js";

export async function GET(): Promise<Response> {
  try {
    return Response.json({
      ok: true,
      bot: `@${BOT_USERNAME}`,
      schedule: DAILY_TIME_LABEL,
      github: GITHUB_REPO_URL,
      configured: {
        telegramToken: Boolean(process.env.TELEGRAM_BOT_TOKEN?.trim()),
        webhookSecret: Boolean(process.env.TELEGRAM_WEBHOOK_SECRET?.trim()),
        upstashRedis: isStorageConfigured(),
        geminiExplain: isGeminiConfigured(),
      },
    });
  } catch (err) {
    console.error("Health endpoint failed:", err);
    return Response.json({ ok: false }, { status: 500 });
  }
}
