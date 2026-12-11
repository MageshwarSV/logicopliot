/** Import leads (collecting agent, the Customs licence PDF, a pasted list) and the phone app /
 * notifications page - carried over from the first Sales portal (2026-12-05) onto components/ui. */
import { useCallback, useEffect, useMemo, useState } from "react";
import { CheckCircle2, Search, Upload } from "lucide-react";
import { useAuth } from "../../auth/useAuth";
import * as S from "../../api/sales";
import { Button } from "../../components/ui/Button";
import { Input } from "../../components/ui/Input";
import { Pill } from "../../components/ui/StatusBadge";
import { ErrorText, Section, TextArea, apiError, istDateTime, useLoad } from "./crm";
import * as Pwa from "./salesPwa";

const IMPORT_COLS = ["company", "phone", "contact_name", "area", "address", "email", "website", "cb_license",
  "contact_role", "city", "erp", "jobs_month", "interest", "referred_by", "notes"] as const;

/** One line a lead: tab (from Excel), | or comma separated. A first line naming the columns is the header. */
function parseList(text: string): S.LeadIn[] {
  const lines = text.split(/\r?\n/).map((l) => l.trim()).filter(Boolean);
  if (!lines.length) return [];
  const sep = lines[0].includes("\t") ? "\t" : lines[0].includes("|") ? "|" : ",";
  const split = (l: string) => l.split(sep).map((c) => c.trim().replace(/^"|"$/g, ""));
  let cols: string[] = [...IMPORT_COLS];
  const first = split(lines[0]).map((c) => c.toLowerCase().replace(/\s+/g, "_"));
  if (first.includes("company")) { cols = first; lines.shift(); }
  return lines.map((l) => {
    const cells = split(l);
    const row: Record<string, string> = {};
    cols.forEach((c, i) => { if ((IMPORT_COLS as readonly string[]).includes(c) && cells[i]) row[c] = cells[i]; });
    const jobs = Number((row.jobs_month ?? "").replace(/\D/g, ""));
    const interest = (row.interest ?? "").toLowerCase();
    const { jobs_month: _j, interest: _i, ...rest } = row;
    return { ...rest, company: row.company ?? "", phone: row.phone ?? "", ...(jobs ? { jobs_month: jobs } : {}),
             ...(["hot", "warm", "cold"].includes(interest) ? { interest } : {}) };
  }).filter((r) => r.company);
}

export function ImportPage() {
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<Awaited<ReturnType<typeof S.importLeads>> | null>(null);
  const [error, setError] = useState<string | null>(null);
  const rows = useMemo(() => parseList(text), [text]);
  async function go() {
    setBusy(true); setError(null);
    try { setResult(await S.importLeads(rows)); setText(""); } catch (e) { setError(apiError(e, "Import failed.")); } finally { setBusy(false); }
  }
  return (
    <div className="mx-auto max-w-4xl space-y-5">
      <p className="text-sm text-slate-600">Imported leads arrive unassigned: a manager assigns them, or the first salesperson to act on one owns it.</p>
      <CollectCard />
      <LicencePdfCard />
      <Section title="Paste a list">
        <p className="mb-3 text-sm text-slate-600">
          Columns, in this order or named in a first header line: <span className="break-words font-mono text-xs text-slate-800">{IMPORT_COLS.join(", ")}</span>.
          A company or phone we already have is not added again; it only gets the details it was missing.
        </p>
        <TextArea label="Rows" className="font-mono" rows={10} value={text} onChange={(e) => setText(e.target.value)}
                  placeholder={"company | phone | contact_name | area | notes\nSri Murugan Logistics | 9840012345 | Mr. Kumar | Parrys | asked to call Tuesday"} />
        <Button className="mt-3" isLoading={busy} disabled={rows.length === 0} onClick={() => void go()}>
          <span className="inline-flex items-center gap-2"><Upload className="h-4 w-4" />Import {rows.length} lead{rows.length === 1 ? "" : "s"}</span>
        </Button>
        <div className="mt-3 space-y-2">
          <ErrorText msg={error} />
          {result && (
            <div className="rounded-lg bg-emerald-50 px-3.5 py-2.5 text-sm text-emerald-800">
              <b>{result.added}</b> added, <b>{result.updated}</b> filled in, <b>{result.skipped}</b> already there.
              {result.skipped_list.slice(0, 20).map((s, i) => <div key={i} className="text-xs text-emerald-700">{s.company} = {s.same_as}</div>)}
            </div>
          )}
        </div>
      </Section>
    </div>
  );
}

