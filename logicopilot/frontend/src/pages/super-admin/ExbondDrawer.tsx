import { useEffect, useState, type FormEvent } from "react";
import { Ban, X } from "lucide-react";
import { Button } from "../../components/ui/Button";
import { Input } from "../../components/ui/Input";
import { SectionHeading } from "../../components/ui/SectionHeading";
import * as emailPullerApi from "../../api/emailPullerMailboxes";
import { TableRunSetup } from "./TableRunSetup";

/** Email Puller > a mailbox's drawer: the subjects of mails that are NOT pre-alerts (Ex-Bond
 *  checklist approvals). A mail whose subject matches one, or almost matches, is set aside -
 *  no job is made (backend app/core/exbond.py). Below: the last mails set aside, so nothing
 *  real is caught by mistake. */
export function ExbondDrawer({
  mailbox,
  onSaved,
}: {
  mailbox: emailPullerApi.ConnectedMailbox;
  onSaved: (updated: emailPullerApi.ConnectedMailbox) => void;
}) {
  const [draft, setDraft] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [mails, setMails] = useState<emailPullerApi.ExbondMail[] | null>(null);

  useEffect(() => {
    emailPullerApi.listExbondMails(mailbox.id).then(setMails).catch(() => setMails([]));
  }, [mailbox.id]);

  async function save(subjects: string[]) {
    setSaving(true);
    setError(null);
    try {
      const updated = await emailPullerApi.updateMailbox(mailbox.id, { exbond_subjects: subjects });
      onSaved(updated);
      return updated;
    } catch {
      setError("Could not save the Ex-Bond subjects.");
      return null;
    } finally {
      setSaving(false);
    }
  }

  async function add(e: FormEvent) {
    e.preventDefault();
    const text = draft.trim();
    if (!text) return;
    const before = mailbox.exbond_subjects.length;
    const updated = await save([...mailbox.exbond_subjects, text]);
    if (updated) {
      setDraft("");
      if (updated.exbond_subjects.length === before) {
        setError("Not added: it is already in the list, or has no words to compare (only numbers or months).");
      }
    }
  }

  return (
    <div className="flex flex-col gap-4 whitespace-normal">
      <SectionHeading icon={<Ban />} title="Ex-Bond mails (not pre-alerts)" className="mb-0" />
      <p className="max-w-3xl text-xs text-slate-500">
        A mail to this mailbox whose subject matches one of these, or almost matches, is set aside: no job
        is made. Capitals, spaces and punctuation do not matter, and the parts that change every time
        (numbers, months, WK) are ignored - so the whole subject of one real mail can be pasted as it is.
      </p>

      <form onSubmit={add} className="flex max-w-3xl items-end gap-2">
        <div className="flex-1">
          <Input
            label="Ex-Bond subject"
            id={`exbond-${mailbox.id}`}
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            placeholder="EX BOND CHECKLIST APPROVAL"
          />
        </div>
        <Button type="submit" isLoading={saving} disabled={!draft.trim()}>
          Add
        </Button>
      </form>

      {error && <p className="text-xs text-rose-700">{error}</p>}

      {mailbox.exbond_subjects.length === 0 ? (
        <p className="text-xs text-slate-500">No Ex-Bond subjects yet - every mail is read as a pre-alert.</p>
      ) : (
        <ul className="flex max-w-3xl flex-col gap-1.5">
          {mailbox.exbond_subjects.map((s) => (
            <li key={s} className="flex items-center justify-between gap-3 rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm text-slate-800">
              <span className="break-all">{s}</span>
              <Button
                size="sm"
                variant="ghost"
                disabled={saving}
                aria-label={`Remove ${s}`}
                onClick={() => save(mailbox.exbond_subjects.filter((x) => x !== s))}
              >
                <X size={16} strokeWidth={1.75} />
              </Button>
            </li>
          ))}
        </ul>
      )}

      <TableRunSetup mailbox={mailbox} onSaved={onSaved} />

      <div className="max-w-3xl">
        <p className="mb-1.5 text-xs font-medium text-slate-700">Last mails set aside as Ex-Bond</p>
        {mails === null && <p className="text-xs text-slate-500">Loading…</p>}
        {mails !== null && mails.length === 0 && <p className="text-xs text-slate-500">None yet.</p>}
        {mails !== null && mails.length > 0 && (
          <ul className="flex flex-col gap-1">
            {mails.map((m, i) => (
              <li key={`${m.seen_at}-${i}`} className="text-xs text-slate-600">
                <span className="text-slate-400">{m.seen_at ? new Date(m.seen_at).toLocaleString() : ""}</span>
                {" · "}
                {m.sender}
                {" · "}
                <span className="text-slate-800">{m.subject}</span>
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  );
}
