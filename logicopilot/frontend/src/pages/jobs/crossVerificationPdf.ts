/** The job's Document Cross-Verification as printed A4 pages (Print pages -> after the E-Docket).
 *  Two sections: "To check" first (mismatch, then review, then missing - not yet accepted), then
 *  "Matched" (matched, and the ones a person accepted). Drawn with pdf-lib straight into the PDF
 *  being built, so it prints, downloads and goes to the office printer the same way. */
import { PDFDocument, StandardFonts, rgb, type PDFFont, type PDFPage } from "pdf-lib";
import type { VerificationRow } from "../../types/jobs";

const A4 = { width: 595.28, height: 841.89 };
const M = 36;                                   // page margin
const COLS = [150, 150, 150, 73.28];            // Field, Source 1, Source 2, Status (= width - 2M)
const SIZE = 8.5;
const LINE = 11;
const PAD = 5;
const FOOTER = "Prepared by Cargora using Cross-Document Validation Skill.";
const GREETING = [
  "Dear Respective Documentation Specialist, Good Day.",
  "Please use the Cross Verification Indicator below also to finalize the Check List Preparation.",
];

const ORDER: Record<string, number> = { mismatch: 0, review: 1, missing: 2 };
const STATUS_TEXT: Record<string, string> = { mismatch: "Mismatch", review: "Review", missing: "Missing", match: "Match" };
const STATUS_COLOR: Record<string, [number, number, number]> = {
  mismatch: [0.75, 0.11, 0.2], review: [0.7, 0.42, 0.02], missing: [0.4, 0.45, 0.52],
  match: [0.02, 0.5, 0.3], accepted: [0.02, 0.5, 0.3],
};
const TINT: Record<string, [number, number, number]> = {
  mismatch: [1, 0.95, 0.96], review: [1, 0.98, 0.92], missing: [0.97, 0.97, 0.98],
};

export function splitVerifications(rows: VerificationRow[]) {
  const toCheck = rows.filter((v) => !v.accepted && v.status !== "match")
    .sort((a, b) => (ORDER[a.status] ?? 9) - (ORDER[b.status] ?? 9));
  const matched = rows.filter((v) => v.accepted || v.status === "match");
  return { toCheck, matched };
}

/** Text the standard PDF font can draw: ₹ becomes "Rs.", anything else it cannot (≈, Korean ...) "?". */
function safe(font: PDFFont, s: string): string {
  let out = "";
  for (const ch of s.replace(/₹\s?/g, "Rs. ").replace(/[–—]/g, "-").replace(/[‘’]/g, "'").replace(/[“”]/g, '"')) {
    if (ch === "\n" || ch === "\t") { out += " "; continue; }
    try { font.encodeText(ch); out += ch; } catch { out += "?"; }
  }
  return out;
}

function wrap(font: PDFFont, text: string, width: number, size = SIZE): string[] {
  const lines: string[] = [];
  for (const para of text.split(/\n/)) {
    let line = "";
    for (const word of safe(font, para).split(/\s+/).filter(Boolean)) {
      const next = line ? `${line} ${word}` : word;
      if (font.widthOfTextAtSize(next, size) <= width) { line = next; continue; }
      if (line) lines.push(line);
      // a single word wider than the cell is cut into pieces
      let w = word;
      while (font.widthOfTextAtSize(w, size) > width) {
        let n = w.length;
        while (n > 1 && font.widthOfTextAtSize(w.slice(0, n), size) > width) n--;
        lines.push(w.slice(0, n));
        w = w.slice(n);
      }
      line = w;
    }
    lines.push(line);
  }
  return lines.length ? lines : [""];
}

