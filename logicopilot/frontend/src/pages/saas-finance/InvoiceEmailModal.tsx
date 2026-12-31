/** Email an invoice (SaaS Finance): To / CC filled from the customer's billing details and the
 *  organisation CC on Invoice Settings, a subject and a summary message - all editable. Send makes
 *  the PDF of the tax invoice page and attaches it. Backend: app/api/v1/invoice_email.py. */
import { useEffect, useState } from "react";
import axios from "axios";
import { Modal } from "../../components/ui/Modal";
import { Alert } from "../../components/ui/Alert";
import { DocumentIcon } from "../../components/ui/icons";
import * as financeApi from "../../api/saasFinance";
import type { InvoiceEmailDraft, InvoiceKind } from "../../api/saasFinance";

const field = "w-full rounded-md border border-slate-300 px-2 py-1.5 text-sm dark:border-slate-700 dark:bg-slate-800 dark:text-slate-100";
/** Comma / semicolon separated; a pasted "Name" <email> stays whole (the server reads it). */
const split = (s: string) => s.split(/[,;]+/).map((x) => x.trim()).filter(Boolean);

export function emailedNote(iso: string | null | undefined, what = "Emailed"): string | null {
  if (!iso) return null;
  const d = new Date(iso);
  return `${what} ${d.toLocaleDateString("en-IN", { day: "2-digit", month: "short" })}, ${d.toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit" })}`;
}

/** Under an invoice's status: when it and its receipt were emailed, or why one could not be. */
export function MailNotes({ row }: { row: { emailed_at?: string | null; receipt_emailed_at?: string | null; auto_email_error?: string | null } }) {
  const said = [emailedNote(row.emailed_at), emailedNote(row.receipt_emailed_at, "Receipt emailed")].filter(Boolean);
  return (
    <>
      {said.map((x) => <span key={x} className="mt-1 block whitespace-nowrap text-xs text-slate-500">{x}</span>)}
      {row.auto_email_error && <span className="mt-1 block w-52 whitespace-normal text-xs text-rose-600">{row.auto_email_error}</span>}
    </>
  );
}

export const confirmPaid = (number: string | null) =>
  window.confirm(`Mark ${number ?? "this invoice"} as paid? If receipts are switched on in Invoice Settings, the customer gets one by email 2 minutes later.`);

export function InvoiceEmailModal({ target, onClose, onSent }: {
  target: { kind: InvoiceKind; invoiceId: string; tenantId: string } | null;
  onClose: () => void;
  onSent: () => void;
}) {
  const [d, setD] = useState<InvoiceEmailDraft | null>(null);
  const [to, setTo] = useState("");
  const [cc, setCc] = useState("");
  const [subject, setSubject] = useState("");
  const [body, setBody] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [sending, setSending] = useState(false);

  useEffect(() => {
    setD(null);
    setError(null);
    if (!target) return;
    financeApi.getInvoiceEmailDraft(target.kind, target.invoiceId).then((x) => {
      setD(x);
      setTo(x.to.join(", "));
      setCc(x.cc.join(", "));
      setSubject(x.subject);
      setBody(x.body);
    }).catch(() => setError("Could not prepare the email."));
  }, [target]);

  async function send() {
    if (!target) return;
    setSending(true);
    setError(null);
    try {
      await financeApi.sendInvoiceEmail({ kind: target.kind, invoice_id: target.invoiceId, to: split(to), cc: split(cc), subject, body });
      onSent();
      onClose();
    } catch (err) {
      setError(axios.isAxiosError(err) && typeof err.response?.data?.detail === "string" ? err.response.data.detail : "Could not send the email.");
    } finally {
      setSending(false);
    }
  }

  const label = (text: string, node: React.ReactNode, hint?: string) => (
    <label className="block text-sm text-slate-700 dark:text-slate-200">
      <span className="font-medium">{text}</span>
      {hint && <span className="ml-1 text-xs text-slate-500">{hint}</span>}
      <div className="mt-1">{node}</div>
    </label>
  );

  return (
    <Modal open={!!target} onClose={() => !sending && onClose()} title={d ? `Email invoice ${d.invoice_number}` : "Email invoice"} maxWidth="max-w-2xl">
      {!d && !error && <p className="py-6 text-center text-sm text-slate-400">Preparing…</p>}
      {error && <div className="mb-3"><Alert>{error}</Alert></div>}
      {d && (
        <div className="space-y-3">
          {!d.mail_configured && (
            <p className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-800 dark:border-amber-500/30 dark:bg-amber-500/10 dark:text-amber-200">
              Email is not set up on the server yet, so this cannot be sent. The developers add the billing mailbox (BILLING_SMTP_*) to the server settings.
            </p>
          )}
          <p className="text-xs text-slate-500">From <b className="text-slate-700 dark:text-slate-200">{d.from}</b> - change it on Invoice Settings.</p>
          {label("To", <input className={field} value={to} onChange={(e) => setTo(e.target.value)} placeholder="accounts@customer.com" />, "comma-separated; \"Name\" <email> is fine")}
          {label("CC", <input className={field} value={cc} onChange={(e) => setCc(e.target.value)} />, "the customer's CC and your organisation CC")}
          {!d.to.length && (
            <p className="text-xs text-amber-700 dark:text-amber-300">This customer has no billing email yet - add it on Customers → the customer → Billing details, or type it here.</p>
          )}
          {label("Subject", <input className={field} value={subject} onChange={(e) => setSubject(e.target.value)} />)}
          {label("Message", <textarea className={`${field} font-mono text-xs`} rows={14} value={body} onChange={(e) => setBody(e.target.value)} />)}
          <p className="flex items-center gap-1.5 text-xs text-slate-500">
            <DocumentIcon className="h-3.5 w-3.5" />Attached: <b>{d.filename}</b> (the tax invoice, as in Preview)
          </p>
          {d.emailed_at && <p className="text-xs text-slate-500">{emailedNote(d.emailed_at)} to {d.emailed_to}</p>}
          <div className="flex justify-end gap-2 pt-1">
            <button type="button" disabled={sending} onClick={onClose}
              className="rounded-lg border border-slate-200 px-4 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50 dark:border-slate-700 dark:text-slate-200">Cancel</button>
            <button type="button" disabled={sending || !d.mail_configured || !split(to).length} onClick={send}
              className="rounded-lg bg-brand-600 px-4 py-2 text-sm font-semibold text-white hover:bg-brand-500 disabled:opacity-50">
              {sending ? "Making the PDF and sending…" : d.emailed_at ? "Send again" : "Send"}
            </button>
          </div>
        </div>
      )}
    </Modal>
  );
}
