/** WhatsApp inbox > Team reminders (2026-12-24): one message a day to our own WhatsApp group with the
 *  tickets still not fixed after 2 days, tagged by person. Set up once: the group, then who is who in
 *  it. The first one goes only when Send now is pressed. Backend: app/core/support_reminders.py. */
import { useCallback, useEffect, useState } from "react";
import { BellRing, Send, Users } from "lucide-react";
import { Alert, InfoNote } from "../../components/ui/Alert";
import { Button } from "../../components/ui/Button";
import { Card } from "../../components/ui/Card";
import { Select } from "../../components/ui/Input";
import { Modal } from "../../components/ui/Modal";
import { SectionHeading } from "../../components/ui/SectionHeading";
import { Pill } from "../../components/ui/StatusBadge";
import { Toggle } from "../../components/ui/Toggle";
import * as api from "../../api/supportWhatsapp";
import type { InboxGroup, TeamReminders as Reminders } from "../../api/supportWhatsapp";
import { pollWhileVisible } from "../../utils/visiblePoll";
import { errorText, when } from "./items/itemsUi";

const HOURS = Array.from({ length: 13 }, (_, n) => n + 8);
const hourText = (h: number) => `${h % 12 || 12}:00 ${h < 12 ? "am" : "pm"}`;

export function TeamReminders({ groups, connected }: { groups: InboxGroup[]; connected: boolean }) {
  const [r, setR] = useState<Reminders | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [confirm, setConfirm] = useState(false);

  const load = useCallback(() => api.teamReminders().then(setR)
    .catch((e) => setError(errorText(e, "Could not load the team reminders."))), []);
  // Quicker while something is on its way: the members of a group just picked, or a message being sent.
  const waiting = !!r && ((!!r.jid && !r.members.length) || r.last?.status === "sending");
  useEffect(() => { void load(); return pollWhileVisible(() => { void load(); }, waiting ? 3000 : 20000); }, [load, waiting]);

  async function act(fn: () => Promise<Reminders>) {
    setBusy(true); setError(null);
    try { setR(await fn()); } catch (e) { setError(errorText(e, "Could not save. Try again.")); } finally { setBusy(false); }
  }
  if (!r) return <Card className="p-5">{error ? <Alert>{error}</Alert> : <p className="text-sm text-slate-500">Loading…</p>}</Card>;

  const save = (change: Partial<Pick<Reminders, "jid" | "hour" | "on">>, member?: { id: string; wa: string }) => act(() => api.saveTeamReminders({
    jid: r.jid, hour: r.hour, on: r.on, ...change,
    members: { ...Object.fromEntries(r.people.map((p) => [p.id, p.member])), ...(member ? { [member.id]: member.wa } : {}) },
  }));
  // No answer after 2 minutes: it can be sent again (the backend allows it then too).
  const sending = r.last?.status === "sending" && Date.now() / 1000 - r.last.at < 120;
  const choices = groups.filter((g) => !g.watching);
  const known = !r.jid || choices.some((g) => g.jid === r.jid);
  const twice = (name: string) => r.people.filter((p) => p.name === name).length > 1;

  return (
    <div className="space-y-5">
      {error && <Alert>{error}</Alert>}
      <Card className="p-5">
        <SectionHeading icon={<BellRing />} title="Late ticket reminders" actions={
          <Pill tone={r.on && r.started ? "emerald" : "slate"}>{!r.on ? "Off" : r.started ? "On" : "Not started"}</Pill>} />
        <InfoNote>One message a day to your own team's group, with the tickets not fixed after 2 days and the person tagged. Not on Sunday,
          and nothing when no ticket is late. It goes from the linked WhatsApp, to this one group only. What is said in that group is not read.</InfoNote>
        <div className="mt-4 flex flex-wrap items-end gap-4">
          <Select label="Internal group" value={r.jid} disabled={busy} onChange={(e) => save({ jid: e.target.value })}>
            <option value="">Pick a group</option>
            {!known && <option value={r.jid}>{r.name || "Chosen group"}</option>}
            {choices.map((g) => <option key={g.jid} value={g.jid}>{g.name || "Group"} ({g.participants} people)</option>)}
          </Select>
          <Select label="Every day at" value={String(r.hour)} disabled={busy} onChange={(e) => save({ hour: Number(e.target.value) })}>
            {HOURS.map((h) => <option key={h} value={h}>{hourText(h)}</option>)}
          </Select>
          <span className="flex items-center gap-2 pb-2 text-sm text-slate-600">Every day
            <Toggle checked={r.on} disabled={busy} label="Send every day" onChange={() => save({ on: !r.on })} /></span>
        </div>
        {!r.started && r.on && r.jid && <p className="mt-3 text-sm text-slate-600">Nothing goes out by itself yet. It starts after you send the first one with Send now.</p>}
      </Card>

      {r.jid && (
        <div className="grid items-start gap-5 lg:grid-cols-2">
          <Card className="p-5">
            <SectionHeading icon={<Users />} title="Who is who in the group" />
            {r.members.length === 0 ? (
              <p className="text-sm text-slate-500">{connected ? "Reading the group's numbers…" : "WhatsApp is not connected."}</p>
            ) : (
              <>
                <p className="mb-3 text-xs text-slate-500">Pick each person's number, so the right person is tagged. Without it only the name is written.</p>
                <div className="space-y-3">
                  {r.people.map((p) => (
                    <Select key={p.id} label={twice(p.name) ? `${p.name} (${p.email})` : p.name} value={p.member} disabled={busy}
                      onChange={(e) => save({}, { id: p.id, wa: e.target.value })}>
                      <option value="">Not in this group</option>
                      {r.members.map((m) => <option key={m.id} value={m.id}>{m.phone ? `+${m.phone}` : m.id.split("@")[0]}</option>)}
                    </Select>
                  ))}
                </div>
              </>
            )}
          </Card>
          <Card className="p-5">
            <SectionHeading icon={<Send />} title="The message now" actions={
              <Button size="sm" disabled={!connected || !r.count || busy || sending} onClick={() => setConfirm(true)}><Send className="h-4 w-4" /> Send now</Button>} />
            {r.count ? <p className="whitespace-pre-wrap break-words rounded-xl bg-slate-50 p-4 text-sm text-ink">{r.preview}</p>
              : <p className="text-sm text-slate-500">No ticket is waiting over 2 days, so there is nothing to send.</p>}
            {r.untagged.length > 0 && <p className="mt-3 text-sm text-amber-700">Not tagged yet: {r.untagged.join(", ")}. Pick their number.</p>}
            {r.last && (
              <p className={`mt-3 text-sm ${r.last.status === "failed" ? "text-rose-700" : "text-slate-500"}`}>
                {sending ? "Sending…" : `${r.last.status === "sent" ? "Last sent" : "Not sent"} ${when(new Date(r.last.at * 1000).toISOString())}`}
                {r.last.error && `: ${r.last.error}`}
              </p>
            )}
          </Card>
        </div>
      )}

      <Modal open={confirm} onClose={() => setConfirm(false)} title={`Send to ${r.name || "the group"}?`}>
        <p className="text-sm text-slate-600">
          {r.participants ? `All ${r.participants} people` : "Everyone"} in <strong>{r.name}</strong> will see it, from your linked WhatsApp. Make sure no customer is in this group.
          {!r.started && r.on && ` After this it also goes by itself every day at ${hourText(r.hour)}.`}
        </p>
        <p className="mt-3 max-h-80 overflow-y-auto whitespace-pre-wrap break-words rounded-xl bg-slate-50 p-4 text-sm text-ink">{r.preview}</p>
        <div className="mt-5 flex justify-end gap-2">
          <Button variant="secondary" onClick={() => setConfirm(false)}>Cancel</Button>
          <Button onClick={() => { setConfirm(false); void act(api.sendTeamReminder); }}><Send className="h-4 w-4" /> Send</Button>
        </div>
      </Modal>
    </div>
  );
}
