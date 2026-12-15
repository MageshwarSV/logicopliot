import { useCallback, useEffect, useMemo, useState, type FormEvent } from "react";
import axios from "axios";
import { FileCheck2, Inbox, ListChecks, Mail, Pencil, Plus, RefreshCw, Send, Settings2, Trash2 } from "lucide-react";
import { AppShell } from "../../components/AppShell";
import { Card } from "../../components/ui/Card";
import { Button } from "../../components/ui/Button";
import { Input, Select } from "../../components/ui/Input";
import { Alert } from "../../components/ui/Alert";
import { Modal } from "../../components/ui/Modal";
import { Tabs } from "../../components/ui/Tabs";
import { EmptyState } from "../../components/ui/EmptyState";
import { SectionHeading } from "../../components/ui/SectionHeading";
import { Pill, type Tone } from "../../components/ui/StatusBadge";
import { DataTable, type Column } from "../../components/ui/DataTable";
import * as api from "../../api/oocCopies";

/** Super Admin > OOC Copy Automation. ICEGATE mails the final OOC copy of each Bill of Entry to the
 *  customer's ICEGATE mailbox (4S: imp1@, connected under Mail intake). Cargora reads the PDF (BE, MAWB,
 *  HAWB), finds the ERP job by BE number in the ERP job register, takes the job's ERP quotation and
 *  forwards the mail with its PDF to the address(es) set for that quotation - from the ICEGATE mailbox
 *  itself. Watch only first: it shows who it WOULD send to; On sends. Unmatched mails are only listed. */

const STORE_KEY = "ooc-copies-source";
const DAY_OPTIONS = [1, 3, 7, 14, 30];
const MODE_LABEL: Record<api.OocMode, string> = { off: "Off", watch: "Watch only", on: "On - sending" };
const MODE_TONE: Record<api.OocMode, Tone> = { off: "slate", watch: "amber", on: "emerald" };
const STATUS_LABEL: Record<string, string> = {
  would_send: "Would send", sent: "Sent", no_pdf: "No PDF", no_job: "No ERP job", hbl_differs: "HBL differs",
  no_quotation: "No quotation", no_email: "No customer email", error: "Send failed",
};
const STATUS_TONE: Record<string, Tone> = {
  would_send: "amber", sent: "emerald", no_pdf: "rose", no_job: "rose", hbl_differs: "rose",
  no_quotation: "violet", no_email: "violet", error: "rose",
};

function when(iso: string | null): string {
  return iso ? new Date(iso).toLocaleString("en-IN", { dateStyle: "medium", timeStyle: "short" }) : "-";
}