function LicencePdfCard() {
  const [rows, setRows] = useState<S.LeadIn[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);
  async function read(file: File | undefined) {
    if (!file) return;
    setBusy(true); setError(null); setDone(null); setRows(null);
    try { setRows((await S.parseLicencePdf(file)).rows); } catch (e) { setError(apiError(e, "Could not read the PDF.")); } finally { setBusy(false); }
  }
  async function save() {
    if (!rows) return;
    setBusy(true); setError(null);
    try {
      const out = await S.importLeads(rows, "import");
      setDone(`${out.added} added, ${out.updated} filled in (licence numbers), ${out.skipped} already there.`);
      setRows(null);
    } catch (e) { setError(apiError(e, "Import failed.")); } finally { setBusy(false); }
  }
  return (
    <Section title="Customs licence list (PDF)">
      <p className="text-sm text-slate-600">Upload the Chennai Customs list of licensed customs brokers. Every broker on it becomes a lead with its licence number; brokers we already have get the licence number added.</p>
      <label className="mt-3 inline-flex cursor-pointer items-center gap-2 rounded-xl border border-slate-200 bg-white px-4 py-2.5 text-sm font-medium text-slate-700 hover:bg-slate-50">
        <Upload className="h-4 w-4" />{busy ? "Reading…" : "Choose the PDF"}
        <input type="file" accept="application/pdf,.pdf" className="sr-only" disabled={busy} onChange={(e) => { void read(e.target.files?.[0]); e.target.value = ""; }} />
      </label>
      <div className="mt-3 space-y-3">
        <ErrorText msg={error} />
        {done && <p className="rounded-lg bg-emerald-50 px-3.5 py-2.5 text-sm text-emerald-800">{done}</p>}
        {rows && (
          <>
            <p className="text-sm text-slate-700">Found <b>{rows.length}</b> brokers. Check the first few:</p>
            <ul className="divide-y divide-slate-100 rounded-xl border border-slate-100">
              {rows.slice(0, 8).map((r, i) => (
                <li key={i} className="px-3 py-2 text-sm"><div className="font-medium text-ink">{r.company}</div>
                  <div className="truncate text-xs text-slate-500">{[r.cb_license, r.address, r.phone].filter(Boolean).join(" · ")}</div></li>
              ))}
            </ul>
            <Button isLoading={busy} onClick={() => void save()}>Import {rows.length} brokers</Button>
          </>
        )}
      </div>
    </Section>
  );
}

/** The collecting agent: OpenStreetMap / Google Maps listings + company websites -> leads.
 * Everyone sees the runs; only the Super Admin starts one (it spends Google credit). */
