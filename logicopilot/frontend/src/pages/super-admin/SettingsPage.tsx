import { useEffect, useState } from "react";
import type React from "react";
import axios from "axios";
import { Link, useNavigate, useParams } from "react-router-dom";
import { AppShell } from "../../components/AppShell";
import { Card } from "../../components/ui/Card";
import { Button } from "../../components/ui/Button";
import { Input } from "../../components/ui/Input";
import * as systemSettingsApi from "../../api/systemSettings";
import * as tenantsApi from "../../api/tenants";
import type { Tenant } from "../../types/tenant";
import { ReferenceSheetsSection } from "./ReferenceSheetsSection";
import { ReferenceValuesSection } from "./ReferenceValuesSection";
import { LargeJobLaneSection } from "./LargeJobLaneSection";
import { QueuesOverview, ServerMonitoring, useQueues } from "./QueuesSection";
import { WorkersPanel } from "./WorkersPanel";
import { IrnStepSwitchCard } from "./IrnStepSwitchCard";
import { ArrowPathIcon, DatabaseIcon, DocumentIcon, GearIcon, MailIcon, MonitorIcon, SparklesIcon, UsersIcon } from "../../components/ui/icons";

function PlayCircleIcon({ className = "h-4 w-4" }: { className?: string }) {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.8} strokeLinejoin="round" className={className} aria-hidden>
      <circle cx="12" cy="12" r="9" /><path d="m10 8.5 5 3.5-5 3.5v-7Z" />
    </svg>
  );
}
function KeyIcon({ className = "h-4 w-4" }: { className?: string }) {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.8} strokeLinecap="round" strokeLinejoin="round" className={className} aria-hidden>
      <circle cx="8" cy="15" r="4" /><path d="m11 12 8-8M16 7l2 2M14 9l2 2" />
    </svg>
  );
}
function ChipIcon({ className = "h-8 w-8" }: { className?: string }) {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.6} strokeLinecap="round" className={className} aria-hidden>
      <rect x="6" y="6" width="12" height="12" rx="2" /><rect x="9.5" y="9.5" width="5" height="5" rx="0.5" />
      <path d="M9 3v3M12 3v3M15 3v3M9 18v3M12 18v3M15 18v3M3 9h3M3 12h3M3 15h3M18 9h3M18 12h3M18 15h3" />
    </svg>
  );
}
function StopIcon({ className = "h-4 w-4" }: { className?: string }) {
  return <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.8} className={className} aria-hidden><rect x="6" y="6" width="12" height="12" rx="2" /></svg>;
}
const TAB_ICONS: Record<string, (p: { className?: string }) => React.ReactElement> = {
  controls: PlayCircleIcon, workers: UsersIcon, ai: SparklesIcon, keys: KeyIcon, reference: DatabaseIcon,
};

/** Two live kill switches for AI-dependent work - NOT a backend shutdown. Everything else
 *  keeps running: viewing jobs, correcting values already extracted, ERP submission for
 *  jobs already extracted, every other admin screen. Meant for exactly one situation - the
 *  AI provider is out of credits or otherwise down - so nothing wastes a doomed call or
 *  files a bad verdict while it lasts. Turning email pull back on needs nothing further:
 *  every deferred message is retried automatically on the very next pull.
 *
 *  Also: a Super Admin's own OpenAI API key (write-only - never shown back, not even
 *  masked) and how many mailboxes are read at once (capped at what this server can
 *  actually sustain). */
type SettingsTab = "controls" | "workers" | "ai" | "keys" | "reference";

// The page grouped by what an admin comes here to do. Display only: every control is the same
// as before, just under its own tab instead of one long page.
const SETTINGS_TABS: { key: SettingsTab; label: string; title: string; help: string }[] = [
  { key: "controls", label: "Controls", title: "System controls",
    help: "Stop or start AI work (mail reading, extraction) without stopping the backend, and see every queue and server. Use the stop switches if the AI provider is out of credits or down." },
  { key: "workers", label: "Workers", title: "Workers",
    help: "How many mailboxes, ERP entries and large jobs run at the same time on this server." },
  { key: "ai", label: "AI & extraction", title: "AI & extraction",
    help: "How documents are read (OCR text or page images) and the AI setup per customer." },
  { key: "keys", label: "OpenAI keys", title: "OpenAI keys & spend",
    help: "The API key every call uses, the key pool, and the Admin key that reads real spend." },
  { key: "reference", label: "Reference data", title: "Reference data",
    help: "Customer reference sheets (part code to CTH) and the values learned from operators." },
];

const isTab = (v: string | undefined): v is SettingsTab => !!v && SETTINGS_TABS.some((t) => t.key === v);

