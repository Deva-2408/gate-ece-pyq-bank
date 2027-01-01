import { randomBytes } from "node:crypto";
import {
  fetchFigureBytesMap,
  fetchFullBank,
  fetchSubjectBank,
  filterInSyllabus,
  formatAnswerSummary,
  formatNegativeLabel,
  pickUnseenQuestions,
} from "./bank.js";
import {
  BOT_USERNAME,
  DAILY_PER_SUBJECT,
  DAILY_TIME_LABEL,
  GITHUB_REPO_URL,
  SUBJECTS,
  SUBJECT_BY_CODE,
  SUBJECT_DRILL_COUNT,
  formatDisplayDate,
  getIstDateKey,
  isSubjectCode,
  type SubjectCode,
} from "./config.js";
import { getOrCreateDailyPaper, sendDailyPaperToChat } from "./daily.js";
import { escapeHtml, telegramChannel } from "./delivery/telegram.js";
import { explainQuestionWithGemini, isGeminiConfigured } from "./gemini.js";
import { generatePracticePdf } from "./pdf.js";
import {
  addSubscriber,
  getBatch,
  getUserSubjectSeen,
  isSubscriber,
  removeSubscriber,
  saveBatch,
  saveUserSubjectSeen,
} from "./storage.js";
import type {
  InlineKeyboardButton,
  InlineKeyboardMarkup,
  Question,
  TelegramCallbackQuery,
  TelegramMessage,
  TelegramUpdate,
} from "./types.js";

function githubButton(): InlineKeyboardButton {
  return { text: "⭐ Star on GitHub", url: GITHUB_REPO_URL };
}

function buildMainMenuKeyboard(subscribed: boolean): InlineKeyboardMarkup {
  return {
    inline_keyboard: [
      [
        subscribed
          ? { text: "🔕 Unsubscribe Daily PDF", callback_data: "cmd:unsubscribe" }
          : { text: `📩 Subscribe (${DAILY_TIME_LABEL})`, callback_data: "cmd:subscribe" },
        { text: "📄 Today's PDF", callback_data: "cmd:today" },
      ],
      [
        { text: "🎯 Subject Drill (5 Qs)", callback_data: "cmd:subject" },
        { text: "✅ Today's Answers", callback_data: "cmd:answers" },
      ],
      [githubButton()],
    ],
  };
}

function buildSubjectKeyboard(): InlineKeyboardMarkup {
  const rows: InlineKeyboardButton[][] = [];
  for (let i = 0; i < SUBJECTS.length; i += 3) {
    const chunk = SUBJECTS.slice(i, i + 3);
    rows.push(
      chunk.map((s) => ({
        text: s.short,
        callback_data: `sub:${s.code}`,
      })),
    );
  }
  rows.push([githubButton()]);
  return { inline_keyboard: rows };
}

function buildExplainKeyboard(questions: readonly Question[]): InlineKeyboardMarkup {
  const rows: InlineKeyboardButton[][] = [];
  const rowSize = 3;
  for (let i = 0; i < questions.length; i += rowSize) {
    const slice = questions.slice(i, i + rowSize);
    rows.push(
      slice.map((q, j) => ({
        text: `✨ Explain Q${String(i + j + 1).padStart(2, "0")}`,
        callback_data: `exp:${q.id}`,
      })),
    );
  }
  rows.push([
    { text: "🎯 Subject Drill", callback_data: "cmd:subject" },
    githubButton(),
  ]);
  return { inline_keyboard: rows };
}