function CollectCard() {
  const { user } = useAuth();
  const { data, error, reload } = useLoad(S.getCollect);
  const [areas, setAreas] = useState<string[] | null>(null);
  const [cap, setCap] = useState(0);
  const [useGoogle, setUseGoogle] = useState(true);
  const [useOsm, setUseOsm] = useState(true);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const running = data?.runs.some((r) => r.status === "running");
  useEffect(() => { if (!running) return; const t = setInterval(reload, 4000); return () => clearInterval(t); }, [running, reload]);
  if (error) return <ErrorText msg={error} />;
  if (!data) return null;
  const chosen = areas ?? data.areas;
  const googleOk = data.configured && data.left_this_month > 0;
  const perRun = Math.min(data.max_searches, data.left_this_month);
  const max = Math.min(cap || perRun, perRun);
  const google = useGoogle && googleOk;
  const sources = [google && "google", useOsm && "osm"].filter(Boolean) as string[];
  async function start() {
    setBusy(true); setMsg(null);
    try { await S.startCollect({ areas: chosen, terms: data!.terms, max_searches: max, sources }); reload(); }
    catch (e) { setMsg(apiError(e, "Could not start.")); } finally { setBusy(false); }
  }
  return (
    <Section title="Collect brokers automatically">
      <p className="text-sm text-slate-600">Finds customs brokers and CHAs in Chennai, reads their own websites for email, phone, services and licence number, and adds them as New leads. Firms we already have only get their missing details. Free sources only.</p>
      {user?.role === "super_admin" && (
        <div className="mt-4 space-y-4">
          <div className="space-y-2">
            <Check on={google} disabled={!googleOk} onChange={() => setUseGoogle(!useGoogle)} title="Google Maps listings"
              sub={!data.configured ? "Off: the Google key is not set on this server." : `${data.left_this_month} of ${data.monthly_limit} free searches left this month. Never goes past the free amount.`} />
            <Check on={useOsm} onChange={() => setUseOsm(!useOsm)} title="OpenStreetMap" sub="Free open map data for all of Chennai. Fewer brokers than Google. © OpenStreetMap contributors." />
          </div>
          {google && (
            <>
              <div>
                <div className="mb-1.5 flex items-center justify-between">
                  <span className="text-sm font-medium text-slate-700">Google Maps areas ({chosen.length})</span>
                  <Button size="sm" variant="ghost" onClick={() => setAreas(chosen.length === data.areas.length ? [] : data.areas)}>{chosen.length === data.areas.length ? "Clear" : "All"}</Button>
                </div>
                <div className="flex flex-wrap gap-2">
                  {data.areas.map((a) => (
                    <label key={a} className={`inline-flex cursor-pointer items-center gap-1.5 rounded-lg border px-2.5 py-1 text-sm ${chosen.includes(a) ? "border-brand-300 bg-brand-50 text-brand-700" : "border-slate-200 text-slate-600"}`}>
                      <input type="checkbox" className="sr-only" checked={chosen.includes(a)} onChange={() => setAreas(chosen.includes(a) ? chosen.filter((x) => x !== a) : [...chosen, a])} />{a}
                    </label>
                  ))}
                </div>
              </div>
              <Input label={`Stop after this many Google searches (most ${perRun})`} inputMode="numeric" value={String(max)}
                     onChange={(e) => setCap(Math.min(perRun, Number(e.target.value.replace(/\D/g, "")) || 0))} />
            </>
          )}
          <ErrorText msg={msg} />
          <Button isLoading={busy} disabled={running || sources.length === 0 || (google && (chosen.length === 0 || max < 1))} onClick={() => void start()}>
            <span className="inline-flex items-center gap-2"><Search className="h-4 w-4" />{running ? "Collecting…" : "Collect now"}</span>
          </Button>
        </div>
      )}
      {data.runs.length > 0 && (
        <ul className="mt-5 space-y-2">
          {data.runs.map((r) => (
            <li key={r.id} className="rounded-xl bg-slate-50 p-3 text-sm">
              <div className="flex items-center justify-between gap-2">
                <span className="font-medium text-ink">{istDateTime(r.started_at)} · {r.started_by}</span>
                <Pill tone={r.status === "done" ? "emerald" : r.status === "failed" ? "rose" : "brand"}>{r.status}</Pill>
              </div>
              <div className="mt-1 text-slate-600">
                {(r.sources ?? []).map((x) => (x === "osm" ? "OpenStreetMap" : "Google")).join(" + ")} · {r.searches} searches · {r.found} found · {r.websites_checked} websites · <b>{r.added} added</b> · {r.updated} filled in · {r.skipped} already there
              </div>
              {r.error && <div className="mt-1 text-rose-700">{r.error}</div>}
              {r.status === "running" && r.log.length > 0 && <div className="mt-1 text-xs text-slate-500">{r.log.at(-1)}</div>}
            </li>
          ))}
        </ul>
      )}
    </Section>
  );
}

function Check({ on, disabled, onChange, title, sub }: { on: boolean; disabled?: boolean; onChange: () => void; title: string; sub: string }) {
  return (
    <label className={`flex cursor-pointer items-start gap-3 rounded-xl border p-3 ${on ? "border-brand-300 bg-brand-50" : "border-slate-200 bg-white"} ${disabled ? "opacity-60" : ""}`}>
      <input type="checkbox" className="mt-0.5 h-4 w-4 accent-brand-600" checked={on} disabled={disabled} onChange={onChange} />
      <span className="min-w-0"><span className="block text-sm font-semibold text-ink">{title}</span><span className="block text-xs text-slate-500">{sub}</span></span>
    </label>
  );
}

