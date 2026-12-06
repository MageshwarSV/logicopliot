/** WhatsApp BI Snapshots, Batch 1 (2026-12-06) - shared by the Tenant Admin (WhatsApp Reports
 *  page) and the SaaS Admin (Tenants > WhatsApp reports, `canAllow`).
 *
 *  The SaaS Admin's "Allow" gates everything. Under it: link the company's existing WhatsApp
 *  Business number by QR (a linked device), tick the groups that may receive reports, send a test
 *  picture, and see what was sent. Cargora only sends - it never reads chats. */
import { useCallback, useEffect, useMemo, useState } from "react";
import axios from "axios";
import { MessageCircle, QrCode, RefreshCw, Search, Send, ShieldCheck, Unlink } from "lucide-react";
import * as api from "../api/biWhatsapp";
import type { WaGroup, WaSend, WaSettings } from "../api/biWhatsapp";
import { Button } from "./ui/Button";
import { Card } from "./ui/Card";
import { EmptyState } from "./ui/EmptyState";
import { SectionHeading } from "./ui/SectionHeading";
import { Pill, type Tone } from "./ui/StatusBadge";
import { Toggle } from "./ui/Toggle";
import { WhatsAppSchedules } from "./WhatsAppSchedules";
import { formatDateTime } from "../utils/dateTime";

function errText(e: unknown) {
  return axios.isAxiosError(e) && typeof e.response?.data?.detail === "string" ? e.response.data.detail : "Could not save. Try again.";
}

const STATUS: Record<WaSettings["status"], { label: string; tone: Tone }> = {
  off: { label: "Not linked", tone: "slate" },
  starting: { label: "Starting", tone: "brand" },
  waiting_qr: { label: "Waiting for scan", tone: "amber" },
  connected: { label: "Connected", tone: "emerald" },
  reconnecting: { label: "Reconnecting", tone: "amber" },
  disconnecting: { label: "Unlinking", tone: "slate" },
  logged_out: { label: "Logged out - scan again", tone: "rose" },
};
const SEND_TONE: Record<WaSend["status"], Tone> = { queued: "brand", sent: "accent", delivered: "emerald", failed: "rose" };

