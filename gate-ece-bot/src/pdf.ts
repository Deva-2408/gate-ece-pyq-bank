import { PDFDocument, StandardFonts, rgb, type PDFFont, type PDFImage, type PDFPage } from "pdf-lib";
import { formatNegativeLabel } from "./bank.js";
import { BOT_USERNAME, GITHUB_REPO_URL, SUBJECT_BY_CODE, type SubjectCode } from "./config.js";
import type { Question } from "./types.js";

const A4_WIDTH = 595.28;
const A4_HEIGHT = 841.89;
const MARGIN_X = 36;
const MARGIN_TOP = 38;
const MARGIN_BOTTOM = 42;
const CONTENT_WIDTH = A4_WIDTH - MARGIN_X * 2;

const COLORS = {
  navy: rgb(0.06, 0.09, 0.16),
  sky: rgb(0.01, 0.52, 0.78),
  skySoft: rgb(0.91, 0.96, 0.99),
  slateBg: rgb(0.95, 0.96, 0.98),
  border: rgb(0.83, 0.87, 0.91),
  text: rgb(0.11, 0.14, 0.19),
  muted: rgb(0.39, 0.45, 0.55),
  white: rgb(1, 1, 1),
  warnBg: rgb(1, 0.97, 0.9),
  warnText: rgb(0.57, 0.31, 0.05),
};

const SYMBOL_MAP: Record<string, string> = {
  // Lowercase Greek + variants
  "α": "alpha",
  "β": "beta",
  "γ": "gamma",
  "δ": "delta",
  "ε": "eps",
  "ϵ": "eps",
  "ζ": "zeta",
  "η": "eta",
  "θ": "theta",
  "ϑ": "theta",
  "ι": "iota",
  "κ": "kappa",
  "ϰ": "kappa",
  "λ": "lambda",
  "μ": "u",
  "µ": "u",
  "ν": "nu",
  "ξ": "xi",
  "ο": "o",
  "π": "pi",
  "ϖ": "pi",
  "ρ": "rho",
  "ϱ": "rho",
  "ς": "sigma",
  "σ": "sigma",
  "τ": "tau",
  "υ": "upsilon",
  "φ": "phi",
  "ϕ": "phi",
  "χ": "chi",
  "ψ": "psi",
  "ω": "w",
  // Uppercase Greek + ohm sign
  "Α": "A",
  "Β": "B",
  "Γ": "Gamma",
  "Δ": "Delta",
  "Ε": "E",
  "Ζ": "Z",
  "Η": "H",
  "Θ": "Theta",
  "Ι": "I",
  "Κ": "K",
  "Λ": "Lambda",
  "Μ": "M",
  "Ν": "N",
  "Ξ": "Xi",
  "Ο": "O",
  "Π": "Pi",
  "Ρ": "P",
  "Σ": "Sigma",
  "Τ": "T",
  "Υ": "Y",
  "Φ": "Phi",
  "Χ": "X",
  "Ψ": "Psi",
  "Ω": "Ohm",
  "Ω": "Ohm",
  // Adobe Symbol font PUA codepoints found in official IIT PDFs (e.g. EC-2024-S1)
  "\uF047": "Gamma",
  "\uF057": "Ohm",
  "\uF070": "pi",
  "\uF0B3": ">=",
  "\uF0A3": "<=",
  "\uF0B1": "+/-",
  "\uF0B4": "x",
  "\uF0B9": "!=",
  "\uF0BB": "~=",
  "\uF0A5": "inf",
  // Sets & common math symbols
  "ℝ": "R",
  "ℂ": "C",
  "ℤ": "Z",
  "ℕ": "N",
  "∞": "inf",
  "∫": "int ",
  "∑": "sum ",
  "∏": "prod ",
  "√": "sqrt",
  "∂": "d",
  "∇": "grad ",
  "±": "+/-",
  "∓": "-/+",
  "×": "x",
  "÷": "/",
  "·": ".",
  "−": "-",
  "–": "-",
  "—": "-",
  "‘": "'",
  "’": "'",
  "′": "'",
  "″": "''",
  "“": '"',
  "”": '"',
  "…": "...",
  "≤": "<=",
  "≥": ">=",
  "≠": "!=",
  "≈": "~=",
  "≡": "===",
  "∝": "~",
  "→": "->",
  "←": "<-",
  "↔": "<->",
  "⇒": "=>",
  "⇔": "<=>",
  "⊕": " XOR ",
  "⊗": " (x) ",
  "⋅": "*",
  "∙": "*",
  "∠": " angle ",
  "°": " deg",
  "∥": "||",
  "⊥": " perp ",
  "∈": " in ",
  "∉": " not in ",
  "⊂": " subset ",
  "∪": " U ",
  "∩": " n ",
  "∀": "for all ",
  "∃": "exists ",
  "₹": "Rs.",
  // Subscripts & superscripts
  "₀": "0",
  "₁": "1",
  "₂": "2",
  "₃": "3",
  "₄": "4",
  "₅": "5",
  "₆": "6",
  "₇": "7",
  "₈": "8",
  "₉": "9",
  "₊": "+",
  "₋": "-",
  "₌": "=",
  "₍": "(",
  "₎": ")",
  "⁰": "^0",
  "¹": "^1",
  "²": "^2",
  "³": "^3",
  "⁴": "^4",
  "⁵": "^5",
  "⁶": "^6",
  "⁷": "^7",
  "⁸": "^8",
  "⁹": "^9",
  "⁺": "+",
  "⁻": "-",
  "⁼": "=",
  "⁽": "(",
  "⁾": ")",
  "ⁿ": "^n",
  "ⁱ": "^i",
  "‾": "_",
  "\u00A0": " ",
  "\u200B": "",
  "\u200C": "",
  "\u200D": "",
  "\uFEFF": "",
};