/** The phone app and its notifications (app/core/sales_push.py). */
export function NotificationsPage() {
  const [, force] = useState(0);
  const [status, setStatus] = useState<S.PushStatus | null>(null);
  const [on, setOn] = useState(false);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const installed = Pwa.isInstalled();
  const ios = Pwa.isIos();
  const refresh = useCallback(async () => {
    const sub = await Pwa.currentSub().catch(() => null);
    const st = await S.getPush(sub?.endpoint ?? "").catch(() => null);
    setStatus(st);
    setOn(!!sub && !!st?.this_phone);
  }, []);
  useEffect(() => { void refresh(); return Pwa.onPwaChange(() => force((n) => n + 1)); }, [refresh]);
  const run = async (f: () => Promise<void>, ok: string) => {
    setBusy(true); setMsg(null);
    try { await f(); setMsg({ ok: true, text: ok }); }
    catch (e) { setMsg({ ok: false, text: e instanceof Error && !("isAxiosError" in e) ? e.message : apiError(e, "Something went wrong.") }); }
    setBusy(false);
    void refresh();
  };
  return (
    <div className="mx-auto max-w-2xl space-y-5">
      <Section title="The phone app">
        {installed ? <p className="flex items-center gap-2 text-sm text-emerald-700"><CheckCircle2 className="h-5 w-5" />Installed - you are using the app.</p>
          : Pwa.canInstall() ? <Button isLoading={busy} onClick={() => void run(async () => { if (!(await Pwa.install())) throw new Error("Not installed."); }, "Installed. Open it from your home screen.")}>Install the app</Button>
          : ios ? (
            <ol className="list-decimal space-y-1 pl-5 text-sm text-slate-700">
              <li>Open this page in <b>Safari</b>.</li><li>Tap <b>Share</b> (square with an arrow).</li>
              <li>Tap <b>Add to Home Screen</b>, then <b>Add</b>.</li><li>Open the app from the home screen and turn on notifications there.</li>
            </ol>)
          : <p className="text-sm text-slate-700">Open the browser menu (⋮) and tap <b>Install app</b> or <b>Add to Home screen</b>.</p>}
      </Section>
      <Section title="Notifications">
        <p className="mb-3 text-sm text-slate-600">A 9:00 morning summary, 30 minutes before your demos, when a follow-up is due, when a lead or demo is given to you, and website demo requests.</p>
        {status && !status.configured ? <p className="rounded-lg bg-amber-50 px-3.5 py-2.5 text-sm text-amber-800">Not set up on the server yet - ask the admin.</p>
          : ios && !installed ? <p className="text-sm text-slate-600">On iPhone, notifications work inside the installed app. Add it to the Home Screen first.</p>
          : !Pwa.pushSupported() ? <p className="text-sm text-slate-600">This browser cannot show notifications. Use Chrome on Android or the installed app on iPhone.</p>
          : on ? (
            <div className="flex flex-wrap gap-2">
              <Button isLoading={busy} onClick={() => void run(Pwa.sendTest, "Sent. Tap it - it should open Demos.")}>Send a test</Button>
              <Button variant="secondary" disabled={busy} onClick={() => void run(Pwa.turnOff, "Notifications off on this device.")}>Turn off</Button>
            </div>)
          : <Button isLoading={busy} disabled={!status} onClick={() => void run(() => Pwa.turnOn(status!.public_key), "Notifications on. Send a test to check.")}>Turn on notifications</Button>}
        {status && status.phones > 0 && <p className="mt-2 text-xs text-slate-500">On for {status.phones} device{status.phones === 1 ? "" : "s"} of yours.</p>}
        {msg && <p className={`mt-3 rounded-lg px-3.5 py-2.5 text-sm ${msg.ok ? "bg-emerald-50 text-emerald-800" : "bg-rose-50 text-rose-700"}`}>{msg.text}</p>}
      </Section>
    </div>
  );
}
