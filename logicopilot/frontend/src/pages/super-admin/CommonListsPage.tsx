import { useCallback, useEffect, useRef, useState } from "react";
import axios from "axios";
import { AppShell } from "../../components/AppShell";
import { Card } from "../../components/ui/Card";
import { Button } from "../../components/ui/Button";
import { Alert, InfoNote } from "../../components/ui/Alert";
import { Modal } from "../../components/ui/Modal";
import { Tabs } from "../../components/ui/Tabs";
import { Pagination } from "../../components/ui/Pagination";
import { DownloadIcon, SearchIcon, UploadIcon } from "../../components/ui/icons";
import { FIELD_CLASS, OUTLINE_BTN } from "../../components/tenant-admin/masterDataUi";
import { formatDateTime } from "../../utils/dateTime";
import * as api from "../../api/commonLists";
import type { CommonList, CommonRow, ListChange, ListPreview, TemplateCompare } from "../../api/commonLists";

const PAGE_SIZE = 25;
const COLUMNS = ["code", "name", "extra", "note"] as const;

function errorText(err: unknown, fallback: string): string {
  const detail = axios.isAxiosError(err) ? err.response?.data?.detail : null;
  return typeof detail === "string" ? detail : fallback;
}

/** Super Admin > Platform Master Data > Common Lists: port, customs house, unit, currency ... codes
 *  once for every customer. Built and compared here first; no job or template reads them yet. */
