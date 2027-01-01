import { GoogleGenAI } from "@google/genai";
import { fetchFigureBytesMap, formatAnswerSummary } from "./bank.js";
import { getCachedExplanation, saveCachedExplanation } from "./storage.js";
import type { Question } from "./types.js";

const DEFAULT_MODEL = "gemini-helium";

export function getGeminiModel(): string {
  return process.env.GEMINI_MODEL?.trim() || DEFAULT_MODEL;
}

export function isGeminiConfigured(): boolean {
  return Boolean(process.env.GEMINI_API_KEY?.trim());
}

/**
 * Generates an AI-assisted step-by-step explanation for a GATE ECE PYQ using
 * Gemini's Interactions API (`@google/genai`). Always clearly labeled as
 * AI-assisted (not an official IIT solution).
 */
export async function explainQuestionWithGemini(question: Question): Promise<string> {
  const cached = await getCachedExplanation(question.id);
  if (cached) {
    return cached;
  }

  const apiKey = process.env.GEMINI_API_KEY?.trim();
  if (!apiKey) {
    return (
      "AI-assisted explanations aren't enabled yet on this deployment (missing GEMINI_API_KEY).\n" +
      `Official verified answer key: ${formatAnswerSummary(question)}`
    );
  }

  const officialKey = formatAnswerSummary(question);
  const figBytes = await fetchFigureBytesMap([question], 2);
  const card = question.figures.find((f) => f.kind === "card") ?? question.figures[0];
  const imgBytes = card ? figBytes.get(card.path) : undefined;

  const optionsText = Array.isArray(question.options)
    ? question.options.map((o) => `(${o.key}) ${o.text_md}`).join("\n")
    : "";

  const prompt = [
    "You are an expert GATE Electronics & Communication Engineering (ECE) tutor.",
    "Write a concise, clear step-by-step solution (plain text / simple Unicode math, NO LaTeX $ delimiters, NO Markdown headers with #).",
    "Keep the entire explanation under 1600 characters so it reads nicely on Telegram mobile.",
    `Question ID: ${question.id} (${question.type}, ${question.marks} mark(s), Topic: ${question.taxonomy.primary_tag})`,
    `Official verified final answer key: ${officialKey}`,
    imgBytes
      ? "Refer carefully to the attached official question image for exact circuit values, diagrams, and equations."
      : "",
    "",
    `Question stem:\n${question.stem_md}`,
    optionsText ? `\nOptions:\n${optionsText}` : "",
    "",
    "Show the key formula/concept, concise derivation steps, and confirm how it matches the official verified answer key.",
  ]
    .filter(Boolean)
    .join("\n");

  const ai = new GoogleGenAI({ apiKey });
  const input = imgBytes
    ? [
        { type: "text" as const, text: prompt },
        {
          type: "image" as const,
          mime_type: "image/png" as const,
          data: Buffer.from(imgBytes).toString("base64"),
        },
      ]
    : prompt;

  const interaction = await ai.interactions.create({
    model: getGeminiModel(),
    input,
    store: false,
  });

  const text = (interaction.output_text ?? "").trim();
  if (!text) {
    throw new Error("Gemini returned an empty explanation.");
  }

  await saveCachedExplanation(question.id, text);
  return text;
}
