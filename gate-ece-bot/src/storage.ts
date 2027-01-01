import { Redis } from "@upstash/redis";
import {
  AI_CACHE_TTL_SECONDS,
  BATCH_TTL_SECONDS,
  EXEC_IDEMPOTENCY_TTL_SECONDS,
  SUBJECT_CODES,
  type SubjectCode,
} from "./config.js";
import type { BatchSnapshot, DailyPaperSnapshot } from "./types.js";

const KEYS = {
  subscribers: "ec_qmania:subscribers",
  dailyPaper: (dateKey: string) => `ec_qmania:daily:${dateKey}`,
  dailyFileId: (dateKey: string) => `ec_qmania:daily_file_id:v2:${dateKey}`,
  dailySeen: (code: SubjectCode) => `ec_qmania:daily_seen:${code}`,
  userSeen: (chatId: string, code: SubjectCode) => `ec_qmania:user_seen:${chatId}:${code}`,
  batch: (id: string) => `ec_qmania:batch:${id}`,
  execLock: (execId: string) => `ec_qmania:exec:${execId}`,
  aiCache: (qid: string) => `ec_qmania:ai:${qid}`,
};

let redisClient: Redis | null = null;

function getRedisCredentials(): { url: string; token: string } | null {
  const url = (
    process.env.UPSTASH_REDIS_REST_URL?.trim() ||
    process.env.KV_REST_API_URL?.trim() ||
    ""
  );
  const token = (
    process.env.UPSTASH_REDIS_REST_TOKEN?.trim() ||
    process.env.KV_REST_API_TOKEN?.trim() ||
    ""
  );
  if (!url || !token) return null;
  return { url, token };
}

/**
 * Lazy Upstash Redis initialization so build-time module imports never crash
 * before Redis env vars are configured. Supports both UPSTASH_REDIS_REST_*
 * and Vercel Upstash Marketplace's KV_REST_API_* env names.
 */
function getRedis(): Redis {
  if (!redisClient) {
    const creds = getRedisCredentials();
    if (!creds) {
      throw new Error(
        "Upstash Redis env vars are missing (UPSTASH_REDIS_REST_URL/TOKEN or KV_REST_API_URL/TOKEN).",
      );
    }
    redisClient = new Redis({ url: creds.url, token: creds.token });
  }
  return redisClient;
}

export function isStorageConfigured(): boolean {
  return getRedisCredentials() !== null;
}

export async function addSubscriber(chatId: string): Promise<boolean> {
  const added = await getRedis().sadd(KEYS.subscribers, chatId);
  return Number(added) > 0;
}

export async function removeSubscriber(chatId: string): Promise<boolean> {
  const removed = await getRedis().srem(KEYS.subscribers, chatId);
  return Number(removed) > 0;
}

export async function isSubscriber(chatId: string): Promise<boolean> {
  const member = await getRedis().sismember(KEYS.subscribers, chatId);
  return Number(member) === 1;
}

export async function listSubscribers(): Promise<string[]> {
  const members = await getRedis().smembers<string[]>(KEYS.subscribers);
  return (members ?? []).map(String);
}

export async function getDailyPaper(dateKey: string): Promise<DailyPaperSnapshot | null> {
  return getRedis().get<DailyPaperSnapshot>(KEYS.dailyPaper(dateKey));
}

export async function saveDailyPaper(snapshot: DailyPaperSnapshot): Promise<void> {
  await getRedis().set(KEYS.dailyPaper(snapshot.dateKey), snapshot, {
    ex: BATCH_TTL_SECONDS,
  });
}

export async function getDailyFileId(dateKey: string): Promise<string | null> {
  const fileId = await getRedis().get<string>(KEYS.dailyFileId(dateKey));
  return typeof fileId === "string" && fileId.length > 0 ? fileId : null;
}

export async function saveDailyFileId(dateKey: string, fileId: string): Promise<void> {
  await getRedis().set(KEYS.dailyFileId(dateKey), fileId, {
    ex: BATCH_TTL_SECONDS,
  });
}

export async function deleteDailyFileId(dateKey: string): Promise<void> {
  await getRedis().del(KEYS.dailyFileId(dateKey));
}

export async function getAllDailySeen(): Promise<Record<SubjectCode, string[]>> {
  const redis = getRedis();
  const keys = SUBJECT_CODES.map((code) => KEYS.dailySeen(code));
  const values = await redis.mget<(string[] | null)[]>(...keys);
  const out = {} as Record<SubjectCode, string[]>;
  SUBJECT_CODES.forEach((code, i) => {
    const raw = values[i];
    out[code] = Array.isArray(raw) ? raw.map(String) : [];
  });
  return out;
}

export async function saveAllDailySeen(
  seenBySubject: Record<SubjectCode, string[]>,
): Promise<void> {
  const redis = getRedis();
  const pipeline = redis.pipeline();
  for (const code of SUBJECT_CODES) {
    pipeline.set(KEYS.dailySeen(code), seenBySubject[code] ?? []);
  }
  await pipeline.exec();
}

export async function getUserSubjectSeen(
  chatId: string,
  subjectCode: SubjectCode,
): Promise<string[]> {
  const data = await getRedis().get<string[]>(KEYS.userSeen(chatId, subjectCode));
  return Array.isArray(data) ? data.map(String) : [];
}

export async function saveUserSubjectSeen(
  chatId: string,
  subjectCode: SubjectCode,
  seenIds: string[],
): Promise<void> {
  await getRedis().set(KEYS.userSeen(chatId, subjectCode), seenIds);
}

export async function saveBatch(batch: BatchSnapshot): Promise<void> {
  await getRedis().set(KEYS.batch(batch.id), batch, { ex: BATCH_TTL_SECONDS });
}

export async function getBatch(id: string): Promise<BatchSnapshot | null> {
  return getRedis().get<BatchSnapshot>(KEYS.batch(id));
}

/**
 * Marks a scheduled execution ID as claimed so duplicate deliveries skip cleanly.
 */
export async function claimExecutionId(executionId: string): Promise<boolean> {
  const result = await getRedis().set(KEYS.execLock(executionId), "1", {
    nx: true,
    ex: EXEC_IDEMPOTENCY_TTL_SECONDS,
  });
  return result === "OK";
}

export async function getCachedExplanation(questionId: string): Promise<string | null> {
  const text = await getRedis().get<string>(KEYS.aiCache(questionId));
  return typeof text === "string" && text.length > 0 ? text : null;
}

export async function saveCachedExplanation(questionId: string, text: string): Promise<void> {
  await getRedis().set(KEYS.aiCache(questionId), text, { ex: AI_CACHE_TTL_SECONDS });
}
