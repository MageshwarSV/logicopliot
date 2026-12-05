/** Quick job-date ranges for report pages, in the browser's local (India) dates; weeks start on Monday. */
export const DATE_PRESETS = [["today", "Today"], ["yesterday", "Yesterday"], ["this_week", "This Week"], ["last_week", "Last Week"],
  ["this_month", "This Month"], ["last_month", "Last Month"], ["custom", "Custom"]] as const;

/** [from, to] as YYYY-MM-DD for a preset key; null for "custom". */
export function presetRange(key: string): [string, string] | null {
  const iso = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
  const t = new Date(); t.setHours(0, 0, 0, 0);
  const add = (d: Date, n: number) => { const x = new Date(d); x.setDate(x.getDate() + n); return x; };
  const monday = add(t, -((t.getDay() + 6) % 7));
  switch (key) {
    case "today": return [iso(t), iso(t)];
    case "yesterday": return [iso(add(t, -1)), iso(add(t, -1))];
    case "this_week": return [iso(monday), iso(t)];
    case "last_week": return [iso(add(monday, -7)), iso(add(monday, -1))];
    case "this_month": return [iso(new Date(t.getFullYear(), t.getMonth(), 1)), iso(t)];
    case "last_month": return [iso(new Date(t.getFullYear(), t.getMonth() - 1, 1)), iso(new Date(t.getFullYear(), t.getMonth(), 0))];
    default: return null;
  }
}