function toLocalInput(iso: string | null): string {
  if (!iso) return "";
  const d = new Date(iso);
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

function errText(e: unknown): string {
  if (axios.isAxiosError(e)) return (e.response?.data as { detail?: string } | undefined)?.detail ?? e.message;
  return e instanceof Error ? e.message : "Something went wrong";
}

export function OocCopiesPage() {
  const [sourceId, setSourceId] = useState<string | null>(() => localStorage.getItem(STORE_KEY));
  const [tab, setTab] = useState("copies");
  const [days, setDays] = useState(7);
  const [overview, setOverview] = useState<api.OocOverview | null>(null);
  const [error, setError] = useState("");
  const [info, setInfo] = useState("");

  const loadOverview = useCallback(async () => {
    try {
      setOverview(await api.getOverview(sourceId, days));
    } catch (e) {
      setError(errText(e));
    }
  }, [sourceId, days]);

  useEffect(() => { void loadOverview(); }, [loadOverview]);

  const source = overview?.source ?? null;
  const pick = (id: string) => {
    const next = id || null;
    setSourceId(next);
    setError("");
    setInfo("");
    if (next) localStorage.setItem(STORE_KEY, next); else localStorage.removeItem(STORE_KEY);
  };

  return (
    <AppShell
      title="OOC Copy Automation"
      icon={<FileCheck2 className="h-6 w-6" />}
      subtitle="ICEGATE's final OOC copy, matched to the ERP job and forwarded to the customer of the job's quotation."
    >
      <div className="flex flex-col gap-5">
        <Card className="flex flex-wrap items-end gap-4 px-5 py-4">
          <div className="min-w-72">
            <Select label="ICEGATE mailbox" value={sourceId ?? ""} onChange={(e) => pick(e.target.value)}>
              <option value="">Choose a mailbox from Mail intake</option>
              {(overview?.sources ?? []).map((s) => (
                <option key={s.id} value={s.id}>{s.email}{s.tenant ? ` - ${s.tenant}` : ""}</option>
              ))}
            </Select>
          </div>
          <p className="flex-1 text-sm text-slate-500">
            The mailbox is read without changing it (mails stay unread). Keep it in Mail intake as Watch only, so no
            ICEGATE mail becomes a pre-alert job.
          </p>
        </Card>

        {error && <Alert>{error}</Alert>}
        {info && <Card className="border-emerald-200 bg-emerald-50 px-4 py-2.5 text-sm text-emerald-800">{info}</Card>}

        {!source ? (
          <Card className="px-5 py-4">
            <EmptyState icon={<Inbox className="h-6 w-6" />} title="Choose the customer's ICEGATE mailbox"
              text="Any mailbox connected under Mail intake can be chosen, e.g. imp1@4slogistics.com for 4S." />
          </Card>
        ) : (
          <>
            <Tabs value={tab} onChange={setTab} items={[
              { key: "copies", label: "OOC copies", icon: <FileCheck2 className="h-4 w-4" /> },
              { key: "emails", label: "Customer emails", icon: <Mail className="h-4 w-4" /> },
              { key: "settings", label: "Settings", icon: <Settings2 className="h-4 w-4" /> },
              { key: "types", label: "Mails by type", icon: <ListChecks className="h-4 w-4" /> },
            ]} />
            {tab === "copies" && <CopiesTab source={source} onError={setError} onInfo={setInfo} />}
            {tab === "emails" && <EmailsTab source={source} onError={setError} onInfo={setInfo} />}
            {tab === "settings" && <SettingsTab source={source} onError={setError} onInfo={setInfo} />}
            {tab === "types" && overview && (
              <TypesTab overview={overview} days={days} setDays={setDays} />
            )}
          </>
        )}
      </div>
    </AppShell>
  );
}

type TabProps = { source: api.OocSource; onError: (s: string) => void; onInfo: (s: string) => void };

function CopiesTab({ source, onError, onInfo }: TabProps) {
  const [data, setData] = useState<{ counts: Record<string, number>; rows: api.OocCopy[] } | null>(null);
  const [setting, setSetting] = useState<api.OocSetting | null>(null);
  const [filter, setFilter] = useState("");
  const [busy, setBusy] = useState("");

  const load = useCallback(async () => {
    try {
      const [c, s] = await Promise.all([api.listCopies(source.id, filter || undefined), api.getSetting(source.id)]);
      setData(c);
      setSetting(s);
    } catch (e) {
      onError(errText(e));
    }
  }, [source.id, filter, onError]);

  useEffect(() => { void load(); }, [load]);

  const check = async () => {
    setBusy("check");
    onError("");
    try {
      const counts = await api.checkNow(source.id);
      const parts = Object.entries(counts).map(([k, n]) => `${n} ${STATUS_LABEL[k] ?? k}`);
      onInfo(parts.length ? `Read now: ${parts.join(", ")}.` : "Read now: no new OOC copy.");
      await load();
    } catch (e) {
      onError(errText(e));
    } finally {
      setBusy("");
    }
  };

  const send = async (row: api.OocCopy) => {
    if (!window.confirm(`Send the OOC copy of BE ${row.be_no} to ${row.emails || "the customer"}?`)) return;
    setBusy(row.id);
    onError("");
    try {
      const r = await api.sendCopy(row.id);
      onInfo(r.status === "sent" ? `BE ${r.be_no}: sent to ${r.emails}.` : `BE ${r.be_no}: ${r.reason}`);
      await load();
    } catch (e) {
      onError(errText(e));
    } finally {
      setBusy("");
    }
  };

  const mode = setting?.mode ?? "off";
  const total = Object.values(data?.counts ?? {}).reduce((a, b) => a + b, 0);
  const columns: Column<api.OocCopy>[] = [
    { header: "Status", render: (r) => <Pill tone={STATUS_TONE[r.status] ?? "slate"}>{STATUS_LABEL[r.status] ?? r.status}</Pill> },
    { header: "BE No / date", render: (r) => <div><p className="font-medium text-ink">{r.be_no || "-"}</p><p className="text-xs text-slate-500">{r.be_date}</p></div> },
    { header: "HAWB / MAWB", render: (r) => <div className="text-xs"><p className="font-medium text-ink">{r.hawb || "-"}</p><p className="text-slate-500">{r.mawb}</p></div> },
    { header: "ERP job", render: (r) => <div className="text-xs"><p className="font-medium text-ink">{r.erp_job_no || "-"}</p><p className="text-slate-500">{[r.mode, r.port_code].filter(Boolean).join(" · ")}</p></div> },
    { header: "Party / quotation", render: (r) => <div className="max-w-64 text-xs"><p className="text-ink">{r.party_name || "-"}</p><p className="text-slate-500">{r.quotation}</p></div> },
    { header: "To", render: (r) => <span className="text-xs text-slate-600">{r.emails || "-"}</span> },
    { header: "What happened", render: (r) => <div className="max-w-80 text-xs text-slate-600"><p>{r.reason}</p><p className="text-slate-400">{r.sent_at ? `Sent ${when(r.sent_at)}` : `Mail of ${when(r.received_at)}`}</p></div> },
    { header: "", render: (r) => (mode === "on" && r.status !== "sent" ? (
      <Button size="sm" variant="secondary" disabled={busy === r.id} onClick={() => void send(r)}><Send className="h-4 w-4" /> Send</Button>
    ) : null) },
  ];

  return (
    <Card>
      <div className="flex flex-wrap items-center gap-3 px-5 pt-4">
        <Pill tone={MODE_TONE[mode]}>{MODE_LABEL[mode]}</Pill>
        <span className="text-sm text-slate-500">
          {setting?.last_check_at ? `Last read ${when(setting.last_check_at)}` : "Not read yet"}
          {setting?.last_error ? ` · ${setting.last_error}` : ""}
        </span>
        <div className="ml-auto flex items-center gap-2">
          <div className="w-52">
            <Select label="Show" value={filter} onChange={(e) => setFilter(e.target.value)}>
              <option value="">All ({total})</option>
              {Object.entries(data?.counts ?? {}).map(([k, n]) => <option key={k} value={k}>{STATUS_LABEL[k] ?? k} ({n})</option>)}
            </Select>
          </div>
          <Button variant="secondary" className="self-end" disabled={busy === "check" || mode === "off"} onClick={() => void check()}>
            <RefreshCw className="h-4 w-4" /> Read now
          </Button>
        </div>
      </div>
      {mode === "off" && <p className="px-5 pt-3 text-sm text-amber-700">This mailbox is Off. Switch it to Watch only under Settings to start reading OOC copies.</p>}
      <div className="mt-3">
        <DataTable columns={columns} rows={data?.rows ?? []} keyFor={(r) => r.id} emptyMessage="No OOC copy read yet." />
      </div>
    </Card>
  );
}

function EmailsTab({ source, onError, onInfo }: TabProps) {
  const [data, setData] = useState<{ rows: api.QuotationEmail[]; missing: string[] } | null>(null);
  const [edit, setEdit] = useState<{ id?: string; quotation: string; emails: string; note: string } | null>(null);
  const [q, setQ] = useState("");

  const load = useCallback(async () => {
    try {
      setData(await api.listQuotationEmails(source.tenant_id));
    } catch (e) {
      onError(errText(e));
    }
  }, [source.tenant_id, onError]);

  useEffect(() => { void load(); }, [load]);

  const save = async (ev: FormEvent) => {
    ev.preventDefault();
    if (!edit) return;
    onError("");
    try {
      const body = { tenant_id: source.tenant_id, quotation: edit.quotation, emails: edit.emails, note: edit.note };
      if (edit.id) await api.editQuotationEmail(edit.id, body); else await api.addQuotationEmail(body);
      onInfo(`Saved: ${edit.quotation}.`);
      setEdit(null);
      await load();
    } catch (e) {
      onError(errText(e));
    }
  };

  const remove = async (r: api.QuotationEmail) => {
    if (!window.confirm(`Remove the emails for quotation "${r.quotation}"?`)) return;
    try {
      await api.deleteQuotationEmail(r.id);
      await load();
    } catch (e) {
      onError(errText(e));
    }
  };

  const rows = useMemo(() => {
    const t = q.trim().toUpperCase();
    return (data?.rows ?? []).filter((r) => !t || `${r.quotation} ${r.emails} ${r.note}`.toUpperCase().includes(t));
  }, [data, q]);

  const columns: Column<api.QuotationEmail>[] = [
    { header: "ERP quotation", render: (r) => <span className="font-medium text-ink">{r.quotation}</span> },
    { header: "Customer emails", render: (r) => <span className="text-sm text-slate-600">{r.emails}</span> },
    { header: "Note", render: (r) => <span className="text-xs text-slate-500">{r.note}</span> },
    { header: "", render: (r) => (
      <div className="flex justify-end gap-1">
        <Button size="sm" variant="ghost" onClick={() => setEdit({ id: r.id, quotation: r.quotation, emails: r.emails, note: r.note })}><Pencil className="h-4 w-4" /></Button>
        <Button size="sm" variant="ghost" onClick={() => void remove(r)}><Trash2 className="h-4 w-4" /></Button>
      </div>
    ) },
  ];

  return (
    <div className="flex flex-col gap-4">
      {(data?.missing.length ?? 0) > 0 && (
        <Card className="border-violet-200 bg-violet-50 px-5 py-4">
          <p className="mb-2 text-sm font-medium text-ink">OOC copies are waiting for these quotations - add their emails:</p>
          <div className="flex flex-wrap gap-2">
            {data!.missing.map((m) => (
              <Button key={m} size="sm" variant="secondary" onClick={() => setEdit({ quotation: m, emails: "", note: "" })}>
                <Plus className="h-4 w-4" /> {m}
              </Button>
            ))}
          </div>
        </Card>
      )}
      <Card>
        <div className="flex flex-wrap items-end gap-3 px-5 pt-4">
          <SectionHeading icon={<Mail className="h-5 w-5" />} title={`Customer emails per ERP quotation - ${source.tenant}`} className="mb-0" />
          <div className="ml-auto w-64"><Input label="Search" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Quotation or email" /></div>
          <Button onClick={() => setEdit({ quotation: "", emails: "", note: "" })}><Plus className="h-4 w-4" /> Add</Button>
        </div>
        <p className="px-5 pt-2 text-sm text-slate-500">The OOC copy of a job goes to the emails set for the job's ERP quotation. Several emails: separate with commas.</p>
        <div className="mt-3">
          <DataTable columns={columns} rows={rows} keyFor={(r) => r.id} emptyMessage="No customer emails set yet." />
        </div>
      </Card>
      <Modal open={edit !== null} onClose={() => setEdit(null)} title={edit?.id ? "Edit customer emails" : "Add customer emails"} maxWidth="max-w-lg">
        {edit && (
          <form className="flex flex-col gap-4" onSubmit={(e) => void save(e)}>
            <Input label="ERP quotation (as in Live IMPEX)" value={edit.quotation} required
              onChange={(e) => setEdit({ ...edit, quotation: e.target.value })} />
            <Input label="Customer emails" value={edit.emails} required placeholder="name@customer.com, other@customer.com"
              onChange={(e) => setEdit({ ...edit, emails: e.target.value })} />
            <Input label="Note (optional)" value={edit.note} onChange={(e) => setEdit({ ...edit, note: e.target.value })} />
            <div className="flex justify-end gap-2">
              <Button type="button" variant="secondary" onClick={() => setEdit(null)}>Cancel</Button>
              <Button type="submit">Save</Button>
            </div>
          </form>
        )}
      </Modal>
    </div>
  );
}

function SettingsTab({ source, onError, onInfo }: TabProps) {
  const [setting, setSetting] = useState<api.OocSetting | null>(null);
  const [mode, setMode] = useState<api.OocMode>("off");
  const [start, setStart] = useState("");
  const [every, setEvery] = useState(5);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    void (async () => {
      try {
        const s = await api.getSetting(source.id);
        setSetting(s);
        setMode(s?.mode ?? "off");
        setStart(toLocalInput(s?.start_from ?? null));
        setEvery(s?.check_every_minutes ?? 5);
      } catch (e) {
        onError(errText(e));
      }
    })();
  }, [source.id, onError]);

  const save = async (ev: FormEvent) => {
    ev.preventDefault();
    if (mode === "on" && !window.confirm("Switch On? OOC copies will be forwarded to customers automatically.")) return;
    setBusy(true);
    onError("");
    try {
      const s = await api.saveSetting({ source_id: source.id, mode, check_every_minutes: every,
        start_from: start ? new Date(start).toISOString() : null });
      setSetting(s);
      onInfo(`Saved: ${MODE_LABEL[s.mode]}.`);
    } catch (e) {
      onError(errText(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Card className="px-5 py-4">
      <SectionHeading icon={<Settings2 className="h-5 w-5" />} title={`Settings - ${source.email}`} />
      <form className="grid max-w-3xl gap-4 sm:grid-cols-3" onSubmit={(e) => void save(e)}>
        <Select label="Mode" value={mode} onChange={(e) => setMode(e.target.value as api.OocMode)}>
          <option value="off">Off - not read</option>
          <option value="watch">Watch only - show who it would send to</option>
          <option value="on">On - forward to customers</option>
        </Select>
        <Input label="Read mails from" type="datetime-local" value={start} onChange={(e) => setStart(e.target.value)} />
        <Input label="Read every (minutes)" type="number" min={1} max={120} value={every}
          onChange={(e) => setEvery(Number(e.target.value) || 5)} />
        <p className="text-sm text-slate-500 sm:col-span-3">
          Only OOC mails that arrive after "Read mails from" are handled (empty = from the moment it is switched on).
          Changing it reads again from the new time; a mail already handled is never handled twice.
        </p>
        <div className="flex items-center gap-3 sm:col-span-3">
          <Button type="submit" disabled={busy}>Save</Button>
          {setting && <span className="text-xs text-slate-500">Changed by {setting.changed_by || "-"} · {when(setting.updated_at)}</span>}
        </div>
      </form>
    </Card>
  );
}

function TypesTab({ overview, days, setDays }: { overview: api.OocOverview; days: number; setDays: (d: number) => void }) {
  const columns: Column<api.OocLatest>[] = [
    { header: "Bill of Entry No", render: (r) => <span className="font-medium text-ink">{r.be_no || "-"}</span> },
    { header: "BE date", render: (r) => r.be_date || "-" },
    { header: "Read by Cargora", render: (r) => when(r.received_at) },
    { header: "Subject", render: (r) => <span className="text-slate-600">{r.subject}</span> },
  ];
  return (
    <div className="flex flex-col gap-4">
      <Card className="px-5 py-4">
        <SectionHeading icon={<ListChecks className="h-5 w-5" />}
          title={`Mails by type, from the Mail intake log - last ${overview.days} day${overview.days === 1 ? "" : "s"}`}
          actions={<div className="flex items-center gap-2"><Pill tone="slate">{overview.total} mails</Pill>
            <div className="w-40"><Select label="Period" value={String(days)} onChange={(e) => setDays(Number(e.target.value))}>
              {DAY_OPTIONS.map((d) => <option key={d} value={d}>Last {d} day{d === 1 ? "" : "s"}</option>)}
            </Select></div></div>} />
        {overview.kinds.length === 0 ? (
          <p className="text-sm text-slate-500">No mails read from this mailbox in this period.</p>
        ) : (
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            {overview.kinds.map((k) => (
              <div key={k.kind} className={`rounded-xl border px-4 py-3 ${k.kind === "ooc_boe" ? "border-emerald-200 bg-emerald-50" : "border-slate-200"}`}>
                <p className="text-2xl font-semibold text-ink">{k.count}</p>
                <p className="text-sm text-slate-600">{k.label}</p>
              </div>
            ))}
          </div>
        )}
      </Card>
      <Card>
        <div className="px-5 pt-4">
          <SectionHeading icon={<FileCheck2 className="h-5 w-5" />} title="Latest final OOC copies (from the subject)"
            actions={<Pill tone="emerald">{overview.latest_ooc.length}</Pill>} />
        </div>
        <DataTable columns={columns} rows={overview.latest_ooc} keyFor={(r) => `${r.be_no}-${r.received_at}-${r.subject}`}
          emptyMessage="No final OOC copy in this period." />
      </Card>
    </div>
  );
}
