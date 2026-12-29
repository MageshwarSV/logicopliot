/** The DSR as the customer gets it, sheet by sheet. A cell can be typed in: what is typed wins over what is read and
 *  stays until it is emptied. */
import { useState } from "react";
import { Card } from "../../../components/ui/Card";
import { DataTable, type Column } from "../../../components/ui/DataTable";
import { Pill } from "../../../components/ui/StatusBadge";
import { Tabs } from "../../../components/ui/Tabs";
import * as api from "../../../api/dsr";
import { apiError } from "../../../api/onboardingTemplate";
import { formatDateTime } from "../../../utils/dateTime";

function Cell({ shown, typed, label, onSave }: { shown: string; typed: boolean; label: string; onSave: (v: string) => Promise<void> }) {
  const [text, setText] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const save = async () => {
    if (text === null || busy) return;
    if (text.trim() !== shown) {
      setBusy(true);
      try { await onSave(text); } finally { setBusy(false); }
    }
    setText(null);
  };
  if (text !== null) {
    return (
      <input autoFocus aria-label={label} value={text} disabled={busy} onChange={(e) => setText(e.target.value)} onBlur={() => void save()}
        onKeyDown={(e) => { if (e.key === "Enter") void save(); if (e.key === "Escape") setText(null); }}
        className="w-44 rounded-lg border border-brand-500 bg-white px-2 py-1 text-sm text-ink outline-none focus:ring-2 focus:ring-brand-500/30" />
    );
  }
  return (
    <button type="button" onClick={() => setText(shown)} aria-label={`${label}: ${shown || "empty"}. Type a value`}
      title={typed ? `${shown}\nTyped by your team - empty it to use the value that is read.` : shown || "Click to type"}
      className={`block min-h-6 min-w-16 max-w-64 truncate rounded px-1.5 py-0.5 text-left hover:bg-brand-50 ${typed ? "bg-violet-50 font-medium text-violet-700" : "text-slate-700"}`}>
      {shown}
    </button>
  );
}

export function ReportTab({ dsr, onChanged, onError }: { dsr: api.DsrDetail; onChanged: () => Promise<void>; onError: (s: string) => void }) {
  const [name, setName] = useState("");
  const sheet = dsr.sheets.find((s) => s.name === name) ?? dsr.sheets[0];
  const editable = new Set(dsr.editable);
  const jobs = new Map(dsr.jobs.map((j) => [j.ref, j]));
  if (!sheet) return null;
  const save = async (job: string, column: string, value: string) => {
    try { await api.typeCell(dsr.profile.id ?? "", job, column, value); await onChanged(); }
    catch (e) { onError(apiError(e, "Could not save the value.")); }
  };
  const read: Column<api.DsrRow> = {
    header: "_read", headerNode: "Read from the ERP",
    render: (r) => {
      const j = jobs.get(String(r.ref));
      if (j?.read_error) return <span title={j.read_error}><Pill tone="rose">Last read failed</Pill></span>;
      return j?.read_at ? <span className="text-xs text-slate-500">{formatDateTime(j.read_at)}</span> : <Pill>Not read yet</Pill>;
    },
  };
  const columns: Column<api.DsrRow>[] = sheet.columns.map((key) => ({
    header: key, headerNode: sheet.heads[key], className: "py-1.5",
    render: (r) => {
      const job = String(r.ref), shown = r[key] == null ? "" : String(r[key]);
      if (!editable.has(key)) return <span className={key === "ref" ? "font-mono text-xs" : ""}>{shown}</span>;
      return <Cell shown={shown} typed={Boolean(dsr.typed[job]?.[key])} label={`${job} ${sheet.heads[key].trim()}`} onSave={(v) => save(job, key, v)} />;
    },
  }));
  return (
    <Card className="p-5">
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <Tabs value={sheet.name} onChange={setName} items={dsr.sheets.map((s) => ({ key: s.name, label: s.name, count: s.rows.length }))} />
        <p className="flex items-center gap-2 text-sm text-slate-500">Click a cell to type in it. <Pill tone="violet">Typed</Pill> values stay when the ERP is read again.</p>
      </div>
      <DataTable rows={sheet.rows} keyFor={(r) => String(r.ref)} columns={[...columns, read]} emptyMessage="No jobs on this sheet." />
    </Card>
  );
}
