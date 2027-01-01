import {
  fetchFigureBytesMap,
  fetchFullBank,
  selectDailyQuestions,
} from "./bank.js";
import {
  BOT_USERNAME,
  DAILY_PER_SUBJECT,
  DAILY_TIME_LABEL,
  GITHUB_REPO_URL,
  SUBJECTS,
  formatDisplayDate,
  getIstDateKey,
  type SubjectCode,
} from "./config.js";
import { escapeHtml, telegramChannel } from "./delivery/telegram.js";
import type { DeliveryResult } from "./delivery/types.js";
import { generatePracticePdf } from "./pdf.js";
import {
  claimExecutionId,
  deleteDailyFileId,
  getAllDailySeen,
  getDailyFileId,
  getDailyPaper,
  listSubscribers,
  removeSubscriber,
  saveAllDailySeen,
  saveDailyFileId,
  saveDailyPaper,
} from "./storage.js";
import type { DailyPaperSnapshot, InlineKeyboardMarkup, Question } from "./types.js";

export interface DailyPaperBundle {
  snapshot: DailyPaperSnapshot;
  questions: Question[];
}

export async function getOrCreateDailyPaper(
  dateKey: string = getIstDateKey(),
): Promise<DailyPaperBundle> {
  const bank = await fetchFullBank();
  const byId = new Map(bank.questions.map((q) => [q.id, q]));

  const existing = await getDailyPaper(dateKey);
  if (existing && existing.questionIds.length > 0) {
    const questions = existing.questionIds
      .map((id) => byId.get(id))
      .filter((q): q is Question => Boolean(q));
    if (questions.length > 0) {
      return { snapshot: existing, questions };
    }
  }

  const seenBySubject = await getAllDailySeen();
  const selection = selectDailyQuestions(bank.questions, seenBySubject, DAILY_PER_SUBJECT);

  const snapshot: DailyPaperSnapshot = {
    dateKey,
    createdAt: new Date().toISOString(),
    questionIds: selection.questions.map((q) => q.id),
    reshuffledSubjects: selection.reshuffledSubjects,
  };

  await Promise.all([
    saveDailyPaper(snapshot),
    saveAllDailySeen(selection.nextSeenBySubject),
  ]);

  return { snapshot, questions: selection.questions };
}

export async function buildDailyPdf(bundle: DailyPaperBundle): Promise<Uint8Array> {
  const displayDate = formatDisplayDate(bundle.snapshot.dateKey);
  const figureBytes = await fetchFigureBytesMap(bundle.questions, 6);
  const totalMarks = bundle.questions.reduce((acc, q) => acc + q.marks, 0);

  return generatePracticePdf({
    title: `GATE ECE Daily Practice — ${displayDate}`,
    subtitle: `${bundle.questions.length} Official PYQs (${SUBJECTS.length} subjects x ${DAILY_PER_SUBJECT}) · ${totalMarks} Marks · GATE 2027 Syllabus`,
    questions: bundle.questions,
    figureBytes,
    groupBySubject: true,
    reshuffledSubjects: bundle.snapshot.reshuffledSubjects,
  });
}

export function buildDailyCaptionFromSnapshot(snapshot: DailyPaperSnapshot): string {
  const displayDate = formatDisplayDate(snapshot.dateKey);
  const resetNote =
    snapshot.reshuffledSubjects.length > 0
      ? `\n♻️ Cycle reset for: ${escapeHtml(snapshot.reshuffledSubjects.join(", "))}`
      : "";

  return (
    `<b>GATE ECE Daily Practice · ${escapeHtml(displayDate)}</b>\n` +
    `${snapshot.questionIds.length} verified official PYQs (2 per subject across all 9 ECE subjects).` +
    resetNote +
    `\n\nNo spoilers inside — tap <b>Unlock Answers</b> when done!\n` +
    `Open PYQ Bank: <a href="${GITHUB_REPO_URL}">Deva-2408/gate-ece-pyq-bank</a>`
  );
}

export function buildDailyCaption(bundle: DailyPaperBundle): string {
  return buildDailyCaptionFromSnapshot(bundle.snapshot);
}

function isStaleFileIdError(error?: string): boolean {
  const msg = (error ?? "").toLowerCase();
  return (
    msg.includes("wrong file identifier") ||
    msg.includes("file reference") ||
    msg.includes("failed to get http url content") ||
    msg.includes("file is temporarily unavailable")
  );
}

export function buildDailyReplyMarkup(dateKey: string): InlineKeyboardMarkup {
  return {
    inline_keyboard: [
      [
        { text: "✅ Unlock Official Answers", callback_data: `ans:d:${dateKey}` },
        { text: "🎯 Subject Drill", callback_data: "cmd:subject" },
      ],
      [{ text: "⭐ Star on GitHub", url: GITHUB_REPO_URL }],
    ],
  };
}

