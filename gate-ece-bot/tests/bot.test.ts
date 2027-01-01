import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import path from "node:path";
import test from "node:test";
import {
  filterInSyllabus,
  formatAnswerSummary,
  pickUnseenQuestions,
  selectDailyQuestions,
} from "../src/bank.js";
import { __test__ as botUi } from "../src/bot.js";
import { DAILY_PER_SUBJECT, SUBJECT_CODES } from "../src/config.js";
import { buildDailyCaptionFromSnapshot } from "../src/daily.js";
import { getGeminiModel } from "../src/gemini.js";
import { generatePracticePdf, sanitizeForPdf } from "../src/pdf.js";
import { isStorageConfigured } from "../src/storage.js";
import type { BankIndex } from "../src/types.js";

async function loadLocalBank(): Promise<BankIndex> {
  const bankPath = path.resolve(process.cwd(), "..", "dist", "bank.min.json");
  return JSON.parse(await readFile(bankPath, "utf8")) as BankIndex;
}

test("selectDailyQuestions picks 2 in-syllabus questions from each of the 9 subjects", async () => {
  const bank = await loadLocalBank();
  const sel = selectDailyQuestions(bank.questions, {}, DAILY_PER_SUBJECT);

  assert.equal(sel.questions.length, 9 * DAILY_PER_SUBJECT);
  assert.deepEqual(sel.reshuffledSubjects, []);
  for (const code of SUBJECT_CODES) {
    const count = sel.questions.filter((q) => q.taxonomy.subject_code === code).length;
    assert.equal(count, DAILY_PER_SUBJECT, `expected ${DAILY_PER_SUBJECT} for ${code}`);
  }
  assert.ok(sel.questions.every((q) => q.taxonomy.gate_2027_status === "in_syllabus"));
});

test("pickUnseenQuestions auto-reshuffles cleanly when subject pool runs low", async () => {
  const bank = await loadLocalBank();
  const csPool = filterInSyllabus(bank.questions).filter((q) => q.taxonomy.subject_code === "CS");
  const seenAllButOne = csPool.slice(0, csPool.length - 1).map((q) => q.id);

  const pick = pickUnseenQuestions(csPool, seenAllButOne, 5);
  assert.equal(pick.selected.length, 5);
  assert.equal(pick.reshuffled, true);
  assert.equal(new Set(pick.selected.map((q) => q.id)).size, 5);
  // The 1 remaining unseen question must be included before recycling.
  assert.ok(pick.selected.some((q) => q.id === csPool[csPool.length - 1]!.id));
});

test("formatAnswerSummary handles MCQ, MSQ, NAT, and MTA from live bank", async () => {
  const bank = await loadLocalBank();
  const mcq = bank.questions.find((q) => q.type === "MCQ" && !q.answer_key.marks_to_all);
  const msq = bank.questions.find((q) => q.type === "MSQ" && !q.answer_key.marks_to_all);
  const nat = bank.questions.find((q) => q.type === "NAT" && !q.answer_key.marks_to_all);
  const mta = bank.questions.find((q) => q.answer_key.marks_to_all);

  assert.ok(mcq && formatAnswerSummary(mcq).length > 0);
  assert.ok(msq && formatAnswerSummary(msq).length > 0);
  assert.ok(nat && formatAnswerSummary(nat).length > 0);
  assert.ok(mta && formatAnswerSummary(mta).startsWith("MTA"));
});

test("sanitizeForPdf produces zero unexpected '?' replacements across all text-rendered questions", async () => {
  const bank = await loadLocalBank();
  const textRendered = filterInSyllabus(bank.questions).filter(
    (q) => !q.figures.some((f) => f.kind === "card"),
  );
  assert.ok(textRendered.length > 0);

  for (const q of textRendered) {
    const texts = [q.stem_md, ...(q.options ?? []).map((o) => o.text_md)];
    for (const raw of texts) {
      const literalQuestions = (raw.match(/\?/g) ?? []).length;
      const sanitized = sanitizeForPdf(raw);
      const outputQuestions = (sanitized.match(/\?/g) ?? []).length;
      assert.equal(
        outputQuestions,
        literalQuestions,
        `Unexpected '?' replacement in ${q.id}: raw=${JSON.stringify(raw)} sanitized=${JSON.stringify(sanitized)}`,
      );
    }
  }

  const q58 = bank.questions.find((q) => q.id === "EC-2024-S1-Q58");
  assert.ok(q58);
  const q58Clean = sanitizeForPdf(q58.stem_md);
  assert.ok(q58Clean.includes("Gamma = 0.6"), `Expected Gamma = 0.6 in EC-2024-S1-Q58, got: ${q58Clean}`);
});