function formatAnswerKeyHtml(title: string, questions: readonly Question[]): string {
  const lines: string[] = [
    `<b>${escapeHtml(title)}</b>`,
    `<i>Verified official IIT final answer keys (GATE 2027 EC syllabus)</i>`,
    "",
  ];

  questions.forEach((q, idx) => {
    const ans = formatAnswerSummary(q);
    const neg = formatNegativeLabel(q);
    const markWord = q.marks === 1 ? "1m" : `${q.marks}m`;
    lines.push(
      `<b>Q${String(idx + 1).padStart(2, "0")}</b> · <code>${escapeHtml(q.id)}</code> [${q.taxonomy.subject_code}] (${q.type}, ${markWord}, Neg ${neg})\n` +
        `   ➜ <b>${escapeHtml(ans)}</b>  <i>(${escapeHtml(q.taxonomy.primary_tag)})</i>`,
    );
  });

  lines.push("");
  if (isGeminiConfigured()) {
    lines.push("Tap any <b>✨ Explain</b> button below for an AI-assisted step-by-step solution (not official).");
  } else {
    lines.push("Tap <b>✨ Explain</b> buttons once <code>GEMINI_API_KEY</code> is enabled for AI-assisted derivations.");
  }
  lines.push(`Found this helpful? <a href="${GITHUB_REPO_URL}">Star gate-ece-pyq-bank on GitHub ⭐</a>`);
  return lines.join("\n");
}

function buildShortBatchId(): string {
  return randomBytes(4).toString("hex"); // 8 chars -> callback_data "ans:b:<8>" = 14 bytes
}

export async function handleStart(chatId: string, firstName?: string): Promise<void> {
  const subscribed = await isSubscriber(chatId);
  const greeting = firstName ? `Hi ${escapeHtml(firstName)}! ` : "";
  const statusLine = subscribed
    ? `✅ You are <b>subscribed</b> to the daily ${DAILY_TIME_LABEL} PDF.`
    : `ℹ️ Daily ${DAILY_TIME_LABEL} PDFs are <b>opt-in</b> — tap <b>Subscribe</b> below to turn them on.`;

  const text =
    `${greeting}Welcome to <b>GATE ECE Daily PYQ (@${escapeHtml(BOT_USERNAME)})</b>! ⚡\n\n` +
    `Practice <b>389 verified official GATE ECE PYQs (2021–2026)</b> mapped to the GATE 2027 EC syllabus — crisp scanned question cards &amp; diagrams right in a mobile-friendly PDF.\n\n` +
    `${statusLine}\n\n` +
    `<b>Commands</b>\n` +
    `/subscribe — Daily ${DAILY_TIME_LABEL} PDF (${DAILY_PER_SUBJECT} Qs × 9 subjects = 18 Qs)\n` +
    `/unsubscribe — Stop daily PDF messages\n` +
    `/today — Grab today's practice PDF anytime\n` +
    `/answers — Official answer keys + optional AI explain\n` +
    `/subject — 5-Q unseen mini-PDF for any ECE subject\n` +
    `/help — Full guide &amp; source repo link\n\n` +
    `Open-source question bank: <a href="${GITHUB_REPO_URL}">Deva-2408/gate-ece-pyq-bank</a> (drop a ⭐ if it helps your prep!)`;

  await telegramChannel.sendButtons(chatId, text, buildMainMenuKeyboard(subscribed));
}

export async function handleHelp(chatId: string): Promise<void> {
  const text =
    `<b>@${escapeHtml(BOT_USERNAME)} — Help &amp; Info</b>\n\n` +
    `• <b>/subscribe</b> — Opt in to receive a daily questions-only PDF at <b>${DAILY_TIME_LABEL}</b> (18 verified PYQs: 2 per subject across all 9 ECE subjects).\n` +
    `• <b>/unsubscribe</b> — Stop receiving daily PDFs anytime.\n` +
    `• <b>/today</b> — Download today's shared 18-question paper immediately.\n` +
    `• <b>/answers</b> — Reveal verified official IIT final answer keys for today's paper + tap <b>✨ Explain</b> for AI-assisted step-by-step solutions.\n` +
    `• <b>/subject</b> — Pick any of the 9 ECE subjects (<code>GA</code>, <code>EM</code>, <code>NS</code>, <code>ED</code>, <code>AC</code>, <code>DC</code>, <code>CS</code>, <code>CM</code>, <code>EMAG</code>) to get a 5-question unseen mini-PDF tracked privately for your account.\n\n` +
    `<b>Question Source &amp; Integrity</b>\n` +
    `All questions and answer keys come straight from <a href="${GITHUB_REPO_URL}">Deva-2408/gate-ece-pyq-bank</a> (zero hallucinated questions). ` +
    `AI explanations are clearly labeled as AI-assisted and should be verified against the official key.\n\n` +
    `Enjoying the bot? Consider giving the repo a ⭐ on GitHub!`;

  await telegramChannel.sendButtons(chatId, text, {
    inline_keyboard: [
      [
        { text: "📄 Today's PDF", callback_data: "cmd:today" },
        { text: "🎯 Subject Drill", callback_data: "cmd:subject" },
      ],
      [githubButton()],
    ],
  });
}