export function WhatsAppReportsPanel({ tenantId, canAllow }: { tenantId?: string; canAllow: boolean }) {
  const [s, setS] = useState<WaSettings | null>(null);
  const [groups, setGroups] = useState<WaGroup[]>([]);
  const [sends, setSends] = useState<WaSend[]>([]);
  const [q, setQ] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const st = await api.getSettings(tenantId);
      setS(st);
      if (st.allowed) {
        const [g, h] = await Promise.all([api.listGroups(tenantId), api.history(tenantId)]);
        setGroups(g);
        setSends(h);
      }
    } catch (e) {
      setError(errText(e));
    }
  }, [tenantId]);

  useEffect(() => { void load(); }, [load]);
  // While linking, or while a send is on its way, check every few seconds.
  const live = !!s && (["starting", "waiting_qr", "reconnecting", "disconnecting"].includes(s.status)
    || sends.some((x) => x.status === "queued"));
  useEffect(() => {
    if (!live) return;
    const id = window.setInterval(() => { void load(); }, 3000);
    return () => window.clearInterval(id);
  }, [live, load]);

  async function act(key: string, fn: () => Promise<unknown>, ok?: string) {
    setBusy(key);
    setError(null);
    setNote(null);
    try {
      await fn();
      if (ok) setNote(ok);
      await load();
    } catch (e) {
      setError(errText(e));
    } finally {
      setBusy(null);
    }
  }

  const shown = useMemo(() => {
    const k = q.trim().toLowerCase();
    return k ? groups.filter((g) => g.name.toLowerCase().includes(k)) : groups;
  }, [groups, q]);
  const ticked = groups.filter((g) => g.ticked && g.present).length;

  if (!s) return <Card className="p-6 text-sm text-slate-500">{error ?? "Loading…"}</Card>;
  const st = STATUS[s.status] ?? STATUS.off;
  const linked = s.status === "connected";

  return (
    <div className="space-y-5">
      {canAllow && (
        <Card className="p-5">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h3 className="font-semibold text-slate-900">Allow WhatsApp reports for {s.tenant_name}</h3>
              <p className="mt-0.5 text-xs text-slate-500">Off by default. Off stops sending; the linked number is kept.</p>
            </div>
            <Toggle checked={s.allowed} disabled={busy === "allow"}
              onChange={() => { void act("allow", () => api.setAllowed(s.tenant_id, !s.allowed)); }} label="Allowed" />
          </div>
          {s.allowed && (
            <div className="mt-4 grid gap-3 sm:grid-cols-4">
              {([["daily_cap", "Messages per day", s.daily_cap], ["max_groups", "Groups", s.max_groups], ["max_schedules", "Schedules", s.max_schedules]] as const).map(([k, label, v]) => (
                <label key={k} className="text-xs font-medium text-slate-600">{label}
                  <input type="number" min={1} defaultValue={v}
                    onBlur={(e) => { const n = Number(e.target.value); if (n && n !== v) void act(k, () => api.setLimits(s.tenant_id, s.allowed, { [k]: n }), "Limit saved."); }}
                    className="mt-1 w-full rounded-lg border border-slate-200 px-3 py-2 text-sm focus:border-brand-400 focus:outline-none focus:ring-2 focus:ring-brand-100" />
                </label>
              ))}
              <div className="text-xs font-medium text-slate-600">Snapshot templates
                <p className="mt-2 text-sm font-normal text-slate-700">Import operations – ERP coverage</p>
              </div>
            </div>
          )}
        </Card>
      )}

      {error && <p className="rounded-xl bg-rose-50 px-4 py-2.5 text-sm text-rose-700">{error}</p>}
      {note && <p className="rounded-xl bg-emerald-50 px-4 py-2.5 text-sm text-emerald-700">{note}</p>}

      {!s.allowed ? (
        <Card><EmptyState icon={<MessageCircle className="h-6 w-6" />} title="WhatsApp reports are not switched on"
          text="Ask the SaaS Admin to allow WhatsApp reports for your company." /></Card>
      ) : (
        <>
          {!s.ready && <p className="rounded-xl bg-amber-50 px-4 py-2.5 text-sm text-amber-800">{s.not_ready_reason}</p>}
          {s.test_mode && (
            <p className="rounded-xl bg-violet-50 px-4 py-2.5 text-sm text-violet-800">
              Test mode on this server: messages go only to the test group(s), whatever is ticked.
            </p>
          )}

          <Card className="p-5">
            <SectionHeading icon={<QrCode className="h-5 w-5" />} title="WhatsApp number"
              actions={<Pill tone={st.tone}>{st.label}</Pill>} />
            {linked ? (
              <div className="flex flex-wrap items-center justify-between gap-4">
                <div className="text-sm text-slate-700">
                  <p className="font-semibold text-slate-900">+{s.phone}{s.display_name ? ` · ${s.display_name}` : ""}</p>
                  <p className="mt-0.5 text-xs text-slate-500">
                    Linked {formatDateTime(s.linked_at)} · {s.sent_today} of {s.daily_cap} messages today
                    {s.waiting ? ` · ${s.waiting} waiting` : ""}
                  </p>
                </div>
                <Button variant="secondary" size="sm" isLoading={busy === "disconnect"}
                  onClick={() => { if (window.confirm("Unlink this WhatsApp number from Cargora? Reports stop until it is linked again.")) void act("disconnect", () => api.disconnect(tenantId)); }}>
                  <Unlink className="h-4 w-4" /> Unlink
                </Button>
              </div>
            ) : s.status === "waiting_qr" && s.qr ? (
              <div className="flex flex-wrap items-start gap-6">
                <img src={s.qr} alt="WhatsApp QR code" className="h-56 w-56 rounded-xl border border-slate-200 bg-white p-2" />
                <ol className="list-decimal space-y-1.5 pl-5 text-sm text-slate-700">
                  <li>Open WhatsApp on the company's business phone.</li>
                  <li>Settings → Linked devices → Link a device.</li>
                  <li>Point the phone at this code. It refreshes by itself.</li>
                </ol>
              </div>
            ) : (
              <div className="space-y-3">
                <p className="flex items-start gap-2 text-sm text-slate-600">
                  <ShieldCheck className="mt-0.5 h-4 w-4 shrink-0 text-emerald-600" />
                  Link your existing WhatsApp Business number as a linked device, like WhatsApp Web. Your phone keeps
                  working as usual. Cargora only sends report pictures to the groups you tick - it never reads or
                  stores your chats.
                </p>
                {s.last_error && <p className="text-sm text-rose-700">{s.last_error}</p>}
                <Button isLoading={busy === "connect" || s.status === "starting"} disabled={!s.ready}
                  onClick={() => act("connect", () => api.connect(tenantId))}>
                  <QrCode className="h-4 w-4" /> {s.status === "starting" ? "Preparing QR code…" : "Connect WhatsApp"}
                </Button>
              </div>
            )}
          </Card>

          {linked && (
            <Card className="p-5">
              <SectionHeading icon={<MessageCircle className="h-5 w-5" />} title={`Groups · ${ticked} ticked`}
                actions={
                  <div className="flex gap-2">
                    <Button variant="secondary" size="sm" isLoading={busy === "refresh"}
                      onClick={() => act("refresh", () => api.refreshGroups(tenantId), "Reading the groups again - the list updates in a moment.")}>
                      <RefreshCw className="h-4 w-4" /> Refresh
                    </Button>
                    <Button size="sm" isLoading={busy === "test"} disabled={!ticked}
                      onClick={() => act("test", () => api.sendTest(tenantId), "Test picture queued - it arrives in the ticked groups shortly.")}>
                      <Send className="h-4 w-4" /> Send test
                    </Button>
                  </div>
                } />
              <p className="mb-3 text-xs text-slate-500">Only ticked groups ever receive reports.</p>
              <div className="relative mb-3 max-w-sm">
                <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
                <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search groups"
                  className="w-full rounded-lg border border-slate-200 py-2 pl-9 pr-3 text-sm focus:border-brand-400 focus:outline-none focus:ring-2 focus:ring-brand-100" />
              </div>
              {shown.length === 0 ? (
                <p className="py-6 text-center text-sm text-slate-500">{groups.length ? "No group matches." : "No groups yet - press Refresh."}</p>
              ) : (
                <ul className="max-h-96 divide-y divide-slate-100 overflow-y-auto rounded-xl border border-slate-200">
                  {shown.map((g) => (
                    <li key={g.id} className="flex items-center justify-between gap-3 px-4 py-2.5">
                      <div className="min-w-0">
                        <p className="truncate text-sm font-medium text-slate-900">{g.name || "(no name)"}</p>
                        <p className="text-xs text-slate-500">
                          {g.participants} members{!g.present ? " · the number is no longer in this group" : ""}
                        </p>
                      </div>
                      <Toggle checked={g.ticked} disabled={busy === g.id || !g.present}
                        onChange={() => { void act(g.id, () => api.tickGroup(g.id, !g.ticked)); }} label={g.ticked ? "Receives reports" : "Off"} />
                    </li>
                  ))}
                </ul>
              )}
            </Card>
          )}

          {linked && <WhatsAppSchedules tenantId={tenantId} groups={groups} maxSchedules={s.max_schedules} onSent={() => { void load(); }} />}

          <Card className="p-5">
            <SectionHeading icon={<Send className="h-5 w-5" />} title="Sent" />
            {sends.length === 0 ? (
              <p className="py-4 text-sm text-slate-500">Nothing sent yet.</p>
            ) : (
              <ul className="divide-y divide-slate-100">
                {sends.map((x) => (
                  <li key={x.id} className="flex flex-wrap items-center justify-between gap-2 py-2.5 text-sm">
                    <div className="min-w-0">
                      <p className="font-medium text-slate-900">{x.group || "—"} <span className="font-normal text-slate-500">· {x.kind === "test" ? "Test" : x.kind === "snapshot" ? "Snapshot" : x.kind}{x.attempts ? ` · try ${x.attempts + 1}` : ""}</span></p>
                      <p className="text-xs text-slate-500">
                        {formatDateTime(x.created_at)}{x.requested_by ? ` · by ${x.requested_by}` : ""}{x.error ? ` · ${x.error}` : ""}
                      </p>
                    </div>
                    <Pill tone={SEND_TONE[x.status]}>{x.status[0].toUpperCase() + x.status.slice(1)}</Pill>
                  </li>
                ))}
              </ul>
            )}
          </Card>
        </>
      )}
    </div>
  );
}
