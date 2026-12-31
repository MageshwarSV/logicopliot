import { useCallback, useEffect, useMemo, useState, type FormEvent, type ReactNode } from "react";
import axios from "axios";
import { Link, useParams, useSearchParams } from "react-router-dom";
import {
  ArrowLeft, ArrowRight, CalendarClock, CheckCircle2, Clock, Eye, Filter, Inbox, Mail, Pencil, Play, Plus, RefreshCw, RotateCcw,
  ExternalLink, Lightbulb, Save, ScanSearch, ScrollText, Search, Send, Settings2, ShieldAlert, ShieldCheck, Trash2, TriangleAlert, Layers,
  Sparkles, ThumbsDown, ThumbsUp, Globe,
} from "lucide-react";
import { AppShell } from "../../components/AppShell";
import { Card, StatCard } from "../../components/ui/Card";
import { Button } from "../../components/ui/Button";
import { Input, Select } from "../../components/ui/Input";
import { Modal } from "../../components/ui/Modal";
import { Alert } from "../../components/ui/Alert";
import { Tabs } from "../../components/ui/Tabs";
import { Pill, type Tone } from "../../components/ui/StatusBadge";
import { EmptyState } from "../../components/ui/EmptyState";
import { SectionHeading } from "../../components/ui/SectionHeading";
import { Toggle } from "../../components/ui/Toggle";
import { DataTable, type Column } from "../../components/ui/DataTable";
import * as api from "../../api/mailIntake";
import * as tenantsApi from "../../api/tenants";
import type { Tenant } from "../../types/tenant";
import { MailGapCheck } from "./MailGapCheck";
import { MailIgnoreList } from "./MailIgnoreList";
import { MailPortals } from "./MailPortals";

/** Super Admin > Mail intake: a customer's own mailbox (e.g. airimport@...) is read on its own interval and
 *  each mail matching a rule is copied, unchanged, into one of Cargora's mailboxes - no forwarding by hand.
 *  Rules are plain words, no AI. A new mailbox starts in Watch only; copying needs an approval of its rules.
 *  /super-admin/mail-intake: every customer mailbox in one table; a click opens that mailbox in a new browser tab
 *  (/super-admin/mail-intake/:sourceId) with Configuration, Filters, Email Preview, Approval and Logs. */

const MODE_TONE: Record<api.IntakeMode, Tone> = { watch: "amber", on: "emerald", paused: "slate" };
const MODE_LABEL: Record<api.IntakeMode, string> = { watch: "Watch only", on: "Active", paused: "Disabled" };
const DECISION_TONE: Record<string, Tone> = { forwarded: "emerald", watch: "amber", waiting: "brand", skipped: "slate", repeat: "violet", error: "rose" };
const DECISION_LABEL: Record<string, string> = { forwarded: "Forwarded", watch: "Would forward", waiting: "Waiting for approval",
  skipped: "Skipped", repeat: "Same shipment", error: "Error" };
/** Each rule's own approval (a new or edited rule waits alone; the others keep forwarding). */
const RULE_TONE: Record<api.RuleApproval, Tone> = { approved: "emerald", new: "amber", changed: "amber", off: "slate" };
const RULE_LABEL: Record<api.RuleApproval, string> = { approved: "Approved", new: "New - waiting for approval",
  changed: "Edited - waiting for approval", off: "Off" };
// the shipment check's marks on a log row
const FLAG_LABEL: Record<string, string> = { same_number: "Shipment already in Cargora", would_hold: "Shipment check would hold",
  new_number: "Possible missed pre-alert" };
const FLAG_TONE: Record<string, Tone> = { same_number: "violet", would_hold: "amber", new_number: "rose" };
const SHIPMENT_CHECK: { key: api.ShipmentCheck; title: string; text: string }[] = [
  { key: "off", title: "Off", text: "Mails are decided by the rules only" },
  { key: "watch", title: "Watch", text: "Notes the mails it would hold and flags possible missed pre-alerts - changes nothing" },
  { key: "on", title: "On", text: "Holds a mail naming an AWB / HAWB Cargora already has, and flags possible missed pre-alerts" },
];
const AI_CHECK: { key: api.AiCheck; title: string; text: string }[] = [
  { key: "off", title: "Off", text: "Only the rules decide - no AI" },
  { key: "watch", title: "Watch", text: "Asks the AI and logs its answer - forwards nothing" },
  { key: "on", title: "On", text: "Forwards the mails the AI says are new pre-alerts (the mailbox must be on Automatic forwarding)" },
];
const REPLIES: { needsInvoice: boolean; title: string; text: string }[] = [
  { needsInvoice: false, title: "Any document", text: "A reply naming a shipment with no job is sent on when it carries any document" },
  { needsInvoice: true, title: "Only with an invoice", text: "It is sent on only when a file is named as an invoice, or the AI check says yes" },
];
type StartAsk = { what: "mode" | "shipment_check" | "ai_check"; value: "watch" | "on"; fromNow: boolean; at: string };
const START_TITLE: Record<StartAsk["what"], string> = { mode: "Start forwarding from when?",
  shipment_check: "Start the shipment check from when?", ai_check: "Start the AI check from when?" };
const AI_LABEL: Record<api.AiAnswer, string> = { yes: "AI: new pre-alert", no: "AI: not a pre-alert", unsure: "AI: unsure" };
const AI_TONE: Record<api.AiAnswer, Tone> = { yes: "emerald", no: "slate", unsure: "amber" };
/** The log's filter tab: a decision, or "flag:<shipment check mark>", or "ai:<answer>". */
function logArgs(filter: string): [string, string, string] {
  if (filter.startsWith("flag:")) return ["", filter.slice(5), ""];
  if (filter.startsWith("ai:")) return ["", "", filter.slice(3)];
  return [filter, "", ""];
}
type SuggestionEdit = { words: string; never: string; box: string };
// what Forward now may send from the log: a mail the rules did not forward
const LATE = ["skipped", "watch", "waiting", "repeat", "error"];
const isWaiting = (r: api.IntakeRule) => r.approval === "new" || r.approval === "changed";
/** The rule as its approved copy reads, to show next to the edit. */
function approvedCopy(r: api.IntakeRule): api.IntakeRule | null {
  if (!r.approved_version) return null;
  return { ...r, ...(r.approved_version as Partial<api.IntakeRule>), destination_email: r.approved_destination_email ?? r.destination_email };
}
const SUGGESTED_NEVER = ["RE:", "CHECKLIST FOR APPROVAL", "APPROVAL PENDING", "BOE COPY", "REVISED", "CORRECT INVOICE",
  "ADDRESS CONFIRMATION", "AUTOMATIC REPLY", "UNDELIVERABLE"];
const TYPE_LABEL: Record<string, string> = { pdf: "PDF", excel: "Excel / CSV", word: "Word", image: "Image", zip: "Zip" };

function errText(e: unknown): string {
  if (axios.isAxiosError(e)) {
    const d = e.response?.data?.detail;
    return typeof d === "string" ? d : "The request failed.";
  }
  return "The request failed.";
}
const when = (iso: string | null | undefined) => (iso ? new Date(iso).toLocaleString() : "—");
const toList = (s: string) => s.split(",").map((x) => x.trim()).filter(Boolean);
const fromList = (l: string[] | null | undefined) => (l ?? []).join(", ");
/** ISO -> the value a datetime-local box shows (local time, to the minute). */
const toLocalInput = (iso: string | null | undefined) => {
  if (!iso) return "";
  const d = new Date(iso);
  return new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
};

/** Log periods, in the browser's own time: [since, until) as ISO; "" = everything. */
const LOG_PERIODS = [{ key: "", label: "All time" }, { key: "today", label: "Today" }, { key: "yesterday", label: "Yesterday" },
  { key: "7d", label: "Last 7 days" }, { key: "month", label: "This month" }];
function periodRange(key: string): { since?: string; until?: string } {
  const d0 = new Date(); d0.setHours(0, 0, 0, 0);
  const day = 86400000;
  if (key === "today") return { since: d0.toISOString() };
  if (key === "yesterday") return { since: new Date(d0.getTime() - day).toISOString(), until: d0.toISOString() };
  if (key === "7d") return { since: new Date(d0.getTime() - 6 * day).toISOString() };
  if (key === "month") return { since: new Date(d0.getFullYear(), d0.getMonth(), 1).toISOString() };
  return {};
}
const detailUrl = (id: string) => `/super-admin/mail-intake/${id}`;

type RuleForm = { name: string; destination_mailbox_id: string; must_contain: string; any_of: string; never_if: string;
  senders_allowed: string; senders_blocked: string; to_contains: string; body_contains: string; has_attachment: boolean;
  attachment_name_contains: string; attachment_types: string[]; priority: string; active: boolean; each_mail_new: boolean };
const EMPTY_RULE: RuleForm = { name: "", destination_mailbox_id: "", must_contain: "", any_of: "", never_if: fromList(SUGGESTED_NEVER),
  senders_allowed: "", senders_blocked: "", to_contains: "", body_contains: "", has_attachment: false,
  attachment_name_contains: "", attachment_types: [], priority: "100", active: true, each_mail_new: false };

/** One line saying what a rule looks for - used in the rule list and on the approval screen. */
function ruleSummary(r: api.IntakeRule): string {
  const parts = [
    r.must_contain.length && `subject has ${fromList(r.must_contain)}`,
    r.any_of.length && `${r.must_contain.length ? "and " : "subject has "}any of ${fromList(r.any_of)}`,
    r.senders_allowed.length && `from ${fromList(r.senders_allowed)}`,
    r.to_contains?.length && `to ${fromList(r.to_contains)}`,
    r.body_contains?.length && `body has ${fromList(r.body_contains)}`,
    r.has_attachment && "has an attachment",
    r.attachment_name_contains?.length && `attachment named ${fromList(r.attachment_name_contains)}`,
    r.attachment_types?.length && `attachment type ${r.attachment_types.map((t) => TYPE_LABEL[t] ?? t).join(" / ")}`,
    r.never_if.length && `never if ${fromList(r.never_if)}`,
    r.each_mail_new_from && `every mail in a thread is new (since ${new Date(r.each_mail_new_from).toLocaleString()})`,
  ].filter(Boolean);
  return parts.join(" · ");
}

function ModeCard({ active, title, text, onClick, disabled }: { active: boolean; title: string; text: string; onClick: () => void; disabled?: boolean }) {
  return (
    <button type="button" onClick={onClick} disabled={disabled}
      className={`flex flex-1 items-start gap-3 rounded-xl border p-4 text-left transition-colors disabled:opacity-50 ${active ? "border-brand-500 bg-brand-50" : "border-slate-200 bg-white hover:border-brand-300"}`}>
      <span className={`mt-0.5 flex h-4 w-4 shrink-0 items-center justify-center rounded-full border-2 ${active ? "border-brand-600" : "border-slate-300"}`}>
        {active && <span className="h-2 w-2 rounded-full bg-brand-600" />}
      </span>
      <span>
        <span className={`block font-semibold ${active ? "text-brand-700" : "text-ink"}`}>{title}</span>
        <span className="block text-sm text-slate-600">{text}</span>
      </span>
    </button>
  );
}

