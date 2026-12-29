/** Production Support > WhatsApp inbox (2026-12-24). One login only (the owner of the WhatsApp):
 *  link by QR once, tick the groups to read, and their messages become tickets. Cargora only reads
 *  the ticked groups; the one thing it sends is the late ticket reminder to our own group (Team reminders).
 *  Backend: app/core/support_inbox.py. */
import { useCallback, useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { BellRing, Inbox, MessageCircle, QrCode, RefreshCw, Unlink, Users } from "lucide-react";
import { AppShell } from "../../components/AppShell";
import { Alert, InfoNote } from "../../components/ui/Alert";
import { Button } from "../../components/ui/Button";
import { Card } from "../../components/ui/Card";
import { EmptyState } from "../../components/ui/EmptyState";
import { Input, Select } from "../../components/ui/Input";
import { Modal } from "../../components/ui/Modal";
import { SectionHeading } from "../../components/ui/SectionHeading";
import { Pill, type Tone } from "../../components/ui/StatusBadge";
import { Tabs } from "../../components/ui/Tabs";
import { Toggle } from "../../components/ui/Toggle";
import { itemOptions, type ItemOptions } from "../../api/supportItems";
import * as api from "../../api/supportWhatsapp";
import type { InboxGroup, InboxLink, InboxReport, InboxStatus, TeamMember } from "../../api/supportWhatsapp";
import { pollWhileVisible } from "../../utils/visiblePoll";
import { errorText, when } from "./items/itemsUi";
import { TeamReminders } from "./TeamReminders";

const STATUS: Record<InboxStatus, { label: string; tone: Tone }> = {
  off: { label: "Not linked", tone: "slate" },
  starting: { label: "Starting", tone: "brand" },
  waiting_qr: { label: "Waiting for scan", tone: "amber" },
  connected: { label: "Connected", tone: "emerald" },
  reconnecting: { label: "Reconnecting", tone: "amber" },
  disconnecting: { label: "Unlinking", tone: "slate" },
  logged_out: { label: "Logged out - scan again", tone: "rose" },
};
const RESULT: Record<InboxReport["result"], { label: string; tone: Tone }> = {
  ticket: { label: "Ticket", tone: "emerald" },
  comment: { label: "Added to a ticket", tone: "brand" },
  draft: { label: "Waiting for you", tone: "amber" },
  ignored: { label: "Not a problem", tone: "slate" },
  team: { label: "Our team", tone: "slate" },
  answer: { label: "Answer to our question", tone: "brand" },
};
const FILTERS: Record<string, string> = { all: "", draft: "draft", ticket: "ticket,comment", ignored: "ignored,team,answer" };

export function WhatsAppInboxPage() {
  const [link, setLink] = useState<InboxLink | null>(null);
  const [groups, setGroups] = useState<InboxGroup[]>([]);
  const [team, setTeam] = useState<TeamMember[]>([]);
  const [opts, setOpts] = useState<ItemOptions | null>(null);
  const [reports, setReports] = useState<InboxReport[]>([]);
  const [drafts, setDrafts] = useState(0);
  const [tab, setTab] = useState("messages");
  const [filter, setFilter] = useState("all");
  const [q, setQ] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [unlinking, setUnlinking] = useState(false);

  const load = useCallback(async () => {
    try {
      const [l, g, r] = await Promise.all([api.inboxLink(), api.inboxGroups(), api.inboxReports(FILTERS[filter])]);
      setLink(l); setGroups(g.groups); setTeam(g.team); setReports(r.reports); setDrafts(r.drafts);
    } catch (err) { setError(errorText(err, "Could not load the WhatsApp inbox.")); }
  }, [filter]);

  const linking = !!link && ["starting", "waiting_qr", "disconnecting"].includes(link.status);
  useEffect(() => { void load(); return pollWhileVisible(() => { void load(); }, linking ? 3000 : 20000); }, [load, linking]);
  useEffect(() => { itemOptions().then(setOpts).catch(() => undefined); }, []);

  async function act(key: string, fn: () => Promise<unknown>) {
    setBusy(key); setError(null);
    try { await fn(); await load(); } catch (err) { setError(errorText(err, "Could not save. Try again.")); } finally { setBusy(null); }
  }

  const save = (g: InboxGroup, change: Partial<InboxGroup>) =>
    act(g.jid, () => api.saveInboxGroup({ jid: g.jid, watching: g.watching, tenant_id: g.tenant_id, module: g.module, mode: g.mode, ...change }));
  const shown = useMemo(() => {
    const k = q.trim().toLowerCase();
    return k ? groups.filter((g) => g.name.toLowerCase().includes(k)) : groups;
  }, [groups, q]);
  const watching = groups.filter((g) => g.watching).length;
  const isTeam = (id: string) => team.some((t) => t.id === id);

  if (!link) {
    return (
      <AppShell title="WhatsApp inbox" icon={<MessageCircle className="h-6 w-6" />}>
        {error ? <Alert>{error}</Alert> : <p className="text-sm text-slate-500">Loading…</p>}
      </AppShell>
    );
  }
  const st = STATUS[link.status];
  const linked = link.status === "connected" || link.status === "reconnecting";

  return (
    <AppShell title="WhatsApp inbox" subtitle="Messages in the groups you choose become tickets" icon={<MessageCircle className="h-6 w-6" />}>
      <div className="mx-auto max-w-[1400px] space-y-5">
        {error && <Alert>{error}</Alert>}
        {!link.ready && <Alert>{link.why_not}</Alert>}

        <Card className="p-5">
          <SectionHeading icon={<QrCode className="h-5 w-5" />} title="My WhatsApp" actions={<Pill tone={st.tone}>{st.label}</Pill>} />
          {link.qr ? (
            <div className="flex flex-wrap items-center gap-6">
              <img src={link.qr} alt="QR code to link WhatsApp" className="h-56 w-56 rounded-xl border border-slate-200" />
              <ol className="list-decimal space-y-1 pl-5 text-sm text-slate-600">
                <li>Open WhatsApp on your phone.</li>
                <li>Settings, then Linked devices, then Link a device.</li>
                <li>Scan this code.</li>
              </ol>
            </div>
          ) : linked ? (
            <p className="text-sm text-ink">{link.name || "Linked"}{link.phone && ` · +${link.phone}`}
              {link.waiting > 0 && <span className="text-slate-500"> · {link.waiting} message(s) being read. A ticket comes about {link.quiet_minutes} minutes after the person stops writing.</span>}</p>
          ) : linking ? (
            <p className="text-sm text-slate-500">One moment…</p>
          ) : (
            <InfoNote>Only the groups you tick are read. Private chats and other groups are never read or saved, and nothing is sent
              from your number, except the reminder you set up in Team reminders. Only your login can see this page.</InfoNote>
          )}
          {link.error && <p className="mt-3 text-sm text-rose-700">{link.error}</p>}
          <div className="mt-4 flex gap-2">
            {(link.status === "off" || link.status === "logged_out") && (
              <Button isLoading={busy === "link"} disabled={!link.ready} onClick={() => act("link", api.linkInbox)}>
                <QrCode className="h-4 w-4" /> Link WhatsApp</Button>
            )}
            {link.status !== "off" && link.status !== "logged_out" && link.status !== "disconnecting" && (
              <Button variant="secondary" size="sm" onClick={() => setUnlinking(true)}><Unlink className="h-4 w-4" /> Unlink</Button>
            )}
          </div>
        </Card>

        <Tabs value={tab} onChange={setTab} items={[
          { key: "messages", label: "Messages", icon: <Inbox className="h-4 w-4" />, count: drafts || undefined },
          { key: "groups", label: "Groups", icon: <Users className="h-4 w-4" />, count: watching || undefined },
          { key: "reminders", label: "Team reminders", icon: <BellRing className="h-4 w-4" /> },
        ]} />

        {tab === "reminders" && <TeamReminders groups={groups} connected={link.status === "connected"} />}

        {tab === "groups" && (
          <Card className="p-5">
            <SectionHeading icon={<Users className="h-5 w-5" />} title="Groups to read" actions={
              <Button variant="ghost" size="sm" disabled={link.status !== "connected"} isLoading={busy === "refresh"}
                onClick={() => act("refresh", api.refreshInboxGroups)}><RefreshCw className="h-4 w-4" /> Refresh list</Button>} />
            {groups.length === 0 ? (
              <EmptyState icon={<Users className="h-6 w-6" />} title="No groups yet"
                text={link.status === "connected" ? "Press Refresh list." : "Link your WhatsApp first; your groups then show here."} />
            ) : (
              <>
                <div className="max-w-sm"><Input label="Find a group" value={q} onChange={(e) => setQ(e.target.value)} /></div>
                <ul className="mt-4 divide-y divide-slate-100">
                  {shown.map((g) => (
                    <li key={g.jid} className="flex flex-wrap items-end justify-between gap-3 py-3">
                      <div className="min-w-0 self-center">
                        <p className="truncate font-medium text-ink">{g.name || "Group"}</p>
                        <p className="text-xs text-slate-500">
                          {g.present ? `${g.participants} people` : g.watching ? "Not in the current list" : ""}
                        </p>
                      </div>
                      <div className="flex flex-wrap items-end gap-3">
                        {g.watching && (
                          <>
                            <Select label="Customer" value={g.tenant_id ?? ""} onChange={(e) => save(g, { tenant_id: e.target.value || null })}>
                              <option value="">—</option>
                              {(opts?.customers ?? []).map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
                            </Select>
                            <Select label="Usual area" value={g.module} onChange={(e) => save(g, { module: e.target.value })}>
                              <option value="">—</option>
                              {(opts?.modules ?? []).map((m) => <option key={m} value={m}>{m}</option>)}
                            </Select>
                            <Select label="Tickets" value={g.mode} onChange={(e) => save(g, { mode: e.target.value as InboxGroup["mode"] })}>
                              <option value="auto">Create by itself</option>
                              <option value="ask">Ask me first</option>
                            </Select>
                          </>
                        )}
                        <span className="flex items-center gap-2 pb-2 text-sm text-slate-600">Read
                          <Toggle checked={g.watching} disabled={busy === g.jid} label={`Read ${g.name}`}
                            onChange={() => save(g, { watching: !g.watching })} /></span>
                      </div>
                    </li>
                  ))}
                </ul>
              </>
            )}
            {team.length > 0 && (
              <div className="mt-5 border-t border-slate-100 pt-4">
                <p className="text-sm font-medium text-ink">Our team - their messages never become tickets</p>
                <div className="mt-2 flex flex-wrap gap-2">
                  {team.map((t) => (
                    <Button key={t.id} variant="secondary" size="sm" onClick={() => act(t.id, () => api.setTeamMember(t.id, t.name, false))}>
                      {t.name || t.id} · Remove</Button>
                  ))}
                </div>
              </div>
            )}
          </Card>
        )}

        {tab === "messages" && (
          <Card className="p-5">
            <Tabs value={filter} onChange={setFilter} items={[
              { key: "all", label: "All" }, { key: "draft", label: "Waiting for you", count: drafts || undefined },
              { key: "ticket", label: "On a ticket" }, { key: "ignored", label: "Not a problem" },
            ]} />
            {reports.length === 0 ? (
              <EmptyState icon={<Inbox className="h-6 w-6" />} title="Nothing here yet"
                text={watching ? "New messages in the ticked groups show here." : "Tick a group in Groups. Only messages written after that are read."} />
            ) : (
              <ul className="mt-3 divide-y divide-slate-100">
                {reports.map((r) => (
                  <li key={r.id} className="space-y-2 py-4">
                    <div className="flex flex-wrap items-center gap-2 text-sm">
                      <Pill tone={RESULT[r.result].tone}>{RESULT[r.result].label}</Pill>
                      <span className="font-medium text-ink">{r.sender || "Someone"}</span>
                      <span className="text-slate-500">{r.group} · {when(r.sent_at)}</span>
                      {r.item_id && <Link className="font-medium text-brand-600 hover:underline" to={`/support/items/${r.item_id}`}>{r.item_key} · {r.item_title}</Link>}
                    </div>
                    {r.text && <p className="whitespace-pre-wrap text-sm text-slate-700">{r.text}</p>}
                    {r.photos.length > 0 && (
                      <div className="flex flex-wrap gap-2">
                        {r.photos.map((p) => (
                          <a key={p} href={api.inboxPhotoUrl(p)} target="_blank" rel="noreferrer">
                            <img src={api.inboxPhotoUrl(p)} alt="Photo from the message" loading="lazy" className="h-20 rounded-lg border border-slate-200" />
                          </a>
                        ))}
                      </div>
                    )}
                    {r.result === "draft" && (
                      <div className="rounded-xl bg-slate-50 p-3 text-sm">
                        <p className="font-medium text-ink">{r.draft_comment_on ? `Comment on ${r.draft_comment_on}` : r.draft_title}</p>
                        {r.draft_job && <p className="text-xs text-slate-500">Job {r.draft_job}</p>}
                        <p className="mt-1 whitespace-pre-wrap text-slate-600">{r.draft_details}</p>
                      </div>
                    )}
                    {(r.result === "ignored" || r.result === "answer") && r.reason && <p className="text-xs text-slate-500">{r.reason}</p>}
                    <div className="flex flex-wrap gap-2">
                      {!r.item_id && (
                        <Button size="sm" variant={r.result === "draft" ? "primary" : "secondary"} isLoading={busy === r.id}
                          onClick={() => act(r.id, () => api.reportToTicket(r.id))}>
                          {r.result !== "draft" ? "Make a ticket" : r.draft_comment_on ? "Add the comment" : "Create ticket"}</Button>
                      )}
                      {r.result === "draft" && (
                        <Button size="sm" variant="ghost" onClick={() => act(r.id, () => api.setReportAside(r.id))}>Not a problem</Button>
                      )}
                      {r.sender_id && r.result !== "team" && !isTeam(r.sender_id) && (
                        <Button size="sm" variant="ghost" onClick={() => act(r.id, () => api.setTeamMember(r.sender_id, r.sender, true))}>
                          {r.sender || "This person"} is our team</Button>
                      )}
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </Card>
        )}
      </div>

      <Modal open={unlinking} onClose={() => setUnlinking(false)} title="Unlink WhatsApp?">
        <p className="text-sm text-slate-600">New messages stop becoming tickets. Tickets already made stay. To start again you scan a new QR code.</p>
        <div className="mt-5 flex justify-end gap-2">
          <Button variant="secondary" onClick={() => setUnlinking(false)}>Cancel</Button>
          <Button variant="danger" onClick={() => { setUnlinking(false); void act("unlink", api.unlinkInbox); }}>Unlink</Button>
        </div>
      </Modal>
    </AppShell>
  );
}