export function SettingsPage() {
  // Each tab has its own address (/super-admin/settings/workers ...) so the Platform Settings
  // menu can point at it. An old /super-admin/settings#workers link still opens that tab.
  const { tab: tabParam } = useParams();
  const navigate = useNavigate();
  const hashTab = (typeof window !== "undefined" ? window.location.hash : "").replace("#", "");
  const tab: SettingsTab = isTab(tabParam) ? tabParam : isTab(hashTab) ? hashTab : "controls";
  useEffect(() => {
    if (!isTab(tabParam)) navigate(`/super-admin/settings/${tab}`, { replace: true });
  }, [tabParam, tab, navigate]);
  const setTab = (t: SettingsTab) => navigate(`/super-admin/settings/${t}`);
  const activeTab = SETTINGS_TABS.find((t) => t.key === tab) ?? SETTINGS_TABS[0];
  const [settings, setSettings] = useState<systemSettingsApi.SystemSettings | null>(null);
  // Controls: queues and servers, re-read every 5 s while Auto refresh is on (Workers has its own).
  const [autoRefresh, setAutoRefresh] = useState(true);
  const queues = useQueues(tab === "controls" && autoRefresh);
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (tab !== "controls") return;
    const t = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(t);
  }, [tab]);
  const liveExtract = queues.status?.servers.length ? queues.status.servers.reduce((n, s) => n + s.extract_workers, 0) : null;
  const [busyEmail, setBusyEmail] = useState(false);
  const [busyExtraction, setBusyExtraction] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [apiKeyInput, setApiKeyInput] = useState("");
  const [busyKey, setBusyKey] = useState(false);
  const [keyError, setKeyError] = useState<string | null>(null);
  const [keySaved, setKeySaved] = useState(false);
  const [replacingApiKey, setReplacingApiKey] = useState(false);
  const [keyPool, setKeyPool] = useState<systemSettingsApi.OpenAIPoolKey[] | null>(null);
  const [poolLabelInput, setPoolLabelInput] = useState("");
  const [poolKeyInput, setPoolKeyInput] = useState("");
  const [busyPool, setBusyPool] = useState(false);
  const [poolError, setPoolError] = useState<string | null>(null);
  const [busyPoolKeyId, setBusyPoolKeyId] = useState<string | null>(null);
  const [adminKeyInput, setAdminKeyInput] = useState("");
  const [busyAdminKey, setBusyAdminKey] = useState(false);
  const [adminKeyError, setAdminKeyError] = useState<string | null>(null);
  const [adminKeySaved, setAdminKeySaved] = useState(false);
  const [engineInput, setEngineInput] =
    useState<systemSettingsApi.SystemSettings["extraction_engine"]>("document_text");
  const [busyEngine, setBusyEngine] = useState(false);
  const [engineError, setEngineError] = useState<string | null>(null);
  const [engineSaved, setEngineSaved] = useState(false);

  // Customer pricing moved to the Finance app (SaaS Finance > Pricing & Plans), 2026-11-29.
  const [tenants, setTenants] = useState<Tenant[]>([]);

  // Per-tenant AI processing (extraction pause + OpenAI key routing) - independent of every
  // other tenant and of the global switches above. "aiTenantId" is its own picker, separate
  // from other pickers, so settings can be looked at for different tenants
  // at once without one overwriting the other's selection.
  const [aiTenantId, setAiTenantId] = useState("");
  const [aiConfig, setAiConfig] = useState<tenantsApi.TenantExtractionConfig | null>(null);
  const [loadingAiConfig, setLoadingAiConfig] = useState(false);
  const [busyAiPause, setBusyAiPause] = useState(false);
  const [aiPauseError, setAiPauseError] = useState<string | null>(null);
  const [aiKeyMode, setAiKeyMode] = useState<"shared" | "own">("shared");
  const [busyAiKeyMode, setBusyAiKeyMode] = useState(false);
  const [aiKeyModeError, setAiKeyModeError] = useState<string | null>(null);
  const [aiKeyModeSaved, setAiKeyModeSaved] = useState(false);
  const [aiKeyPool, setAiKeyPool] = useState<tenantsApi.TenantOpenAIKey[] | null>(null);
  const [aiPoolLabelInput, setAiPoolLabelInput] = useState("");
  const [aiPoolKeyInput, setAiPoolKeyInput] = useState("");
  const [busyAiPool, setBusyAiPool] = useState(false);
  const [aiPoolError, setAiPoolError] = useState<string | null>(null);
  const [busyAiPoolKeyId, setBusyAiPoolKeyId] = useState<string | null>(null);

  async function load() {
    try {
      const s = await systemSettingsApi.getSystemSettings();
      setSettings(s);
      setEngineInput(s.extraction_engine);
    } catch {
      setError("Could not load system settings.");
    }
    try {
      setKeyPool(await systemSettingsApi.listOpenAIKeyPool());
    } catch {
      setPoolError("Could not load the key pool.");
    }
  }

  useEffect(() => {
    load();
    tenantsApi.listTenants().then(setTenants).catch(() => setTenants([]));
  }, []);

  useEffect(() => {
    if (!aiTenantId) {
      setAiConfig(null);
      setAiKeyPool(null);
      return;
    }
    let cancelled = false;
    setLoadingAiConfig(true);
    setAiPauseError(null);
    setAiKeyModeError(null);
    setAiKeyModeSaved(false);
    setAiPoolError(null);
    Promise.all([
      tenantsApi.getTenantExtractionConfig(aiTenantId),
      tenantsApi.listTenantOpenAIKeys(aiTenantId),
    ])
      .then(([config, keys]) => {
        if (cancelled) return;
        setAiConfig(config);
        setAiKeyMode(config.openai_key_mode);
        setAiKeyPool(keys);
      })
      .catch(() => {
        if (!cancelled) setAiKeyModeError("Could not load this tenant's AI settings.");
      })
      .finally(() => {
        if (!cancelled) setLoadingAiConfig(false);
      });
    return () => {
      cancelled = true;
    };
  }, [aiTenantId]);

  async function toggleAiPause() {
    if (!aiTenantId || !aiConfig) return;
    setBusyAiPause(true);
    setAiPauseError(null);
    try {
      const result = await tenantsApi.updateTenantExtractionConfig(aiTenantId, {
        extraction_paused: !aiConfig.extraction_paused,
      });
      setAiConfig(result);
    } catch {
      setAiPauseError("Could not update extraction for this tenant.");
    } finally {
      setBusyAiPause(false);
    }
  }

  async function saveAiKeyMode() {
    if (!aiTenantId) return;
    setBusyAiKeyMode(true);
    setAiKeyModeError(null);
    setAiKeyModeSaved(false);
    try {
      const result = await tenantsApi.updateTenantExtractionConfig(aiTenantId, {
        openai_key_mode: aiKeyMode,
      });
      setAiConfig(result);
      setAiKeyModeSaved(true);
    } catch (err) {
      setAiKeyModeError(
        axios.isAxiosError(err)
          ? err.response?.data?.detail ?? "Could not update this tenant's key mode."
          : "Could not update this tenant's key mode.",
      );
    } finally {
      setBusyAiKeyMode(false);
    }
  }

  async function addAiPoolKey() {
    if (!aiTenantId || !aiPoolLabelInput.trim() || !aiPoolKeyInput.trim()) return;
    setBusyAiPool(true);
    setAiPoolError(null);
    try {
      const row = await tenantsApi.addTenantOpenAIKey(aiTenantId, aiPoolLabelInput.trim(), aiPoolKeyInput.trim());
      setAiKeyPool((prev) => [...(prev ?? []), row]);
      setAiPoolLabelInput("");
      setAiPoolKeyInput("");
    } catch (err) {
      setAiPoolError(
        axios.isAxiosError(err) ? err.response?.data?.detail ?? "Could not verify that key." : "Could not verify that key.",
      );
    } finally {
      setBusyAiPool(false);
    }
  }

  async function toggleAiPoolKeyActive(row: tenantsApi.TenantOpenAIKey) {
    if (!aiTenantId) return;
    setBusyAiPoolKeyId(row.id);
    setAiPoolError(null);
    try {
      const updated = await tenantsApi.setTenantOpenAIKeyActive(aiTenantId, row.id, !row.is_active);
      setAiKeyPool((prev) => (prev ?? []).map((k) => (k.id === updated.id ? updated : k)));
    } catch {
      setAiPoolError("Could not update that key.");
    } finally {
      setBusyAiPoolKeyId(null);
    }
  }

  async function removeAiPoolKey(row: tenantsApi.TenantOpenAIKey) {
    if (!aiTenantId) return;
    setBusyAiPoolKeyId(row.id);
    setAiPoolError(null);
    try {
      await tenantsApi.deleteTenantOpenAIKey(aiTenantId, row.id);
      setAiKeyPool((prev) => (prev ?? []).filter((k) => k.id !== row.id));
    } catch {
      setAiPoolError("Could not remove that key.");
    } finally {
      setBusyAiPoolKeyId(null);
    }
  }

  async function toggleEmailPull() {
    if (!settings) return;
    setBusyEmail(true);
    setError(null);
    setNote(null);
    try {
      const next = !settings.email_pull_paused;
      const result = await systemSettingsApi.setEmailPullPaused(next);
      setSettings({ ...settings, email_pull_paused: result.email_pull_paused });
      if (next && result.cleared_in_progress > 0) {
        setNote(
          `${result.cleared_in_progress} message(s) that were mid-read got nothing done for ` +
            `them — cleared so they're retried automatically once resumed.`,
        );
      }
    } catch {
      setError("Could not update email pull.");
    } finally {
      setBusyEmail(false);
    }
  }

  async function toggleExtraction() {
    if (!settings) return;
    setBusyExtraction(true);
    setError(null);
    try {
      const result = await systemSettingsApi.setExtractionPaused(!settings.extraction_paused);
      setSettings({ ...settings, extraction_paused: result.extraction_paused });
    } catch {
      setError("Could not update extraction.");
    } finally {
      setBusyExtraction(false);
    }
  }

  async function saveApiKey() {
    if (!apiKeyInput.trim()) return;
    setBusyKey(true);
    setKeyError(null);
    setKeySaved(false);
    try {
      const result = await systemSettingsApi.setOpenAIApiKey(apiKeyInput.trim());
      setSettings((prev) => (prev ? { ...prev, openai_api_key_set: result.openai_api_key_set } : prev));
      setApiKeyInput("");
      setKeySaved(true);
      setReplacingApiKey(false);
    } catch (err) {
      // OpenAI rejected it live — nothing was saved, the old key (if any) is still in effect.
      setKeyError(
        axios.isAxiosError(err) ? err.response?.data?.detail ?? "Could not verify that key." : "Could not verify that key.",
      );
    } finally {
      setBusyKey(false);
    }
  }

  async function addPoolKey() {
    if (!poolLabelInput.trim() || !poolKeyInput.trim()) return;
    setBusyPool(true);
    setPoolError(null);
    try {
      const row = await systemSettingsApi.addOpenAIKeyPoolKey(poolLabelInput.trim(), poolKeyInput.trim());
      setKeyPool((prev) => [...(prev ?? []), row]);
      setPoolLabelInput("");
      setPoolKeyInput("");
      setSettings((prev) =>
        prev ? { ...prev, openai_key_pool_active_count: prev.openai_key_pool_active_count + 1 } : prev,
      );
    } catch (err) {
      setPoolError(
        axios.isAxiosError(err) ? err.response?.data?.detail ?? "Could not verify that key." : "Could not verify that key.",
      );
    } finally {
      setBusyPool(false);
    }
  }

  async function togglePoolKeyActive(row: systemSettingsApi.OpenAIPoolKey) {
    setBusyPoolKeyId(row.id);
    setPoolError(null);
    try {
      const updated = await systemSettingsApi.setOpenAIKeyPoolKeyActive(row.id, !row.is_active);
      setKeyPool((prev) => (prev ?? []).map((k) => (k.id === updated.id ? updated : k)));
      setSettings((prev) =>
        prev
          ? { ...prev, openai_key_pool_active_count: prev.openai_key_pool_active_count + (updated.is_active ? 1 : -1) }
          : prev,
      );
    } catch {
      setPoolError("Could not update that key.");
    } finally {
      setBusyPoolKeyId(null);
    }
  }

  async function removePoolKey(row: systemSettingsApi.OpenAIPoolKey) {
    setBusyPoolKeyId(row.id);
    setPoolError(null);
    try {
      await systemSettingsApi.deleteOpenAIKeyPoolKey(row.id);
      setKeyPool((prev) => (prev ?? []).filter((k) => k.id !== row.id));
      if (row.is_active) {
        setSettings((prev) =>
          prev ? { ...prev, openai_key_pool_active_count: prev.openai_key_pool_active_count - 1 } : prev,
        );
      }
    } catch {
      setPoolError("Could not remove that key.");
    } finally {
      setBusyPoolKeyId(null);
    }
  }

  async function saveAdminKey() {
    if (!adminKeyInput.trim()) return;
    setBusyAdminKey(true);
    setAdminKeyError(null);
    setAdminKeySaved(false);
    try {
      const result = await systemSettingsApi.setOpenAIAdminKey(adminKeyInput.trim());
      setSettings((prev) => (prev ? { ...prev, openai_admin_key_set: result.openai_admin_key_set } : prev));
      setAdminKeyInput("");
      setAdminKeySaved(true);
    } catch (err) {
      setAdminKeyError(
        axios.isAxiosError(err)
          ? err.response?.data?.detail ?? "Could not verify that Admin key."
          : "Could not verify that Admin key.",
      );
    } finally {
      setBusyAdminKey(false);
    }
  }

  async function disconnectAdminKey() {
    setBusyAdminKey(true);
    setAdminKeyError(null);
    try {
      const result = await systemSettingsApi.disconnectOpenAIAdminKey();
      setSettings((prev) => (prev ? { ...prev, openai_admin_key_set: result.openai_admin_key_set } : prev));
    } catch {
      setAdminKeyError("Could not disconnect the Admin key.");
    } finally {
      setBusyAdminKey(false);
    }
  }

  async function saveExtractionEngine() {
    setBusyEngine(true);
    setEngineError(null);
    setEngineSaved(false);
    try {
      const result = await systemSettingsApi.setExtractionEngine(engineInput);
      setSettings((prev) => (prev ? { ...prev, extraction_engine: result.extraction_engine } : prev));
      setEngineSaved(true);
    } catch (err) {
      setEngineError(
        axios.isAxiosError(err)
          ? err.response?.data?.detail ?? "Could not update the extraction engine."
          : "Could not update the extraction engine.",
      );
    } finally {
      setBusyEngine(false);
    }
  }

  return (
    <AppShell
      title="Settings"
      subtitle="System-wide controls — visible to Super Admin only."
      icon={<GearIcon className="h-6 w-6" />}
    >
      {/* The AI model every document is read with, on top of every tab - so a change (a
          server's .env, a deploy) is seen by whoever opens Settings, not found later in the bill. */}
      {settings?.ai_models && (
        <div className="mb-4 flex flex-wrap items-center gap-x-6 gap-y-2 rounded-xl border border-brand-200 bg-gradient-to-r from-brand-50 to-cyan-50 px-5 py-3 dark:border-brand-500/30 dark:from-brand-500/10 dark:to-cyan-500/10">
          <div className="flex items-center gap-3">
            <ChipIcon className="h-8 w-8 text-brand-600 dark:text-brand-300" />
            <span className="text-xs font-semibold uppercase tracking-wider text-brand-700 dark:text-brand-300">AI model in use</span>
            <span className="rounded-lg bg-brand-600 px-3 py-1 font-mono text-base font-semibold text-white shadow-sm">
              {settings.ai_models.document_model}
            </span>
          </div>
          <span className="text-sm text-slate-700 dark:text-slate-200">
            Documents (classify + extract){settings.ai_models.reads_page_images ? " · reads page images" : " · reads OCR text"}
          </span>
          <span className="text-sm text-slate-700 dark:text-slate-200">
            Text calls: <b className="font-mono">{settings.ai_models.text_model}</b>
          </span>
          <span className="ml-auto text-xs text-slate-500 dark:text-slate-400">Set in each server's .env (OPENAI_MODEL, VISION_ENGINE_MODEL)</span>
        </div>
      )}
      <div className="mb-4 flex flex-wrap gap-1 rounded-xl border border-slate-200 bg-white p-1 dark:border-slate-700 dark:bg-slate-900" role="tablist">
        {SETTINGS_TABS.map((t) => (
          <button key={t.key} type="button" role="tab" aria-selected={tab === t.key} onClick={() => setTab(t.key)}
            className={`inline-flex items-center gap-2 rounded-lg px-4 py-2 text-sm font-medium transition-colors ${tab === t.key
              ? "bg-brand-600 text-white shadow-sm"
              : "text-slate-600 hover:bg-slate-50 dark:text-slate-300 dark:hover:bg-slate-800"}`}>
            {(() => { const I = TAB_ICONS[t.key]; return I ? <I className="h-4 w-4" /> : null; })()}
            {t.label}
          </button>
        ))}
      </div>
      <Card>
        {/* Workers draws its own section headings (WorkersPanel). */}
        {tab !== "workers" && (
          <div className="flex flex-wrap items-center gap-3 border-b border-slate-200 px-5 py-4 dark:border-slate-800">
            {tab === "controls" && <MonitorIcon className="h-7 w-7 text-brand-600 dark:text-brand-400" />}
            <div className="min-w-0 flex-1">
              <h2 className={tab === "controls" ? "text-lg font-bold text-slate-900 dark:text-slate-50" : "font-semibold text-slate-900 dark:text-slate-50"}>{activeTab.title}</h2>
              <p className={tab === "controls" ? "text-sm text-slate-500 dark:text-slate-400" : "text-xs text-slate-500 dark:text-slate-400"}>{activeTab.help}</p>
            </div>
            {tab === "controls" && (
              <div className="flex items-center gap-5 text-sm text-slate-600 dark:text-slate-300">
                <button type="button" onClick={() => void queues.refresh()} className="inline-flex items-center gap-1.5 hover:text-brand-600" title="Refresh now">
                  <ArrowPathIcon className="h-4 w-4" />
                  Last refreshed: {queues.lastAt ? `${Math.max(0, Math.round((now - queues.lastAt) / 1000))}s ago` : "—"}
                </button>
                <label className="inline-flex cursor-pointer items-center gap-2">
                  Auto refresh (5s)
                  <button type="button" role="switch" aria-checked={autoRefresh} aria-label="Auto refresh" onClick={() => setAutoRefresh((v) => !v)}
                    className={`relative h-6 w-11 rounded-full transition-colors ${autoRefresh ? "bg-brand-600" : "bg-slate-300 dark:bg-slate-600"}`}>
                    <span className={`absolute top-0.5 h-5 w-5 rounded-full bg-white shadow transition-all ${autoRefresh ? "left-[22px]" : "left-0.5"}`} />
                  </button>
                </label>
              </div>
            )}
          </div>
        )}

        {!settings && !error && (
          <p className="px-5 py-6 text-sm text-slate-500 dark:text-slate-400">Loading…</p>
        )}

        {tab === "controls" && (<>
        {settings && (() => {
          // Mail is read by the worker server, so the servers' heartbeats say whether it runs - this
          // server's own setting is 0 on the web server. Unknown (no heartbeat) falls back to it.
          const pollers = queues.status?.servers.filter((s) => s.mail_polling && s.seen_seconds_ago <= 90) ?? [];
          const emailOff = pollers.length === 0 && settings.email_poll_minutes <= 0;
          const cards = [
            { key: "email", title: "Email Work", Icon: MailIcon, paused: settings.email_pull_paused, off: emailOff,
              text: emailOff
                ? "Off - no server is checking the mailboxes on schedule (a server setting, not this button)."
                : settings.email_pull_paused ? "Paused — no mailbox is being checked." : `Running - mailboxes are checked on schedule${pollers.length ? ` by ${pollers.map((s) => s.host).join(", ")}` : ""}.`,
              extra: <> Mailboxes: <Link to="/super-admin/email-puller" className="underline">Email Puller</Link> · <Link to="/super-admin/mail-intake" className="underline">Mail Intake &amp; Forwarding</Link>.</>,
              workers: settings.email_poll_workers, busy: busyEmail, toggle: toggleEmailPull },
            { key: "extract", title: "Extraction", Icon: DocumentIcon, paused: settings.extraction_paused, off: false,
              text: settings.extraction_paused ? "Paused — Extract and Smart Upload are refused." : "Running — documents are read as normal.",
              extra: null, workers: liveExtract ?? "—", busy: busyExtraction, toggle: toggleExtraction },
          ];
          return (
            <div className="grid grid-cols-1 gap-4 p-5 lg:grid-cols-2">
              {cards.map((c) => (
                <div key={c.key} className="flex flex-wrap items-center gap-4 rounded-2xl sm:flex-nowrap border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900">
                  <span className="flex h-14 w-14 shrink-0 items-center justify-center rounded-xl bg-violet-100/70 text-violet-600 dark:bg-violet-500/15 dark:text-violet-300"><c.Icon className="h-7 w-7" /></span>
                  <div className="min-w-0 flex-1 basis-full sm:basis-auto">
                    <p className="text-lg font-bold text-slate-900 dark:text-slate-50">{c.title}</p>
                    <p className="text-sm text-slate-500 dark:text-slate-400">{c.text}{c.extra}</p>
                    <span className={`mt-2 inline-flex items-center gap-1.5 rounded-full px-3 py-1 text-xs font-semibold ${c.off
                      ? "bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-300"
                      : c.paused ? "bg-amber-50 text-amber-700 dark:bg-amber-500/10 dark:text-amber-300"
                      : "bg-emerald-50 text-emerald-700 dark:bg-emerald-500/10 dark:text-emerald-300"}`}>
                      <span className={`h-1.5 w-1.5 rounded-full ${c.off ? "bg-slate-400" : c.paused ? "bg-amber-500" : "bg-emerald-500"}`} />
                      {c.off ? "Off" : c.paused ? "Paused" : "Running"}
                    </span>
                  </div>
                  <div className="shrink-0 border-x border-slate-200 px-6 text-center dark:border-slate-700">
                    <div className="text-sm text-slate-500 dark:text-slate-400">Workers</div>
                    <div className="text-2xl font-bold tabular-nums text-slate-900 dark:text-slate-50">{c.workers}</div>
                  </div>
                  <button type="button" onClick={c.toggle} disabled={c.busy}
                    className={`inline-flex h-11 shrink-0 items-center gap-2 rounded-xl px-5 text-sm font-semibold disabled:opacity-50 ${c.paused
                      ? "bg-brand-600 text-white shadow-sm hover:bg-brand-700"
                      : "border-2 border-rose-400 text-rose-600 hover:bg-rose-50 dark:text-rose-400 dark:hover:bg-rose-500/10"}`}
                    title={c.paused ? `Resume ${c.title}` : `Stop ${c.title}`}>
                    {c.paused ? <PlayCircleIcon /> : <StopIcon />}{c.paused ? "Resume" : "Stop"}
                  </button>
                </div>
              ))}
            </div>
          );
        })()}
        <IrnStepSwitchCard />

        </>)}
        {tab === "workers" && settings && (
          <WorkersPanel settings={settings} onChange={(p) => setSettings((prev) => (prev ? { ...prev, ...p } : prev))} />
        )}
        {tab === "controls" && (<>
        <QueuesOverview status={queues.status} />
        <ServerMonitoring status={queues.status} />
        </>)}
        {tab === "workers" && (<>
        {settings && <LargeJobLaneSection settings={settings} />}

        </>)}
        {tab === "ai" && (<>
        {settings && (
          <div className="border-t border-slate-200 px-5 py-5 dark:border-slate-800">
            <h3 className="text-sm font-semibold text-slate-900 dark:text-slate-50">Extraction engine</h3>
            <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
              Which engine production document classification and field extraction use.
              "AI Vision" reads the page image directly for both steps; "Document OCR + AI
              text" reads Document AI's OCR text instead. Takes effect on the very next job, no
              restart. Which AI model runs is set per server in .env (OPENAI_MODEL and
              VISION_ENGINE_MODEL - e.g. gpt-6-luna).
            </p>
            <div className="mt-3 flex flex-col gap-2 sm:flex-row sm:items-end">
              <div className="flex-1 sm:max-w-xs">
                <label className="mb-1 block text-xs font-medium text-slate-700 dark:text-slate-300">
                  Engine
                </label>
                <select
                  className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 focus:border-brand-500 focus:outline-none focus:ring-1 focus:ring-brand-500 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100"
                  value={engineInput}
                  onChange={(e) =>
                    setEngineInput(e.target.value as systemSettingsApi.SystemSettings["extraction_engine"])
                  }
                >
                  {systemSettingsApi.EXTRACTION_ENGINE_OPTIONS.map((opt) => (
                    <option key={opt.value} value={opt.value}>
                      {opt.label}
                    </option>
                  ))}
                </select>
              </div>
              <Button size="sm" onClick={saveExtractionEngine} disabled={busyEngine}>
                {busyEngine ? "Saving…" : "Save"}
              </Button>
            </div>
            {engineSaved && (
              <p className="mt-2 rounded-lg bg-emerald-50 px-3 py-2 text-xs text-emerald-800 dark:bg-emerald-500/10 dark:text-emerald-300">
                Saved — the next job uses this engine.
              </p>
            )}
            {engineError && (
              <p className="mt-2 rounded-lg bg-rose-50 px-3 py-2 text-xs text-rose-700 dark:bg-rose-500/10 dark:text-rose-300">
                {engineError}
              </p>
            )}
          </div>
        )}

        </>)}
        {tab === "ai" && (<>
        <div className="border-t border-slate-200 px-5 py-5 dark:border-slate-800">
          <h3 className="text-sm font-semibold text-slate-900 dark:text-slate-50">Per-tenant AI processing</h3>
          <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
            Pause extraction, or route OpenAI calls to a dedicated key or pool, for ONE tenant
            only — independent of every other tenant and of the global switches above. A
            tenant with nothing set here behaves exactly as before this existed (not paused,
            shared pool).
          </p>

          <div className="mt-3 sm:max-w-xs">
            <label className="mb-1 block text-xs font-medium text-slate-700 dark:text-slate-300">Tenant</label>
            <select
              className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 focus:border-brand-500 focus:outline-none focus:ring-1 focus:ring-brand-500 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100"
              value={aiTenantId}
              onChange={(e) => setAiTenantId(e.target.value)}
            >
              <option value="">Choose a tenant…</option>
              {tenants.map((t) => (
                <option key={t.id} value={t.id}>{t.name}</option>
              ))}
            </select>
          </div>

          {loadingAiConfig && <p className="mt-3 text-xs text-slate-400">Loading…</p>}

          {aiConfig && !loadingAiConfig && (
            <div className="mt-4 flex flex-col gap-5">
              <div>
                <div className="flex items-center justify-between rounded-xl border border-slate-200 px-4 py-3 dark:border-slate-800">
                  <div>
                    <p className="text-sm font-medium text-slate-900 dark:text-slate-100">Extraction</p>
                    <p className="text-xs text-slate-500 dark:text-slate-400">
                      {aiConfig.extraction_paused
                        ? "Paused for this tenant only — Extract and Smart Upload are refused for their jobs."
                        : "Running — this tenant's documents are read as normal."}
                    </p>
                  </div>
                  <Button
                    size="sm"
                    variant={aiConfig.extraction_paused ? "primary" : "danger"}
                    onClick={toggleAiPause}
                    disabled={busyAiPause}
                  >
                    {aiConfig.extraction_paused ? "Resume Extraction" : "Stop Extraction"}
                  </Button>
                </div>
                {aiPauseError && (
                  <p className="mt-2 rounded-lg bg-rose-50 px-3 py-2 text-xs text-rose-700 dark:bg-rose-500/10 dark:text-rose-300">
                    {aiPauseError}
                  </p>
                )}
              </div>

              <div>
                <label className="mb-1 block text-xs font-medium text-slate-700 dark:text-slate-300">
                  OpenAI key
                </label>
                <div className="flex flex-col gap-2 sm:max-w-md sm:flex-row sm:items-end">
                  <select
                    className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 focus:border-brand-500 focus:outline-none focus:ring-1 focus:ring-brand-500 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100"
                    value={aiKeyMode}
                    onChange={(e) => setAiKeyMode(e.target.value as "shared" | "own")}
                  >
                    <option value="shared">Use the shared pool</option>
                    <option value="own">Use this tenant's own key(s)</option>
                  </select>
                  <Button
                    size="sm"
                    onClick={saveAiKeyMode}
                    disabled={busyAiKeyMode || aiKeyMode === aiConfig.openai_key_mode}
                  >
                    {busyAiKeyMode ? "Saving…" : "Save"}
                  </Button>
                </div>
                {aiKeyModeSaved && (
                  <p className="mt-2 rounded-lg bg-emerald-50 px-3 py-2 text-xs text-emerald-800 dark:bg-emerald-500/10 dark:text-emerald-300">
                    Saved — takes effect on this tenant's very next call.
                  </p>
                )}
                {aiKeyModeError && (
                  <p className="mt-2 rounded-lg bg-rose-50 px-3 py-2 text-xs text-rose-700 dark:bg-rose-500/10 dark:text-rose-300">
                    {aiKeyModeError}
                  </p>
                )}
              </div>

              {aiKeyMode === "own" && (
                <div>
                  <p className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-500 dark:text-slate-400">
                    This tenant's keys
                  </p>
                  <p className="mb-2 text-xs text-slate-500 dark:text-slate-400">
                    One key here is a dedicated key for this tenant alone. Several are
                    round-robinned across, the same pooling the global pool below does — just
                    scoped to this one tenant. Write-only, never shown back once saved. With
                    none added, this tenant falls back to the key configured below.
                  </p>
                  {aiKeyPool && aiKeyPool.length > 0 && (
                    <ul className="mb-3 flex flex-col gap-2">
                      {aiKeyPool.map((row) => (
                        <li
                          key={row.id}
                          className="flex items-center justify-between gap-2 rounded-lg border border-slate-200 px-3 py-2 text-sm dark:border-slate-700"
                        >
                          <span className="truncate text-slate-800 dark:text-slate-200">{row.label}</span>
                          <span className="flex items-center gap-2">
                            {row.is_active ? (
                              <span className="text-xs text-emerald-600 dark:text-emerald-400">Active</span>
                            ) : (
                              <span className="text-xs text-slate-400">Paused</span>
                            )}
                            <Button
                              size="sm"
                              variant="ghost"
                              onClick={() => toggleAiPoolKeyActive(row)}
                              disabled={busyAiPoolKeyId === row.id}
                            >
                              {row.is_active ? "Pause" : "Resume"}
                            </Button>
                            <Button
                              size="sm"
                              variant="ghost"
                              onClick={() => removeAiPoolKey(row)}
                              disabled={busyAiPoolKeyId === row.id}
                            >
                              Remove
                            </Button>
                          </span>
                        </li>
                      ))}
                    </ul>
                  )}
                  <div className="flex flex-col gap-2 sm:flex-row sm:items-end">
                    <div className="w-full sm:w-40">
                      <Input
                        label="Label"
                        value={aiPoolLabelInput}
                        onChange={(e) => setAiPoolLabelInput(e.target.value)}
                        placeholder="Project A"
                      />
                    </div>
                    <div className="flex-1">
                      <Input
                        label="API key"
                        type="password"
                        autoComplete="off"
                        value={aiPoolKeyInput}
                        onChange={(e) => setAiPoolKeyInput(e.target.value)}
                        placeholder="sk-..."
                      />
                    </div>
                    <Button
                      size="sm"
                      onClick={addAiPoolKey}
                      disabled={busyAiPool || !aiPoolLabelInput.trim() || !aiPoolKeyInput.trim()}
                    >
                      {busyAiPool ? "Verifying…" : "Add Key"}
                    </Button>
                  </div>
                  {aiPoolError && (
                    <p className="mt-2 rounded-lg bg-rose-50 px-3 py-2 text-xs text-rose-700 dark:bg-rose-500/10 dark:text-rose-300">
                      {aiPoolError}
                    </p>
                  )}
                </div>
              )}
            </div>
          )}
        </div>

        </>)}
        {tab === "keys" && (<>
        {settings && (
          <div className="border-t border-slate-200 px-5 py-5 dark:border-slate-800">
            <h3 className="text-sm font-semibold text-slate-900 dark:text-slate-50">OpenAI API key</h3>
            <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
              {settings.openai_api_key_set
                ? "A custom key is saved here and in use."
                : "Using the key configured on the server (.env)."}
              {" "}Write-only — it is never shown back once saved, not even partially.
              Verified against OpenAI before saving — a wrong key is rejected, never saved.
              Applies immediately, no restart.
            </p>
            {settings.openai_api_key_set && !replacingApiKey ? (
              <div className="mt-3 flex items-center justify-between gap-2 text-sm">
                <span className="text-emerald-600 dark:text-emerald-400">Connected</span>
                <Button
                  size="sm"
                  variant="ghost"
                  onClick={() => {
                    setReplacingApiKey(true);
                    setKeySaved(false);
                    setKeyError(null);
                  }}
                >
                  Replace Key
                </Button>
              </div>
            ) : (
              <div className="mt-3 flex flex-col gap-2 sm:flex-row sm:items-end">
                <div className="flex-1">
                  <Input
                    label="New API key"
                    type="password"
                    autoComplete="off"
                    value={apiKeyInput}
                    onChange={(e) => setApiKeyInput(e.target.value)}
                    placeholder="sk-..."
                  />
                </div>
                <Button size="sm" onClick={saveApiKey} disabled={busyKey || !apiKeyInput.trim()}>
                  {busyKey ? "Verifying…" : settings.openai_api_key_set ? "Save New Key" : "Save Key"}
                </Button>
                {settings.openai_api_key_set && (
                  <Button
                    size="sm"
                    variant="ghost"
                    onClick={() => {
                      setReplacingApiKey(false);
                      setApiKeyInput("");
                      setKeyError(null);
                    }}
                    disabled={busyKey}
                  >
                    Cancel
                  </Button>
                )}
              </div>
            )}
            {keySaved && (
              <p className="mt-2 rounded-lg bg-emerald-50 px-3 py-2 text-xs text-emerald-800 dark:bg-emerald-500/10 dark:text-emerald-300">
                Saved and verified — every AI call from now on uses this key.
              </p>
            )}
            {keyError && (
              <p className="mt-2 rounded-lg bg-rose-50 px-3 py-2 text-xs text-rose-700 dark:bg-rose-500/10 dark:text-rose-300">
                {keyError}
              </p>
            )}
          </div>
        )}

        {settings && (
          <div className="border-t border-slate-200 px-5 py-5 dark:border-slate-800">
            <h3 className="text-sm font-semibold text-slate-900 dark:text-slate-50">OpenAI key pool</h3>
            <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
              Add several keys and calls are spread across them in rotation, so one key's rate
              limit never blocks everything. This only raises real throughput when each key
              comes from a SEPARATE OpenAI Project (platform.openai.com → Settings → Projects
              → API keys) — OpenAI meters rate limits per project, so several keys from the
              SAME project still share one budget. With no keys added here, every call keeps
              using the single key above, exactly as before.
              {" "}Write-only, same as the key above — never shown back once saved.
              {settings.openai_key_pool_active_count > 0 && (
                <span className="font-medium text-emerald-700 dark:text-emerald-400">
                  {" "}{settings.openai_key_pool_active_count} active key{settings.openai_key_pool_active_count === 1 ? "" : "s"} in rotation.
                </span>
              )}
            </p>

            {keyPool && keyPool.length > 0 && (
              <ul className="mt-3 flex flex-col gap-2">
                {keyPool.map((row) => (
                  <li
                    key={row.id}
                    className="flex items-center justify-between gap-2 rounded-lg border border-slate-200 px-3 py-2 text-sm dark:border-slate-700"
                  >
                    <span className="truncate text-slate-800 dark:text-slate-200">{row.label}</span>
                    <span className="flex items-center gap-2">
                      {row.is_active ? (
                        <span className="text-xs text-emerald-600 dark:text-emerald-400">Active</span>
                      ) : (
                        <span className="text-xs text-slate-400">Paused</span>
                      )}
                      <Button
                        size="sm"
                        variant="ghost"
                        onClick={() => togglePoolKeyActive(row)}
                        disabled={busyPoolKeyId === row.id}
                      >
                        {row.is_active ? "Pause" : "Resume"}
                      </Button>
                      <Button
                        size="sm"
                        variant="ghost"
                        onClick={() => removePoolKey(row)}
                        disabled={busyPoolKeyId === row.id}
                      >
                        Remove
                      </Button>
                    </span>
                  </li>
                ))}
              </ul>
            )}

            <div className="mt-3 flex flex-col gap-2 sm:flex-row sm:items-end">
              <div className="w-full sm:w-40">
                <Input
                  label="Label"
                  value={poolLabelInput}
                  onChange={(e) => setPoolLabelInput(e.target.value)}
                  placeholder="Project A"
                />
              </div>
              <div className="flex-1">
                <Input
                  label="API key"
                  type="password"
                  autoComplete="off"
                  value={poolKeyInput}
                  onChange={(e) => setPoolKeyInput(e.target.value)}
                  placeholder="sk-..."
                />
              </div>
              <Button
                size="sm"
                onClick={addPoolKey}
                disabled={busyPool || !poolLabelInput.trim() || !poolKeyInput.trim()}
              >
                {busyPool ? "Verifying…" : "Add Key"}
              </Button>
            </div>
            {poolError && (
              <p className="mt-2 rounded-lg bg-rose-50 px-3 py-2 text-xs text-rose-700 dark:bg-rose-500/10 dark:text-rose-300">
                {poolError}
              </p>
            )}
          </div>
        )}

        {settings && (
          <div className="border-t border-slate-200 px-5 py-5 dark:border-slate-800">
            <h3 className="text-sm font-semibold text-slate-900 dark:text-slate-50">OpenAI Admin API key (for real spend)</h3>
            <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
              A SEPARATE key from the one above — an "Admin API key" from your OpenAI
              organization (platform.openai.com → Settings → Organization → Admin keys), not
              the regular key. The regular key makes calls and cannot read what they cost;
              this one only reads spend, never makes a call. Connect it to see the real
              dollar figure (not an estimate) on the Spend Analytics screen.
            </p>
            {settings.openai_admin_key_set ? (
              <div className="mt-3 flex items-center justify-between gap-2 text-sm">
                <span className="text-emerald-600 dark:text-emerald-400">Connected</span>
                <Button size="sm" variant="ghost" onClick={disconnectAdminKey} disabled={busyAdminKey}>
                  Disconnect
                </Button>
              </div>
            ) : (
              <div className="mt-3 flex flex-col gap-2 sm:flex-row sm:items-end">
                <div className="flex-1">
                  <Input
                    label="Admin API key"
                    type="password"
                    autoComplete="off"
                    value={adminKeyInput}
                    onChange={(e) => setAdminKeyInput(e.target.value)}
                    placeholder="sk-admin-..."
                  />
                </div>
                <Button size="sm" onClick={saveAdminKey} disabled={busyAdminKey || !adminKeyInput.trim()}>
                  {busyAdminKey ? "Verifying…" : "Connect"}
                </Button>
              </div>
            )}
            {adminKeySaved && (
              <p className="mt-2 rounded-lg bg-emerald-50 px-3 py-2 text-xs text-emerald-800 dark:bg-emerald-500/10 dark:text-emerald-300">
                Connected and verified — Spend Analytics now shows real spend.
              </p>
            )}
            {adminKeyError && (
              <p className="mt-2 rounded-lg bg-rose-50 px-3 py-2 text-xs text-rose-700 dark:bg-rose-500/10 dark:text-rose-300">
                {adminKeyError}
              </p>
            )}
          </div>
        )}

        {settings && (
          <SitAdminKeyCard connected={settings.openai_sit_admin_key_set}
            onChange={(set) => setSettings((prev) => (prev ? { ...prev, openai_sit_admin_key_set: set } : prev))} />
        )}

        {settings && (
          <div className="border-t border-slate-200 px-5 py-5 dark:border-slate-800">
            <div className="flex items-center justify-between gap-4">
              <div>
                <h3 className="text-sm font-semibold text-slate-900 dark:text-slate-50">Spendings</h3>
                <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
                  OpenAI's real spend from the Admin API key, jobs, pages and tokens -
                  live for any range, plus the saved daily records.
                </p>
              </div>
              <Link to="/super-admin/api-cost">
                <Button size="sm" variant="secondary">Open API Cost &amp; Usage →</Button>
              </Link>
            </div>
          </div>
        )}

        </>)}
        {tab === "reference" && (<>
        {settings && <ReferenceSheetsSection />}

        {settings && <ReferenceValuesSection />}

        </>)}
        {note && (
          <p className="mx-5 mb-4 rounded-lg bg-amber-50 px-3 py-2 text-xs text-amber-800 dark:bg-amber-500/10 dark:text-amber-300">
            {note}
          </p>
        )}
        {error && (
          <p className="mx-5 mb-4 rounded-lg bg-rose-50 px-3 py-2 text-xs text-rose-700 dark:bg-rose-500/10 dark:text-rose-300">
            {error}
          </p>
        )}
      </Card>
    </AppShell>
  );
}