async function handleSubscribe(chatId: string): Promise<void> {
  const newlyAdded = await addSubscriber(chatId);
  const msg = newlyAdded
    ? `✅ <b>Subscribed!</b> You'll receive your daily 18-question GATE ECE PDF every morning at <b>${DAILY_TIME_LABEL}</b>.\n\nWant to start right now? Tap <b>Today's PDF</b> below!`
    : `✅ You're already subscribed to the daily <b>${DAILY_TIME_LABEL}</b> GATE ECE PDF.`;

  await telegramChannel.sendButtons(chatId, msg, buildMainMenuKeyboard(true));
}

async function handleUnsubscribe(chatId: string): Promise<void> {
  const removed = await removeSubscriber(chatId);
  const msg = removed
    ? `🔕 <b>Unsubscribed.</b> Daily PDFs are paused. You can still use /today, /answers, and /subject anytime — or /subscribe again whenever you're ready.`
    : `ℹ️ You aren't currently subscribed to daily PDFs. Tap <b>Subscribe</b> anytime to turn them on.`;

  await telegramChannel.sendButtons(chatId, msg, buildMainMenuKeyboard(false));
}

async function handleToday(chatId: string): Promise<void> {
  await telegramChannel.sendChatAction(chatId, "upload_document");
  const dateKey = getIstDateKey();
  const res = await sendDailyPaperToChat(chatId, dateKey);
  if (!res.ok) {
    console.error("Failed to send /today PDF:", res.error);
    await telegramChannel.sendText({
      recipientId: chatId,
      text: "Sorry, I couldn't generate today's PDF right now. Please try again in a moment.",
    });
  }
}

async function handleDailyAnswers(chatId: string, dateKey: string = getIstDateKey()): Promise<void> {
  const bundle = await getOrCreateDailyPaper(dateKey);
  const title = `Answer Key — Daily Practice (${formatDisplayDate(dateKey)})`;
  const html = formatAnswerKeyHtml(title, bundle.questions);
  await telegramChannel.sendButtons(chatId, html, buildExplainKeyboard(bundle.questions));
}

async function handleSubjectMenu(chatId: string): Promise<void> {
  const text =
    `<b>Choose a GATE ECE Subject</b>\n` +
    `I'll build a fresh <b>${SUBJECT_DRILL_COUNT}-question mini-PDF</b> from your unseen in-syllabus PYQs (auto-reshuffles when a subject finishes).\n\n` +
    `<i>Note: Networks + Signals &amp; Systems are combined under <code>NS</code> in GATE 2027 EC bank.</i>`;
  await telegramChannel.sendButtons(chatId, text, buildSubjectKeyboard());
}

