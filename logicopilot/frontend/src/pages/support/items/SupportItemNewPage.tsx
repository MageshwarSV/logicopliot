/** Production Support - raise a Requirement or Defect by chat. Type or speak (Tamil / English /
 *  mixed); the AI asks at most three short questions and fills the draft card on the right.
 *  Nothing is saved until Save. The draft card is also the plain form: fill it by hand if the AI
 *  is not wanted or not working. ?job=JOB-xxxx&text=... pre-fill it from a failed job. */
import { useEffect, useRef, useState, type FormEvent } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { Bot, ClipboardList, Mic, Paperclip, Send, Square } from "lucide-react";
import { AppShell } from "../../../components/AppShell";
import { Alert } from "../../../components/ui/Alert";
import { Button } from "../../../components/ui/Button";
import { Card } from "../../../components/ui/Card";
import { Input, Select, Textarea } from "../../../components/ui/Input";
import { SectionHeading } from "../../../components/ui/SectionHeading";
import * as api from "../../../api/supportItems";
import type { ChatTurn, ItemKind, ItemOptions, ItemPriority } from "../../../api/supportItems";
import { StatusPill, errorText } from "./itemsUi";

type Msg = { role: "user" | "assistant"; content: string };

interface Draft {
  kind: ItemKind; title: string; details: string; priority: ItemPriority; module: string;
  tenant_id: string; job_ref: string; assigned_to_id: string;
}
const EMPTY: Draft = { kind: "defect", title: "", details: "", priority: "medium", module: "", tenant_id: "", job_ref: "", assigned_to_id: "" };

/** Record from the microphone; on stop, the recording is turned into text on the server. */
function useVoice(onText: (text: string) => void, onError: (msg: string) => void) {
  const [recording, setRecording] = useState(false);
  const [hearing, setHearing] = useState(false);
  const [seconds, setSeconds] = useState(0);
  const rec = useRef<MediaRecorder | null>(null);
  const timer = useRef<number | null>(null);
  useEffect(() => () => { if (timer.current) window.clearInterval(timer.current); }, []);
  const start = async () => {
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const type = ["audio/webm", "audio/mp4", "audio/ogg"].find((t) => MediaRecorder.isTypeSupported?.(t)) || "";
      const r = new MediaRecorder(stream, type ? { mimeType: type } : undefined);
      const chunks: Blob[] = [];
      r.ondataavailable = (e) => { if (e.data.size) chunks.push(e.data); };
      r.onstop = async () => {
        stream.getTracks().forEach((t) => t.stop());
        const blob = new Blob(chunks, { type: r.mimeType || "audio/webm" });
        const ext = (r.mimeType || "").includes("mp4") ? "m4a" : (r.mimeType || "").includes("ogg") ? "ogg" : "webm";
        setHearing(true);
        try { onText((await api.voiceToText(blob, `note.${ext}`)).text); }
        catch (e) { onError(errorText(e, "Could not turn the recording into text. Type it instead.")); }
        finally { setHearing(false); }
      };
      r.start();
      rec.current = r;
      setRecording(true); setSeconds(0);
      timer.current = window.setInterval(() => setSeconds((s) => s + 1), 1000);
    } catch { onError("The microphone could not be opened. Allow microphone access for this site, or type instead."); }
  };
  const stop = () => { rec.current?.stop(); setRecording(false); if (timer.current) window.clearInterval(timer.current); };
  return { recording, hearing, seconds, start, stop, supported: typeof MediaRecorder !== "undefined" };
}