export async function addCrossVerificationPages(
  out: PDFDocument,
  job: { reference: string; groupName: string; rows: VerificationRow[] },
): Promise<number> {
  const font = await out.embedFont(StandardFonts.Helvetica);
  const bold = await out.embedFont(StandardFonts.HelveticaBold);
  const { toCheck, matched } = splitVerifications(job.rows);
  const ink = rgb(0.06, 0.09, 0.16);
  const grey = rgb(0.45, 0.5, 0.57);
  const rule = rgb(0.85, 0.87, 0.9);
  let page: PDFPage;
  let y = 0;
  let pages = 0;
  const made: PDFPage[] = [];

  const newPage = (first: boolean) => {
    page = out.addPage([A4.width, A4.height]);
    made.push(page);
    pages++;
    y = A4.height - M;
    page.drawText(safe(bold, first ? "Document Cross-Verification" : "Document Cross-Verification (continued)"), { x: M, y: y - 12, size: 14, font: bold, color: ink });
    const right = safe(font, `Job ${job.reference}`);
    page.drawText(right, { x: A4.width - M - font.widthOfTextAtSize(right, 10), y: y - 11, size: 10, font, color: ink });
    y -= 26;
    if (first) {
      const sub = safe(font, `${job.groupName} - printed ${new Date().toLocaleString("en-IN", { day: "2-digit", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" })}`
        + ` - ${toCheck.length} to check, ${matched.length} matched`);
      page.drawText(sub, { x: M, y: y - 2, size: 9, font, color: grey });
      y -= 22;
      // Note to the person preparing the checklist (wording from the user, 1 Dec 2026).
      for (const [i, line] of GREETING.entries()) {
        page.drawText(line, { x: M, y: y - 2, size: 9.5, font: i === 0 ? bold : font, color: ink });
        y -= 14;
      }
      y -= 2;
    }
  };
  const header = () => {
    const labels = ["FIELD", "SOURCE 1", "SOURCE 2", "STATUS"];
    let x = M;
    labels.forEach((l, i) => { page.drawText(l, { x: x + PAD, y: y - 10, size: 7.5, font: bold, color: grey }); x += COLS[i]; });
    y -= 15;
    page.drawLine({ start: { x: M, y }, end: { x: A4.width - M, y }, thickness: 0.8, color: rule });
  };
  const section = (title: string, count: number, color: [number, number, number]) => {
    if (y < M + 60) { newPage(false); }
    y -= 8;
    page.drawRectangle({ x: M, y: y - 16, width: 3, height: 16, color: rgb(...color) });
    page.drawText(safe(bold, `${title} (${count})`), { x: M + 9, y: y - 12, size: 11, font: bold, color: ink });
    y -= 22;
    header();
  };
  const row = (v: VerificationRow) => {
    const self = v.target_document === "";
    const key = v.accepted ? "accepted" : v.status;
    const cells: { lines: string[]; sub?: string; color?: [number, number, number]; boldText?: boolean }[] = [
      { lines: wrap(bold, v.field_label, COLS[0] - 2 * PAD), sub: self ? "Self-verifying" : `${v.source_document} vs ${v.target_document}`, boldText: true },
      { lines: wrap(font, v.source_value ?? "not found", COLS[1] - 2 * PAD), sub: v.source_document },
      { lines: self ? ["-"] : wrap(font, v.target_value ?? "not found", COLS[2] - 2 * PAD), sub: self ? undefined : v.target_document },
      { lines: [v.accepted ? "Accepted" : STATUS_TEXT[v.status] ?? v.status], color: STATUS_COLOR[key] ?? [0.4, 0.45, 0.52], boldText: true },
    ];
    const subLines = cells.map((c) => (c.sub ? wrap(font, c.sub.toUpperCase(), COLS[0] - 2 * PAD, 6.5) : []));
    const height = Math.max(...cells.map((c, i) => c.lines.length * LINE + subLines[i].length * 8.5)) + 2 * PAD;
    if (y - height < M) { newPage(false); header(); }
    const tint = !v.accepted ? TINT[v.status] : undefined;
    if (tint) page.drawRectangle({ x: M, y: y - height, width: A4.width - 2 * M, height, color: rgb(...tint) });
    let x = M;
    cells.forEach((c, i) => {
      let ty = y - PAD - 7;
      // the document name sits above the value (as on screen); for the field, below it
      if (i > 0 && c.sub) for (const s of subLines[i]) { page.drawText(s, { x: x + PAD, y: ty, size: 6.5, font, color: grey }); ty -= 8.5; }
      for (const l of c.lines) {
        const missing = (i === 1 && !v.source_value) || (i === 2 && !self && !v.target_value);
        page.drawText(l, { x: x + PAD, y: ty, size: SIZE, font: c.boldText ? bold : font,
          color: c.color ? rgb(...c.color) : missing ? grey : ink });
        ty -= LINE;
      }
      if (i === 0 && c.sub) for (const s of subLines[0]) { page.drawText(s, { x: x + PAD, y: ty + 2, size: 6.5, font, color: grey }); ty -= 8.5; }
      x += COLS[i];
    });
    y -= height;
    page.drawLine({ start: { x: M, y }, end: { x: A4.width - M, y }, thickness: 0.5, color: rule });
  };

  newPage(true);
  section("To check", toCheck.length, [0.85, 0.2, 0.3]);
  if (toCheck.length === 0) {
    page!.drawText("Nothing to check - every field matched or was accepted.", { x: M + PAD, y: y - 14, size: 9, font, color: grey });
    y -= 22;
  }
  toCheck.forEach(row);
  section("Matched", matched.length, [0.06, 0.6, 0.4]);
  matched.forEach(row);
  // Footer on every page of the sheet - the skill that made it (Human Work to AI Skills vision).
  for (const pg of made) {
    const w = font.widthOfTextAtSize(FOOTER, 7.5);
    pg.drawText(FOOTER, { x: (A4.width - w) / 2, y: M / 2, size: 7.5, font, color: grey });
  }
  return pages;
}