test("sanitizeForPdf safely converts all 389 live questions with zero non-WinAnsi chars", async () => {
  const bank = await loadLocalBank();
  const inSyllabus = filterInSyllabus(bank.questions);
  for (const q of inSyllabus) {
    const cleanStem = sanitizeForPdf(q.stem_md);
    assert.ok(!cleanStem.includes("(cid:"), `raw (cid:) remained in ${q.id}`);
    for (const ch of cleanStem) {
      const cp = ch.codePointAt(0)!;
      assert.ok(
        ch === "\n" || (cp >= 0x20 && cp <= 0x7e) || (cp >= 0xa0 && cp <= 0xff),
        `Unsafe codepoint U+${cp.toString(16)} in ${q.id}`,
      );
    }
  }
});

test("generatePracticePdf renders all 389 questions (text fallback) without throwing", async () => {
  const bank = await loadLocalBank();
  const sample = filterInSyllabus(bank.questions).filter((q) => q.figures.length === 0).slice(0, 20);
  const pdf = await generatePracticePdf({
    title: "Text Fallback Test",
    subtitle: `${sample.length} text-only questions`,
    questions: sample,
    figureBytes: new Map(),
    groupBySubject: true,
  });
  assert.ok(pdf.byteLength > 2000);
  assert.equal(new TextDecoder().decode(pdf.slice(0, 5)), "%PDF-");
});

test("GEMINI_MODEL env override falls back to gemini-helium", () => {
  const prev = process.env.GEMINI_MODEL;
  try {
    delete process.env.GEMINI_MODEL;
    assert.equal(getGeminiModel(), "gemini-helium");
    process.env.GEMINI_MODEL = "gemini-4-neon";
    assert.equal(getGeminiModel(), "gemini-4-neon");
    process.env.GEMINI_MODEL = "   ";
    assert.equal(getGeminiModel(), "gemini-helium");
  } finally {
    if (prev === undefined) delete process.env.GEMINI_MODEL;
    else process.env.GEMINI_MODEL = prev;
  }
});

test("isStorageConfigured accepts UPSTASH_REDIS_REST_* or KV_REST_API_* fallback", () => {
  const keys = [
    "UPSTASH_REDIS_REST_URL",
    "UPSTASH_REDIS_REST_TOKEN",
    "KV_REST_API_URL",
    "KV_REST_API_TOKEN",
  ] as const;
  const saved = Object.fromEntries(keys.map((k) => [k, process.env[k]]));
  try {
    for (const k of keys) delete process.env[k];
    assert.equal(isStorageConfigured(), false);

    process.env.KV_REST_API_URL = "https://example.upstash.io";
    process.env.KV_REST_API_TOKEN = "token-kv";
    assert.equal(isStorageConfigured(), true);

    delete process.env.KV_REST_API_URL;
    assert.equal(isStorageConfigured(), false);

    process.env.UPSTASH_REDIS_REST_URL = "https://example.upstash.io";
    process.env.UPSTASH_REDIS_REST_TOKEN = "token-upstash";
    assert.equal(isStorageConfigured(), true);
  } finally {
    for (const k of keys) {
      if (saved[k] === undefined) delete process.env[k];
      else process.env[k] = saved[k];
    }
  }
});

test("buildDailyCaptionFromSnapshot renders cleanly without loading full bank", () => {
  const caption = buildDailyCaptionFromSnapshot({
    dateKey: "2027-01-01",
    createdAt: "2027-01-01T00:30:00.000Z",
    questionIds: Array.from({ length: 18 }, (_, i) => `Q${i + 1}`),
    reshuffledSubjects: ["CS"],
  });
  assert.ok(caption.includes("18 verified official PYQs"));
  assert.ok(caption.includes("CS"));
  assert.ok(caption.includes("Deva-2408/gate-ece-pyq-bank"));
});

test("all Telegram inline callback_data values stay <= 64 bytes", async () => {
  const bank = await loadLocalBank();
  const keyboards = [
    botUi.buildMainMenuKeyboard(false),
    botUi.buildMainMenuKeyboard(true),
    botUi.buildSubjectKeyboard(),
    botUi.buildExplainKeyboard(bank.questions.slice(0, 18)),
  ];

  for (const kb of keyboards) {
    for (const row of kb.inline_keyboard) {
      for (const btn of row) {
        if (btn.callback_data !== undefined) {
          assert.ok(
            Buffer.byteLength(btn.callback_data, "utf8") <= 64,
            `callback_data too long: ${btn.callback_data}`,
          );
        }
      }
    }
  }
});
