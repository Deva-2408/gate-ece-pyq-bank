import type { DeliveryChannel, DeliveryResult, SendPdfPayload, SendTextPayload } from "./types.js";

/**
 * Phase 2 placeholder for Meta WhatsApp Business Cloud API delivery.
 *
 * When enabling dual delivery:
 * 1. Add WHATSAPP_ACCESS_TOKEN, WHATSAPP_PHONE_NUMBER_ID, and WHATSAPP_TEMPLATE_NAME env vars.
 * 2. In sendPdf(): upload pdfBytes via POST https://graph.facebook.com/<VERSION>/{PHONE_NUMBER_ID}/media
 *    to obtain media_id, then POST /messages with an approved Utility template (document header).
 * 3. Wire whatsappChannel alongside telegramChannel inside src/daily.ts.
 */
export class WhatsAppChannel implements DeliveryChannel {
  readonly name = "whatsapp" as const;

  async sendText(payload: SendTextPayload): Promise<DeliveryResult> {
    return {
      channel: "whatsapp",
      recipientId: payload.recipientId,
      ok: false,
      error: "WhatsApp Cloud API channel is not configured yet (Phase 2).",
    };
  }

  async sendPdf(payload: SendPdfPayload): Promise<DeliveryResult> {
    return {
      channel: "whatsapp",
      recipientId: payload.recipientId,
      ok: false,
      error: "WhatsApp Cloud API channel is not configured yet (Phase 2).",
    };
  }
}
