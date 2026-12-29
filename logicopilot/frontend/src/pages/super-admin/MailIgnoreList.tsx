import { useState } from "react";
import { Ban, FlaskConical, Save } from "lucide-react";
import { Button } from "../../components/ui/Button";
import { Textarea } from "../../components/ui/Input";
import { Alert, InfoNote } from "../../components/ui/Alert";
import { Pill } from "../../components/ui/StatusBadge";
import { SectionHeading } from "../../components/ui/SectionHeading";
import * as api from "../../api/mailIntake";

const toEntries = (s: string) => s.split(/[\n,]/).map((x) => x.trim()).filter(Boolean);

/** Mail intake > Configuration > Ignore list (21 Dec 2026): subject words, or senders, this mailbox never sends on.
 *  Checked first, on the subject and sender only: an ignored mail is not downloaded, not shown to the AI and makes
 *  no job. "Test on the last 30 days" lists every mail the list would have stopped that WAS sent on, so a real
 *  pre-alert is never ignored by mistake. */
export function MailIgnoreList({ source, onSaved }: { source: api.IntakeSource; onSaved: (msg: string) => void }) {
  const saved = (source.ignore_list ?? []).join("\n");
  const [text, setText] = useState(saved);
  const [test, setTest] = useState<api.IgnoreTest | null>(null);
  const [tested, setTested] = useState<string | null>(null);   // the text the test result belongs to
  const [busy, setBusy] = useState<"test" | "save" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const changed = text.trim() !== saved.trim();
  const testIsCurrent = tested === text;

  async function go(kind: "test" | "save") {
    setBusy(kind);
    setError(null);
    try {
      if (kind === "test") {
        setTest(await api.testIgnoreList(source.id, toEntries(text)));
        setTested(text);
      } else {
        const out = await api.updateSource(source.id, { ignore_list: toEntries(text) });
        setText((out.ignore_list ?? []).join("\n"));
        setTest(null);
        setTested(null);
        onSaved("Ignore list saved - from the next check.");
      }
    } catch (e: unknown) {
      const d = (e as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail;
      setError(typeof d === "string" ? d : Array.isArray(d) ? String(d[0]?.msg ?? "Could not save") : "Could not save");
    } finally {
      setBusy(null);
    }
  }

  return (
    <div className="rounded-xl border border-slate-200 p-5">
      <SectionHeading icon={<Ban />} title="Ignore list" />
      <p className="mb-3 text-sm text-slate-600">Mails that are never a job - arrival alerts, landing lists, status updates. Checked first, on
        the subject and sender only: such a mail is not downloaded, not shown to the AI and never sent to Cargora. One per line: a word or
        phrase from the subject (whole words, at least 4 letters), a sender with "@" (an address or @domain.com), or both: LEO COPY + @domain.com.</p>
      <Textarea label="Never send on" rows={4} value={text} onChange={(e) => setText(e.target.value)}
        placeholder={"ARRIVAL-ALERT\nTOMORROW LANDING\nmaa-shipment-update@expeditors.com"} />
      {error && <div className="mt-3"><Alert>{error}</Alert></div>}
      <div className="mt-3 flex flex-wrap gap-2">
        <Button variant="secondary" isLoading={busy === "test"} disabled={!toEntries(text).length} onClick={() => go("test")}>
          <FlaskConical className="h-4 w-4" /> Test on the last 30 days
        </Button>
        <Button isLoading={busy === "save"} disabled={!changed || (toEntries(text).length > 0 && !testIsCurrent)} onClick={() => go("save")}>
          <Save className="h-4 w-4" /> Save
        </Button>
      </div>
      {changed && toEntries(text).length > 0 && !testIsCurrent && (
        <p className="mt-2 text-xs text-slate-500">Test the list first - Save is on once the test has run for what is written.</p>)}
      {test && testIsCurrent && (
        <div className="mt-4 space-y-3 text-sm">
          <p className="text-slate-700">Of {test.looked} mail(s) in the last {test.days} days, the list would have stopped <b>{test.would_ignore}</b>.
            {" "}{Object.entries(test.by_entry).map(([k, n]) => <span key={k} className="mr-2"><Pill tone="slate">{k}: {n}</Pill></span>)}</p>
          {test.was_sent_on.length > 0 ? (
            <div>
              <InfoNote>{test.was_sent_on.length} of them were sent on to Cargora. Check each one is NOT a real pre-alert before saving -
                a real one would be missed.</InfoNote>
              <ul className="mt-2 space-y-1">
                {test.was_sent_on.map((r, i) => (
                  <li key={i} className="rounded-lg bg-amber-50 px-3 py-2 text-amber-900">
                    <span className="font-medium">{r.subject}</span>
                    <span className="block text-xs">{new Date(r.at).toLocaleString()} · {r.sender} · {r.rule || "—"} · {r.why}</span>
                  </li>))}
              </ul>
            </div>
          ) : test.would_ignore > 0 ? <p className="text-emerald-700">None of them was sent on to Cargora - safe to save.</p> : null}
        </div>)}
    </div>
  );
}
