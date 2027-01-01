import {
  BANK_URL,
  RAW_GITHUB_BASE,
  SUBJECT_CODES,
  SUBJECT_URL,
  type SubjectCode,
} from "./config.js";
import type { BankIndex, Question, SubjectIndex } from "./types.js";

let bankCache: { data: BankIndex; fetchedAt: number } | null = null;
const BANK_CACHE_TTL_MS = 1000 * 60 * 15; // 15 minutes per warm instance

async function fetchJsonWithTimeout<T>(url: string, timeoutMs = 20_000): Promise<T> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    const res = await fetch(url, {
      headers: { "User-Agent": "ec-qmania-bot/1.0 (+https://t.me/ec_qmania_bot)" },
      signal: controller.signal,
    });
    if (!res.ok) {
      throw new Error(`Failed to fetch ${url}: HTTP ${res.status}`);
    }
    return (await res.json()) as T;
  } finally {
    clearTimeout(timer);
  }
}

export async function fetchFullBank(forceRefresh = false): Promise<BankIndex> {
  const now = Date.now();
  if (!forceRefresh && bankCache && now - bankCache.fetchedAt < BANK_CACHE_TTL_MS) {
    return bankCache.data;
  }
  const data = await fetchJsonWithTimeout<BankIndex>(BANK_URL);
  bankCache = { data, fetchedAt: now };
  return data;
}

export async function fetchSubjectBank(subjectCode: SubjectCode): Promise<SubjectIndex> {
  return fetchJsonWithTimeout<SubjectIndex>(SUBJECT_URL(subjectCode));
}

export function filterInSyllabus(questions: readonly Question[]): Question[] {
  return questions.filter((q) => q.taxonomy.gate_2027_status === "in_syllabus");
}

export function getFigureUrl(path: string): string {
  return `${RAW_GITHUB_BASE}/${path.replace(/^\/+/, "")}`;
}

export function shuffleCopy<T>(items: readonly T[]): T[] {
  const copy = [...items];
  for (let i = copy.length - 1; i > 0; i--) {
    const j = Math.floor(Math.random() * (i + 1));
    const tmp = copy[i]!;
    copy[i] = copy[j]!;
    copy[j] = tmp;
  }
  return copy;
}

export interface SelectionResult {
  selected: Question[];
  updatedSeenIds: string[];
  reshuffled: boolean;
}

/**
 * Picks up to `count` unseen questions from `pool`, automatically resetting
 * and reshuffling that subject's pool once fewer than `count` unseen items remain.
 */
export function pickUnseenQuestions(
  pool: readonly Question[],
  seenIds: readonly string[],
  count: number,
): SelectionResult {
  if (pool.length === 0 || count <= 0) {
    return { selected: [], updatedSeenIds: [...seenIds], reshuffled: false };
  }

  const seenSet = new Set(seenIds);
  const unseen = pool.filter((q) => !seenSet.has(q.id));

  if (unseen.length >= count) {
    const picked = shuffleCopy(unseen).slice(0, count);
    const updatedSeen = [...new Set([...seenIds, ...picked.map((q) => q.id)])];
    return { selected: picked, updatedSeenIds: updatedSeen, reshuffled: false };
  }

  // Not enough unseen questions left: serve whatever remains first, then reshuffle the rest.
  const picked: Question[] = shuffleCopy(unseen);
  const pickedIds = new Set(picked.map((q) => q.id));
  const refillPool = shuffleCopy(pool.filter((q) => !pickedIds.has(q.id)));
  const needed = Math.min(count - picked.length, refillPool.length);
  const refillPicked = refillPool.slice(0, needed);
  picked.push(...refillPicked);

  // Reset cycle history to only the freshly recycled picks (keep remainder clean).
  const newSeenIds = refillPicked.map((q) => q.id);
  return { selected: picked, updatedSeenIds: newSeenIds, reshuffled: true };
}

export interface DailySelection {
  questions: Question[];
  nextSeenBySubject: Record<SubjectCode, string[]>;
  reshuffledSubjects: SubjectCode[];
}

export function selectDailyQuestions(
  allQuestions: readonly Question[],
  seenBySubject: Partial<Record<SubjectCode, string[]>>,
  perSubject: number,
): DailySelection {
  const inSyllabus = filterInSyllabus(allQuestions);
  const selected: Question[] = [];
  const nextSeenBySubject = {} as Record<SubjectCode, string[]>;
  const reshuffledSubjects: SubjectCode[] = [];

  for (const code of SUBJECT_CODES) {
    const pool = inSyllabus.filter((q) => q.taxonomy.subject_code === code);
    const seen = seenBySubject[code] ?? [];
    const result = pickUnseenQuestions(pool, seen, perSubject);
    selected.push(...result.selected);
    nextSeenBySubject[code] = result.updatedSeenIds;
    if (result.reshuffled) {
      reshuffledSubjects.push(code);
    }
  }

  return { questions: selected, nextSeenBySubject, reshuffledSubjects };
}

/**
 * Matches examples/fetch_daily_pyq.py format_answer_summary exactly.
 */
export function formatAnswerSummary(question: Question): string {
  const ak = question.answer_key;
  if (ak.marks_to_all) {
    const markWord = question.marks === 1 ? "mark" : "marks";
    return `MTA (Marks to All — full ${question.marks} ${markWord})`;
  }
  if (question.type === "MCQ" || question.type === "MSQ") {
    if (Array.isArray(ak.alt_choices) && ak.alt_choices.length > 0) {
      return ak.alt_choices.map((grp) => grp.join(",")).join(" OR ");
    }
    return (ak.choices ?? []).join(",") || "N/A";
  }
  const ranges = ak.nat_ranges ?? [];
  const parts = ranges.map((r) => (r.min === r.max ? String(r.min) : `${r.min} to ${r.max}`));
  const summary = parts.join(" OR ") || "N/A";
  return ak.unit ? `${summary} ${ak.unit}` : summary;
}

export function formatNegativeLabel(question: Question): string {
  return question.negative_fraction === "0" ? "0" : `-${question.negative_fraction}`;
}

export async function fetchFigureBytesMap(
  questions: readonly Question[],
  concurrency = 6,
): Promise<Map<string, Uint8Array>> {
  const paths = new Set<string>();
  for (const q of questions) {
    const card = q.figures.find((f) => f.kind === "card");
    if (card) {
      paths.add(card.path);
    } else {
      for (const f of q.figures) {
        paths.add(f.path);
      }
    }
  }

  const list = [...paths];
  const result = new Map<string, Uint8Array>();
  let idx = 0;

  async function worker(): Promise<void> {
    while (idx < list.length) {
      const current = list[idx++];
      if (!current) continue;
      const url = getFigureUrl(current);
      try {
        const controller = new AbortController();
        const timer = setTimeout(() => controller.abort(), 15_000);
        try {
          const res = await fetch(url, {
            headers: { "User-Agent": "ec-qmania-bot/1.0" },
            signal: controller.signal,
          });
          if (res.ok) {
            const buf = new Uint8Array(await res.arrayBuffer());
            result.set(current, buf);
          } else {
            console.error(`Figure fetch failed (${res.status}): ${url}`);
          }
        } finally {
          clearTimeout(timer);
        }
      } catch (err) {
        console.error(`Figure fetch error for ${url}:`, err);
      }
    }
  }

  const workers = Array.from({ length: Math.min(concurrency, list.length) }, () => worker());
  await Promise.all(workers);
  return result;
}
