/** Finance > Profit & Loss (31 Dec 2026): the statement in the order Indian accounts use (Companies Act, Schedule III),
 *  April to March: the year next to the year before, or every month side by side with the total. Same figures as Income & Expense > Reports: invoices before GST on their
 *  month, expenses on the day they were paid. For our own view - the CA makes the final accounts. */
import { useEffect, useState } from "react";
import { Printer, Scale } from "lucide-react";
import { AppShell } from "../../components/AppShell";
import { Card } from "../../components/ui/Card";
import { Button } from "../../components/ui/Button";
import { Alert, InfoNote } from "../../components/ui/Alert";
import { Tabs } from "../../components/ui/Tabs";
import * as api from "../../api/expenses";
import { apiError } from "../../api/onboardingTemplate";

const fyOf = (d: Date) => d.getFullYear() - (d.getMonth() < 3 ? 1 : 0);
const fyLabel = (y: number) => `${y}-${String((y + 1) % 100).padStart(2, "0")}`;
const FIRST_FY = 2026;
const amount = (n: number) => {
  const s = Math.abs(n).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  return Math.abs(n) < 0.005 ? "–" : n < 0 ? `(${s})` : s;
};
type Figures = { usage: number; services: number; other: number; salary: number; items: Map<string, number> };

function yearOf(r: api.Report, salaryIds: Set<string>): Figures {
  const items = new Map(r.categories.filter((c) => !salaryIds.has(c.id)).map((c) => [c.name, c.amount]));
  return { usage: r.totals.invoiced_usage, services: r.totals.invoiced_other, other: r.totals.income_manual, items,
    salary: r.categories.filter((c) => salaryIds.has(c.id)).reduce((a, c) => a + c.amount, 0) };
}

/** Each month up to this one, from the first that has a figure. */
function monthsOf(r: api.Report, salaryIds: Set<string>): Column[] {
  const today = new Date();
  const now = `${today.getFullYear()}-${String(today.getMonth() + 1).padStart(2, "0")}`;
  const rows = r.months.filter((m) => m.month <= now);
  const first = rows.findIndex((m) => m.invoiced || m.spent);
  return (first < 0 ? rows.slice(-1) : rows.slice(first)).map((m) => {
    const spent = Object.entries(m.by_category);
    return { label: new Date(`${m.month}-01T00:00:00`).toLocaleDateString("en-GB", { month: "short", year: "2-digit" }),
      f: { usage: m.invoiced_usage, services: m.invoiced_other, other: m.income_manual,
        salary: spent.filter(([id]) => salaryIds.has(id)).reduce((a, [, n]) => a + n, 0),
        items: new Map(spent.filter(([id]) => !salaryIds.has(id)).map(([id, n]) => [r.category_names[id] ?? "?", n])) } };
  });
}
type Column = { label: string; f: Figures };

