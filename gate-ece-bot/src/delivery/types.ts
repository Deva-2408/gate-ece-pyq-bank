import type { InlineKeyboardMarkup } from "../types.js";

export type ChannelName = "telegram" | "whatsapp";

export interface SendTextPayload {
  recipientId: string;
  text: string;
  parseMode?: "HTML" | "MarkdownV2";
  replyMarkup?: InlineKeyboardMarkup;
  disableLinkPreview?: boolean;
}

export interface SendPdfPayload {
  recipientId: string;
  filename: string;
  pdfBytes: Uint8Array;
  caption?: string;
  parseMode?: "HTML" | "MarkdownV2";
  replyMarkup?: InlineKeyboardMarkup;
}

export interface SendPdfByFileIdPayload {
  recipientId: string;
  fileId: string;
  caption?: string;
  parseMode?: "HTML" | "MarkdownV2";
  replyMarkup?: InlineKeyboardMarkup;
}

export interface DeliveryResult {
  channel: ChannelName;
  recipientId: string;
  ok: boolean;
  messageId?: string;
  /** Telegram document.file_id returned on upload so subsequent sends skip re-uploading. */
  fileId?: string;
  error?: string;
  /** True when the user blocked the bot or deleted their chat (safe to unsubscribe). */
  permanentFailure?: boolean;
}

export interface DeliveryChannel {
  readonly name: ChannelName;
  sendText(payload: SendTextPayload): Promise<DeliveryResult>;
  sendPdf(payload: SendPdfPayload): Promise<DeliveryResult>;
  sendPdfByFileId?(payload: SendPdfByFileIdPayload): Promise<DeliveryResult>;
}