export async function sendDailyPaperToChat(
  chatId: string,
  dateKey: string = getIstDateKey(),
  prebuilt?: { snapshot: DailyPaperSnapshot; fileId?: string; pdfBytes?: Uint8Array },
): Promise<DeliveryResult> {
  // Fast path: reuse cached Telegram document.file_id without fetching GitHub or rebuilding the PDF.
  const cachedFileId = prebuilt?.fileId ?? (prebuilt?.pdfBytes ? null : await getDailyFileId(dateKey));
  if (cachedFileId) {
    const snapshot = prebuilt?.snapshot ?? (await getDailyPaper(dateKey));
    if (snapshot) {
      const fastRes = await telegramChannel.sendPdfByFileId({
        recipientId: chatId,
        fileId: cachedFileId,
        caption: buildDailyCaptionFromSnapshot(snapshot),
        parseMode: "HTML",
        replyMarkup: buildDailyReplyMarkup(snapshot.dateKey),
      });
      if (fastRes.ok || fastRes.permanentFailure || !isStaleFileIdError(fastRes.error)) {
        return fastRes;
      }
      console.warn(`Cached file_id rejected for ${dateKey}; rebuilding PDF (${fastRes.error}).`);
      await deleteDailyFileId(dateKey);
    }
  }

  // Fallback / first upload of the day: build PDF once, upload, and cache Telegram's returned file_id.
  const bundle = await getOrCreateDailyPaper(dateKey);
  const pdfBytes = prebuilt?.pdfBytes ?? (await buildDailyPdf(bundle));
  const filename = `GATE-ECE-${bundle.snapshot.dateKey}.pdf`;

  const res = await telegramChannel.sendPdf({
    recipientId: chatId,
    filename,
    pdfBytes,
    caption: buildDailyCaptionFromSnapshot(bundle.snapshot),
    parseMode: "HTML",
    replyMarkup: buildDailyReplyMarkup(bundle.snapshot.dateKey),
  });

  if (res.ok && res.fileId) {
    await saveDailyFileId(bundle.snapshot.dateKey, res.fileId);
  }
  return res;
}

export interface BroadcastSummary {
  skipped: boolean;
  dateKey: string;
  subscriberCount: number;
  sent: number;
  failed: number;
  unsubscribed: number;
  usedCachedFileId: boolean;
  reshuffledSubjects: SubjectCode[];
}

export async function runDailyBroadcast(executionId: string): Promise<BroadcastSummary> {
  const dateKey = getIstDateKey();
  const claimed = await claimExecutionId(executionId);
  if (!claimed) {
    console.log(`Skipping duplicate schedule executionId=${executionId}`);
    return {
      skipped: true,
      dateKey,
      subscriberCount: 0,
      sent: 0,
      failed: 0,
      unsubscribed: 0,
      usedCachedFileId: false,
      reshuffledSubjects: [],
    };
  }

  const subscribers = await listSubscribers();
  if (subscribers.length === 0) {
    console.log(`No subscribers for ${DAILY_TIME_LABEL} broadcast on ${dateKey}`);
    return {
      skipped: false,
      dateKey,
      subscriberCount: 0,
      sent: 0,
      failed: 0,
      unsubscribed: 0,
      usedCachedFileId: false,
      reshuffledSubjects: [],
    };
  }

  const bundle = await getOrCreateDailyPaper(dateKey);
  let activeFileId = await getDailyFileId(dateKey);
  let usedCachedFileId = Boolean(activeFileId);
  let pdfBytes: Uint8Array | undefined;

  let sent = 0;
  let failed = 0;
  let unsubscribed = 0;
  let startIndex = 0;

  // Prime Telegram's file_id with the first reachable subscriber so everyone else reuses file_id.
  if (!activeFileId) {
    pdfBytes = await buildDailyPdf(bundle);
    while (startIndex < subscribers.length && !activeFileId) {
      const chatId = subscribers[startIndex++]!;
      const res = await sendDailyPaperToChat(chatId, dateKey, {
        snapshot: bundle.snapshot,
        pdfBytes,
      });
      if (res.ok) {
        sent += 1;
        if (res.fileId) {
          activeFileId = res.fileId;
        }
      } else {
        failed += 1;
        console.error(
          `@${BOT_USERNAME} delivery failed for chat=${res.recipientId}: ${res.error}`,
        );
        if (res.permanentFailure) {
          await removeSubscriber(res.recipientId);
          unsubscribed += 1;
        }
      }
    }
  }

  // Send to remaining subscribers in small concurrent batches reusing cached file_id when available.
  const batchSize = 8;
  for (let i = startIndex; i < subscribers.length; i += batchSize) {
    const slice = subscribers.slice(i, i + batchSize);
    const results = await Promise.all(
      slice.map((chatId) =>
        sendDailyPaperToChat(chatId, dateKey, {
          snapshot: bundle.snapshot,
          fileId: activeFileId ?? undefined,
          pdfBytes: activeFileId ? undefined : pdfBytes,
        }),
      ),
    );
    for (const res of results) {
      if (res.ok) {
        sent += 1;
        if (!activeFileId && res.fileId) activeFileId = res.fileId;
      } else {
        failed += 1;
        console.error(
          `@${BOT_USERNAME} delivery failed for chat=${res.recipientId}: ${res.error}`,
        );
        if (res.permanentFailure) {
          await removeSubscriber(res.recipientId);
          unsubscribed += 1;
        }
      }
    }
  }

  // Phase 2 hook: WhatsAppChannel broadcast can run independently right here.

  return {
    skipped: false,
    dateKey,
    subscriberCount: subscribers.length,
    sent,
    failed,
    unsubscribed,
    usedCachedFileId,
    reshuffledSubjects: bundle.snapshot.reshuffledSubjects,
  };
}