function mapMathAlphanumeric(codePoint: number): string | null {
  // Mathematical Bold / Italic / Bold-Italic / Script / Fraktur / Sans-Serif / Monospace
  const ranges: [number, number, number][] = [
    [0x1d400, 0x1d419, 65], // Bold A-Z
    [0x1d41a, 0x1d433, 97], // Bold a-z
    [0x1d434, 0x1d44d, 65], // Italic A-Z
    [0x1d44e, 0x1d467, 97], // Italic a-z
    [0x1d468, 0x1d481, 65], // Bold Italic A-Z
    [0x1d482, 0x1d49b, 97], // Bold Italic a-z
    [0x1d5a0, 0x1d5b9, 65], // Sans A-Z
    [0x1d5ba, 0x1d5d3, 97], // Sans a-z
    [0x1d5d4, 0x1d5ed, 65], // Sans Bold A-Z
    [0x1d5ee, 0x1d607, 97], // Sans Bold a-z
    [0x1d608, 0x1d621, 65], // Sans Italic A-Z
    [0x1d622, 0x1d63b, 97], // Sans Italic a-z
    [0x1d670, 0x1d689, 65], // Monospace A-Z
    [0x1d68a, 0x1d6a3, 97], // Monospace a-z
    [0x1d7ce, 0x1d7d7, 48], // Bold 0-9
    [0x1d7d8, 0x1d7e1, 48], // Double-struck 0-9
    [0x1d7e2, 0x1d7eb, 48], // Sans 0-9
    [0x1d7ec, 0x1d7f5, 48], // Sans Bold 0-9
    [0x1d7f6, 0x1d7ff, 48], // Monospace 0-9
  ];
  for (const [start, end, asciiBase] of ranges) {
    if (codePoint >= start && codePoint <= end) {
      return String.fromCharCode(asciiBase + (codePoint - start));
    }
  }
  // Italic h (Planck constant)
  if (codePoint === 0x210e) return "h";
  // Math italic Greek lowercase (0x1D6FC-0x1D714) -> basic Greek then SYMBOL_MAP
  if (codePoint >= 0x1d6fc && codePoint <= 0x1d714) {
    const mapped = String.fromCodePoint(0x03b1 + (codePoint - 0x1d6fc));
    return SYMBOL_MAP[mapped] ?? mapped;
  }
  const mathGreekVariants: Record<number, string> = {
    0x1d715: "d",
    0x1d716: "eps",
    0x1d717: "theta",
    0x1d718: "kappa",
    0x1d719: "phi",
    0x1d71a: "rho",
    0x1d71b: "pi",
  };
  if (mathGreekVariants[codePoint] !== undefined) {
    return mathGreekVariants[codePoint]!;
  }
  // Math bold/italic Greek variants
  if (codePoint >= 0x1d6a8 && codePoint <= 0x1d6c0) {
    const mapped = String.fromCodePoint(0x0391 + (codePoint - 0x1d6a8));
    return SYMBOL_MAP[mapped] ?? mapped;
  }
  if (codePoint >= 0x1d6c2 && codePoint <= 0x1d6da) {
    const mapped = String.fromCodePoint(0x03b1 + (codePoint - 0x1d6c2));
    return SYMBOL_MAP[mapped] ?? mapped;
  }
  return null;
}

