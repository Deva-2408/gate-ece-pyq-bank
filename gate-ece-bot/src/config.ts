export const BOT_USERNAME = (process.env.BOT_USERNAME || "ec_qmania_bot").replace(/^@/, "");
export const BOT_LINK = `https://t.me/${BOT_USERNAME}`;
export const GITHUB_REPO_URL =
  process.env.GITHUB_REPO_URL || "https://github.com/Deva-2408/gate-ece-pyq-bank";
export const RAW_GITHUB_BASE = (
  process.env.RAW_GITHUB_BASE ||
  "https://raw.githubusercontent.com/Deva-2408/gate-ece-pyq-bank/main"
).replace(/\/+$/, "");

export const BANK_URL = `${RAW_GITHUB_BASE}/dist/bank.min.json`;
export const SUBJECT_URL = (code: SubjectCode): string =>
  `${RAW_GITHUB_BASE}/dist/by-subject/${code}.json`;

export const DAILY_TIMEZONE = "Asia/Kolkata";
export const DAILY_TIME_LABEL = "6:00 AM IST";
export const DAILY_PER_SUBJECT = 2;
export const SUBJECT_DRILL_COUNT = 5;
export const BATCH_TTL_SECONDS = 60 * 60 * 24 * 14; // 14 days
export const AI_CACHE_TTL_SECONDS = 60 * 60 * 24 * 30; // 30 days
export const EXEC_IDEMPOTENCY_TTL_SECONDS = 60 * 60 * 24 * 2; // 48 hours

export const SUBJECTS = [
  { code: "GA", name: "General Aptitude", short: "GA · Aptitude" },
  { code: "EM", name: "Engineering Mathematics", short: "EM · Engg Maths" },
  { code: "NS", name: "Networks, Signals and Systems", short: "NS · Net & Signals" },
  { code: "ED", name: "Electronic Devices", short: "ED · Devices" },
  { code: "AC", name: "Analog Circuits", short: "AC · Analog" },
  { code: "DC", name: "Digital Circuits", short: "DC · Digital" },
  { code: "CS", name: "Control Systems", short: "CS · Control" },
  { code: "CM", name: "Communications", short: "CM · Comms" },
  { code: "EMAG", name: "Electromagnetics", short: "EMAG · EM Theory" },
] as const;

export type SubjectCode = (typeof SUBJECTS)[number]["code"];

export const SUBJECT_CODES: readonly SubjectCode[] = SUBJECTS.map((s) => s.code);

export const SUBJECT_BY_CODE: Record<SubjectCode, (typeof SUBJECTS)[number]> = Object.fromEntries(
  SUBJECTS.map((s) => [s.code, s]),
) as Record<SubjectCode, (typeof SUBJECTS)[number]>;

export function isSubjectCode(value: string): value is SubjectCode {
  return (SUBJECT_CODES as readonly string[]).includes(value);
}

/**
 * Returns the current calendar date in IST (Asia/Kolkata) as YYYY-MM-DD.
 */
export function getIstDateKey(now: Date = new Date()): string {
  const parts = new Intl.DateTimeFormat("en-CA", {
    timeZone: DAILY_TIMEZONE,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).formatToParts(now);

  const year = parts.find((p) => p.type === "year")?.value ?? "1970";
  const month = parts.find((p) => p.type === "month")?.value ?? "01";
  const day = parts.find((p) => p.type === "day")?.value ?? "01";
  return `${year}-${month}-${day}`;
}

export function formatDisplayDate(dateKey: string): string {
  const [year, month, day] = dateKey.split("-").map(Number);
  if (!year || !month || !day) return dateKey;
  const date = new Date(Date.UTC(year, month - 1, day, 12, 0, 0));
  return new Intl.DateTimeFormat("en-IN", {
    timeZone: DAILY_TIMEZONE,
    day: "2-digit",
    month: "short",
    year: "numeric",
  }).format(date);
}