function Block({ title, icon, children, actions }: { title: string; icon?: ReactNode; children: ReactNode; actions?: ReactNode }) {
  return (
    <div className="rounded-xl border border-slate-200 p-5">
      <SectionHeading icon={icon} title={title} actions={actions} />
      {children}
    </div>
  );
}

export function MailIntakePage() {
  const { sourceId } = useParams();
  const isDetail = !!sourceId;
  const [tenants, setTenants] = useState<Tenant[]>([]);
  const [tenantId, setTenantId] = useState("");           // the list's customer filter; "" = every customer
  const [addTenantId, setAddTenantId] = useState("");
  const [sources, setSources] = useState<api.IntakeSource[]>([]);
  const [loaded, setLoaded] = useState(false);
  const selectedId = sourceId ?? null;
  const [search, setSearch] = useState("");
  // the list's "Forward to" filter: a Cargora mailbox, or "-" = forwards nowhere yet (14 Dec 2026)
  const [fwdFilter, setFwdFilter] = useState("");
  const [tab, setTab] = useState("config");
  const [rules, setRules] = useState<api.IntakeRule[]>([]);
  const [log, setLog] = useState<api.IntakeLog[]>([]);
  const [logFilter, setLogFilter] = useState("");
  const [logQuery, setLogQuery] = useState("");
  const [logPeriod, setLogPeriod] = useState("today");
  const [destinations, setDestinations] = useState<api.IntakeDestination[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [addOpen, setAddOpen] = useState(false);
  const [addEmail, setAddEmail] = useState("");
  const [addName, setAddName] = useState("");
  const [nameEdit, setNameEdit] = useState("");
  const [addType, setAddType] = useState("");
  const [addPassword, setAddPassword] = useState("");
  const [addMode, setAddMode] = useState<api.IntakeMode>("watch");
  const [addEvery, setAddEvery] = useState("0");
  const [addStart, setAddStart] = useState("");
  const [ruleOpen, setRuleOpen] = useState(false);
  const [ruleEditId, setRuleEditId] = useState<string | null>(null);
  const [ruleForm, setRuleForm] = useState<RuleForm>(EMPTY_RULE);
  const [testDays, setTestDays] = useState("30");
  const [previewQuery, setPreviewQuery] = useState("");
  const [master, setMaster] = useState<api.IntakeSwitch | null>(null);
  const [approval, setApproval] = useState<api.IntakeApproval | null>(null);
  // per waiting rule: also forward the mails it held while it waited (default yes)
  const [forwardHeld, setForwardHeld] = useState<Record<string, boolean>>({});
  // the list page: the mailboxes, or the Gap check (ERP jobs vs Cargora jobs)
  const [listTab, setListTab] = useState("mailboxes");
  // ?suggest=<log id> (from the Gap check): open the rule form filled in from that mail
  const [params, setParams] = useSearchParams();
  // Forward now from the log
  const [fwdLog, setFwdLog] = useState<api.IntakeLog | null>(null);
  const [fwdBox, setFwdBox] = useState("");
  // the Pulling Schedule being edited (saved with Save changes)
  const [startEdit, setStartEdit] = useState("");
  // Switching a mailbox to automatic forwarding asks WHERE TO START first. Switched on with
  // no starting moment it reads every mail it holds, however old: 4S's shipments of 18
  // December came back as new jobs on the 24th and the ERP refused them one by one (24 Dec
  // 2026). The question is asked rather than defaulted so whoever switches it on decides.
  const [startAsk, setStartAsk] = useState<StartAsk | null>(null);
  const [everyEdit, setEveryEdit] = useState("0");
  const [recheckAt, setRecheckAt] = useState("");
  // Suggested rules (AI check): open / approved / rejected, and the words a person changed before approving
  const [suggestions, setSuggestions] = useState<api.RuleSuggestion[]>([]);
  const [suggestStatus, setSuggestStatus] = useState("open");
  const [suggestEdit, setSuggestEdit] = useState<Record<string, SuggestionEdit>>({});

  const selected = useMemo(() => sources.find((s) => s.id === selectedId) ?? null, [sources, selectedId]);
  // A rule offers only the Cargora mailboxes of the source's shipment type (all of the customer's for an older source).
  const tenantDestinations = destinations.filter((d) => d.tenant_id === selected?.tenant_id
    && (!selected?.shipment_type || (selected.shipment_type === api.SEVERAL ? !!d.shipment_type : d.shipment_type === selected.shipment_type)));
  const addDestinations = destinations.filter((d) => d.tenant_id === addTenantId && !!addType
    && (addType === api.SEVERAL ? !!d.shipment_type : d.shipment_type === addType));
  const [statusFilter, setStatusFilter] = useState("");
  const visibleSources = sources.filter((s) => (!tenantId || s.tenant_id === tenantId)
    && (!statusFilter || s.mode === statusFilter)
    && (!fwdFilter || (fwdFilter === "-" ? !s.forward_to.length : s.forward_to.includes(fwdFilter)))
    && (!search.trim() || `${s.name} ${s.email} ${s.tenant_name ?? ""}`.toLowerCase().includes(search.trim().toLowerCase())));
  // the Cargora mailboxes the listed customer's mailboxes forward to, for the filter
  const forwardChoices = Array.from(new Set(sources.filter((s) => !tenantId || s.tenant_id === tenantId)
    .flatMap((s) => s.forward_to))).sort();

  // every customer's mailboxes; the details tab finds its own mailbox in it
  const loadSources = useCallback(async () => {
    setSources(await api.listSources());
    setLoaded(true);
  }, []);

  useEffect(() => {
    tenantsApi.listTenants().then((t) => {
      setTenants(t);
      if (t.length) setAddTenantId(t.find((x) => x.name.toLowerCase().startsWith("4s"))?.id ?? t[0].id);
    }).catch((e) => setError(errText(e)));
    api.listDestinations().then(setDestinations).catch(() => setDestinations([]));
    api.getSwitch().then(setMaster).catch(() => setMaster(null));
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => { loadSources().catch((e) => setError(errText(e))); }, [loadSources]);

  // the browser tab is named after its mailbox, so several open tabs can be told apart
  useEffect(() => {
    document.title = selected ? `${selected.email} · Mail Intake` : "Mail Intake & Forwarding";
  }, [selected?.email]); // eslint-disable-line react-hooks/exhaustive-deps

  // the list stays fresh while details are changed in other tabs
  useEffect(() => {
    if (isDetail) return;
    const t = setInterval(() => { loadSources().catch(() => undefined); }, 30000);
    const onFocus = () => { loadSources().catch(() => undefined); };
    window.addEventListener("focus", onFocus);
    return () => { clearInterval(t); window.removeEventListener("focus", onFocus); };
  }, [isDetail, loadSources]);

  useEffect(() => {
    if (!selectedId) { setRules([]); setLog([]); return; }
    api.listRules(selectedId).then(setRules).catch((e) => setError(errText(e)));
  }, [selectedId]);

  useEffect(() => {
    const logId = params.get("suggest");
    if (!logId || !selected || !destinations.length) return;
    setParams({}, { replace: true });
    suggestFrom(logId);
  }, [params, selected?.id, destinations.length]); // eslint-disable-line react-hooks/exhaustive-deps

  /** Open the rule form filled in from one logged mail (sender's domain, first subject words). */
  function suggestFrom(logId: string) {
    if (!selected) return;
    api.suggestRule(logId).then((sug) => {
      if (sug.source_id !== selected.id) return;
      setTab("filters");
      setRuleEditId(null);
      setRuleForm({ ...EMPTY_RULE, destination_mailbox_id: tenantDestinations[0]?.id ?? "", name: sug.name,
        senders_allowed: sug.senders_allowed.join(", "), must_contain: sug.must_contain.join(", ") });
      setRuleOpen(true);
      setNotice(`Rule suggested from "${sug.subject}" (${sug.sender}). Check the words, run Email Preview after saving, then approve it.`);
    }).catch((e) => setError(errText(e)));
  }

  // the schedule boxes follow the selected mailbox
  useEffect(() => {
    setStartEdit(toLocalInput(selected?.start_from));
    setEveryEdit(String(selected?.check_every_minutes ?? 0));
  }, [selected?.id, selected?.start_from, selected?.check_every_minutes]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { setNameEdit(selected?.name ?? ""); }, [selected?.id, selected?.name]);

  useEffect(() => {
    if (!selectedId || tab !== "log") return;
    const [decision, flag, ai] = logArgs(logFilter);
    api.listLog(selectedId, decision, logQuery, periodRange(logPeriod), flag, ai).then(setLog).catch((e) => setError(errText(e)));
  }, [selectedId, tab, logFilter, logQuery, logPeriod]);

  useEffect(() => {
    if (!selectedId || tab !== "suggest") return;
    api.listSuggestions(selectedId, suggestStatus).then(setSuggestions).catch((e) => setError(errText(e)));
  }, [selectedId, tab, suggestStatus]);

  /** A suggestion as the person has edited it (words, never-words, destination). */
  function suggestionEdit(g: api.RuleSuggestion): SuggestionEdit {
    return suggestEdit[g.id] ?? { words: fromList(g.must_contain), never: fromList(g.never_if),
      box: g.destination_mailbox_id ?? tenantDestinations[0]?.id ?? "" };
  }
  const suggestionChanges = (e: SuggestionEdit): api.SuggestionChanges =>
    ({ must_contain: toList(e.words), never_if: toList(e.never), destination_mailbox_id: e.box || undefined });

  useEffect(() => {
    if (!selectedId || tab !== "approval") return;
    api.getApproval(selectedId).then(setApproval).catch((e) => setError(errText(e)));
  }, [selectedId, tab, rules, selected?.approval]);

  // While a "test on past days" runs, look again every 5 seconds.
  useEffect(() => {
    if (!selected?.last_test?.running) return;
    const t = setTimeout(() => { loadSources().catch(() => undefined); }, 5000);
    return () => clearTimeout(t);
  }, [selected, loadSources]);

  async function run(label: string, fn: () => Promise<void>) {
    setBusy(label); setError(null); setNotice(null);
    try { await fn(); } catch (e) { setError(errText(e)); } finally { setBusy(null); }
  }

  async function handleAdd(e: FormEvent) {
    e.preventDefault();
    await run("add", async () => {
      const s = await api.addSource(addTenantId, addEmail.trim(), addPassword, {
        name: addName.trim(), shipment_type: addType, mode: addMode === "on" ? "watch" : addMode, check_every_minutes: Number(addEvery),
        start_from: addStart ? new Date(addStart).toISOString() : null });
      setAddOpen(false); setAddEmail(""); setAddName(""); setAddType(""); setAddPassword(""); setAddMode("watch"); setAddEvery("0"); setAddStart("");
      await loadSources();
      setNotice(`${s.email} added in Watch only. Open it from the table to add its rules, check Email Preview, then approve forwarding.`);
    });
  }

  function chooseMode(mode: api.IntakeMode) {
    if (!selected || selected.mode === mode) return;
    if (mode === "on" && selected.approval === "none") {
      setTab("approval");
      setNotice("Automatic forwarding needs at least one approved rule - review them below and approve.");
      return;
    }
    if (mode === "on") {
      setStartAsk({ what: "mode", value: "on", fromNow: true, at: toLocalInput(selected.start_from) || toLocalInput(new Date().toISOString()) });
      return;
    }
    run("mode", async () => { await api.updateSource(selected.id, { mode }); await loadSources(); });
  }

  /** Shipment check / AI check: switching one further on asks from when it works; back to Watch or Off does not. */
  function chooseCheck(what: "shipment_check" | "ai_check", title: string, value: "off" | "watch" | "on") {
    if (!selected) return;
    const now = selected[what] ?? "off";
    if (now === value) return;
    if (value !== "off" && now !== "on") {
      setStartAsk({ what, value, fromNow: true, at: toLocalInput(new Date().toISOString()) });
      return;
    }
    run(what, async () => {
      await api.updateSource(selected.id, { [what]: value });
      await loadSources();
      setNotice(`${title} is now ${value === "off" ? "Off" : "Watch"} - from the next check.`);
    });
  }

  /** Switch it on, from the moment the question was answered with. */
  function switchOnFrom(ask: StartAsk) {
    if (!selected) return;
    const from = ask.fromNow ? new Date() : new Date(ask.at);
    if (!ask.fromNow && Number.isNaN(from.getTime())) { setNotice("Give a date and time to start from."); return; }
    setStartAsk(null);
    const { what, value } = ask;
    if (what !== "mode") {
      run(what, async () => {
        await api.updateSource(selected.id, { [what]: value, ...(ask.fromNow ? {} : { checks_from: from.toISOString() }) });
        await loadSources();
        setNotice(`${what === "ai_check" ? "AI check" : "Shipment check"} is ${value === "on" ? "On" : "in Watch"} for mail from ${from.toLocaleString()}.`
          + (!ask.fromNow && from < new Date() ? " Mails skipped since then are judged again at the next checks." : ""));
      });
      return;
    }
    run("mode", async () => {
      await api.updateSource(selected.id, { mode: "on", start_from: from.toISOString() });
      await loadSources();
      setNotice(`${selected.email} is forwarding, from ${from.toLocaleString()}. Mail older than that is never sent.`);
    });
  }

  function toggleEnabled() {
    if (!selected) return;
    const off = selected.mode !== "paused";
    run("enabled", async () => {
      await api.updateSource(selected.id, { mode: off ? "paused" : "watch" });
      await loadSources();
      setNotice(off ? `${selected.email} is disabled - it is not read.` : `${selected.email} is enabled again in Watch only.`);
    });
  }

  const scheduleDirty = !!selected && (startEdit !== toLocalInput(selected.start_from) || everyEdit !== String(selected.check_every_minutes ?? 0));
  function saveSchedule() {
    if (!selected) return;
    run("save", async () => {
      const patch: Parameters<typeof api.updateSource>[1] = { check_every_minutes: Number(everyEdit) };
      if (startEdit !== toLocalInput(selected.start_from)) {
        if (startEdit) patch.start_from = new Date(startEdit).toISOString(); else patch.clear_start = true;
      }
      await api.updateSource(selected.id, patch);
      await loadSources();
      setNotice("Saved. A new start time is read from at the next check; a mail already copied is never copied again.");
    });
  }

  function openRule(r?: api.IntakeRule) {
    setRuleEditId(r?.id ?? null);
    setRuleForm(r ? { name: r.name, destination_mailbox_id: r.destination_mailbox_id, must_contain: fromList(r.must_contain),
      any_of: fromList(r.any_of), never_if: fromList(r.never_if), senders_allowed: fromList(r.senders_allowed),
      senders_blocked: fromList(r.senders_blocked), to_contains: fromList(r.to_contains), body_contains: fromList(r.body_contains),
      has_attachment: r.has_attachment, attachment_name_contains: fromList(r.attachment_name_contains),
      attachment_types: r.attachment_types ?? [], priority: String(r.priority), active: r.active,
      each_mail_new: Boolean(r.each_mail_new_from) }
      : { ...EMPTY_RULE, destination_mailbox_id: tenantDestinations[0]?.id ?? "" });
    setRuleOpen(true);
  }

  async function saveRule(e: FormEvent) {
    e.preventDefault();
    if (!selected) return;
    const body = { source_id: selected.id, destination_mailbox_id: ruleForm.destination_mailbox_id, name: ruleForm.name.trim(),
      must_contain: toList(ruleForm.must_contain), any_of: toList(ruleForm.any_of), never_if: toList(ruleForm.never_if),
      senders_allowed: toList(ruleForm.senders_allowed), senders_blocked: toList(ruleForm.senders_blocked),
      to_contains: toList(ruleForm.to_contains), body_contains: toList(ruleForm.body_contains), has_attachment: ruleForm.has_attachment,
      attachment_name_contains: toList(ruleForm.attachment_name_contains), attachment_types: ruleForm.attachment_types,
      priority: Number(ruleForm.priority) || 100, active: ruleForm.active, each_mail_new: ruleForm.each_mail_new };
    await run("rule", async () => {
      if (ruleEditId) await api.updateRule(ruleEditId, body); else await api.addRule(body);
      setRuleOpen(false);
      setRules(await api.listRules(selected.id));
      await loadSources();
      setNotice(ruleForm.active ? "Saved. This rule waits for its own approval (Approval tab) - the other rules keep forwarding as before."
        : "Saved. The rule is off - it forwards nothing from now on.");
    });
  }

  const ruleColumns: Column<api.IntakeRule>[] = [
    { header: "Rule", render: (r) => (
      <span className="block">
        <span className="font-medium text-ink">{r.name}{!r.active && <span className="text-slate-400"> (off)</span>}</span>
        <span className="block text-xs text-slate-500">order {r.priority} · to {r.destination_email ?? "—"}</span>
        {r.approval && r.approval !== "off" && (
          <span className="mt-1 flex flex-wrap items-center gap-1.5">
            <Pill tone={RULE_TONE[r.approval]}>{RULE_LABEL[r.approval]}</Pill>
            {!!r.waiting_mails && <span className="text-xs text-brand-700">{r.waiting_mails} mail{r.waiting_mails === 1 ? "" : "s"} held</span>}
            {r.quiet && <span title={`Last mail ${when(r.last_match_at)}`}><Pill tone="slate">No mail for 30 days - clean up?</Pill></span>}
          </span>)}
        {r.origin && <span className="mt-1 flex items-center gap-1 text-xs text-violet-700"><Sparkles className="h-3.5 w-3.5" /> {r.origin}</span>}
      </span>) },
    { header: "Looks for", render: (r) => <span className="block min-w-[14rem] whitespace-normal text-sm text-slate-600">{ruleSummary(r)}</span> },
    { header: "", render: (r) => (
      <div className="flex justify-end gap-1">
        <Button size="sm" variant="ghost" onClick={() => openRule(r)} aria-label="Edit rule"><Pencil className="h-4 w-4" /></Button>
        <Button size="sm" variant="ghost" aria-label="Delete rule" onClick={() => run("delrule", async () => {
          if (!window.confirm(`Delete the rule "${r.name}"?`)) return;
          await api.deleteRule(r.id); setRules(await api.listRules(r.source_id)); await loadSources(); })}><Trash2 className="h-4 w-4" /></Button>
      </div>) },
  ];

  const initials = (s: api.IntakeSource) => (s.name || s.email).split(/[\s@._-]+/).filter(Boolean).slice(0, 2).map((w) => w[0]).join("").toUpperCase();
  const listColumns: Column<api.IntakeSource>[] = [
    { header: "Customer mailbox", render: (s) => (
      <span className="flex items-center gap-3">
        <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-brand-50 text-sm font-bold text-brand-700">{initials(s)}</span>
        <span className="block">
          {s.name && <span className="block font-semibold text-ink">{s.name}</span>}
          <span className={`flex items-center gap-1.5 text-brand-700 ${s.name ? "text-sm" : "font-semibold"}`}>{s.email}<ExternalLink className="h-3.5 w-3.5 text-slate-400" /></span>
          <span className="block text-xs text-slate-500">{s.tenant_name ?? "—"}{s.shipment_type ? ` · ${s.shipment_type}` : ""}</span>
        </span>
      </span>) },
    { header: "Status", render: (s) => (
      <span className="flex flex-col items-start gap-1">
        <Pill tone={MODE_TONE[s.mode]}>{s.mode === "on" ? <CheckCircle2 className="h-3.5 w-3.5" /> : s.mode === "watch" ? <Eye className="h-3.5 w-3.5" /> : null}{MODE_LABEL[s.mode]}</Pill>
        <span className={`text-xs ${s.approval === "approved" ? "text-emerald-700" : "text-amber-700"}`}>
          {s.approval === "approved" ? "Approved" : s.approval === "waiting"
            ? `${s.rules_waiting} rule${s.rules_waiting === 1 ? "" : "s"} waiting for approval` : "Not approved"}</span>
      </span>) },
    { header: "Forward to", render: (s) => (
      <span className="flex flex-col items-start gap-1 whitespace-normal text-sm">
        <span className="text-slate-700">{s.forward_to?.length ? s.forward_to.join(", ") : "—"}</span>
        <Pill tone="slate">{s.rules} rule{s.rules === 1 ? "" : "s"}</Pill>
      </span>) },
    { header: "Rules", render: (s) => s.rules ? <Pill tone="brand"><Layers className="h-3.5 w-3.5" /> {s.rules}</Pill> : <span className="text-slate-400">—</span> },
    { header: "Last 24 h", render: (s) => (
      <span className="flex items-center gap-2 whitespace-nowrap text-slate-700"><Mail className="h-4 w-4 text-slate-400" />
        <span className="flex flex-col">
          <span>{s.mode === "on" ? `${s.forwarded_today} forwarded` : `${s.watch_today} would forward`}</span>
          {!!s.possible_misses_today && <span className="text-xs text-rose-600">{s.possible_misses_today} possible missed pre-alert{s.possible_misses_today === 1 ? "" : "s"}</span>}
          {!!s.ai_today?.yes && <span className="text-xs text-emerald-700">{s.ai_today.yes} new pre-alert{s.ai_today.yes === 1 ? "" : "s"} found by AI</span>}
          {!!s.suggestions_open && <span className="text-xs text-violet-700">{s.suggestions_open} suggested rule{s.suggestions_open === 1 ? "" : "s"}</span>}
        </span></span>) },
    { header: "Checks", render: (s) => (
      <span className="flex items-start gap-2 whitespace-nowrap text-sm">
        <RefreshCw className="mt-0.5 h-4 w-4 text-brand-600" />
        <span>
          <span className="block text-slate-700">{s.check_every_minutes ? `Every ${s.check_every_minutes} min` : "Default interval"}</span>
          <span className="block text-xs text-slate-500">Last {when(s.last_check_at)}</span>
          {s.last_error && <span className="block text-xs text-rose-600">Problem - open to see</span>}
        </span>
      </span>) },
    { header: "Actions", render: (s) => (
      <Button size="sm" variant="secondary" title="Open in a new tab"
        onClick={(e) => { e.stopPropagation(); window.open(detailUrl(s.id), "_blank", "noopener"); }}><Pencil className="h-4 w-4" /></Button>) },
  ];

  const logSlNo = new Map(log.map((l, i) => [l.id, i + 1]));
  const logColumns: Column<api.IntakeLog>[] = [
    { header: "Sl No", render: (l) => <span className="text-slate-500">{logSlNo.get(l.id)}</span> },
    { header: "When", render: (l) => <span className="whitespace-nowrap text-slate-600">{when(l.created_at)}</span> },
    { header: "Result", render: (l) => (
      <span className="flex flex-col items-start gap-1">
        <Pill tone={DECISION_TONE[l.decision]}>{DECISION_LABEL[l.decision]}</Pill>
        {l.flag && <Pill tone={FLAG_TONE[l.flag]}>{FLAG_LABEL[l.flag]}</Pill>}
        {l.ai_answer && <Pill tone={AI_TONE[l.ai_answer]}><Sparkles className="h-3.5 w-3.5" /> {AI_LABEL[l.ai_answer]}</Pill>}
      </span>) },
    { header: "From", render: (l) => <span className="text-slate-600">{l.sender}</span> },
    { header: "Subject", render: (l) => <span className="text-ink">{l.subject}</span> },
    { header: "Why", render: (l) => <span className="text-slate-600">{l.rule_name ? `${l.rule_name}: ` : ""}{l.reason}</span> },
    { header: "", render: (l) => LATE.includes(l.decision) ? (
      <div className="flex justify-end gap-1">
        <Button size="sm" variant="secondary" onClick={() => { setFwdBox(tenantDestinations[0]?.id ?? ""); setFwdLog(l); }}>
          <Send className="h-4 w-4" /> Forward now</Button>
        {l.decision === "skipped" && (
          <Button size="sm" variant="ghost" onClick={() => suggestFrom(l.id)}><Lightbulb className="h-4 w-4" /> Suggest rule</Button>)}
      </div>) : null },
  ];

  const test = selected?.last_test;
  const matches = (test?.matches ?? []).filter((m) => !previewQuery.trim()
    || `${m.subject} ${m.sender} ${m.rule}`.toLowerCase().includes(previewQuery.trim().toLowerCase()));
  const previewColumns: Column<NonNullable<api.IntakeTest["matches"]>[number]>[] = [
    { header: "Mail", render: (m) => (
      <span className="block whitespace-normal">
        <span className="block text-ink">{m.subject}</span>
        <span className="block text-xs text-slate-500">{m.sender} · {m.date}</span>
      </span>) },
    { header: "Rule → forward to", render: (m) => (
      <span className="block whitespace-normal">
        <Pill tone="brand">{m.rule}</Pill>
        <span className="mt-1 block text-xs text-slate-500">{m.destination}</span>
      </span>) },
  ];
  // The checks run on the worker server; every_minutes is the web server's own setting (0 there), so the
  // mailboxes' last check says whether they really run.
  const lastCheckAt = sources.reduce((t, s) => Math.max(t, s.last_check_at ? Date.parse(s.last_check_at) : 0), 0);
  const checkedMinsAgo = lastCheckAt ? Math.max(0, Math.round((Date.now() - lastCheckAt) / 60000)) : null;
  const checksRun = !!master?.on && checkedMinsAgo !== null && checkedMinsAgo <= 90;
  const forwardTo = Array.from(new Set(rules.filter((r) => r.active).map((r) => r.destination_email).filter(Boolean)));

  const approvalBanner = selected && (() => {
    const a = selected.approval;
    const good = a === "approved";
    return (
      <div className={`flex flex-wrap items-center justify-between gap-4 rounded-xl border p-4 ${good ? "border-emerald-200 bg-emerald-50" : "border-amber-200 bg-amber-50"}`}>
        <div className="flex items-start gap-3">
          {good ? <CheckCircle2 className="mt-0.5 h-6 w-6 text-emerald-600" /> : <ShieldAlert className="mt-0.5 h-6 w-6 text-amber-600" />}
          <div>
            <p className="font-semibold text-ink">Forwarding approval</p>
            <p className="text-sm text-slate-600">
              {a === "approved" && `Every rule is approved (latest by ${selected.approved_by || "someone"} · ${when(selected.approved_at)}). Mails matching the rules are forwarded to Cargora.`}
              {a === "waiting" && `${selected.rules_waiting} new or edited rule${selected.rules_waiting === 1 ? " waits" : "s wait"} for approval`
                + (selected.waiting_mails ? ` (${selected.waiting_mails} mail${selected.waiting_mails === 1 ? "" : "s"} held)` : "")
                + ". The approved rules keep forwarding as before; an edited rule forwards on its approved copy until then."}
              {a === "none" && "No rule approved yet. Review the rules and the Email Preview, then approve to start forwarding."}
            </p>
          </div>
        </div>
        {good ? <Pill tone="emerald"><ShieldCheck className="h-3.5 w-3.5" /> Approved</Pill>
          : <Button size="sm" onClick={() => setTab("approval")}>Review and approve</Button>}
      </div>
    );
  })();

  return (
    <AppShell
      title="Mail Intake & Forwarding"
      icon={<Mail className="h-6 w-6" />}
      subtitle="Pull pre-alert mails from the customer's own mailbox and forward them to Cargora for job creation."
    >
      <div className="flex flex-col gap-5">
      {!isDetail && (
        <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
          <StatCard tinted icon={<Mail className="h-5 w-5" />} label="Mailboxes" value={sources.length}
            badge={<Pill tone="emerald">{sources.filter((s) => s.mode === "on").length} active</Pill>} />
          <StatCard tinted tone="emerald" icon={<Send className="h-5 w-5" />} label="Mails forwarded" valueCaption="Last 24 hours"
            value={sources.reduce((n, s) => n + (s.forwarded_today || 0), 0)} />
          <StatCard tinted tone="violet" icon={<TriangleAlert className="h-5 w-5" />} label="Mailboxes with a problem"
            value={sources.filter((s) => s.last_error).length} />
          <StatCard tinted tone="amber" icon={<Clock className="h-5 w-5" />} label={master?.every_minutes ? "Default check interval" : "Last mailbox check"}
            value={!master ? "-" : master.every_minutes ? `~${master.every_minutes} min`
              : checkedMinsAgo === null ? "Never" : checkedMinsAgo < 1 ? "Just now" : checkedMinsAgo < 120 ? `${checkedMinsAgo} min ago` : `${Math.round(checkedMinsAgo / 60)} h ago`} />
        </div>
      )}
      {master && (
        <Card className={`flex flex-wrap items-center gap-4 px-5 py-3 ${master.on ? "" : "border-amber-200 bg-amber-50/40"}`}>
          <div className="flex items-center gap-2 text-sm font-semibold text-ink">
            <Toggle checked={master.on} disabled={busy === "master"} label="Email pulling on or off for all mailboxes"
              onChange={() => run("master", async () => {
                if (master.on && !window.confirm("Switch email pulling off for every customer mailbox? Nothing will be forwarded until it is on again.")) return;
                setMaster(await api.setSwitch(!master.on));
              })} />
            {master.on ? "On" : "Off"}
          </div>
          <p className="min-w-64 flex-1 border-l border-slate-200 pl-4 text-sm text-slate-700">
            Email pulling is <b className="text-ink">{master.on ? "on" : "off"}</b>
            {master.on ? " for every customer mailbox below, each on its own interval." : " - no customer mailbox is read. Pre-alerts must be forwarded by hand."}
            {master.changed_at && <span className="text-slate-500"> Changed by {master.changed_by || "someone"} · {when(master.changed_at)}.</span>}
          </p>
          {master.on && master.every_minutes === 0 && !checksRun && (
            <span className="flex items-center gap-2 rounded-lg bg-amber-50 px-3 py-1.5 text-sm text-amber-800">
              <TriangleAlert className="h-4 w-4" /> No mailbox was checked in the last 90 minutes - automatic checks may be off on the server.
            </span>
          )}
        </Card>
      )}

      {error && <Alert>{error}</Alert>}
      {notice && <p className="rounded-lg bg-emerald-50 px-3.5 py-2.5 text-sm text-emerald-700">{notice}</p>}

      {!isDetail && (
        <Tabs value={listTab} onChange={setListTab}
          items={[{ key: "mailboxes", label: "Mailboxes", icon: <Inbox className="h-4 w-4" /> },
            { key: "portals", label: "Portals", icon: <Globe className="h-4 w-4" /> },
            { key: "gap", label: "Gap check", icon: <Search className="h-4 w-4" /> }]} />
      )}

      {!isDetail && listTab === "gap" && (
        <MailGapCheck tenants={tenants} destinations={destinations}
          initialTenantId={tenantId || (tenants.find((x) => x.name.toLowerCase().startsWith("4s"))?.id ?? tenants[0]?.id ?? "")} />
      )}

      {!isDetail && listTab === "portals" && (
        <MailPortals tenants={tenants} destinations={destinations} initialTenantId={tenantId} />
      )}

      {!isDetail && listTab === "mailboxes" && (
        <Card className="p-5">
          <div className="mb-4 flex flex-wrap items-end justify-between gap-3">
            <div className="flex flex-wrap items-end gap-3">
              <div className="w-56">
                <Select label="Customer" value={tenantId} onChange={(e) => setTenantId(e.target.value)}>
                  <option value="">All customers</option>
                  {tenants.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
                </Select>
              </div>
              <div className="w-72">
                <Select label="Forward to" value={fwdFilter} onChange={(e) => setFwdFilter(e.target.value)}>
                  <option value="">All</option>
                  {forwardChoices.map((f) => <option key={f} value={f}>{f}</option>)}
                  <option value="-">Not forwarding (no active rule)</option>
                </Select>
              </div>
              <div className="w-44">
                <Select label="Status" value={statusFilter} onChange={(e) => setStatusFilter(e.target.value)}>
                  <option value="">All</option>
                  {(Object.keys(MODE_LABEL) as api.IntakeMode[]).map((m) => <option key={m} value={m}>{MODE_LABEL[m]}</option>)}
                </Select>
              </div>
              <div className="relative w-72">
                <Search className="pointer-events-none absolute left-3 top-[2.45rem] z-10 h-4 w-4 text-slate-400" />
                <Input label="Search mailbox" value={search} onChange={(e) => setSearch(e.target.value)} className="pl-9" placeholder="airimport@…" />
              </div>
            </div>
            <Button onClick={() => setAddOpen(true)} disabled={!tenants.length}><Plus className="h-4 w-4" /> Add Mail Intake</Button>
          </div>
          <DataTable columns={listColumns} rows={visibleSources} keyFor={(s) => s.id}
            onRowClick={(s) => window.open(detailUrl(s.id), "_blank", "noopener")}
            emptyMessage={loaded ? "No customer mailbox yet - press Add Mail Intake." : "Loading…"} />
          <p className="mt-3 text-xs text-slate-500">
            Click a mailbox to open it in a new browser tab. Cargora's own mailboxes (where mails are forwarded to) are on
            the <Link to="/super-admin/email-puller" className="font-medium text-brand-600 underline">Email Puller</Link> page.
          </p>
        </Card>
      )}

      {isDetail && (selected ? (
          <Card className="p-5">
            <Link to="/super-admin/mail-intake" className="mb-3 inline-flex items-center gap-1 text-sm font-medium text-brand-600 hover:underline">
              <ArrowLeft className="h-4 w-4" /> All mailboxes
            </Link>
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="flex items-center gap-3">
                <span className="flex h-11 w-11 items-center justify-center rounded-xl bg-brand-50 text-brand-600"><Inbox className="h-6 w-6" /></span>
                <div>
                  <div className="flex items-center gap-2">
                    <h2 className="text-xl font-bold text-ink">{selected.name || selected.email}</h2>
                    <Pill tone={MODE_TONE[selected.mode]}>{MODE_LABEL[selected.mode]}</Pill>
                  </div>
                  <p className="text-sm text-slate-500">{selected.name ? `${selected.email} · ` : ""}{selected.tenant_name} · last check {when(selected.last_check_at)}</p>
                </div>
              </div>
              <div className="flex items-center gap-3">
                <span className="text-sm font-medium text-ink">{selected.mode === "paused" ? "Disabled" : "Enabled"}</span>
                <Toggle checked={selected.mode !== "paused"} disabled={busy === "enabled"} label="This mailbox on or off" onChange={toggleEnabled} />
                <Button size="sm" variant="ghost" aria-label="Remove mailbox" onClick={() => run("delsrc", async () => {
                  if (!window.confirm(`Remove ${selected.email} with its rules and log? The mailbox itself is not touched.`)) return;
                  await api.deleteSource(selected.id); await loadSources(); })}>
                  <Trash2 className="h-4 w-4" />
                </Button>
              </div>
            </div>
            {selected.last_error && <div className="mt-3"><Alert>{selected.last_error}</Alert></div>}

            <Tabs className="my-5" value={tab} onChange={setTab} items={[
              { key: "config", label: "Configuration", icon: <Settings2 className="h-4 w-4" /> },
              { key: "filters", label: "Filters", icon: <Filter className="h-4 w-4" />, count: rules.length },
              { key: "preview", label: "Email Preview", icon: <Eye className="h-4 w-4" /> },
              { key: "approval", label: "Approval", icon: <ShieldCheck className="h-4 w-4" /> },
              { key: "suggest", label: "Suggested rules", icon: <Sparkles className="h-4 w-4" />, count: selected.suggestions_open || undefined },
              { key: "log", label: "Logs", icon: <ScrollText className="h-4 w-4" /> },
            ]} />

            {tab === "config" && (
              <div className="flex flex-col gap-5">
                <Block title="Email accounts" icon={<Mail />}>
                  <div className="mb-4 flex max-w-xl items-end gap-2">
                    <div className="flex-1">
                      <Input label="Name" value={nameEdit} onChange={(e) => setNameEdit(e.target.value)} placeholder="e.g. Nokia Air Import pre-alerts" />
                    </div>
                    <Button variant="secondary" disabled={nameEdit.trim() === (selected.name ?? "") || busy === "name"} isLoading={busy === "name"}
                      onClick={() => run("name", async () => { await api.updateSource(selected.id, { name: nameEdit.trim() }); await loadSources(); setNotice("Name saved."); })}>
                      <Save className="h-4 w-4" /> Save name
                    </Button>
                  </div>
                  <div className="mb-4 max-w-sm">
                    <Select label="Shipment type of this mailbox" value={selected.shipment_type ?? ""} disabled={busy === "type"}
                      onChange={(e) => { const v = e.target.value; if (v) run("type", async () => { await api.updateSource(selected.id, { shipment_type: v }); await loadSources(); }); }}>
                      {!selected.shipment_type && <option value="">Not set - choose one</option>}
                      {api.SHIPMENT_TYPES.map((t) => <option key={t} value={t}>{t}</option>)}
                      <option value={api.SEVERAL}>{api.SEVERAL_LABEL}</option>
                    </Select>
                    <p className="mt-1 text-xs text-slate-500">{selected.shipment_type === api.SEVERAL
                      ? "This mailbox gets more than one kind of mail: each rule names the Cargora mailbox it forwards to."
                      : "Rules forward only to the Cargora mailbox whose template has this shipment type."}</p>
                  </div>
                  <div className="grid items-end gap-3 md:grid-cols-[minmax(0,1fr)_auto_minmax(0,1fr)]">
                    <div>
                      <p className="mb-1.5 text-sm font-medium text-slate-700">Source email (customer pre-alerts)</p>
                      <div className="flex items-center gap-2 rounded-lg border border-slate-200 bg-slate-50 px-3 py-2.5 text-sm text-ink">
                        <Mail className="h-4 w-4 text-slate-400" /> {selected.email}
                      </div>
                    </div>
                    <ArrowRight className="mb-3 hidden h-5 w-5 text-slate-400 md:block" />
                    <div>
                      <p className="mb-1.5 text-sm font-medium text-slate-700">Forward to (Cargora, job creation)</p>
                      <div className="flex min-h-[2.75rem] flex-wrap items-center gap-2 rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-sm text-ink">
                        {forwardTo.length ? forwardTo.map((d) => <span key={d} className="flex items-center gap-1.5"><Mail className="h-4 w-4 text-slate-400" />{d}</span>)
                          : <span className="text-slate-500">Set by the rules - <button type="button" className="font-medium text-brand-600 underline" onClick={() => setTab("filters")}>add a rule</button></span>}
                      </div>
                    </div>
                  </div>
                  <p className="mb-2 mt-5 text-sm font-medium text-slate-700">Mode</p>
                  <div className="flex flex-col gap-3 md:flex-row">
                    <ModeCard active={selected.mode === "on"} title="Automatic forwarding" text="Pull and forward matching mails to create jobs"
                      onClick={() => chooseMode("on")} disabled={busy === "mode" || selected.mode === "paused"} />
                    <ModeCard active={selected.mode === "watch"} title="Watch only" text="Check and log every mail, forward nothing"
                      onClick={() => chooseMode("watch")} disabled={busy === "mode" || selected.mode === "paused"} />
                  </div>
                  {selected.mode === "paused" && <p className="mt-2 text-sm text-slate-500">This mailbox is disabled - switch it on at the top right to choose a mode.</p>}
                </Block>

                <Block title="Pulling schedule" icon={<CalendarClock />}>
                  <div className="grid gap-4 md:grid-cols-2">
                    <div>
                      <Input label="Start pulling from" type="datetime-local" value={startEdit} onChange={(e) => setStartEdit(e.target.value)} />
                      <p className="mt-1 text-xs text-slate-500">{startEdit ? "Mail before this moment is never forwarded. A future time waits until then." : "Empty: every mail in the mailbox, however old. Switching the mailbox On fills this with that moment, so a shipment filed weeks ago is not sent again."}</p>
                    </div>
                    <div>
                      <Select label="Pulling interval" value={everyEdit} onChange={(e) => setEveryEdit(e.target.value)}>
                        <option value="0">Default{master?.every_minutes ? ` (every ${master.every_minutes} min)` : ""}</option>
                        {api.CHECK_EVERY_CHOICES.map((m) => <option key={m} value={String(m)}>Every {m} minute{m > 1 ? "s" : ""}</option>)}
                      </Select>
                      <p className="mt-1 flex items-center gap-1 text-xs text-slate-500"><Clock className="h-3.5 w-3.5" /> Last check {when(selected.last_check_at)}</p>
                    </div>
                  </div>
                </Block>

                <Block title="Shipment check" icon={<ScanSearch />}>
                  <p className="mb-3 text-sm text-slate-600">Compares the AWB / HAWB numbers in each mail's subject with the customer's
                    Cargora jobs and forwarded mails of the last 30 days. A mail naming a shipment Cargora already has is a reminder or a
                    second copy; a skipped mail from outside naming a new shipment is flagged as a possible missed pre-alert (Log tab).</p>
                  <div className="flex flex-col gap-3 md:flex-row">
                    {SHIPMENT_CHECK.map((o) => (
                      <ModeCard key={o.key} active={(selected.shipment_check ?? "off") === o.key} title={o.title} text={o.text}
                        disabled={busy === "shipment_check"} onClick={() => chooseCheck("shipment_check", "Shipment check", o.key)} />))}
                  </div>
                  {(selected.shipment_check ?? "off") !== "off" && selected.shipment_check_from && (
                    <p className="mt-3 text-sm text-slate-600">Works on mail from {when(selected.shipment_check_from)}.</p>)}
                </Block>

                <MailIgnoreList key={selected.id} source={selected}
                  onSaved={(msg) => { setNotice(msg); loadSources().catch(() => undefined); }} />

                <Block title="AI check" icon={<Sparkles />}>
                  <p className="mb-3 text-sm text-slate-600">The rules decide first. The AI is asked only about a mail no rule took that
                    comes from outside the customer, carries documents (PDF, Excel, Word, zip) and names no shipment Cargora already has -
                    and never about a mail a rule for that sender refused for one of its skip words (ARRIVAL, LANDING ...): a person already said no.
                    It reads the sender, subject, file names and the start of the body - never the documents - and answers: new pre-alert
                    yes / no / unsure. At most 300 mails a day. Its yes answers become suggested rules (Suggested rules tab), so it is
                    needed less over time.</p>
                  <div className="flex flex-col gap-3 md:flex-row">
                    {AI_CHECK.map((o) => (
                      <ModeCard key={o.key} active={(selected.ai_check ?? "off") === o.key} title={o.title} text={o.text}
                        disabled={busy === "ai_check"} onClick={() => chooseCheck("ai_check", "AI check", o.key)} />))}
                  </div>
                  {(selected.ai_check ?? "off") !== "off" && selected.ai_check_from && (
                    <p className="mt-3 text-sm text-slate-600">Works on mail from {when(selected.ai_check_from)}.</p>)}
                  {(selected.ai_check ?? "off") !== "off" && (
                    <p className="mt-3 text-sm text-slate-600">Last 24 h: {selected.ai_today?.yes ?? 0} new pre-alert(s), {selected.ai_today?.unsure ?? 0} unsure,
                      {" "}{selected.ai_today?.no ?? 0} not a pre-alert.{" "}
                      <button type="button" className="font-medium text-brand-600 underline" onClick={() => { setLogFilter("ai:unsure"); setTab("log"); }}>See the unsure ones</button></p>)}
                  {selected.ai_check === "on" && selected.mode !== "on" && (
                    <p className="mt-2 text-sm text-amber-700">The mailbox is in Watch only - the AI's answers are logged, nothing is forwarded.</p>)}
                </Block>

                <Block title="Replies about a shipment with no job" icon={<ScanSearch />}>
                  <p className="mb-3 text-sm text-slate-600">With the shipment check or AI check on, a "RE:" mail naming a house bill Cargora
                    has no job for is taken as a new pre-alert. Pick "Only with an invoice" when the team also works shipments outside Cargora:
                    their replies carry e-way bills and certificates, and each would make a job.</p>
                  <div className="flex flex-col gap-3 md:flex-row">
                    {REPLIES.map((o) => (
                      <ModeCard key={o.title} active={!!selected.reply_needs_invoice === o.needsInvoice} title={o.title} text={o.text}
                        disabled={busy === "replies"} onClick={() => !!selected.reply_needs_invoice !== o.needsInvoice && run("replies", async () => {
                          await api.updateSource(selected.id, { reply_needs_invoice: o.needsInvoice }); await loadSources();
                          setNotice(`Replies: ${o.title} - from the next check.`); })} />))}
                  </div>
                </Block>

                <Block title="Re-check from a time" icon={<RotateCcw />}>
                  <div className="flex flex-wrap items-end gap-3">
                    <div className="min-w-[14rem]">
                      <Input label="Re-check mails from" type="datetime-local" value={recheckAt} onChange={(e) => setRecheckAt(e.target.value)} />
                    </div>
                    <Button variant="secondary" isLoading={busy === "recheck"} disabled={!recheckAt || selected.mode === "paused"} onClick={() => run("recheck", async () => {
                      const since = new Date(recheckAt);
                      if (!window.confirm(`Check every mail since ${since.toLocaleString()} again with today's rules? Mails already forwarded are not copied twice.`)) return;
                      const r = await api.recheck(selected.id, since.toISOString()); await loadSources();
                      const c = r.checked;
                      setRecheckAt("");
                      setNotice(`Re-check set from ${since.toLocaleString()} (${r.cleared} earlier decision(s) cleared). `
                        + (r.error ? `The check now failed (${r.error}); the next scheduled check does it.`
                          : c ? `Checked: ${c.looked ?? 0} mail(s), ${c.forwarded ?? 0} forwarded, ${c.watch ?? 0} would forward, ${c.skipped ?? 0} skipped.`
                            : "It runs at the next check (email pulling is off or the mailbox is not on)."));
                    })}>
                      <RotateCcw className="h-4 w-4" /> Re-check
                    </Button>
                  </div>
                  <p className="mt-1 text-xs text-slate-500">After adding or changing a rule: mails skipped since this time are judged again with today's rules. Mails already forwarded are never copied twice. This also moves "Start pulling from" to this time.</p>
                </Block>

                {approvalBanner}

                <div className="flex flex-wrap items-center justify-between gap-3 border-t border-slate-100 pt-4">
                  <div className="flex gap-2">
                    <Button variant="secondary" isLoading={!!test?.running || busy === "test"} onClick={() => run("test", async () => {
                      await api.testPast(selected.id, 7); await loadSources(); setTab("preview"); })}>
                      <Play className="h-4 w-4" /> Test now
                    </Button>
                    <Button variant="secondary" isLoading={busy === "check"} disabled={selected.mode === "paused" || master?.on === false} onClick={() => run("check", async () => {
                      const r = await api.checkNow(selected.id); await loadSources();
                      setNotice(r.started_at_uid != null ? "First check done - reading starts from the start time (old mail is never sent)."
                        : `Checked: ${r.looked ?? 0} new mail(s), ${r.forwarded ?? 0} forwarded, ${r.watch ?? 0} would forward, `
                          + `${r.waiting ? `${r.waiting} held for approval, ` : ""}${r.skipped ?? 0} skipped.`); })}>
                      <RefreshCw className="h-4 w-4" /> Fetch now
                    </Button>
                  </div>
                  <div className="flex gap-2">
                    <Button variant="secondary" disabled={!scheduleDirty} onClick={() => { setStartEdit(toLocalInput(selected.start_from)); setEveryEdit(String(selected.check_every_minutes ?? 0)); }}>Cancel</Button>
                    <Button disabled={!scheduleDirty} isLoading={busy === "save"} onClick={saveSchedule}>Save changes</Button>
                  </div>
                </div>
              </div>
            )}

            {tab === "filters" && (
              <div className="flex flex-col gap-3">
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <p className="text-sm text-slate-600">Which mails are forwarded, and where. Rules are checked in order; the first match wins. A new or edited rule needs its own approval - the other rules keep forwarding meanwhile. Switching a rule off or deleting it takes effect at once.</p>
                  <Button size="sm" onClick={() => openRule()} disabled={!tenantDestinations.length}><Plus className="h-4 w-4" /> Add rule</Button>
                </div>
                {!tenantDestinations.length && <Alert>{selected.shipment_type
                  ? `This customer has no Cargora mailbox with a ${selected.shipment_type} template yet - connect one on the Email Puller page first.`
                  : "This customer has no Cargora mailbox yet - connect one on the Email Puller page first."}</Alert>}
                <DataTable columns={ruleColumns} rows={rules} keyFor={(r) => r.id}
                  emptyMessage="No rule yet - nothing will be forwarded. Add one per customer and shipment type (e.g. Nokia - Air Import)." />
              </div>
            )}

            {tab === "preview" && (
              <div className="flex flex-col gap-4">
                <div className="flex flex-wrap items-end gap-3">
                  <div className="w-32">
                    <Select label="Days" value={testDays} onChange={(e) => setTestDays(e.target.value)}>
                      {["7", "14", "30", "60"].map((d) => <option key={d} value={d}>{d}</option>)}
                    </Select>
                  </div>
                  <Button isLoading={!!test?.running} onClick={() => run("test", async () => { await api.testPast(selected.id, Number(testDays)); await loadSources(); })}>
                    <Play className="h-4 w-4" /> Run preview
                  </Button>
                  <p className="text-sm text-slate-600">Read-only: today's rules over past mail. Nothing is forwarded or marked read.</p>
                </div>
                {test?.running && <p className="text-sm text-slate-600">Reading the mailbox… a month takes a few minutes.</p>}
                {test?.error && <Alert>{test.error}</Alert>}
                {test && !test.running && !test.error && test.inbox != null && (
                  <>
                    <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
                      {[["Mails read", test.inbox], ["Would forward", test.would_forward], ["Forwarded by hand", test.manual],
                        ["Of those, the rules catch", test.manual_caught]].map(([k, v]) => (
                        <div key={String(k)} className="rounded-xl border border-slate-200 p-4">
                          <p className="text-xs font-medium text-slate-500">{k}</p>
                          <p className="text-2xl font-semibold text-ink">{v ?? 0}</p>
                        </div>))}
                    </div>
                    <p className="text-sm text-slate-600">
                      Last {test.days} days, run {when(test.at)}. {test.forward_not_manual ?? 0} pre-alert(s) the rules would send were never forwarded by hand.
                    </p>
                    {!!test.manual_missed?.length && (
                      <Alert>Forwarded by hand but not caught by the rules: {test.manual_missed.join(" · ")}</Alert>)}
                    <div className="flex items-end justify-between gap-3">
                      <p className="font-semibold text-ink">Mails that would be forwarded ({test.matches?.length ?? 0})</p>
                      <div className="w-64"><Input label="Search" value={previewQuery} onChange={(e) => setPreviewQuery(e.target.value)} placeholder="subject, sender, rule" /></div>
                    </div>
                    {test.matches ? <DataTable columns={previewColumns} rows={matches} keyFor={(m) => `${m.date}-${m.subject}-${m.sender}`} emptyMessage="Nothing matches." />
                      : <p className="text-sm text-slate-500">Run the preview again to list every matching mail.</p>}
                    {!!test.examples_skipped_close?.length && (
                      <div><p className="mb-1 text-sm font-medium text-ink">Close, but skipped</p>
                        <ul className="list-disc pl-5 text-sm text-slate-600">{test.examples_skipped_close.map((x, i) => <li key={i}>{x.subject} <span className="text-slate-400">- {x.why}</span></li>)}</ul></div>)}
                  </>
                )}
                {!test && <EmptyState icon={<Eye className="h-6 w-6" />} title="No preview yet" text="Add a rule, then run a preview on the last 30 days." />}
              </div>
            )}

            {tab === "approval" && (
              <div className="flex flex-col gap-4">
                {approvalBanner}
                {approval && (
                  <>
                    <div className="grid gap-3 md:grid-cols-3">
                      {[["Source mailbox", approval.source], ["Start pulling from", approval.start_from ? when(approval.start_from) : "When it was added"],
                        ["Pulling interval", approval.check_every_minutes ? `Every ${approval.check_every_minutes} min` : `Default${master?.every_minutes ? ` (${master.every_minutes} min)` : ""}`]].map(([k, v]) => (
                        <div key={k} className="rounded-xl border border-slate-200 p-4">
                          <p className="text-xs font-medium text-slate-500">{k}</p>
                          <p className="mt-1 font-semibold text-ink">{v}</p>
                        </div>))}
                    </div>
                    <div className="flex flex-col gap-3">
                      <p className="font-semibold text-ink">Waiting for approval ({approval.rules.filter(isWaiting).length})</p>
                      {!approval.rules.filter(isWaiting).length && <p className="text-sm text-slate-500">Nothing waits - every active rule is approved.</p>}
                      {approval.rules.filter(isWaiting).map((r) => {
                        const old = r.approval === "changed" ? approvedCopy(r) : null;
                        const held = r.waiting_mails ?? 0;
                        const fwd = forwardHeld[r.id] ?? true;
                        return (
                          <div key={r.id} className="rounded-xl border border-amber-200 p-4">
                            <div className="flex flex-wrap items-center justify-between gap-2">
                              <span className="flex flex-wrap items-center gap-2">
                                <span className="font-semibold text-ink">{r.name}</span>
                                <Pill tone="amber">{r.approval === "new" ? "New rule" : "Edited"}</Pill>
                                {!!held && <Pill tone="brand">{held} mail{held === 1 ? "" : "s"} held</Pill>}
                              </span>
                              <span className="text-xs text-slate-500">order {r.priority}</span>
                            </div>
                            <div className={`mt-3 grid gap-3 ${old ? "md:grid-cols-2" : ""}`}>
                              {old && (
                                <div className="rounded-lg bg-slate-50 p-3 text-sm">
                                  <p className="text-xs font-medium text-slate-500">Forwarding today (approved {when(r.approved_at)}{r.approved_by ? ` by ${r.approved_by}` : ""})</p>
                                  <p className="mt-1 text-slate-700">{ruleSummary(old) || "—"}</p>
                                  <p className="mt-1 text-xs text-slate-500">order {old.priority} · to {old.destination_email ?? "—"}</p>
                                </div>)}
                              <div className="rounded-lg bg-brand-50 p-3 text-sm">
                                <p className="text-xs font-medium text-slate-500">{old ? "After approval" : "Looks for"}</p>
                                <p className="mt-1 text-slate-700">{ruleSummary(r) || "—"}</p>
                                <p className="mt-1 text-xs text-slate-500">order {r.priority} · to {r.destination_email ?? "—"}</p>
                              </div>
                            </div>
                            <div className="mt-3 flex flex-wrap items-center justify-between gap-3">
                              {held ? (
                                <span className="flex items-center gap-2 text-sm text-slate-700">
                                  <Toggle checked={fwd} label="Also forward the held mails" onChange={() => setForwardHeld((m) => ({ ...m, [r.id]: !fwd }))} />
                                  {fwd ? `Also forward the ${held} held mail${held === 1 ? "" : "s"} now` : `Do not forward the ${held} held mail${held === 1 ? "" : "s"}`}
                                </span>) : <span className="text-sm text-slate-500">No mail held yet.</span>}
                              <Button size="sm" isLoading={busy === `approve-${r.id}`} onClick={() => run(`approve-${r.id}`, async () => {
                                const res = await api.approveRule(r.id, fwd);
                                setRules(await api.listRules(selected.id)); await loadSources();
                                setNotice(`"${res.rule}" approved.`
                                  + (res.forwarded ? ` ${res.forwarded} held mail(s) forwarded.` : "")
                                  + (res.discarded ? ` ${res.discarded} held mail(s) not forwarded.` : "")
                                  + (res.error ? ` ${res.left} mail(s) still held: ${res.error}` : ""));
                              })}><ShieldCheck className="h-4 w-4" /> Approve this rule</Button>
                            </div>
                          </div>);
                      })}
                    </div>
                    <div>
                      <p className="mb-2 font-semibold text-ink">Approved and forwarding ({approval.rules.filter((r) => r.approval === "approved").length})</p>
                      <DataTable columns={ruleColumns.slice(0, 2)} rows={approval.rules.filter((r) => r.approval === "approved")} keyFor={(r) => r.id}
                        emptyMessage={approval.rules.length ? "No rule approved yet." : "No active rule - add one on the Filters tab."} />
                    </div>
                    <div className="rounded-xl border border-slate-200 p-4 text-sm">
                      <p className="font-semibold text-ink">Latest Email Preview</p>
                      {approval.test ? (
                        <p className="mt-1 text-slate-600">Last {approval.test.days} days, run {when(approval.test.at)}: {approval.test.would_forward} would be forwarded;
                          the team forwarded {approval.test.manual} by hand and the rules catch {approval.test.manual_caught} of them.</p>
                      ) : <p className="mt-1 text-amber-700">No preview run yet - run one on the Email Preview tab before approving.</p>}
                    </div>
                    <div className="flex flex-wrap items-center justify-end gap-3">
                      {selected.mode === "on"
                        ? <Button variant="secondary" isLoading={busy === "mode"} onClick={() => chooseMode("watch")}>Back to Watch only</Button>
                        : <Button isLoading={busy === "approve"} disabled={!approval.rules.length || selected.mode === "paused"} onClick={() => run("approve", async () => {
                          await api.approve(selected.id); setRules(await api.listRules(selected.id)); await loadSources();
                          setNotice("Approved - matching mails are forwarded to Cargora from the next check."); })}>
                          <ShieldCheck className="h-4 w-4" /> {approval.rules.some(isWaiting) ? "Approve all and switch On" : "Switch On"}
                        </Button>}
                    </div>
                  </>
                )}
              </div>
            )}

            {tab === "suggest" && (
              <div className="flex flex-col gap-4">
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <p className="max-w-3xl text-sm text-slate-600">When the AI says yes (or someone forwards by hand) to 3 or more mails from one
                    sender with the same subject words and different shipment numbers, Cargora suggests a rule. Check the words and the test on
                    the last 14 days, then approve it - the rule is added, already approved, and the next such mail goes through it without AI.
                    A rejected suggestion is never made again.</p>
                  <Tabs value={suggestStatus} onChange={setSuggestStatus}
                    items={[{ key: "open", label: "Open" }, { key: "approved", label: "Approved" }, { key: "rejected", label: "Rejected" }]} />
                </div>
                {!suggestions.length && (
                  <EmptyState icon={<Sparkles className="h-6 w-6" />} title={suggestStatus === "open" ? "No suggested rule" : `None ${suggestStatus}`}
                    text={(selected.ai_check ?? "off") === "off" ? "Switch the AI check to Watch or On (Configuration tab) - its answers become suggestions."
                      : "Suggestions appear once the AI finds 3 or more pre-alerts of one kind that no rule takes."} />)}
                {suggestions.map((g) => {
                  const e = suggestionEdit(g);
                  const set = (patch: Partial<SuggestionEdit>) => setSuggestEdit((m) => ({ ...m, [g.id]: { ...e, ...patch } }));
                  const t = g.test ?? {};
                  return (
                    <div key={g.id} className="rounded-xl border border-violet-200 p-4">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <span className="flex flex-wrap items-center gap-2">
                          <Sparkles className="h-4 w-4 text-violet-600" />
                          <span className="font-semibold text-ink">{g.name}</span>
                          <Pill tone="violet">from {fromList(g.senders_allowed)}</Pill>
                          {g.status !== "open" && <Pill tone={g.status === "approved" ? "emerald" : "slate"}>
                            {g.status === "approved" ? "Approved" : "Rejected"}{g.decided_by ? ` by ${g.decided_by}` : ""} · {when(g.decided_at)}</Pill>}
                        </span>
                        <span className="text-xs text-slate-500">suggested {when(g.created_at)}</span>
                      </div>
                      {g.status === "open" ? (
                        <div className="mt-3 grid gap-3 md:grid-cols-3">
                          <Input label="Subject must contain" value={e.words} onChange={(ev) => set({ words: ev.target.value })} />
                          <Input label="Never if the subject contains" value={e.never} onChange={(ev) => set({ never: ev.target.value })} />
                          <Select label="Forward to (Cargora mailbox)" value={e.box} onChange={(ev) => set({ box: ev.target.value })}>
                            {!e.box && <option value="">Choose…</option>}
                            {tenantDestinations.map((d) => <option key={d.id} value={d.id}>{d.email}{d.shipment_type ? ` (${d.shipment_type})` : ""}</option>)}
                          </Select>
                        </div>
                      ) : (
                        <p className="mt-2 text-sm text-slate-600">Subject has {fromList(g.must_contain)} · never if {fromList(g.never_if) || "—"} · to {g.destination_email ?? "—"}</p>
                      )}
                      <div className="mt-3 grid gap-3 md:grid-cols-2">
                        <div className="rounded-lg bg-slate-50 p-3 text-sm">
                          <p className="text-xs font-medium text-slate-500">Why: {g.examples.length} pre-alert{g.examples.length === 1 ? "" : "s"} like this</p>
                          <ul className="mt-1 flex flex-col gap-1">
                            {g.examples.map((x) => (
                              <li key={x.log_id} className="text-slate-700">{x.subject}
                                <span className="block text-xs text-slate-500">{x.sender} · {when(x.at)} · {x.by}</span></li>))}
                          </ul>
                        </div>
                        <div className="rounded-lg bg-brand-50 p-3 text-sm">
                          <p className="text-xs font-medium text-slate-500">Test on the last {t.days ?? 14} days of the log{t.at ? ` (${when(t.at)})` : ""}</p>
                          <p className="mt-1 text-slate-700">Takes <b>{t.matches ?? 0}</b> mail(s): {t.already_forwarded ?? 0} already forwarded,
                            {" "}<b>{t.new ?? 0}</b> that were not.</p>
                          {!!t.ai_no?.length && (
                            <div className="mt-2">
                              <p className="flex items-center gap-1 text-xs font-medium text-rose-700"><TriangleAlert className="h-3.5 w-3.5" /> It would also take {t.ai_no.length} mail(s) the AI said are not pre-alerts:</p>
                              <ul className="mt-1 flex flex-col gap-1">{t.ai_no.map((x) => (
                                <li key={x.log_id} className="text-slate-700">{x.subject}<span className="block text-xs text-slate-500">{x.ai_note}</span></li>))}</ul>
                            </div>)}
                          {!t.ai_no?.length && !!t.examples?.length && (
                            <ul className="mt-2 flex flex-col gap-1">{t.examples.slice(0, 5).map((x) => (
                              <li key={x.log_id} className="text-xs text-slate-600">{x.subject} · {DECISION_LABEL[x.decision] ?? x.decision}</li>))}</ul>)}
                        </div>
                      </div>
                      {g.status === "open" && (
                        <div className="mt-3 flex flex-wrap justify-end gap-2">
                          <Button size="sm" variant="ghost" isLoading={busy === `stest-${g.id}`} onClick={() => run(`stest-${g.id}`, async () => {
                            const r = await api.testSuggestion(g.id, suggestionChanges(e));
                            setSuggestions((l) => l.map((x) => (x.id === g.id ? { ...x, test: r.test } : x))); })}>
                            <Play className="h-4 w-4" /> Test again</Button>
                          <Button size="sm" variant="secondary" isLoading={busy === `sreject-${g.id}`} onClick={() => run(`sreject-${g.id}`, async () => {
                            if (!window.confirm(`Reject "${g.name}"? It is never suggested again.`)) return;
                            await api.rejectSuggestion(g.id);
                            setSuggestions(await api.listSuggestions(selected.id, suggestStatus)); await loadSources();
                            setNotice("Rejected - it is not suggested again."); })}>
                            <ThumbsDown className="h-4 w-4" /> Reject</Button>
                          <Button size="sm" disabled={!e.box || !toList(e.words).length} isLoading={busy === `sapprove-${g.id}`} onClick={() => run(`sapprove-${g.id}`, async () => {
                            const rule = await api.approveSuggestion(g.id, suggestionChanges(e));
                            setSuggestions(await api.listSuggestions(selected.id, suggestStatus));
                            setRules(await api.listRules(selected.id)); await loadSources();
                            setNotice(`Rule "${rule.name}" added and approved - such mails are forwarded by the rule from the next check.`); })}>
                            <ThumbsUp className="h-4 w-4" /> Approve and add rule</Button>
                        </div>)}
                    </div>);
                })}
              </div>
            )}

            {tab === "log" && (
              <div className="flex flex-col gap-3">
                <Tabs value={logPeriod} onChange={setLogPeriod} items={LOG_PERIODS} />
                <div className="flex flex-wrap items-end gap-3">
                  <Tabs value={logFilter} onChange={setLogFilter}
                    items={[{ key: "", label: "All" }, { key: "forwarded", label: "Forwarded" }, { key: "watch", label: "Would forward" },
                      { key: "flag:new_number", label: "Possible missed pre-alerts" },
                      { key: "ai:yes", label: "AI: new pre-alert" }, { key: "ai:unsure", label: "AI: unsure" },
                      { key: "waiting", label: "Waiting for approval" }, { key: "skipped", label: "Skipped" }, { key: "error", label: "Errors" }]} />
                  <div className="w-64"><Input label="Search subject or sender" value={logQuery} onChange={(e) => setLogQuery(e.target.value)} /></div>
                </div>
                <p className="text-sm text-slate-500">{log.length} mail{log.length === 1 ? "" : "s"}{log.length >= 200 ? " (the latest 200)" : ""}</p>
                <DataTable columns={logColumns} rows={log} keyFor={(l) => l.id} emptyMessage={logPeriod ? "Nothing logged in this period." : "Nothing logged yet - the first check only marks where reading starts."} />
              </div>
            )}
          </Card>
        ) : loaded && (
          <Card className="p-10"><EmptyState icon={<Inbox className="h-6 w-6" />} title="Mailbox not found"
            text="It may have been removed. Go back to the Mail Intake list." /></Card>
        ))}
      </div>

      <Modal open={!!startAsk} onClose={() => setStartAsk(null)} title={START_TITLE[startAsk?.what ?? "mode"]} maxWidth="max-w-lg">
        {startAsk && (
          <div className="flex flex-col gap-4">
            <p className="text-sm text-slate-600">
              {startAsk.what === "mode" ? (<>
                <span className="font-medium text-ink">{selected?.email}</span> will forward matching mail and make jobs.
                Mail older than the moment you pick is never sent, so a shipment already filed does not come back.
              </>) : (<>
                The check works on mail that arrives in <span className="font-medium text-ink">{selected?.email}</span> from
                the moment you pick. Older mail is left as it is.
              </>)}
            </p>
            <label className="flex cursor-pointer items-start gap-3 rounded-lg border border-slate-200 p-3 hover:bg-slate-50">
              <input type="radio" checked={startAsk.fromNow} onChange={() => setStartAsk({ ...startAsk, fromNow: true })}
                className="mt-1 h-4 w-4 accent-brand-600" />
              <span>
                <span className="block text-sm font-medium text-ink">From now on</span>
                <span className="block text-xs text-slate-500">Only mail that arrives from this moment. What you want nearly always.</span>
              </span>
            </label>
            <label className="flex cursor-pointer items-start gap-3 rounded-lg border border-slate-200 p-3 hover:bg-slate-50">
              <input type="radio" checked={!startAsk.fromNow} onChange={() => setStartAsk({ ...startAsk, fromNow: false })}
                className="mt-1 h-4 w-4 accent-brand-600" />
              <span className="flex-1">
                <span className="block text-sm font-medium text-ink">From a time I choose</span>
                <span className="mb-2 block text-xs text-slate-500">{startAsk.what === "mode" ? "To pick up mail that came in earlier today, say."
                  : "A past time: mails skipped since then are judged again and can make jobs; forwarded ones are not sent twice. A future time waits until then."}</span>
                <Input label="Start from" type="datetime-local" value={startAsk.at} disabled={startAsk.fromNow}
                  onChange={(e) => setStartAsk({ ...startAsk, at: e.target.value, fromNow: false })} />
              </span>
            </label>
            <div className="flex justify-end gap-2">
              <Button variant="secondary" onClick={() => setStartAsk(null)}>Cancel</Button>
              <Button isLoading={busy === startAsk.what} onClick={() => switchOnFrom(startAsk)}>Switch on</Button>
            </div>
          </div>
        )}
      </Modal>

      <Modal open={!!fwdLog} onClose={() => setFwdLog(null)} title="Forward now" maxWidth="max-w-lg">
        {fwdLog && selected && (
          <div className="flex flex-col gap-4">
            <div className="rounded-lg bg-slate-50 p-3 text-sm">
              <p className="text-ink">{fwdLog.subject}</p>
              <p className="text-xs text-slate-500">{fwdLog.sender} · {when(fwdLog.created_at)}</p>
            </div>
            <Select label="Forward to (Cargora mailbox)" value={fwdBox} onChange={(e) => setFwdBox(e.target.value)}>
              {tenantDestinations.map((d) => <option key={d.id} value={d.id}>{d.email}{d.shipment_type ? ` (${d.shipment_type})` : ""}</option>)}
            </Select>
            <p className="text-sm text-slate-600">The mail is copied unchanged, once, and the email puller makes the job as for any
              forwarded mail. Cargora's duplicate check still holds it if a job already has its HAWB.</p>
            <div className="flex justify-end gap-2">
              <Button variant="secondary" onClick={() => setFwdLog(null)}>Cancel</Button>
              <Button isLoading={busy === "fwd"} disabled={!fwdBox} onClick={() => run("fwd", async () => {
                const res = await api.forwardNow(fwdLog.id, fwdBox);
                setFwdLog(null);
                const [decision, flag, ai] = logArgs(logFilter);
                setLog(await api.listLog(selected.id, decision, logQuery, periodRange(logPeriod), flag, ai));
                setNotice(`Forwarded to ${res.destination_email} - the job is made at the email puller's next read.`);
              })}><Send className="h-4 w-4" /> Forward now</Button>
            </div>
          </div>
        )}
      </Modal>

      <Modal open={addOpen} onClose={() => setAddOpen(false)} title="Add mail intake" maxWidth="max-w-2xl">
        <form className="flex flex-col gap-4" onSubmit={handleAdd}>
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <Select label="Customer" value={addTenantId} onChange={(e) => setAddTenantId(e.target.value)}>
              {tenants.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
            </Select>
            <Select label="Shipment type" value={addType} onChange={(e) => setAddType(e.target.value)} required>
              <option value="">Choose…</option>
              {api.SHIPMENT_TYPES.map((t) => <option key={t} value={t}>{t}</option>)}
              <option value={api.SEVERAL}>{api.SEVERAL_LABEL}</option>
            </Select>
          </div>
          {addType && (addDestinations.length ? (
            <p className="-mt-2 flex flex-wrap items-center gap-1.5 text-sm text-slate-600">
              <ArrowRight className="h-4 w-4 text-slate-400" /> {addType === api.SEVERAL ? "Each rule forwards to one of" : `${addType} mail goes to`}
              {addDestinations.map((d) => <span key={d.id} className="font-medium text-ink">{d.email}{addType === api.SEVERAL && d.shipment_type ? ` (${d.shipment_type})` : d.group_name ? ` (${d.group_name})` : ""}</span>)}
            </p>
          ) : (
            <Alert>No Cargora mailbox with a {addType} template for this customer yet - connect one on the Email Puller page before adding rules.</Alert>
          ))}
          <Input label="Name" value={addName} onChange={(e) => setAddName(e.target.value)} placeholder="e.g. Nokia Air Import pre-alerts (optional)" />
          <Input label="Customer's mailbox (source)" type="email" value={addEmail} onChange={(e) => setAddEmail(e.target.value)} placeholder="airimport@company.com" required />
          <Input label="App password" type="text" value={addPassword} onChange={(e) => setAddPassword(e.target.value)} placeholder="App password from Zoho / Google" required />
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
            <Select label="Start as" value={addMode} onChange={(e) => setAddMode(e.target.value as api.IntakeMode)}>
              <option value="watch">Watch only</option>
              <option value="paused">Disabled</option>
            </Select>
            <Select label="Pulling interval" value={addEvery} onChange={(e) => setAddEvery(e.target.value)}>
              <option value="0">Default{master?.every_minutes ? ` (${master.every_minutes} min)` : ""}</option>
              {api.CHECK_EVERY_CHOICES.map((m) => <option key={m} value={String(m)}>{m} min</option>)}
            </Select>
            <Input label="Start pulling from" type="datetime-local" value={addStart} onChange={(e) => setAddStart(e.target.value)} />
          </div>
          <p className="-mt-2 text-xs text-slate-500">The login is tested now. Forwarding starts only after you add rules and approve them. Reading never marks the customer's mail as read.</p>
          <Button type="submit" isLoading={busy === "add"}>Test and add</Button>
        </form>
      </Modal>

      <Modal open={ruleOpen} onClose={() => setRuleOpen(false)} title={ruleEditId ? "Edit rule" : "Add rule"} maxWidth="max-w-3xl">
        <form className="flex flex-col gap-4" onSubmit={saveRule}>
          <div className="grid gap-4 md:grid-cols-2">
            <Input label="Name" value={ruleForm.name} onChange={(e) => setRuleForm({ ...ruleForm, name: e.target.value })} placeholder="Nokia - Air Import pre-alerts" required />
            <Select label="Forward to (Cargora mailbox)" value={ruleForm.destination_mailbox_id} onChange={(e) => setRuleForm({ ...ruleForm, destination_mailbox_id: e.target.value })}>
              {tenantDestinations.map((d) => <option key={d.id} value={d.id}>{d.email}{d.group_name ? ` - ${d.group_name}` : ""}{selected?.shipment_type === api.SEVERAL && d.shipment_type ? ` (${d.shipment_type})` : ""}</option>)}
            </Select>
          </div>
          <p className="text-sm font-semibold text-ink">Subject</p>
          <div className="grid gap-4 md:grid-cols-2">
            <Input label="Must contain (all of these, comma-separated)" value={ruleForm.must_contain} onChange={(e) => setRuleForm({ ...ruleForm, must_contain: e.target.value })} placeholder="NOKIA" />
            <Input label="Contains any of" value={ruleForm.any_of} onChange={(e) => setRuleForm({ ...ruleForm, any_of: e.target.value })} placeholder="PRE ALERT, PRE-ALERT, PREALERT" />
          </div>
          <Input label="Never if the subject contains" value={ruleForm.never_if} onChange={(e) => setRuleForm({ ...ruleForm, never_if: e.target.value })} />
          <p className="text-sm font-semibold text-ink">Sender and recipients</p>
          <div className="grid gap-4 md:grid-cols-3">
            <Input label="Only these senders" value={ruleForm.senders_allowed} onChange={(e) => setRuleForm({ ...ruleForm, senders_allowed: e.target.value })} placeholder="any sender" />
            <Input label="Never these senders" value={ruleForm.senders_blocked} onChange={(e) => setRuleForm({ ...ruleForm, senders_blocked: e.target.value })} placeholder="@company.com (own staff)" />
            <Input label="Sent to / cc contains" value={ruleForm.to_contains} onChange={(e) => setRuleForm({ ...ruleForm, to_contains: e.target.value })} placeholder="airimport@" />
          </div>
          <p className="text-sm font-semibold text-ink">Body and attachments <span className="font-normal text-slate-500">(the mail is read only when the subject and sender already match)</span></p>
          <div className="grid gap-4 md:grid-cols-2">
            <Input label="Body must contain" value={ruleForm.body_contains} onChange={(e) => setRuleForm({ ...ruleForm, body_contains: e.target.value })} placeholder="HAWB, ETA" />
            <Input label="An attachment's name contains" value={ruleForm.attachment_name_contains} onChange={(e) => setRuleForm({ ...ruleForm, attachment_name_contains: e.target.value })} placeholder="invoice, packing" />
          </div>
          <div className="flex flex-wrap items-center gap-4 text-sm text-slate-700">
            <label className="flex items-center gap-2"><input type="checkbox" className="h-4 w-4 rounded border-slate-300 text-brand-600" checked={ruleForm.has_attachment}
              onChange={(e) => setRuleForm({ ...ruleForm, has_attachment: e.target.checked })} /> Must have an attachment</label>
            <span className="text-slate-400">|</span>
            <span>Attachment type:</span>
            {api.ATTACHMENT_TYPES.map((t) => (
              <label key={t} className="flex items-center gap-1.5"><input type="checkbox" className="h-4 w-4 rounded border-slate-300 text-brand-600"
                checked={ruleForm.attachment_types.includes(t)}
                onChange={(e) => setRuleForm({ ...ruleForm, attachment_types: e.target.checked ? [...ruleForm.attachment_types, t] : ruleForm.attachment_types.filter((x) => x !== t) })} />
                {TYPE_LABEL[t]}</label>
            ))}
          </div>
          <div className="grid grid-cols-2 gap-4">
            <Input label="Order (lower is checked first)" type="number" value={ruleForm.priority} onChange={(e) => setRuleForm({ ...ruleForm, priority: e.target.value })} />
            <Select label="Rule" value={ruleForm.active ? "1" : "0"} onChange={(e) => setRuleForm({ ...ruleForm, active: e.target.value === "1" })}>
              <option value="1">Active</option>
              <option value="0">Off</option>
            </Select>
          </div>
          <div className="flex items-start gap-3 rounded-lg border border-slate-200 p-3">
            <Toggle checked={ruleForm.each_mail_new} label="Every mail in a thread is a new pre-alert"
              onChange={() => setRuleForm({ ...ruleForm, each_mail_new: !ruleForm.each_mail_new })} />
            <div className="text-sm">
              <p className="font-medium text-ink">Every mail in a thread is a new pre-alert</p>
              <p className="text-slate-500">
                For an agent who sends each new pre-alert inside one old thread with the same subject. Normally such a mail is held
                as a repeat; with this on it is copied. Only mail from the moment it is switched on - older mail is never sent again.
              </p>
            </div>
          </div>
          <p className="text-xs text-slate-500">Matching ignores upper / lower case and extra spaces. A rule needs at least one word under "must contain" or "contains any of".</p>
          <Button type="submit" isLoading={busy === "rule"}>{ruleEditId ? "Save rule" : "Add rule"}</Button>
        </form>
      </Modal>
    </AppShell>
  );
}
