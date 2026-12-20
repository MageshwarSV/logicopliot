/**
 * The customs Branch Sl. No. inside an ERP branch name - the same rules as the backend's
 * app/core/party_standard.py branch_sl_no: "CHENGALPATTU (0)" -> "0", "BRANCH # 12" -> "12",
 * "15 - TUMKUR" -> "15", "33" -> "33". "" when the name carries no number ("ORAGADAM") - then the
 * number is simply not known, never guessed.
 */
const PATTERNS = [/\((\d+)\)\s*$/, /^\s*branch\s*#?\s*(\d+)\s*$/i, /^\s*(\d+)\s*-\s*\S/, /^\s*(\d+)\s*$/, /\bBR\s*-?\s*(\d+)\s*$/i];

export function branchSlNo(branch: string | null | undefined): string {
  const text = String(branch ?? "").split(/\s+/).filter(Boolean).join(" ");
  for (const p of PATTERNS) {
    const m = text.match(p);
    if (m) return String(Number(m[1]));
  }
  return "";
}