async function handleSubjectDrill(chatId: string, subjectCode: SubjectCode): Promise<void> {
  await telegramChannel.sendChatAction(chatId, "upload_document");
  const subjectInfo = SUBJECT_BY_CODE[subjectCode];
  const [subjectBank, seenIds] = await Promise.all([
    fetchSubjectBank(subjectCode),
    getUserSubjectSeen(chatId, subjectCode),
  ]);

  const pool = filterInSyllabus(subjectBank.questions);
  const pick = pickUnseenQuestions(pool, seenIds, SUBJECT_DRILL_COUNT);
  if (pick.selected.length === 0) {
    await telegramChannel.sendText({
      recipientId: chatId,
      text: `No in-syllabus questions found for ${subjectInfo.name} right now.`,
    });
    return;
  }

  const batchId = buildShortBatchId();
  const [figureBytes] = await Promise.all([
    fetchFigureBytesMap(pick.selected, 5),
    saveUserSubjectSeen(chatId, subjectCode, pick.updatedSeenIds),
    saveBatch({
      id: batchId,
      label: `${subjectInfo.code} — ${subjectInfo.name} (${pick.selected.length} Qs)`,
      subjectCode,
      questionIds: pick.selected.map((q) => q.id),
      createdAt: new Date().toISOString(),
    }),
  ]);

  const totalMarks = pick.selected.reduce((acc, q) => acc + q.marks, 0);
  const pdfBytes = await generatePracticePdf({
    title: `${subjectInfo.code} · ${subjectInfo.name}`,
    subtitle: `${pick.selected.length} Unseen Official PYQs · ${totalMarks} Marks · GATE 2027 Syllabus`,
    footerNote: `Subject drill mini-PDF (questions only). Tap Unlock Answers in @${BOT_USERNAME} for verified official keys + AI explain.`,
    questions: pick.selected,
    figureBytes,
    groupBySubject: false,
    reshuffledSubjects: pick.reshuffled ? [subjectCode] : [],
  });

  const remaining = Math.max(pool.length - pick.updatedSeenIds.length, 0);
  const cycleNote = pick.reshuffled
    ? `\n♻️ You finished all ${pool.length} questions — pool reshuffled for a fresh cycle!`
    : `\n📊 Unseen left in your ${subjectCode} pool: <b>${remaining}/${pool.length}</b>`;

  const caption =
    `<b>${escapeHtml(subjectInfo.code)} · ${escapeHtml(subjectInfo.name)}</b>\n` +
    `${pick.selected.length} official PYQs (${totalMarks} marks).` +
    cycleNote +
    `\n\nSource: <a href="${GITHUB_REPO_URL}">Deva-2408/gate-ece-pyq-bank</a>`;

  await telegramChannel.sendPdf({
    recipientId: chatId,
    filename: `GATE-ECE-${subjectCode}-${batchId}.pdf`,
    pdfBytes,
    caption,
    parseMode: "HTML",
    replyMarkup: {
      inline_keyboard: [
        [
          { text: "✅ Unlock Official Answers", callback_data: `ans:b:${batchId}` },
          { text: "🎯 Another Subject", callback_data: "cmd:subject" },
        ],
        [githubButton()],
      ],
    },
  });
}

async function handleBatchAnswers(chatId: string, batchId: string): Promise<void> {
  const batch = await getBatch(batchId);
  if (!batch) {
    await telegramChannel.sendButtons(
      chatId,
      "That drill session expired (kept for 14 days). Run /subject to start a fresh mini-PDF!",
      buildSubjectKeyboard(),
    );
    return;
  }

  const bank = await fetchFullBank();
  const byId = new Map(bank.questions.map((q) => [q.id, q]));
  const questions = batch.questionIds
    .map((id) => byId.get(id))
    .filter((q): q is Question => Boolean(q));

  if (questions.length === 0) {
    await telegramChannel.sendText({
      recipientId: chatId,
      text: "Couldn't load those questions from the bank right now. Please try again.",
    });
    return;
  }

  const html = formatAnswerKeyHtml(`Answer Key — ${batch.label}`, questions);
  await telegramChannel.sendButtons(chatId, html, buildExplainKeyboard(questions));
}

async function handleExplain(chatId: string, questionId: string): Promise<void> {
  await telegramChannel.sendChatAction(chatId, "typing");
  const bank = await fetchFullBank();
  const question = bank.questions.find((q) => q.id === questionId);
  if (!question) {
    await telegramChannel.sendText({
      recipientId: chatId,
      text: `Couldn't find question ${questionId} in the bank.`,
    });
    return;
  }

  const official = formatAnswerSummary(question);
  try {
    const explanation = await explainQuestionWithGemini(question);
    const html =
      `<b>${escapeHtml(question.id)}</b> · Official Key: <b>${escapeHtml(official)}</b>\n` +
      `<i>⚠️ AI-assisted explanation (Gemini — not an official IIT solution). Always verify against the official key above.</i>\n\n` +
      escapeHtml(explanation) +
      `\n\n<a href="${GITHUB_REPO_URL}">⭐ Star gate-ece-pyq-bank on GitHub</a>`;

    await telegramChannel.sendText({
      recipientId: chatId,
      text: html,
      parseMode: "HTML",
      disableLinkPreview: true,
    });
  } catch (err) {
    console.error(`Gemini explanation failed for ${questionId}:`, err);
    await telegramChannel.sendText({
      recipientId: chatId,
      text:
        `Official verified key for <b>${escapeHtml(question.id)}</b>: <b>${escapeHtml(official)}</b>\n` +
        "AI-assisted explanation is temporarily unavailable. Please try again shortly.",
      parseMode: "HTML",
    });
  }
}

