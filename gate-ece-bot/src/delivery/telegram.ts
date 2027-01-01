import type { InlineKeyboardMarkup } from "../types.js";
import type {
  DeliveryChannel,
  DeliveryResult,
  SendPdfByFileIdPayload,
  SendPdfPayload,
  SendTextPayload,
} from "./types.js";

const TELEGRAM_MAX_TEXT = 4096;

interface TelegramApiResponse<T = unknown> {
  ok: boolean;
  result?: T;
  error_code?: number;
  description?: string;
}

interface SentMessageResult {
  message_id: number;
  document?: {
    file_id?: string;
  };
}

export function escapeHtml(input: string): string {
  return input
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

/**
 * Splits long messages along line boundaries to stay safely within Telegram's 4096-char limit.
 */
export function splitMessageText(text: string, maxLen: number = 3900): string[] {
  if (text.length <= maxLen) return [text];
  const chunks: string[] = [];
  let remaining = text;
  while (remaining.length > maxLen) {
    let splitIdx = remaining.lastIndexOf("\n\n", maxLen);
    if (splitIdx < maxLen * 0.4) {
      splitIdx = remaining.lastIndexOf("\n", maxLen);
    }
    if (splitIdx < maxLen * 0.4) {
      splitIdx = maxLen;
    }
    chunks.push(remaining.slice(0, splitIdx).trimEnd());
    remaining = remaining.slice(splitIdx).trimStart();
  }
  if (remaining.length > 0) chunks.push(remaining);
  return chunks;
}

function getToken(): string {
  const token = process.env.TELEGRAM_BOT_TOKEN?.trim();
  if (!token) {
    throw new Error("TELEGRAM_BOT_TOKEN is not configured.");
  }
  return token;
}

async function callTelegramApi<T>(
  method: string,
  body: Record<string, unknown> | FormData,
  timeoutMs = 30_000,
): Promise<TelegramApiResponse<T>> {
  const token = getToken();
  const url = `https://api.telegram.org/bot${token}/${method}`;
  const isFormData = body instanceof FormData;
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);

  try {
    const res = await fetch(url, {
      method: "POST",
      headers: isFormData ? undefined : { "Content-Type": "application/json" },
      body: isFormData ? body : JSON.stringify(body),
      signal: controller.signal,
    });
    const json = (await res.json()) as TelegramApiResponse<T>;
    return json;
  } finally {
    clearTimeout(timer);
  }
}

function isPermanentDeliveryError(res: TelegramApiResponse<unknown>): boolean {
  if (res.error_code === 403) return true; // bot blocked or user deactivated
  const desc = (res.description ?? "").toLowerCase();
  return desc.includes("chat not found") || desc.includes("user is deactivated");
}

export class TelegramChannel implements DeliveryChannel {
  readonly name = "telegram" as const;

  async sendText(payload: SendTextPayload): Promise<DeliveryResult> {
    const chunks = splitMessageText(payload.text, Math.min(3900, TELEGRAM_MAX_TEXT));
    let lastMsgId: string | undefined;

    for (let i = 0; i < chunks.length; i++) {
      const isLast = i === chunks.length - 1;
      const body: Record<string, unknown> = {
        chat_id: payload.recipientId,
        text: chunks[i],
        link_preview_options: { is_disabled: payload.disableLinkPreview ?? true },
      };
      if (payload.parseMode) body.parse_mode = payload.parseMode;
      if (isLast && payload.replyMarkup) body.reply_markup = payload.replyMarkup;

      const res = await callTelegramApi<SentMessageResult>("sendMessage", body);
      if (!res.ok) {
        return {
          channel: "telegram",
          recipientId: payload.recipientId,
          ok: false,
          error: res.description ?? `Telegram error ${res.error_code ?? "unknown"}`,
          permanentFailure: isPermanentDeliveryError(res),
        };
      }
      if (res.result?.message_id !== undefined) {
        lastMsgId = String(res.result.message_id);
      }
    }

    return {
      channel: "telegram",
      recipientId: payload.recipientId,
      ok: true,
      messageId: lastMsgId,
    };
  }