/** The Admin key of the test server's (SIT) own OpenAI account - Finance shows its cost as a separate expense. */
function SitAdminKeyCard({ connected, onChange }: { connected: boolean; onChange: (set: boolean) => void }) {
  const [key, setKey] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const act = async (work: () => Promise<void>, set: boolean, fallback: string) => {
    setBusy(true); setError("");
    try { await work(); setKey(""); onChange(set); }
    catch (e) { setError((e as { response?: { data?: { detail?: string } } }).response?.data?.detail ?? fallback); }
    finally { setBusy(false); }
  };
  return (
    <div className="border-t border-slate-200 px-5 py-5 dark:border-slate-800">
      <h3 className="text-sm font-semibold text-slate-900 dark:text-slate-50">Test server (SIT) OpenAI Admin key</h3>
      <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
        Our test server has an OpenAI account of its own. Its Admin key only reads what was spent there. Finance then shows
        it each month as the expense "R&amp;D AI Cost". It is never part of the cost per page or a customer's cost.
      </p>
      {connected ? (
        <div className="mt-3 flex items-center justify-between gap-2 text-sm">
          <span className="text-emerald-600 dark:text-emerald-400">Connected</span>
          <Button size="sm" variant="ghost" disabled={busy}
            onClick={() => void act(systemSettingsApi.disconnectOpenAISitAdminKey, false, "Could not disconnect the key.")}>Disconnect</Button>
        </div>
      ) : (
        <div className="mt-3 flex flex-col gap-2 sm:flex-row sm:items-end">
          <div className="flex-1">
            <Input label="SIT Admin API key" type="password" autoComplete="off" value={key} placeholder="sk-admin-..."
              onChange={(e) => setKey(e.target.value)} />
          </div>
          <Button size="sm" disabled={busy || !key.trim()}
            onClick={() => void act(() => systemSettingsApi.setOpenAISitAdminKey(key.trim()), true, "Could not save the key.")}>
            {busy ? "Verifying…" : "Connect"}</Button>
        </div>
      )}
      {error && <p className="mt-2 rounded-lg bg-rose-50 px-3 py-2 text-xs text-rose-700 dark:bg-rose-500/10 dark:text-rose-300">{error}</p>}
    </div>
  );
}
