import { useState, type FormEvent } from "react";
import { isAxiosError } from "axios";
import { MailX, X } from "lucide-react";
import { Button } from "../../components/ui/Button";
import { Input } from "../../components/ui/Input";
import { SectionHeading } from "../../components/ui/SectionHeading";
import * as emailPullerApi from "../../api/emailPullerMailboxes";

/** Email Puller > a mailbox's drawer: senders whose mails to this mailbox never make a job
 *  (backend app/core/exception_senders.py). */
export function ExceptionMails({
  mailbox,
  onSaved,
}: {
  mailbox: emailPullerApi.ConnectedMailbox;
  onSaved: (updated: emailPullerApi.ConnectedMailbox) => void;
}) {
  const [draft, setDraft] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function save(senders: string[]) {
    setSaving(true);
    setError(null);
    try {
      onSaved(await emailPullerApi.updateMailbox(mailbox.id, { exception_senders: senders }));
      return true;
    } catch (err) {
      const detail = isAxiosError(err) ? err.response?.data?.detail : null;
      setError(typeof detail === "string" ? detail : "Could not save the exception mails.");
      return false;
    } finally {
      setSaving(false);
    }
  }

  async function add(e: FormEvent) {
    e.preventDefault();
    const typed = draft.split(/[\s,;]+/).filter(Boolean);
    if (typed.length === 0) return;
    if (await save([...mailbox.exception_senders, ...typed])) setDraft("");
  }

  return (
    <div className="flex flex-col gap-4 whitespace-normal">
      <SectionHeading icon={<MailX />} title="Exception mails (no job is made)" className="mb-0" />
      <p className="max-w-3xl text-xs text-slate-500">
        A mail to this mailbox sent from one of these addresses makes no job. Only the From address counts.
        Enter @company.com to cover everyone at a company.
      </p>

      <form onSubmit={add} className="flex max-w-3xl items-end gap-2">
        <div className="flex-1">
          <Input
            label="From address"
            id={`exception-${mailbox.id}`}
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            placeholder="name@company.com"
          />
        </div>
        <Button type="submit" isLoading={saving} disabled={!draft.trim()}>
          Add
        </Button>
      </form>

      {error && <p className="text-xs text-rose-700">{error}</p>}

      {mailbox.exception_senders.length === 0 ? (
        <p className="text-xs text-slate-500">No exception mails yet.</p>
      ) : (
        <ul className="flex max-w-3xl flex-col gap-1.5">
          {mailbox.exception_senders.map((s) => (
            <li key={s} className="flex items-center justify-between gap-3 rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm text-slate-800">
              <span className="break-all">{s}</span>
              <Button
                size="sm"
                variant="ghost"
                disabled={saving}
                aria-label={`Remove ${s}`}
                onClick={() => void save(mailbox.exception_senders.filter((x) => x !== s))}
              >
                <X size={16} strokeWidth={1.75} />
              </Button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