/**
 * Converts arbitrary Unicode/LaTeX-like question text into clean WinAnsi-safe ASCII/Latin-1
 * so pdf-lib's StandardFonts never throw an encoding error on any of the 389 questions.
 */
export function sanitizeForPdf(raw: string): string {
  const cleaned = raw
    .replaceAll("\r\n", "\n")
    .replaceAll("\r", "\n")
    .replace(/\(cid:\d+\)/g, "[?]")
    .replace(/\t/g, "  ");

  let out = "";
  for (const ch of cleaned) {
    if (ch === "\n") {
      out += "\n";
      continue;
    }
    const mapped = SYMBOL_MAP[ch];
    if (mapped !== undefined) {
      out += mapped;
      continue;
    }
    const cp = ch.codePointAt(0);
    if (cp === undefined) continue;
    // Drop combining diacritical marks (e.g. U+20D7 vector arrow, overlines)
    if ((cp >= 0x0300 && cp <= 0x036f) || (cp >= 0x20d0 && cp <= 0x20ff)) {
      continue;
    }
    const mathAscii = mapMathAlphanumeric(cp);
    if (mathAscii !== null) {
      out += mathAscii;
      continue;
    }
    // Keep printable ASCII and safe WinAnsi Latin-1 range (excluding C1 controls)
    if ((cp >= 0x20 && cp <= 0x7e) || (cp >= 0xa0 && cp <= 0xff)) {
      out += ch;
      continue;
    }
    out += "?";
  }

  return out.replace(/[ ]{3,}/g, "  ").trim();
}

function wrapText(text: string, font: PDFFont, fontSize: number, maxWidth: number): string[] {
  const safe = sanitizeForPdf(text);
  const paragraphs = safe.split("\n");
  const lines: string[] = [];

  for (const paragraph of paragraphs) {
    const trimmed = paragraph.trim();
    if (!trimmed) {
      if (lines.length > 0 && lines[lines.length - 1] !== "") {
        lines.push("");
      }
      continue;
    }

    const words = trimmed.split(/\s+/);
    let current = "";
    for (const word of words) {
      const candidate = current ? `${current} ${word}` : word;
      if (font.widthOfTextAtSize(candidate, fontSize) <= maxWidth) {
        current = candidate;
      } else {
        if (current) lines.push(current);
        // Break overly long single tokens
        if (font.widthOfTextAtSize(word, fontSize) <= maxWidth) {
          current = word;
        } else {
          let piece = "";
          for (const ch of word) {
            if (font.widthOfTextAtSize(piece + ch, fontSize) <= maxWidth) {
              piece += ch;
            } else {
              if (piece) lines.push(piece);
              piece = ch;
            }
          }
          current = piece;
        }
      }
    }
    if (current) lines.push(current);
  }

  return lines;
}

export interface PracticePdfOptions {
  title: string;
  subtitle: string;
  footerNote?: string;
  questions: Question[];
  figureBytes: Map<string, Uint8Array>;
  groupBySubject?: boolean;
  reshuffledSubjects?: SubjectCode[];
}