async function dispatchCommand(chatId: string, command: string, firstName?: string): Promise<void> {
  switch (command) {
    case "start":
      await handleStart(chatId, firstName);
      break;
    case "subscribe":
      await handleSubscribe(chatId);
      break;
    case "unsubscribe":
    case "stop":
      await handleUnsubscribe(chatId);
      break;
    case "today":
      await handleToday(chatId);
      break;
    case "answers":
      await handleDailyAnswers(chatId);
      break;
    case "subject":
      await handleSubjectMenu(chatId);
      break;
    case "help":
      await handleHelp(chatId);
      break;
    default:
      await telegramChannel.sendButtons(
        chatId,
        `I didn't recognize that command. Use the menu below or send /help.`,
        buildMainMenuKeyboard(await isSubscriber(chatId)),
      );
      break;
  }
}

async function handleMessage(msg: TelegramMessage): Promise<void> {
  const chatId = String(msg.chat.id);
  const rawText = msg.text?.trim() ?? "";
  if (!rawText) return;

  if (rawText.startsWith("/")) {
    // Handles "/start", "/start@ec_qmania_bot", and optional args like "/start payload"
    const token = rawText.slice(1).split(/\s+/)[0] ?? "";
    const cmd = (token.split("@")[0] ?? "").toLowerCase();
    await dispatchCommand(chatId, cmd, msg.from?.first_name);
    return;
  }

  // Friendly fallback for non-command messages in private chats
  if (msg.chat.type === "private") {
    await handleStart(chatId, msg.from?.first_name);
  }
}

async function handleCallbackQuery(query: TelegramCallbackQuery): Promise<void> {
  const data = query.data ?? "";
  const chatId = query.message?.chat.id !== undefined ? String(query.message.chat.id) : String(query.from.id);

  if (data.startsWith("sub:")) {
    const code = data.slice(4);
    if (!isSubjectCode(code)) {
      await telegramChannel.answerCallbackQuery(query.id, "Unknown subject code.", true);
      return;
    }
    await telegramChannel.answerCallbackQuery(query.id, `Building ${code} 5-question PDF...`);
    await handleSubjectDrill(chatId, code);
    return;
  }

  if (data.startsWith("ans:d:")) {
    const dateKey = data.slice(6);
    await telegramChannel.answerCallbackQuery(query.id, "Loading verified official keys...");
    await handleDailyAnswers(chatId, dateKey);
    return;
  }

  if (data.startsWith("ans:b:")) {
    const batchId = data.slice(6);
    await telegramChannel.answerCallbackQuery(query.id, "Loading verified official keys...");
    await handleBatchAnswers(chatId, batchId);
    return;
  }

  if (data.startsWith("exp:")) {
    const questionId = data.slice(4);
    await telegramChannel.answerCallbackQuery(query.id, "Generating AI-assisted explanation...");
    await handleExplain(chatId, questionId);
    return;
  }

  if (data.startsWith("cmd:")) {
    const cmd = data.slice(4);
    await telegramChannel.answerCallbackQuery(query.id);
    await dispatchCommand(chatId, cmd, query.from.first_name);
    return;
  }

  await telegramChannel.answerCallbackQuery(query.id);
}

export async function handleTelegramUpdate(update: TelegramUpdate): Promise<void> {
  if (update.callback_query) {
    await handleCallbackQuery(update.callback_query);
  } else if (update.message) {
    await handleMessage(update.message);
  }
}

// Re-export helper for tests
export const __test__ = {
  buildMainMenuKeyboard,
  buildSubjectKeyboard,
  buildExplainKeyboard,
  formatAnswerKeyHtml,
};
