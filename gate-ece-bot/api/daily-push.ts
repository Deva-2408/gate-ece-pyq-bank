import { handleSchedule } from "@vercel/schedules";
import { runDailyBroadcast } from "../src/daily.js";

export const POST = handleSchedule(async (metadata) => {
  console.log(
    `[schedule] ${metadata.name} executionId=${metadata.executionId} scheduledAt=${metadata.scheduledAt.toISOString()}`,
  );
  try {
    const summary = await runDailyBroadcast(metadata.executionId);
    console.log("[schedule] summary:", JSON.stringify(summary));
  } catch (err) {
    console.error("[schedule] daily broadcast failed:", err);
    throw err;
  }
});