export async function generatePracticePdf(options: PracticePdfOptions): Promise<Uint8Array> {
  const doc = await PDFDocument.create();
  doc.setTitle(sanitizeForPdf(options.title));
  doc.setAuthor(`@${BOT_USERNAME}`);
  doc.setSubject("GATE ECE Official PYQ Practice (GATE 2027 Syllabus)");
  doc.setCreator(`ec_qmania_bot (${GITHUB_REPO_URL})`);

  const fontRegular = await doc.embedFont(StandardFonts.Helvetica);
  const fontBold = await doc.embedFont(StandardFonts.HelveticaBold);
  const fontItalic = await doc.embedFont(StandardFonts.HelveticaOblique);

  // Pre-embed PNG images safely
  const embeddedImages = new Map<string, PDFImage>();
  for (const [path, bytes] of options.figureBytes.entries()) {
    try {
      const img = await doc.embedPng(bytes);
      embeddedImages.set(path, img);
    } catch (err) {
      console.error(`Failed to embed PNG ${path}:`, err);
    }
  }

  let page: PDFPage = doc.addPage([A4_WIDTH, A4_HEIGHT]);
  let cursorY = A4_HEIGHT - MARGIN_TOP;

  function addPage(): void {
    page = doc.addPage([A4_WIDTH, A4_HEIGHT]);
    cursorY = A4_HEIGHT - MARGIN_TOP;
  }

  function ensureSpace(heightNeeded: number): void {
    if (cursorY - heightNeeded < MARGIN_BOTTOM) {
      addPage();
    }
  }

  // Cover Header Banner (Page 1)
  const bannerHeight = 104;
  page.drawRectangle({
    x: MARGIN_X,
    y: cursorY - bannerHeight,
    width: CONTENT_WIDTH,
    height: bannerHeight,
    color: COLORS.navy,
  });
  page.drawRectangle({
    x: MARGIN_X,
    y: cursorY - bannerHeight,
    width: 6,
    height: bannerHeight,
    color: COLORS.sky,
  });

  page.drawText(sanitizeForPdf(options.title), {
    x: MARGIN_X + 18,
    y: cursorY - 30,
    size: 18,
    font: fontBold,
    color: COLORS.white,
  });
  page.drawText(sanitizeForPdf(options.subtitle), {
    x: MARGIN_X + 18,
    y: cursorY - 50,
    size: 10,
    font: fontRegular,
    color: rgb(0.82, 0.88, 0.96),
  });
  page.drawText(
    sanitizeForPdf(`Telegram Bot: @${BOT_USERNAME} (t.me/${BOT_USERNAME})`),
    {
      x: MARGIN_X + 18,
      y: cursorY - 71,
      size: 9,
      font: fontBold,
      color: rgb(0.49, 0.83, 0.99),
    },
  );
  page.drawText(sanitizeForPdf(`Star the open PYQ Bank: ${GITHUB_REPO_URL}`), {
    x: MARGIN_X + 18,
    y: cursorY - 87,
    size: 8.5,
    font: fontRegular,
    color: rgb(0.82, 0.88, 0.96),
  });

  cursorY -= bannerHeight + 12;

  // Instructions bar
  const infoHeight = options.reshuffledSubjects?.length ? 42 : 30;
  page.drawRectangle({
    x: MARGIN_X,
    y: cursorY - infoHeight,
    width: CONTENT_WIDTH,
    height: infoHeight,
    color: COLORS.skySoft,
    borderColor: COLORS.border,
    borderWidth: 0.75,
  });
  page.drawText(
    sanitizeForPdf(
      options.footerNote ||
        `Questions only (no spoilers). Open @${BOT_USERNAME} and send /answers for official verified keys + AI explain.`,
    ),
    {
      x: MARGIN_X + 10,
      y: cursorY - 19,
      size: 8.6,
      font: fontRegular,
      color: COLORS.navy,
    },
  );
  if (options.reshuffledSubjects && options.reshuffledSubjects.length > 0) {
    page.drawText(
      sanitizeForPdf(
        `Cycle reset: ${options.reshuffledSubjects.join(", ")} ran through all unseen PYQs and reshuffled.`,
      ),
      {
        x: MARGIN_X + 10,
        y: cursorY - 33,
        size: 8,
        font: fontItalic,
        color: COLORS.warnText,
      },
    );
  }
  cursorY -= infoHeight + 18;

  // Compact Paper Overview table on Page 1 for multi-subject papers
  if (options.groupBySubject !== false && options.questions.length > 0) {
    const groupedCounts = new Map<SubjectCode, { count: number; marks: number }>();
    for (const q of options.questions) {
      const code = q.taxonomy.subject_code;
      const cur = groupedCounts.get(code) ?? { count: 0, marks: 0 };
      cur.count += 1;
      cur.marks += q.marks;
      groupedCounts.set(code, cur);
    }
    const entries = [...groupedCounts.entries()];
    const rowH = 22;
    const tableH = 28 + entries.length * rowH + 8;
    if (cursorY - tableH >= MARGIN_BOTTOM) {
      page.drawText("Paper Contents", {
        x: MARGIN_X,
        y: cursorY - 12,
        size: 11,
        font: fontBold,
        color: COLORS.navy,
      });
      cursorY -= 20;

      // Table header
      page.drawRectangle({
        x: MARGIN_X,
        y: cursorY - 22,
        width: CONTENT_WIDTH,
        height: 22,
        color: COLORS.navy,
      });
      page.drawText("Code", { x: MARGIN_X + 10, y: cursorY - 15, size: 8.5, font: fontBold, color: COLORS.white });
      page.drawText("Subject", { x: MARGIN_X + 68, y: cursorY - 15, size: 8.5, font: fontBold, color: COLORS.white });
      page.drawText("Questions", { x: MARGIN_X + 365, y: cursorY - 15, size: 8.5, font: fontBold, color: COLORS.white });
      page.drawText("Marks", { x: MARGIN_X + 455, y: cursorY - 15, size: 8.5, font: fontBold, color: COLORS.white });
      cursorY -= 22;

      entries.forEach(([code, stats], idx) => {
        const info = SUBJECT_BY_CODE[code];
        const bg = idx % 2 === 0 ? COLORS.white : COLORS.slateBg;
        page.drawRectangle({
          x: MARGIN_X,
          y: cursorY - rowH,
          width: CONTENT_WIDTH,
          height: rowH,
          color: bg,
          borderColor: COLORS.border,
          borderWidth: 0.4,
        });
        page.drawText(code, { x: MARGIN_X + 10, y: cursorY - 14, size: 8.5, font: fontBold, color: COLORS.sky });
        page.drawText(sanitizeForPdf(info.name), { x: MARGIN_X + 68, y: cursorY - 14, size: 8.5, font: fontRegular, color: COLORS.text });
        page.drawText(String(stats.count), { x: MARGIN_X + 382, y: cursorY - 14, size: 8.5, font: fontRegular, color: COLORS.text });
        page.drawText(String(stats.marks), { x: MARGIN_X + 465, y: cursorY - 14, size: 8.5, font: fontRegular, color: COLORS.text });
        cursorY -= rowH;
      });
      // Always start questions cleanly on Page 2 for daily papers
      addPage();
    }
  }

  let lastSubject: SubjectCode | null = null;
  let globalIdx = 0;

  for (const q of options.questions) {
    globalIdx += 1;
    const subj = q.taxonomy.subject_code;

    const cardFig = q.figures.find((f) => f.kind === "card");
    const cardImg = cardFig ? embeddedImages.get(cardFig.path) : undefined;
    const headerH = 30;
    const subjectBarReserve = options.groupBySubject !== false && subj !== lastSubject ? 32 : 0;

    let cardDrawW = 0;
    let cardDrawH = 0;
    let estimatedBlockH = headerH + 140;
    if (cardImg) {
      const maxImgW = CONTENT_WIDTH - 16;
      const maxImgH = A4_HEIGHT - MARGIN_TOP - MARGIN_BOTTOM - headerH - 36 - subjectBarReserve;
      const scale = Math.min(maxImgW / cardImg.width, maxImgH / cardImg.height, 1.0);
      cardDrawW = cardImg.width * scale;
      cardDrawH = cardImg.height * scale;
      estimatedBlockH = headerH + cardDrawH + 16;
    }

    // Keep subject divider bar glued to its first question (never orphaned at bottom of a page)
    if (options.groupBySubject !== false && subj !== lastSubject) {
      ensureSpace(subjectBarReserve + Math.min(estimatedBlockH, 420));
      const subjInfo = SUBJECT_BY_CODE[subj];
      const barH = 22;
      page.drawRectangle({
        x: MARGIN_X,
        y: cursorY - barH,
        width: CONTENT_WIDTH,
        height: barH,
        color: COLORS.sky,
      });
      page.drawText(sanitizeForPdf(`${subjInfo.code}  |  ${subjInfo.name}`), {
        x: MARGIN_X + 10,
        y: cursorY - 15,
        size: 10,
        font: fontBold,
        color: COLORS.white,
      });
      cursorY -= barH + 10;
      lastSubject = subj;
    }

    const negLabel = formatNegativeLabel(q);
    const markLabel = q.marks === 1 ? "1 mark" : `${q.marks} marks`;
    const metaLeft = `Q${String(globalIdx).padStart(2, "0")}  |  ${q.id}  |  GATE EC ${q.year}`;
    const metaRight = `${q.type}  |  ${markLabel}  |  Neg: ${negLabel}`;
    const topicLine = `Tag: ${q.taxonomy.primary_tag}`;

    if (cardImg) {
      const drawW = cardDrawW;
      const drawH = cardDrawH;
      const blockH = headerH + drawH + 16;

      ensureSpace(blockH);

      // Card container border
      page.drawRectangle({
        x: MARGIN_X,
        y: cursorY - blockH,
        width: CONTENT_WIDTH,
        height: blockH,
        color: COLORS.white,
        borderColor: COLORS.border,
        borderWidth: 0.75,
      });
      // Metadata strip
      page.drawRectangle({
        x: MARGIN_X,
        y: cursorY - headerH,
        width: CONTENT_WIDTH,
        height: headerH,
        color: COLORS.slateBg,
      });
      page.drawText(sanitizeForPdf(metaLeft), {
        x: MARGIN_X + 8,
        y: cursorY - 12,
        size: 8.5,
        font: fontBold,
        color: COLORS.navy,
      });
      const rightW = fontBold.widthOfTextAtSize(sanitizeForPdf(metaRight), 8.2);
      page.drawText(sanitizeForPdf(metaRight), {
        x: MARGIN_X + CONTENT_WIDTH - 8 - rightW,
        y: cursorY - 12,
        size: 8.2,
        font: fontBold,
        color: COLORS.sky,
      });
      page.drawText(sanitizeForPdf(topicLine), {
        x: MARGIN_X + 8,
        y: cursorY - 24,
        size: 7.4,
        font: fontRegular,
        color: COLORS.muted,
      });

      const imgX = MARGIN_X + (CONTENT_WIDTH - drawW) / 2;
      const imgY = cursorY - headerH - 8 - drawH;
      page.drawImage(cardImg, {
        x: imgX,
        y: imgY,
        width: drawW,
        height: drawH,
      });

      cursorY -= blockH + 14;
    } else {
      // Text + optional diagram(s) + options
      const textWidth = CONTENT_WIDTH - 20;
      const stemLines = wrapText(q.stem_md, fontRegular, 9.5, textWidth);
      const lineH = 13;
      const stemH = stemLines.length * lineH;

      const diagImgs: PDFImage[] = [];
      for (const f of q.figures) {
        const img = embeddedImages.get(f.path);
        if (img) diagImgs.push(img);
      }
      const diagDims = diagImgs.map((img) => {
        const scale = Math.min(textWidth / img.width, 220 / img.height, 1.0);
        return { img, w: img.width * scale, h: img.height * scale };
      });
      const totalDiagH = diagDims.reduce((acc, d) => acc + d.h + 8, 0);

      const optionLines: string[] = [];
      if (Array.isArray(q.options) && q.options.length > 0) {
        for (const opt of q.options) {
          const wrapped = wrapText(`(${opt.key}) ${opt.text_md}`, fontRegular, 9.2, textWidth - 6);
          optionLines.push(...wrapped);
        }
      }
      const optionsH = optionLines.length > 0 ? optionLines.length * 12.5 + 8 : 0;

      const hasCidArtifact =
        q.stem_md.includes("(cid:") ||
        (q.options?.some((o) => o.text_md.includes("(cid:")) ?? false);
      const noteH = hasCidArtifact ? 16 : 0;

      const blockH = headerH + 10 + stemH + totalDiagH + optionsH + noteH + 10;
      ensureSpace(Math.min(blockH, A4_HEIGHT - MARGIN_TOP - MARGIN_BOTTOM));

      const startPage = page;
      const boxTop = cursorY;
      // Draw header strip
      startPage.drawRectangle({
        x: MARGIN_X,
        y: cursorY - headerH,
        width: CONTENT_WIDTH,
        height: headerH,
        color: COLORS.slateBg,
        borderColor: COLORS.border,
        borderWidth: 0.75,
      });
      startPage.drawText(sanitizeForPdf(metaLeft), {
        x: MARGIN_X + 8,
        y: cursorY - 12,
        size: 8.5,
        font: fontBold,
        color: COLORS.navy,
      });
      const rightW = fontBold.widthOfTextAtSize(sanitizeForPdf(metaRight), 8.2);
      startPage.drawText(sanitizeForPdf(metaRight), {
        x: MARGIN_X + CONTENT_WIDTH - 8 - rightW,
        y: cursorY - 12,
        size: 8.2,
        font: fontBold,
        color: COLORS.sky,
      });
      startPage.drawText(sanitizeForPdf(topicLine), {
        x: MARGIN_X + 8,
        y: cursorY - 24,
        size: 7.4,
        font: fontRegular,
        color: COLORS.muted,
      });

      cursorY -= headerH + 12;

      for (const line of stemLines) {
        if (cursorY - lineH < MARGIN_BOTTOM) addPage();
        if (line) {
          page.drawText(line, {
            x: MARGIN_X + 10,
            y: cursorY - 8,
            size: 9.5,
            font: fontRegular,
            color: COLORS.text,
          });
        }
        cursorY -= lineH;
      }

      for (const d of diagDims) {
        cursorY -= 6;
        if (cursorY - d.h < MARGIN_BOTTOM) addPage();
        page.drawImage(d.img, {
          x: MARGIN_X + (CONTENT_WIDTH - d.w) / 2,
          y: cursorY - d.h,
          width: d.w,
          height: d.h,
        });
        cursorY -= d.h + 4;
      }

      if (optionLines.length > 0) {
        cursorY -= 6;
        for (const line of optionLines) {
          if (cursorY - 12.5 < MARGIN_BOTTOM) addPage();
          page.drawText(line, {
            x: MARGIN_X + 16,
            y: cursorY - 8,
            size: 9.2,
            font: fontRegular,
            color: COLORS.text,
          });
          cursorY -= 12.5;
        }
      }

      if (hasCidArtifact) {
        if (cursorY - 14 < MARGIN_BOTTOM) addPage();
        page.drawText(
          sanitizeForPdf(
            "Note: Source text had PDF font-glyph codes ([?]); verify symbols via official paper ID.",
          ),
          {
            x: MARGIN_X + 10,
            y: cursorY - 9,
            size: 7.4,
            font: fontItalic,
            color: COLORS.warnText,
          },
        );
        cursorY -= 14;
      }

      cursorY -= 6;
      // Draw subtle outline if stayed on the same page
      if (page === startPage) {
        page.drawRectangle({
          x: MARGIN_X,
          y: cursorY,
          width: CONTENT_WIDTH,
          height: boxTop - cursorY,
          borderColor: COLORS.border,
          borderWidth: 0.75,
        });
      }
      cursorY -= 14;
    }
  }

  // Footers on every page
  const pages = doc.getPages();
  const totalPages = pages.length;
  for (let i = 0; i < totalPages; i++) {
    const p = pages[i]!;
    p.drawLine({
      start: { x: MARGIN_X, y: MARGIN_BOTTOM - 12 },
      end: { x: A4_WIDTH - MARGIN_X, y: MARGIN_BOTTOM - 12 },
      thickness: 0.5,
      color: COLORS.border,
    });
    const footerLeft = sanitizeForPdf(
      `@${BOT_USERNAME}  |  Open PYQ Bank: github.com/Deva-2408/gate-ece-pyq-bank`,
    );
    p.drawText(footerLeft, {
      x: MARGIN_X,
      y: MARGIN_BOTTOM - 24,
      size: 7.6,
      font: fontRegular,
      color: COLORS.muted,
    });
    const pageStr = `Page ${i + 1} of ${totalPages}`;
    const pageW = fontRegular.widthOfTextAtSize(pageStr, 7.6);
    p.drawText(pageStr, {
      x: A4_WIDTH - MARGIN_X - pageW,
      y: MARGIN_BOTTOM - 24,
      size: 7.6,
      font: fontRegular,
      color: COLORS.muted,
    });
  }

  return doc.save();
}