export function ProfitLossPage() {
  const now = fyOf(new Date());
  const [fy, setFy] = useState(now);
  const [view, setView] = useState<"month" | "year">("year");
  const [data, setData] = useState<{ year: Column[]; month: Column[] } | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    let alive = true;
    setData(null); setError("");
    Promise.all([api.getReport(`${fy}-04`, `${fy + 1}-03`), api.getReport(`${fy - 1}-04`, `${fy}-03`), api.listCategories()])
      .then(([a, b, cats]) => {
        const salary = new Set(cats.filter((c) => c.kind === "salary").map((c) => c.id));
        const year = yearOf(a, salary);
        if (alive) setData({ year: [{ label: fyLabel(fy), f: year }, { label: fyLabel(fy - 1), f: yearOf(b, salary) }],
          month: [...monthsOf(a, salary), { label: "Total", f: year }] });
      })
      .catch((e) => alive && setError(apiError(e, "Could not load the statement.")));
    return () => { alive = false; };
  }, [fy]);

  const cols = data?.[view] ?? [];
  const monthly = view === "month";
  const pick = (f: (y: Figures) => number) => cols.map((c) => f(c.f));
  const others = (y: Figures) => [...y.items.values()].reduce((a, n) => a + n, 0);
  const income = (y: Figures) => y.usage + y.services + y.other;
  const spent = (y: Figures) => y.salary + others(y);
  const total = data?.year[0].f;
  const names = [...new Set(cols.flatMap((c) => [...c.f.items.keys()]))]
    .sort((a, b) => (total?.items.get(b) ?? 0) - (total?.items.get(a) ?? 0));
  const width = monthly ? "min-w-28 whitespace-nowrap pl-3" : "w-40";
  const last = (i: number) => monthly && i === cols.length - 1 ? "bg-slate-50 font-semibold" : "";
  // On a narrow screen the months scroll under the names.
  const name = monthly ? "sticky left-0 z-10 bg-white pr-3 print:static" : "";

  const Row = ({ no = "", label, v, kind = "item" }: { no?: string; label: string; v?: number[]; kind?: "head" | "item" | "total" | "profit" }) => (
    <tr className={kind === "total" ? "border-t border-slate-300 font-semibold" : kind === "profit" ? "border-y-2 border-ink bg-slate-50 font-bold" : ""}>
      <td className="w-12 py-2 pl-4 align-top text-slate-500">{no}</td>
      <td className={`py-2 ${name} ${kind === "profit" && monthly ? "!bg-slate-50" : ""} ${kind === "item" ? "pl-4 text-slate-700" : "font-semibold text-ink"}`}>{label}</td>
      {cols.map((c, i) => <td key={c.label} className={`${width} ${last(i)} py-2 pr-4 text-right tabular-nums ${kind === "profit" && v && v[i] < 0 ? "text-rose-600" : "text-ink"}`}>{v ? amount(v[i]) : ""}</td>)}
    </tr>
  );

  return (
    <AppShell title="Profit & Loss" icon={<Scale className="h-6 w-6" />} subtitle="Indian format, April to March, before GST.">
      <style>{`@media print { aside, header { display: none !important; } } ${monthly ? "@page { size: landscape; }" : ""}`}</style>
      <div className="flex flex-col gap-5">
        <div className="flex flex-wrap items-center justify-between gap-3 print:hidden">
          <Tabs value={String(fy)} onChange={(k) => setFy(Number(k))}
            items={Array.from({ length: Math.max(1, now - FIRST_FY + 1) }, (_, i) => now - i).map((y) => ({ key: String(y), label: `FY ${fyLabel(y)}` }))} />
          <div className="flex flex-wrap items-center gap-3">
            <Tabs value={view} onChange={(k) => setView(k as "month" | "year")} items={[{ key: "year", label: "Yearly" }, { key: "month", label: "Monthly" }]} />
            <Button variant="secondary" disabled={!data} onClick={() => window.print()}><Printer className="h-4 w-4" /> Print / PDF</Button>
          </div>
        </div>
        {error && <Alert>{error}</Alert>}
        <Card className="overflow-x-auto px-2 py-5">
          <div className="mb-4 text-center">
            <p className="text-lg font-bold text-ink">Statement of Profit and Loss</p>
            <p className="text-sm text-slate-500">{fy === now ? `1 April ${fy} to today` : `For the year ended 31 March ${fy + 1}`} · in ₹</p>
          </div>
          {!data && !error && <p className="py-8 text-center text-sm text-slate-500">Loading…</p>}
          {data && (
            <table className={`mx-auto w-full text-sm ${monthly ? "print:text-[10px]" : "max-w-3xl"}`}>
              <thead><tr className="border-b-2 border-ink text-left text-ink">
                <th className="py-2 pl-4" /><th className={`py-2 ${name}`}>Particulars</th>
                {cols.map((c, i) => <th key={c.label} className={`py-2 pr-4 text-right ${width} ${last(i)}`}>{c.label}</th>)}
              </tr></thead>
              <tbody>
                <Row no="I" label="Revenue from operations" v={pick((y) => y.usage + y.services)} kind="head" />
                <Row label="Usage invoices" v={pick((y) => y.usage)} />
                <Row label="Other invoices" v={pick((y) => y.services)} />
                <Row no="II" label="Other income" v={pick((y) => y.other)} kind="head" />
                <Row no="III" label="Total income (I + II)" v={pick(income)} kind="total" />
                <Row no="IV" label="Expenses" kind="head" />
                <Row label="Employee benefits expense (salaries)" v={pick((y) => y.salary)} />
                {names.map((n) => <Row key={n} label={n} v={pick((y) => y.items.get(n) ?? 0)} />)}
                <Row label="Total expenses" v={pick(spent)} kind="total" />
                <Row no="V" label="Profit / (loss) before depreciation and tax (III − IV)" v={pick((y) => income(y) - spent(y))} kind="profit" />
              </tbody>
            </table>
          )}
        </Card>
        <InfoNote>
          Invoices count in their month, before GST. Expenses count on the day they were paid. Depreciation, tax and this
          month's usage that is not invoiced yet are not in it. This is for our own view; the CA makes the final accounts.
        </InfoNote>
      </div>
    </AppShell>
  );
}