export function CommonListsPage() {
  const [lists, setLists] = useState<CommonList[] | null>(null);
  const [key, setKey] = useState("ports_sea");
  const [tab, setTab] = useState("codes");
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [version, setVersion] = useState(0);
  const [busy, setBusy] = useState<"templates" | "file" | "save" | null>(null);
  const [pending, setPending] = useState<{ file: File | null; preview: ListPreview } | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);

  const fail = useCallback((err: unknown, fallback: string) => setError(errorText(err, fallback)), []);

  useEffect(() => {
    api.getLists().then(setLists).catch((e) => fail(e, "Could not load the lists."));
  }, [version, fail]);

  const list = lists?.find((l) => l.key === key);

  async function show(file: File | null) {
    if (fileRef.current) fileRef.current.value = "";
    setError(null);
    setNotice(null);
    setBusy(file ? "file" : "templates");
    try {
      setPending({ file, preview: await api.updateList(key, file, false) });
    } catch (err) {
      fail(err, "Could not read that.");
    } finally {
      setBusy(null);
    }
  }

  async function save() {
    if (!pending) return;
    setBusy("save");
    try {
      const r = await api.updateList(key, pending.file, true);
      setNotice(`${list?.title}: ${r.added.toLocaleString()} added, ${r.changed.toLocaleString()} changed, ${r.deactivated.toLocaleString()} made inactive.`);
      setPending(null);
      setVersion((v) => v + 1);
    } catch (err) {
      setPending(null);
      fail(err, "Could not save the list.");
    } finally {
      setBusy(null);
    }
  }

  const p = pending?.preview;

  return (
    <AppShell title="Common Lists" subtitle="Codes that are the same for every customer. Jobs still use each template's own copy.">
      <div className="flex flex-col gap-4">
        {error && <Alert>{error}</Alert>}
        {notice && <InfoNote>{notice}</InfoNote>}

        <div className="grid gap-4 md:grid-cols-[14rem_minmax(0,1fr)]">
          <Card className="h-fit p-2">
            <nav aria-label="Lists" className="grid grid-cols-2 gap-0.5 md:grid-cols-1">
              {!lists && <p className="px-3 py-2 text-sm text-slate-500">Loading…</p>}
              {lists?.map((l) => (
                <button key={l.key} type="button" aria-current={l.key === key ? "true" : undefined}
                  onClick={() => { setKey(l.key); setTab("codes"); setError(null); setNotice(null); }}
                  className={`flex items-center justify-between gap-2 rounded-lg px-3 py-2 text-left text-sm ${l.key === key
                    ? "bg-brand-50 font-semibold text-brand-700 dark:bg-brand-500/10 dark:text-brand-300"
                    : "text-slate-700 hover:bg-slate-50 dark:text-slate-300 dark:hover:bg-slate-800"}`}>
                  <span>{l.title}</span>
                  <span className="text-xs font-normal text-slate-500 dark:text-slate-400">{l.active ? l.active.toLocaleString() : "Empty"}</span>
                </button>
              ))}
            </nav>
          </Card>

          {list && (
            <div className="flex min-w-0 flex-col gap-4">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div>
                  <h2 className="text-lg font-semibold text-slate-900 dark:text-slate-50">{list.title}</h2>
                  {list.about && <p className="text-sm text-slate-500 dark:text-slate-400">{list.about}</p>}
                </div>
                <div className="flex flex-wrap gap-2">
                  <button type="button" className={OUTLINE_BTN} disabled={!list.active}
                    onClick={() => void api.downloadList(key).catch((e) => fail(e, "Could not download."))}>
                    <DownloadIcon className="h-4 w-4" /> Download
                  </button>
                  <button type="button" className={OUTLINE_BTN} disabled={!!busy} onClick={() => fileRef.current?.click()}>
                    <UploadIcon className="h-4 w-4" /> {busy === "file" ? "Reading…" : "Upload file"}
                  </button>
                  <Button size="sm" className="px-4 py-2" isLoading={busy === "templates"} disabled={!!busy} onClick={() => void show(null)}>
                    {list.in_templates ? "Fill from templates" : "Fill built-in list"}
                  </Button>
                  <input ref={fileRef} type="file" accept=".xlsx,.xlsm,.csv" className="hidden" aria-label="List file"
                    onChange={(e) => { const f = e.target.files?.[0]; if (f) void show(f); }} />
                </div>
              </div>

              <Tabs value={tab} onChange={setTab} items={[
                { key: "codes", label: "Codes" },
                ...(list.in_templates ? [{ key: "compare", label: "Compare with templates" }] : []),
                { key: "history", label: "History" },
              ]} />

              {tab === "codes" && <Codes key={`${key}-${version}`} list={list} onError={fail} />}
              {tab === "compare" && <Compare key={`${key}-${version}`} list={list} onError={fail} />}
              {tab === "history" && <History key={`${key}-${version}`} list={list} onError={fail} />}
            </div>
          )}
        </div>
      </div>

      <Modal open={!!pending} onClose={() => { if (busy !== "save") setPending(null); }} title={`Check before saving: ${list?.title ?? ""}`} maxWidth="max-w-2xl">
        {p && (
          <div className="flex flex-col gap-4 text-sm text-slate-700 dark:text-slate-300">
            <p>
              {pending?.file ? <><b>{pending.file.name}</b> replaces the list. A code missing from it becomes inactive, never deleted.</>
                : "New codes are added. Nothing is removed, and no template is changed."}
            </p>
            <dl className="grid grid-cols-2 gap-2 sm:grid-cols-4">
              {([["New", p.added], ["Changed", p.changed], ["Back to active", p.reactivated], ["Become inactive", p.deactivated]] as const).map(([label, n]) => (
                <div key={label} className="rounded-lg border border-slate-200 px-3 py-2 dark:border-slate-700">
                  <dt className="text-xs text-slate-500 dark:text-slate-400">{label}</dt>
                  <dd className="text-lg font-semibold text-slate-900 dark:text-slate-50">{n.toLocaleString()}</dd>
                </div>
              ))}
            </dl>
            {p.large_removal && <Alert>This file would make {p.deactivated.toLocaleString()} of {p.active_now.toLocaleString()} codes inactive. Check that it is the full list.</Alert>}
            {p.skipped > 0 && (
              <div>
                <p className="font-medium">{p.skipped.toLocaleString()} left out:</p>
                <ul className="mt-1 max-h-40 list-disc overflow-y-auto pl-5 text-xs">
                  {p.examples_skipped.map((s, i) => <li key={i}>{s.value}: {s.reason}</li>)}
                </ul>
              </div>
            )}
            {p.examples_added.length > 0 && <p className="text-xs"><b>New, for example:</b> {p.examples_added.slice(0, 5).join("; ")}</p>}
            {p.examples_deactivated.length > 0 && <p className="text-xs"><b>Become inactive, for example:</b> {p.examples_deactivated.slice(0, 5).join("; ")}</p>}
            <div className="flex justify-end gap-2">
              <Button variant="ghost" disabled={busy === "save"} onClick={() => setPending(null)}>Cancel</Button>
              <Button isLoading={busy === "save"} disabled={!(p.added + p.changed + p.reactivated + p.deactivated)} onClick={() => void save()}>
                {p.added + p.changed + p.reactivated + p.deactivated ? "Save the list" : "Nothing to change"}
              </Button>
            </div>
          </div>
        )}
      </Modal>
    </AppShell>
  );
}