  async sendPdf(payload: SendPdfPayload): Promise<DeliveryResult> {
    const form = new FormData();
    form.set("chat_id", payload.recipientId);
    const copy = new Uint8Array(payload.pdfBytes.byteLength);
    copy.set(payload.pdfBytes);
    form.set(
      "document",
      new Blob([copy], { type: "application/pdf" }),
      payload.filename,
    );
    if (payload.caption) {
      form.set("caption", payload.caption.slice(0, 1024));
    }
    if (payload.parseMode) {
      form.set("parse_mode", payload.parseMode);
    }
    if (payload.replyMarkup) {
      form.set("reply_markup", JSON.stringify(payload.replyMarkup));
    }

    const res = await callTelegramApi<SentMessageResult>("sendDocument", form, 60_000);
    if (!res.ok) {
      return {
        channel: "telegram",
        recipientId: payload.recipientId,
        ok: false,
        error: res.description ?? `Telegram error ${res.error_code ?? "unknown"}`,
        permanentFailure: isPermanentDeliveryError(res),
      };
    }

    return {
      channel: "telegram",
      recipientId: payload.recipientId,
      ok: true,
      messageId: res.result?.message_id !== undefined ? String(res.result.message_id) : undefined,
      fileId: res.result?.document?.file_id,
    };
  }

  async sendPdfByFileId(payload: SendPdfByFileIdPayload): Promise<DeliveryResult> {
    const body: Record<string, unknown> = {
      chat_id: payload.recipientId,
      document: payload.fileId,
    };
    if (payload.caption) body.caption = payload.caption.slice(0, 1024);
    if (payload.parseMode) body.parse_mode = payload.parseMode;
    if (payload.replyMarkup) body.reply_markup = payload.replyMarkup;

    const res = await callTelegramApi<SentMessageResult>("sendDocument", body, 20_000);
    if (!res.ok) {
      return {
        channel: "telegram",
        recipientId: payload.recipientId,
        ok: false,
        error: res.description ?? `Telegram error ${res.error_code ?? "unknown"}`,
        permanentFailure: isPermanentDeliveryError(res),
      };
    }

    return {
      channel: "telegram",
      recipientId: payload.recipientId,
      ok: true,
      messageId: res.result?.message_id !== undefined ? String(res.result.message_id) : undefined,
      fileId: res.result?.document?.file_id ?? payload.fileId,
    };
  }

  async answerCallbackQuery(
    callbackQueryId: string,
    text?: string,
    showAlert = false,
  ): Promise<void> {
    const body: Record<string, unknown> = {
      callback_query_id: callbackQueryId,
      show_alert: showAlert,
    };
    if (text) body.text = text.slice(0, 200);
    const res = await callTelegramApi("answerCallbackQuery", body, 10_000);
    if (!res.ok) {
      console.error("answerCallbackQuery failed:", res.error_code, res.description);
    }
  }

  async sendChatAction(chatId: string, action: "typing" | "upload_document"): Promise<void> {
    try {
      await callTelegramApi("sendChatAction", { chat_id: chatId, action }, 8_000);
    } catch {
      // Non-fatal cosmetic indicator.
    }
  }

  async setWebhook(webhookUrl: string, secretToken: string): Promise<TelegramApiResponse<boolean>> {
    return callTelegramApi<boolean>("setWebhook", {
      url: webhookUrl,
      secret_token: secretToken,
      allowed_updates: ["message", "callback_query"],
      drop_pending_updates: false,
    });
  }

  async getMe(): Promise<TelegramApiResponse<{ id: number; username?: string; first_name?: string }>> {
    return callTelegramApi("getMe", {});
  }

  async sendButtons(
    chatId: string,
    htmlText: string,
    replyMarkup: InlineKeyboardMarkup,
  ): Promise<DeliveryResult> {
    return this.sendText({
      recipientId: chatId,
      text: htmlText,
      parseMode: "HTML",
      replyMarkup,
      disableLinkPreview: true,
    });
  }
}

export const telegramChannel = new TelegramChannel();