export function SupportItemNewPage() {
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const [opts, setOpts] = useState<ItemOptions | null>(null);
  const [msgs, setMsgs] = useState<Msg[]>([]);
  const [text, setText] = useState("");
  const [thinking, setThinking] = useState(false);
  const [draft, setDraft] = useState<Draft>(EMPTY);
  const [turn, setTurn] = useState<ChatTurn | null>(null);
  const [files, setFiles] = useState<File[]>([]);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const bottom = useRef<HTMLDivElement | null>(null);

  useEffect(() => { api.itemOptions().then(setOpts).catch(() => undefined); }, []);
  useEffect(() => {
    const job = params.get("job") || "";
    const said = params.get("text") || "";
    if (job || said) {
      setDraft((d) => ({ ...d, job_ref: job }));
      setText([job && `Job ${job}:`, said].filter(Boolean).join(" "));
    }
  }, [params]);
  useEffect(() => { bottom.current?.scrollIntoView({ behavior: "smooth", block: "end" }); }, [msgs, thinking]);

  const voice = useVoice((t) => setText((cur) => (cur ? `${cur} ${t}` : t)), setError);

  async function send(e?: FormEvent) {
    e?.preventDefault();
    const said = text.trim();
    if (!said || thinking) return;
    const next: Msg[] = [...msgs, { role: "user", content: said }];
    setMsgs(next); setText(""); setThinking(true); setError(null);
    try {
      const out = await api.chatItem(next);
      setTurn(out);
      setMsgs([...next, { role: "assistant", content: out.reply }]);
      const d = out.draft;
      setDraft({
        kind: d.kind, title: d.title, details: d.details, priority: d.priority, module: d.module,
        tenant_id: d.tenant_id || "", job_ref: d.job_ref, assigned_to_id: d.assigned_to_id || "",
      });
    } catch (err) {
      setError(errorText(err, "The AI could not answer. Fill the card by hand, or try again."));
      setMsgs(next);
    } finally {
      setThinking(false);
    }
  }

  async function save() {
    if (draft.title.trim().length < 3) { setError("Give it a title (at least 3 letters)."); return; }
    setSaving(true); setError(null);
    try {
      const said = msgs.filter((m) => m.role === "user").map((m) => m.content).join("\n");
      const item = await api.createItem({
        kind: draft.kind, title: draft.title.trim(), details: draft.details, priority: draft.priority,
        module: draft.module, tenant_id: draft.tenant_id || null, job_ref: draft.job_ref,
        assigned_to_id: draft.assigned_to_id || null, source: said ? "chat" : "form", original_text: said,
      });
      for (const f of files) {
        try { await api.addItemFile(item.id, f); } catch { /* the item is saved; a failed file can be added again */ }
      }
      navigate(`/support/items/${item.id}`);
    } catch (err) {
      setError(errorText(err, "Could not save."));
      setSaving(false);
    }
  }

  const set = <K extends keyof Draft>(k: K, v: Draft[K]) => setDraft((d) => ({ ...d, [k]: v }));
  const job = turn?.draft.job && turn.draft.job.reference === draft.job_ref.toUpperCase() ? turn.draft.job : null;

  return (
    <AppShell title="New ticket" subtitle="Type or speak in Tamil or English - the AI writes it up. Nothing is saved until you press Save."
      icon={<ClipboardList className="h-6 w-6" />}
      actions={<Button variant="secondary" onClick={() => navigate("/support/items")}>Back to list</Button>}>
      <div className="mx-auto grid max-w-[1400px] gap-5 lg:grid-cols-[minmax(0,1fr)_minmax(0,28rem)]">
        <Card className="flex min-h-[32rem] flex-col p-5">
          <SectionHeading icon={<Bot className="h-5 w-5" />} title="Tell me what is wrong or what is needed" />
          <div className="flex-1 space-y-3 overflow-y-auto py-2">
            {msgs.length === 0 && (
              <div className="rounded-lg bg-slate-50 p-4 text-sm text-slate-600">
                <p className="font-medium text-ink">Say it the way you would tell a colleague. For example:</p>
                <p className="mt-2 italic">"4S la JOB-1234 ku BL number ERP la varala, Kamatchi complaint pannanga, urgent"</p>
                <p className="mt-1 italic">"Need an Excel download on the DSR screen for JUSDA"</p>
                <p className="mt-3">Press the microphone to speak, or type below. You can also fill the card on the right by hand.</p>
              </div>
            )}
            {msgs.map((m, i) => (
              <div key={i} className={`flex ${m.role === "user" ? "justify-end" : "justify-start"}`}>
                <p className={`max-w-[85%] whitespace-pre-wrap rounded-xl px-4 py-2.5 text-sm ${m.role === "user"
                  ? "bg-brand-600 text-white" : "bg-slate-100 text-ink"}`}>{m.content}</p>
              </div>
            ))}
            {thinking && <p className="text-sm text-slate-500">Writing it up…</p>}
            <div ref={bottom} />
          </div>
          {error && <div className="mb-3"><Alert>{error}</Alert></div>}
          <form onSubmit={send} className="flex items-end gap-2 border-t border-slate-100 pt-4">
            <textarea value={text} onChange={(e) => setText(e.target.value)} rows={2}
              onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); } }}
              placeholder={voice.recording ? `Listening… ${voice.seconds}s - press stop when done` : voice.hearing ? "Turning your voice into text…" : "Type here, or press the microphone"}
              className="min-h-[2.75rem] flex-1 resize-none rounded-lg border border-slate-200 px-3.5 py-2.5 text-sm outline-none focus:border-brand-500 focus:ring-2 focus:ring-brand-500/30" />
            {voice.supported && (voice.recording
              ? <Button type="button" variant="danger" onClick={voice.stop} title="Stop recording"><Square className="h-4 w-4" /> {voice.seconds}s</Button>
              : <Button type="button" variant="secondary" onClick={voice.start} isLoading={voice.hearing} title="Speak"><Mic className="h-4 w-4" /></Button>)}
            <Button type="submit" isLoading={thinking} disabled={!text.trim()}><Send className="h-4 w-4" /> Send</Button>
          </form>
        </Card>

        <Card className="space-y-4 p-5">
          <SectionHeading icon={<ClipboardList className="h-5 w-5" />} title="Draft" />
          {turn && turn.similar.length > 0 && (
            <div className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-800">
              <p className="font-medium">Looks like it may already be raised:</p>
              <ul className="mt-1 space-y-1">
                {turn.similar.map((s) => (
                  <li key={s.id} className="flex items-center gap-2">
                    <Link to={`/support/items/${s.id}`} className="font-semibold text-brand-700 hover:underline">{s.key}</Link>
                    <span className="truncate">{s.title}</span>
                    <StatusPill status={s.status} />
                  </li>
                ))}
              </ul>
              <p className="mt-1 text-xs">If it is the same, open it and add a comment instead of saving a new one.</p>
            </div>
          )}
          <div className="grid grid-cols-2 gap-3">
            <Select label="Type" value={draft.kind} onChange={(e) => set("kind", e.target.value as ItemKind)}>
              <option value="defect">Defect</option>
              <option value="requirement">Requirement</option>
            </Select>
            <Select label="Priority" value={draft.priority} onChange={(e) => set("priority", e.target.value as ItemPriority)}>
              {(opts?.priorities ?? ["blocker", "critical", "high", "medium", "low"] as ItemPriority[]).map((p) =>
                <option key={p} value={p}>{api.PRIORITY_LABEL[p]}</option>)}
            </Select>
          </div>
          <Input label="Title" value={draft.title} onChange={(e) => set("title", e.target.value)} placeholder="What is wrong, or what is needed" />
          <Textarea label="Details" rows={7} value={draft.details} onChange={(e) => set("details", e.target.value)} />
          <div className="grid grid-cols-2 gap-3">
            <Select label="Customer" value={draft.tenant_id} onChange={(e) => set("tenant_id", e.target.value)}>
              <option value="">—</option>
              {(opts?.customers ?? []).map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
            </Select>
            <Input label="Job number" value={draft.job_ref} onChange={(e) => set("job_ref", e.target.value)} placeholder="JOB-1A2B3C" />
          </div>
          {job && (job.found
            ? <p className="text-xs text-emerald-700">Job {job.reference} found ({job.status}).</p>
            : <p className="text-xs text-amber-700">No job {job.reference} found in Cargora - check the number.</p>)}
          <div className="grid grid-cols-2 gap-3">
            <Select label="Area" value={draft.module} onChange={(e) => set("module", e.target.value)}>
              <option value="">—</option>
              {(opts?.modules ?? []).map((m) => <option key={m} value={m}>{m}</option>)}
            </Select>
            <Select label="Assign to" value={draft.assigned_to_id === opts?.default_owner_id ? "" : draft.assigned_to_id} onChange={(e) => set("assigned_to_id", e.target.value)}>
              <option value="">{opts?.people.find((p) => p.id === opts.default_owner_id)?.name ?? "Nobody yet"}</option>
              {(opts?.people ?? []).filter((p) => p.id !== opts?.default_owner_id).map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
            </Select>
          </div>
          <div>
            <label className="inline-flex cursor-pointer items-center gap-2 text-sm font-medium text-brand-700 hover:underline">
              <Paperclip className="h-4 w-4" /> Attach screenshots or files
              <input type="file" multiple className="hidden" onChange={(e) => setFiles([...files, ...Array.from(e.target.files ?? [])])} />
            </label>
            {files.length > 0 && <p className="mt-1 text-xs text-slate-500">{files.map((f) => f.name).join(", ")}</p>}
          </div>
          <div className="flex justify-end gap-2 border-t border-slate-100 pt-4">
            <Button variant="secondary" onClick={() => navigate("/support/items")}>Cancel</Button>
            <Button onClick={save} isLoading={saving}>Save</Button>
          </div>
        </Card>
      </div>
    </AppShell>
  );
}
