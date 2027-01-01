import { readFile, writeFile } from "node:fs/promises";
import path from "node:path";
import { selectDailyQuestions } from "../src/bank.js";
import { DAILY_PER_SUBJECT } from "../src/config.js";
import { generatePracticePdf } from "../src/pdf.js";
import type { BankIndex } from "../src/types.js";

/**
 * Local smoke test: generates a real 18-question daily PDF using the local repo's
 * dist/bank.min.json and assets/figures PNGs into scripts/tmp-daily-smoke.pdf.
 */
async function main(): Promise<void> {
  const repoRoot = path.resolve(process.cwd(), "..");
  const bankRaw = await readFile(path.join(repoRoot, "dist", "bank.min.json"), "utf8");
  const bank = JSON.parse(bankRaw) as BankIndex;

  const selection = selectDailyQuestions(bank.questions, {}, DAILY_PER_SUBJECT);
  const figureBytes = new Map<string, Uint8Array>();

  for (const q of selection.questions) {
    const card = q.figures.find((f) => f.kind === "card");
    const targetFigs = card ? [card] : q.figures;
    for (const f of targetFigs) {
      const fullPath = path.join(repoRoot, f.path);
      try {
        figureBytes.set(f.path, new Uint8Array(await readFile(fullPath)));
      } catch {
        console.warn(`Missing local figure: ${f.path}`);
      }
    }
  }

  const pdfBytes = await generatePracticePdf({
    title: "GATE ECE Daily Practice — Smoke Test",
    subtitle: `${selection.questions.length} Official PYQs (2 per subject) · Local Verification`,
    questions: selection.questions,
    figureBytes,
    groupBySubject: true,
    reshuffledSubjects: selection.reshuffledSubjects,
  });

  const outPath = path.join(process.cwd(), "scripts", "tmp-daily-smoke.pdf");
  await writeFile(outPath, pdfBytes);
  console.log(
    `Generated ${outPath}: ${selection.questions.length} questions, ${(pdfBytes.byteLength / 1024 / 1024).toFixed(2)} MB`,
  );
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