type PartProps = { list: CommonList; onError: (err: unknown, fallback: string) => void };
const TH = "px-4 py-3 font-semibold";
const TD = "px-4 py-2.5 align-top";
const HEAD = "bg-slate-50 text-slate-600 dark:bg-slate-800/50 dark:text-slate-300";
const BODY = "divide-y divide-slate-100 text-slate-700 dark:divide-slate-800 dark:text-slate-300";

function Codes({ list, onError }: PartProps) {
  const [search, setSearch] = useState("");
  const [query, setQuery] = useState("");
  const [inactive, setInactive] = useState(false);
  const [page, setPage] = useState(1);
  const [data, setData] = useState<{ total: number; rows: CommonRow[] } | null>(null);

  useEffect(() => {
    const t = window.setTimeout(() => { setQuery(search.trim()); setPage(1); }, 300);
    return () => window.clearTimeout(t);
  }, [search]);

  useEffect(() => {
    let live = true;
    api.searchList(list.key, { q: query || undefined, include_inactive: inactive, page, page_size: PAGE_SIZE })
      .then((d) => { if (live) setData(d); }).catch((e) => { if (live) onError(e, "Could not load the codes."); });
    return () => { live = false; };
  }, [list.key, query, inactive, page, onError]);

  const shown = COLUMNS.slice(0, list.headers.length);
  return (
    <Card className="overflow-hidden">
      <div className="flex flex-wrap items-center justify-between gap-3 px-4 py-3">
        <div className="relative">
          <SearchIcon className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
          <input type="search" value={search} onChange={(e) => setSearch(e.target.value)} aria-label={`Search ${list.title}`}
            placeholder="Code or name…" className={`${FIELD_CLASS} w-72 pl-9`} />
        </div>
        {list.inactive > 0 && (
          <label className="flex items-center gap-2 text-sm text-slate-600 dark:text-slate-300">
            <input type="checkbox" checked={inactive} onChange={(e) => { setInactive(e.target.checked); setPage(1); }} />
            Show inactive ({list.inactive.toLocaleString()})
          </label>
        )}
      </div>
      <div className="overflow-x-auto">
        <table className="w-full text-left text-sm">
          <thead className={HEAD}>
            <tr>{list.headers.map((h) => <th key={h} className={TH}>{h}</th>)}<th className={TH}>Came from</th></tr>
          </thead>
          <tbody className={BODY}>
            {(!data || data.rows.length === 0) && (
              <tr><td colSpan={shown.length + 1} className="py-12 text-center text-slate-500">
                {!data ? "Loading…" : query ? "No code matches this search." : "This list is empty. Fill it from the templates or upload a file."}
              </td></tr>
            )}
            {data?.rows.map((r) => (
              <tr key={r.id} className={r.is_active ? "" : "opacity-60"}>
                {shown.map((c) => <td key={c} className={`${TD} ${c === "code" ? "font-semibold" : ""}`}>{r[c] || "—"}</td>)}
                <td className={`${TD} text-slate-500 dark:text-slate-400`}>{r.source}{r.is_active ? "" : " (inactive)"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {data && data.total > PAGE_SIZE && (
        <div className="px-4 pb-4"><Pagination page={page} pageSize={PAGE_SIZE} total={data.total} onPageChange={setPage} noun="codes" showEnds /></div>
      )}
    </Card>
  );
}

function Compare({ list, onError }: PartProps) {
  const [rows, setRows] = useState<TemplateCompare[] | null>(null);
  useEffect(() => {
    let live = true;
    if (list.active) api.compareTemplates(list.key).then((r) => { if (live) setRows(r); }).catch((e) => { if (live) onError(e, "Could not compare."); });
    return () => { live = false; };
  }, [list.key, list.active, onError]);

  if (!list.active) return <Card className="p-6 text-sm text-slate-500">Fill this list first, then compare.</Card>;
  return (
    <Card className="overflow-x-auto">
      <table className="w-full text-left text-sm">
        <thead className={HEAD}>
          <tr>{["Template", "Field", "Same", "Only in template", "Only in common list", "Name differs"].map((h) => <th key={h} className={TH}>{h}</th>)}</tr>
        </thead>
        <tbody className={BODY}>
          {!rows?.length && <tr><td colSpan={6} className="py-12 text-center text-slate-500">{rows ? "No approved template carries this list." : "Comparing…"}</td></tr>}
          {rows?.map((r, i) => (
            <tr key={i}>
              <td className={TD}><span className="font-medium text-slate-900 dark:text-slate-50">{r.template}</span><br /><span className="text-xs text-slate-500 dark:text-slate-400">{r.tenant}</span></td>
              <td className={TD}>{r.field}</td>
              <td className={TD}>{r.same.toLocaleString()} of {r.rows.toLocaleString()}</td>
              <td className={TD}><Examples n={r.only_template} items={r.examples_only_template} warn /></td>
              <td className={TD}><Examples n={r.only_common} items={r.examples_only_common} /></td>
              <td className={TD}><Examples n={r.name_differs} items={r.examples_name_differs} /></td>
            </tr>
          ))}
        </tbody>
      </table>
    </Card>
  );
}

function Examples({ n, items, warn = false }: { n: number; items: string[]; warn?: boolean }) {
  if (!n) return <span className="text-slate-500">0</span>;
  return (
    <details className="max-w-xs">
      <summary className={`cursor-pointer font-medium ${warn ? "text-amber-700 dark:text-amber-300" : ""}`}>{n.toLocaleString()}</summary>
      <ul className="mt-1 space-y-0.5 text-xs">{items.map((t, i) => <li key={i}>{t}</li>)}{n > items.length && <li>and {(n - items.length).toLocaleString()} more</li>}</ul>
    </details>
  );
}

function History({ list, onError }: PartProps) {
  const [rows, setRows] = useState<ListChange[] | null>(null);
  useEffect(() => {
    let live = true;
    api.getHistory(list.key).then((r) => { if (live) setRows(r); }).catch((e) => { if (live) onError(e, "Could not load the history."); });
    return () => { live = false; };
  }, [list.key, onError]);
  return (
    <Card className="overflow-x-auto">
      <table className="w-full text-left text-sm">
        <thead className={HEAD}><tr>{["When", "From", "By", "Added", "Changed", "Inactive", "Left out"].map((h) => <th key={h} className={TH}>{h}</th>)}</tr></thead>
        <tbody className={BODY}>
          {!rows?.length && <tr><td colSpan={7} className="py-12 text-center text-slate-500">{rows ? "Nothing saved yet." : "Loading…"}</td></tr>}
          {rows?.map((c) => (
            <tr key={c.id}>
              <td className={TD}>{c.at ? formatDateTime(c.at, { year: true }) : "—"}</td><td className={TD}>{c.source}</td><td className={TD}>{c.by ?? "—"}</td>
              {[c.added, c.changed, c.deactivated, c.skipped].map((n, i) => <td key={i} className={TD}>{n.toLocaleString()}</td>)}
            </tr>
          ))}
        </tbody>
      </table>
    </Card>
  );
}
