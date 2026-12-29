import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { FlaskConical, MailX } from "lucide-react";
import { Alert, InfoNote } from "../../components/ui/Alert";
import { Button } from "../../components/ui/Button";
import { Input } from "../../components/ui/Input";
import { Modal } from "../../components/ui/Modal";
import * as api from "../../api/support";

function errorText(e: unknown): string {
  const d = (e as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail;
  return typeof d === "string" ? d : "Could not do that - try again.";
}

/** Production Support, on a job whose mail was never a pre-alert: puts the job away and, when the mail came through
 *  Mail intake, makes that customer mailbox ignore similar mails (some subject words + the sender's domain). The
 *  words are tested on the last 30 days first; words that would have stopped a real job cannot be saved. */
export function WrongMailButton({ jobId }: { jobId: string }) {
  const navigate = useNavigate();
  const [open, setOpen] = useState(false);
  const [info, setInfo] = useState<api.WrongMailInfo | null>(null);
  const [words, setWords] = useState("");
  const [typing, setTyping] = useState(false);   // no safe words were found: the box opens only on request
  const [test, setTest] = useState<api.WrongMailTest | null>(null);
  const [busy, setBusy] = useState<"load" | "test" | "rule" | "job" | null>(null);
  const [error, setError] = useState<string | null>(null);

  const entry = `${words.trim().toUpperCase()} + ${info?.domain ?? ""}`;
  const tested = test !== null && test.entry === entry;
  const safe = tested && test.real_jobs.length === 0;

  async function run(kind: "load" | "test" | "rule" | "job", work: () => Promise<void>) {
    setBusy(kind);
    setError(null);
    try {
      await work();
    } catch (e: unknown) {
      setError(errorText(e));
    } finally {
      setBusy(null);
    }
  }

  function start() {
    setOpen(true);
    setInfo(null);
    setTest(null);
    setTyping(false);
    void run("load", async () => {
      const got = await api.getWrongMail(jobId);
      setInfo(got);
      setTest(got.suggestion);
      setWords(got.suggestion ? got.suggestion.entry.split(" + ")[0] : "");
    });
  }

  const mark = (kind: "rule" | "job") => run(kind, async () => {
    await api.markWrongMail(jobId, kind === "rule" ? entry : null);
    setOpen(false);
    navigate("/support/issues");
  });

  return (
    <>
      <Button size="sm" variant="secondary" onClick={start}><MailX className="h-4 w-4" /> Wrong mail</Button>
      <Modal open={open} onClose={() => setOpen(false)} title="Wrong mail - not a pre-alert" maxWidth="max-w-xl">
        <div className="space-y-4 text-sm text-slate-700">
          {error && <Alert>{error}</Alert>}
          {busy === "load" && <p className="text-slate-500">Reading the mail&apos;s details...</p>}
          {info && (
            <>
              <dl className="space-y-1">
                <div><dt className="inline font-medium">Subject: </dt><dd className="inline">{info.subject}</dd></div>
                <div><dt className="inline font-medium">From: </dt><dd className="inline">{info.sender}</dd></div>
                {info.mailbox && <div><dt className="inline font-medium">Came through: </dt>
                  <dd className="inline">{info.mailbox}{info.rule ? ` (rule "${info.rule}")` : ""}</dd></div>}
              </dl>
              {info.mailbox ? (
                <>
                  {!info.suggestion && (
                    <InfoNote><b>Check this first: it may be a real shipment.</b> Mails with the same words became real jobs, so
                      similar mails cannot be stopped. If a document is missing, ask the sender for it. If the mail really is
                      wrong, use &quot;Archive only this job&quot; - there is nothing to type.</InfoNote>)}
                  {!info.suggestion && !typing ? (
                    <Button size="sm" variant="ghost" onClick={() => setTyping(true)}>Try my own words</Button>
                  ) : (
                    <Input label={`Do not read mails from ${info.domain} with these words in the subject`} value={words}
                      onChange={(e) => setWords(e.target.value)} />)}
                  {tested && (test.real_jobs.length > 0 ? (
                    <Alert>These words would have stopped {test.real_jobs.length} real job(s) in the last {test.days} days, such
                      as {test.real_jobs.slice(0, 3).map((r) => r.reference).join(", ")}. Use more exact words.</Alert>
                  ) : (
                    <div className="rounded-lg bg-emerald-50 px-3.5 py-2.5 text-emerald-800">
                      <p>Safe: in the last {test.days} days these words match {test.would_stop} mail(s), none of them a real job.</p>
                      <p className="mt-1">Check that the words say what kind of mail it is, not only the customer&apos;s name.</p>
                      <ul className="mt-1 list-disc pl-5 text-xs">
                        {test.examples.map((r, i) => <li key={i}>{r.reference ? `${r.reference} - ` : ""}{r.subject}</li>)}
                      </ul>
                    </div>))}
                </>
              ) : (
                <InfoNote>This mail was forwarded to Cargora by a person, not by Mail intake, so there is no mailbox rule to add.
                  Only this job is archived.</InfoNote>)}
              <p className="text-xs text-slate-500">The job is archived and its pages are not billed.</p>
              <div className="flex flex-wrap justify-end gap-2">
                <Button size="sm" variant="secondary" isLoading={busy === "job"} disabled={busy !== null} onClick={() => mark("job")}>
                  Archive only this job
                </Button>
                {info.mailbox && (info.suggestion || typing) && (safe ? (
                  <Button size="sm" isLoading={busy === "rule"} disabled={busy !== null} onClick={() => mark("rule")}>
                    Archive and stop similar mails
                  </Button>
                ) : (
                  <Button size="sm" isLoading={busy === "test"} disabled={busy !== null || !words.trim()}
                    onClick={() => run("test", async () => setTest(await api.testWrongMail(jobId, entry)))}>
                    <FlaskConical className="h-4 w-4" /> Test these words
                  </Button>))}
              </div>
            </>
          )}
        </div>
      </Modal>
    </>
  );
}
