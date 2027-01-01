import { telegramChannel } from "../src/delivery/telegram.js";

/**
 * Registers the Telegram webhook URL + secret_token for @ec_qmania_bot.
 * Usage:
 *   $env:WEBHOOK_URL="https://<your-vercel-domain>/api/telegram"
 *   npx tsx --env-file=.env.local scripts/set-webhook.ts
 */
async function main(): Promise<void> {
  const webhookUrl = process.env.WEBHOOK_URL?.trim();
  const secretToken = process.env.TELEGRAM_WEBHOOK_SECRET?.trim();

  if (!webhookUrl || !webhookUrl.startsWith("https://")) {
    throw new Error("Set WEBHOOK_URL to your HTTPS endpoint (e.g. https://your-app.vercel.app/api/telegram).");
  }
  if (!secretToken || secretToken.length < 16) {
    throw new Error("Set TELEGRAM_WEBHOOK_SECRET to a random string of at least 16 characters.");
  }

  const me = await telegramChannel.getMe();
  if (!me.ok) {
    throw new Error(`getMe failed: ${me.description ?? me.error_code}`);
  }
  console.log(`Authenticated bot: @${me.result?.username} (${me.result?.first_name})`);

  const res = await telegramChannel.setWebhook(webhookUrl, secretToken);
  if (!res.ok) {
    throw new Error(`setWebhook failed: ${res.description ?? res.error_code}`);
  }
  console.log(`Webhook registered successfully -> ${webhookUrl}`);
}

main().catch((err) => {
  console.error(err instanceof Error ? err.message : err);
  process.exit(1);
});
