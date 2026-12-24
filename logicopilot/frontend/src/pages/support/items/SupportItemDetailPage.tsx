/** Production Support - one Requirement or Defect: details (editable), the three status buttons
 *  (moving back asks for a reason), comments, files and the history of who did what. */
import { useCallback, useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { Archive, ArchiveRestore, ClipboardList, History, MessageSquare, Paperclip, Pencil, Send } from "lucide-react";
import { AppShell } from "../../../components/AppShell";
import { Alert } from "../../../components/ui/Alert";
import { Button } from "../../../components/ui/Button";
import { Card } from "../../../components/ui/Card";
import { Input, Select, Textarea } from "../../../components/ui/Input";
import { Modal } from "../../../components/ui/Modal";
import { SectionHeading } from "../../../components/ui/SectionHeading";
import { Pill } from "../../../components/ui/StatusBadge";
import * as api from "../../../api/supportItems";
import type { ItemFile, ItemKind, ItemOptions, ItemPriority, ItemStatus, SupportItemDetail } from "../../../api/supportItems";
import { AgePill, ArchivedPill, FromCustomerPill, KindPill, PriorityPill, StatusPill, cameFrom, errorText, isPhoto, when } from "./itemsUi";

const ORDER: ItemStatus[] = ["open", "in_progress", "fixed"];

export function SupportItemDetailPage() {
  const { itemId = "" } = useParams();
  const navigate = useNavigate();
  const [item, setItem] = useState<SupportItemDetail | null>(null);
  const [opts, setOpts] = useState<ItemOptions | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [comment, setComment] = useState("");
  const [back, setBack] = useState<ItemStatus | null>(null);
  const [reason, setReason] = useState("");
  const [editing, setEditing] = useState(false);
  const [photo, setPhoto] = useState<ItemFile | null>(null);
  const [edit, setEdit] = useState({ kind: "defect" as ItemKind, title: "", details: "", priority: "medium" as ItemPriority, module: "", tenant_id: "", job_ref: "" });

  const load = useCallback(async () => {
    try { setItem(await api.getItem(itemId)); } catch (err) { setError(errorText(err, "Could not load this item.")); }
  }, [itemId]);
  useEffect(() => { load(); api.itemOptions().then(setOpts).catch(() => undefined); }, [load]);

  async function run(fn: () => Promise<SupportItemDetail>) {
    setBusy(true); setError(null);
    try { setItem(await fn()); return true; } catch (err) { setError(errorText(err, "Could not save.")); return false; } finally { setBusy(false); }
  }

  function move(to: ItemStatus) {
    if (!item) return;
    if (ORDER.indexOf(to) < ORDER.indexOf(item.status)) { setReason(""); setBack(to); return; }
    run(() => api.setItemStatus(item.id, to));
  }

  function startEdit() {
    if (!item) return;
    setEdit({ kind: item.kind, title: item.title, details: item.details, priority: item.priority, module: item.module,
      tenant_id: item.tenant_id || "", job_ref: item.job_ref });
    setEditing(true);
  }

  if (!item) {
    return (
      <AppShell title="Tickets" icon={<ClipboardList className="h-6 w-6" />}>
        <div className="mx-auto max-w-[1100px]">{error ? <Alert>{error}</Alert> : <p className="text-sm text-slate-500">Loading…</p>}</div>
      </AppShell>
    );
  }

  const comments = item.notes.filter((n) => n.kind === "comment");
  const photos = item.files.filter((f) => isPhoto(f.content_type));
  const others = item.files.filter((f) => !isPhoto(f.content_type));
  const history = item.notes.filter((n) => n.kind !== "comment");

  return (
    <AppShell title={`${item.key} · ${item.title}`} subtitle={`Raised by ${item.raised_by} on ${when(item.created_at)}`}
      icon={<ClipboardList className="h-6 w-6" />}
      actions={<Button variant="secondary" onClick={() => navigate(item.archived ? "/support/items/archived" : "/support/items")}>Back to list</Button>}>
      <div className="mx-auto grid max-w-[1400px] gap-5 lg:grid-cols-[minmax(0,1fr)_minmax(0,24rem)]">
        <div className="space-y-5">
          {error && <Alert>{error}</Alert>}
          <Card className="space-y-4 p-5">
            <div className="flex flex-wrap items-center gap-2">
              <KindPill kind={item.kind} />
              <PriorityPill priority={item.priority} />
              <StatusPill status={item.status} />
              <AgePill item={item} />
              {item.from_customer && <FromCustomerPill />}
              {item.archived && <ArchivedPill />}
              {item.module && <span className="text-sm text-slate-500">{item.module}</span>}
              <span className="ml-auto" />
              {!editing && <Button variant="ghost" size="sm" onClick={startEdit}><Pencil className="h-4 w-4" /> Edit</Button>}
            </div>
            {editing ? (
              <div className="space-y-3">
                <div className="grid grid-cols-2 gap-3">
                  <Select label="Type" value={edit.kind} onChange={(e) => setEdit({ ...edit, kind: e.target.value as ItemKind })}>
                    <option value="defect">Defect</option>
                    <option value="requirement">Requirement</option>
                  </Select>
                  <Select label="Priority" value={edit.priority} onChange={(e) => setEdit({ ...edit, priority: e.target.value as ItemPriority })}>
                    {(opts?.priorities ?? []).map((p) => <option key={p} value={p}>{api.PRIORITY_LABEL[p]}</option>)}
                  </Select>
                </div>
                <Input label="Title" value={edit.title} onChange={(e) => setEdit({ ...edit, title: e.target.value })} />
                <Textarea label="Details" rows={8} value={edit.details} onChange={(e) => setEdit({ ...edit, details: e.target.value })} />
                <div className="grid grid-cols-3 gap-3">
                  <Select label="Customer" value={edit.tenant_id} onChange={(e) => setEdit({ ...edit, tenant_id: e.target.value })}>
                    <option value="">—</option>
                    {(opts?.customers ?? []).map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
                  </Select>
                  <Input label="Job number" value={edit.job_ref} onChange={(e) => setEdit({ ...edit, job_ref: e.target.value })} />
                  <Select label="Area" value={edit.module} onChange={(e) => setEdit({ ...edit, module: e.target.value })}>
                    <option value="">—</option>
                    {(opts?.modules ?? []).map((m) => <option key={m} value={m}>{m}</option>)}
                  </Select>
                </div>
                <div className="flex justify-end gap-2">
                  <Button variant="secondary" onClick={() => setEditing(false)}>Cancel</Button>
                  <Button isLoading={busy} onClick={async () => {
                    if (await run(() => api.updateItem(item.id, { ...edit, tenant_id: edit.tenant_id || null }))) setEditing(false);
                  }}>Save</Button>
                </div>
              </div>
            ) : (
              <>
                <p className="whitespace-pre-wrap text-sm text-ink">{item.details || <span className="text-slate-400">No details.</span>}</p>
                {photos.length > 0 && (
                  <div className="flex flex-wrap gap-3">
                    {photos.map((f) => (
                      <button key={f.id} type="button" onClick={() => setPhoto(f)} title="See it larger"
                        className="overflow-hidden rounded-xl border border-slate-200 bg-slate-50 hover:border-brand-400">
                        <img src={api.fileUrl(f.id)} alt={f.file_name} loading="lazy" className="max-h-96 max-w-full object-contain" />
                      </button>
                    ))}
                  </div>
                )}
                <dl className="grid grid-cols-2 gap-3 border-t border-slate-100 pt-4 text-sm sm:grid-cols-4">
                  <div><dt className="text-xs text-slate-500">Customer</dt><dd>{item.customer || "—"}</dd></div>
                  <div><dt className="text-xs text-slate-500">Job</dt><dd>{item.job_ref || "—"}</dd></div>
                  <div><dt className="text-xs text-slate-500">Came from</dt><dd>{cameFrom(item.source)}</dd></div>
                  <div><dt className="text-xs text-slate-500">Fixed on</dt><dd>{when(item.fixed_at)}</dd></div>
                </dl>
                {item.job && item.job.erp_reason && (
                  <p className="rounded-lg bg-rose-50 px-3 py-2 text-sm text-rose-700">ERP error on {item.job.reference}: {item.job.erp_reason}</p>
                )}
                {item.original_text && (
                  <details className="text-sm text-slate-600">
                    <summary className="cursor-pointer text-xs font-medium text-slate-500">What was said when it was raised</summary>
                    <p className="mt-2 whitespace-pre-wrap rounded-lg bg-slate-50 p-3">{item.original_text}</p>
                  </details>
                )}
              </>
            )}
          </Card>

          <Card className="p-5">
            <SectionHeading icon={<MessageSquare className="h-5 w-5" />} title={`Comments (${comments.length})`} />
            <div className="space-y-3">
              {item.from_customer && (
                <p className="text-xs text-slate-500">
                  Raised by the customer in the Cargora AI app. They see only the replies marked "Sent to customer" and the status - internal notes stay with our team.
                </p>
              )}
              {comments.map((n) => (
                <div key={n.id} className={`rounded-lg p-3 text-sm ${n.to_customer ? "bg-brand-50" : "bg-slate-50"}`}>
                  <p className="flex flex-wrap items-center gap-2 text-xs text-slate-500">
                    <span><span className="font-semibold text-ink">{n.user_name}</span> · {when(n.created_at)}</span>
                    {n.by_customer ? <Pill tone="accent">Customer</Pill> : n.to_customer ? <Pill tone="brand">Sent to customer</Pill> : item.from_customer ? <Pill tone="slate">Internal note</Pill> : null}
                  </p>
                  <p className="mt-1 whitespace-pre-wrap text-ink">{n.text}</p>
                </div>
              ))}
              <Textarea label={item.from_customer ? "Write a reply or an internal note" : "Add a comment"} rows={3} value={comment} onChange={(e) => setComment(e.target.value)} />
              <div className="flex justify-end gap-2">
                {item.from_customer ? (
                  <>
                    <Button size="sm" variant="secondary" isLoading={busy} disabled={!comment.trim()} onClick={async () => {
                      if (await run(() => api.addItemComment(item.id, comment, false))) setComment("");
                    }}>Internal note</Button>
                    <Button size="sm" isLoading={busy} disabled={!comment.trim()} onClick={async () => {
                      if (await run(() => api.addItemComment(item.id, comment, true))) setComment("");
                    }}><Send className="h-4 w-4" /> Reply to customer</Button>
                  </>
                ) : (
                  <Button size="sm" isLoading={busy} disabled={!comment.trim()} onClick={async () => {
                    if (await run(() => api.addItemComment(item.id, comment))) setComment("");
                  }}>Add comment</Button>
                )}
              </div>
            </div>
          </Card>
        </div>

        <div className="space-y-5">
          <Card className="space-y-3 p-5">
            <SectionHeading title="Status" />
            <div className="grid grid-cols-3 gap-2">
              {ORDER.map((s) => (
                <Button key={s} size="sm" variant={item.status === s ? "primary" : "secondary"} disabled={busy || item.status === s}
                  onClick={() => move(s)}>{api.STATUS_LABEL[s]}</Button>
              ))}
            </div>
            {item.status === "fixed" && (item.archived ? (
              <Button size="sm" variant="secondary" className="w-full" disabled={busy} onClick={() => run(() => api.archiveItem(item.id, false))}>
                <ArchiveRestore className="h-4 w-4" /> Bring back to Fixed
              </Button>
            ) : (
              <Button size="sm" variant="ghost" className="w-full" disabled={busy} onClick={() => run(() => api.archiveItem(item.id, true))}>
                <Archive className="h-4 w-4" /> Archive now
              </Button>
            ))}
            <Select label="Assigned to" value={item.assigned_to_id || ""} disabled={busy}
              onChange={(e) => run(() => api.updateItem(item.id, { assigned_to_id: e.target.value || null, clear: e.target.value ? [] : ["assigned_to_id"] }))}>
              {!(item.assigned_to_id && opts?.default_owner_id) && <option value="">Nobody yet</option>}
              {(opts?.people ?? []).map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
            </Select>
          </Card>

          <Card className="space-y-3 p-5">
            <SectionHeading icon={<Paperclip className="h-5 w-5" />} title={`Files (${others.length})`} />
            {others.map((f) => (
              <a key={f.id} href={api.fileUrl(f.id)} target="_blank" rel="noreferrer" className="block truncate text-sm font-medium text-brand-700 hover:underline">
                {f.file_name} <span className="text-xs font-normal text-slate-500">· {f.user_name}</span>
              </a>
            ))}
            <label className="inline-flex cursor-pointer items-center gap-2 text-sm font-medium text-brand-700 hover:underline">
              <Paperclip className="h-4 w-4" /> Attach a photo or file
              <input type="file" className="hidden" onChange={(e) => {
                const f = e.target.files?.[0];
                if (f) run(() => api.addItemFile(item.id, f));
                e.target.value = "";
              }} />
            </label>
          </Card>

          <Card className="p-5">
            <SectionHeading icon={<History className="h-5 w-5" />} title="History" />
            <ol className="space-y-2 text-sm">
              {history.map((n) => (
                <li key={n.id} className="border-l-2 border-slate-200 pl-3">
                  <p className="text-ink">
                    {n.kind === "status" && n.from_status && n.to_status
                      ? <>{api.STATUS_LABEL[n.from_status]} → {api.STATUS_LABEL[n.to_status]}</>
                      : n.text}
                  </p>
                  {n.kind === "status" && n.text && <p className="text-slate-600">“{n.text}”</p>}
                  <p className="text-xs text-slate-500">{n.user_name} · {when(n.created_at)}</p>
                </li>
              ))}
            </ol>
          </Card>
        </div>
      </div>

      <Modal open={photo !== null} onClose={() => setPhoto(null)} title={photo?.file_name ?? ""} maxWidth="max-w-6xl">
        {photo && <img src={api.fileUrl(photo.id)} alt={photo.file_name} className="mx-auto max-w-full" />}
      </Modal>
      <Modal open={back !== null} onClose={() => setBack(null)} title={`Move back to ${back ? api.STATUS_LABEL[back] : ""}`}>
        <div className="space-y-4">
          <Textarea label="Why is it moving back?" rows={3} value={reason} onChange={(e) => setReason(e.target.value)}
            hint="For example: still happening on JOB-1A2B3C after the fix." />
          <div className="flex justify-end gap-2">
            <Button variant="secondary" onClick={() => setBack(null)}>Cancel</Button>
            <Button disabled={!reason.trim()} isLoading={busy} onClick={async () => {
              if (back && await run(() => api.setItemStatus(item.id, back, reason))) setBack(null);
            }}>Move back</Button>
          </div>
        </div>
      </Modal>
    </AppShell>
  );
}
