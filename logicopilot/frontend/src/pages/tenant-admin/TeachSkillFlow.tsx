import { useEffect, useMemo, useRef, useState } from "react";

import * as api from "../../api/mySkills";
import type { ClientCount, MySkill, SkillCardDraft, SkillForm, StreamCount } from "../../api/mySkills";
import type { TestResult } from "../../api/skills";
import { apiError } from "../../api/onboardingTemplate";
import { TestPanel } from "../skills/SkillStudio";

/** Teach a skill (2026-12-05) - one question at a time, the way Claude Code asks:
 *    1 Which work (stream)   2 Every client or one   3 Which client (from your own jobs)
 *    4 Say or type it        5 Which field  6 Which value  7 Always, or only when the documents leave it empty
 *  then one card: what Cargora will do, tested on your recent jobs, and "Send for approval".
 *  Each answer shrinks into the path line at the top; tap it to change only that answer.
 *  A skill made here covers every template of the stream (backend app/api/v1/my_skills.py _fill). */

type Key = "stream" | "who" | "client" | "say" | "card" | "field" | "value" | "keep";
type Field = { label: string; display: string };

const box = "rounded-xl border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900";
const btn = "rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-sm font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200 dark:hover:bg-slate-800";
const btnPrimary = "rounded-lg bg-violet-600 px-4 py-2 text-sm font-semibold text-white hover:bg-violet-700 disabled:opacity-50";
const input = "w-full rounded-lg border border-slate-200 px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-800";
const ALWAYS_WORDS = /\b(always|every time|whatever|even if|override|regardless)\b/i;

type Option = { key: string; label: string; sub?: string; recommended?: boolean; warn?: string };

/** One question: up to a handful of options (number keys pick them), the recommended one first,
 *  and an "Other…" box when typing your own answer makes sense. */
function Question({ title, hint, options, onPick, other, otherPlaceholder, extra }: {
  title: string; hint?: string; options: Option[]; onPick: (key: string) => void;
  other?: (text: string) => void; otherPlaceholder?: string; extra?: React.ReactNode;
}) {
  const [text, setText] = useState("");
  const [typing, setTyping] = useState(false);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const el = e.target as HTMLElement | null;
      if (el && (el.tagName === "INPUT" || el.tagName === "TEXTAREA" || el.isContentEditable)) return;
      const n = Number(e.key);
      if (n >= 1 && n <= options.length) { e.preventDefault(); onPick(options[n - 1].key); }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [options, onPick]);
  return (
    <div className="grid gap-3">
      <div>
        <h3 className="text-lg font-semibold text-slate-900 dark:text-slate-50">{title}</h3>
        {hint && <p className="text-sm text-slate-500">{hint}</p>}
      </div>
      <div className="grid gap-2">
        {options.map((o, i) => (
          <button key={o.key} type="button" onClick={() => onPick(o.key)}
            className="group flex items-center gap-3 rounded-xl border border-slate-200 px-4 py-3 text-left hover:border-violet-400 hover:bg-violet-50/50 dark:border-slate-700 dark:hover:bg-violet-500/10">
            <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-md bg-slate-100 text-xs font-bold text-slate-500 group-hover:bg-violet-600 group-hover:text-white dark:bg-slate-800">{i + 1}</span>
            <span className="min-w-0 flex-1">
              <span className="block font-medium text-slate-900 dark:text-slate-50">{o.label}
                {o.recommended && <span className="ml-2 rounded-full bg-violet-100 px-2 py-0.5 text-[11px] font-semibold text-violet-700 dark:bg-violet-500/15 dark:text-violet-300">Recommended</span>}</span>
              {o.sub && <span className="block text-xs text-slate-500">{o.sub}</span>}
              {o.warn && <span className="block text-xs font-semibold text-amber-700 dark:text-amber-300">⚠ {o.warn}</span>}
            </span>
          </button>
        ))}
        {extra}
        {other && (typing ? (
          <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); if (text.trim()) other(text.trim()); }}>
            <input autoFocus className={input} value={text} onChange={(e) => setText(e.target.value)} placeholder={otherPlaceholder} />
            <button type="submit" className={btn} disabled={!text.trim()}>Use</button>
          </form>
        ) : (
          <button type="button" onClick={() => setTyping(true)} className="rounded-xl border border-dashed border-slate-300 px-4 py-2.5 text-left text-sm text-slate-500 hover:border-violet-400 dark:border-slate-700">
            Other… <span className="text-xs">type your own</span></button>
        ))}
      </div>
      {options.length > 0 && <p className="text-[11px] text-slate-400">Press 1-{Math.min(options.length, 9)} to pick.</p>}
    </div>
  );
}

/** Record a spoken skill; the words come back to check (POST /my-skills/teach/voice). */
function useRecorder(onText: (text: string, noteId: string) => void, onError: (msg: string) => void) {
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
        try { const out = await api.sayMySkill(blob, `skill.${ext}`); onText(out.text, out.note_id); }
        catch (e) { onError(apiError(e, "Could not turn the recording into text. Type the skill instead.")); } finally { setHearing(false); }
      };
      r.start();
      rec.current = r;
      setRecording(true); setSeconds(0);
      timer.current = window.setInterval(() => setSeconds((s) => s + 1), 1000);
    } catch { onError("The microphone could not be opened. Allow microphone access for this site, or type the skill."); }
  };
  const stop = () => { rec.current?.stop(); setRecording(false); if (timer.current) window.clearInterval(timer.current); };
  return { recording, hearing, seconds, start, stop, supported: typeof MediaRecorder !== "undefined" };
}

const short = (name: string) => name.replace(/\b(private|pvt\.?|limited|ltd\.?|india|solutions?|and|networks?|&)\b/gi, " ").replace(/\s+/g, " ").trim() || name;

/** The fields worth offering first: the AI's pick, then fields whose words appear in the sentence. */
function bestFields(fields: Field[], sentence: string, wanted: string): Field[] {
  const low = sentence.toLowerCase();
  const w = wanted.toLowerCase();
  const score = (f: Field) => {
    if (w && (f.label.toLowerCase() === w || f.display.toLowerCase() === w)) return 100;
    const words = f.display.toLowerCase().replace(/[^a-z0-9 ]+/g, " ").split(/\s+/).filter((x) => x.length > 2);
    const hits = words.filter((x) => low.includes(x)).length;
    return words.length ? (hits * 10) / words.length + hits : 0;
  };
  return fields.map((f) => [score(f), f] as const).filter(([s]) => s > 0).sort((a, b) => b[0] - a[0]).map(([, f]) => f);
}

export function TeachSkillFlow({ skill, head, onClose, onDone }: {
  skill: MySkill | null; head: boolean; onClose: () => void; onDone: (sent: boolean) => void;
}) {
  const editing = !!skill;
  const [streams, setStreams] = useState<StreamCount[] | null>(null);
  const [stream, setStream] = useState(skill?.stream || "");
  const [who, setWho] = useState<"" | "one" | "every">(skill ? (skill.party_name ? "one" : "every") : "");
  const [client, setClient] = useState(skill?.party_name || "");
  const [clients, setClients] = useState<{ list: ClientCount[]; party: string } | null>(null);
  const [clientQ, setClientQ] = useState("");
  const [text, setText] = useState(skill?.note?.transcript || "");
  const [noteId, setNoteId] = useState<string | null>(skill?.note_id ?? null);
  const [said, setSaid] = useState(editing);            // the sentence was read by Cargora
  const [reading, setReading] = useState(false);
  const [cards, setCards] = useState<SkillCardDraft[] | null>(null);
  const [card, setCard] = useState<SkillCardDraft | null>(null);
  const [saidAlways, setSaidAlways] = useState(false);
  const [fields, setFields] = useState<Field[]>([]);
  const [fieldQ, setFieldQ] = useState("");
  const [field, setField] = useState<Field | null>(skill?.job_field ? { label: skill.job_field, display: skill.job_field_display || skill.job_field } : null);
  const [value, setValue] = useState(skill?.then?.value != null ? String(skill.then.value) : "");
  const [keep, setKeep] = useState<"" | "always" | "empty">(skill ? (skill.then?.only_if_empty ? "empty" : "always") : "");
  const [title, setTitle] = useState(skill?.title || "");
  const [asking, setAsking] = useState<Key | null>(null);
  const [more, setMore] = useState(false);
  const [error, setError] = useState("");
  const [saved, setSaved] = useState<MySkill | null>(skill);
  const [savedSig, setSavedSig] = useState(skill ? "start" : "");
  const [test, setTest] = useState<TestResult | null>(skill?.test_result || null);
  const [working, setWorking] = useState<"" | "save" | "send" | "drop">("");
  const [sendNote, setSendNote] = useState("");
  const rec = useRecorder((t, id) => { setText((x) => (x.trim() ? `${x.trim()}\n${t}` : t)); setNoteId(id); }, setError);

  // A skill made before streams (one template) keeps its template; everything else is the whole stream.
  const templateId = skill?.template_id && skill.stream === stream ? skill.template_id : "";

  useEffect(() => { api.getMyStreams().then(setStreams).catch((e) => setError(apiError(e, "Could not load your streams."))); }, []);
  useEffect(() => {
    if (!stream) { setFields([]); return; }
    api.getMyJobFields(templateId, stream).then(setFields).catch(() => setFields([]));
  }, [stream, templateId]);
  useEffect(() => {
    if (!stream || who !== "one") return;
    const t = window.setTimeout(() => {
      api.getMyClients(stream, clientQ).then((r) => setClients({ list: r.clients, party: r.party })).catch(() => setClients({ list: [], party: "importer" }));
    }, clientQ ? 250 : 0);
    return () => window.clearTimeout(t);
  }, [stream, who, clientQ]);

  const party = clients?.party || (stream.toLowerCase().includes("export") ? "exporter" : "importer");
  const streamJobs = streams?.find((s) => s.stream === stream)?.jobs || 0;

  // The next question: the one being changed, else the first not answered yet.
  const next: Key | "review" = asking
    || (!stream ? "stream" : !who ? "who" : who === "one" && !client ? "client" : !said ? "say"
      : cards && cards.length > 1 && !card ? "card" : !field ? "field" : !value.trim() ? "value" : !keep ? "keep" : "review");

  const answer = (fn: () => void) => { fn(); setAsking(null); setError(""); };
  const answered = (k: Key) => ({ stream: !!stream, who: !!who, client: !!client, say: said, card: !!card, field: !!field, value: !!value.trim(), keep: !!keep })[k];

  const read = async () => {
    setReading(true); setError("");
    try {
      const out = await api.teachMySkill(text.trim(), noteId, { stream, party_name: who === "one" ? client : "" });
      setNoteId(out.note_id);
      setCards(out.cards);
      setSaidAlways(!!out.said_always || ALWAYS_WORDS.test(text));
      const only = out.cards.length === 1 ? out.cards[0] : null;
      setCard(only);
      if (only) applyCard(only);
      setSaid(true); setAsking(null);
    } catch (e) {
      setError(apiError(e, "Cargora could not read it - answer the next questions yourself."));
      setSaidAlways(ALWAYS_WORDS.test(text)); setCards([]); setSaid(true); setAsking(null);
    } finally { setReading(false); }
  };
  const applyCard = (c: SkillCardDraft) => {
    const v = c.then?.value;
    if (v != null && String(v).trim()) setValue(String(v).trim());
    if (c.title) setTitle(c.title);
    const wanted = String(c.then?.field || "");
    const hit = fields.find((f) => f.label.toLowerCase() === wanted.toLowerCase() || f.display.toLowerCase() === wanted.toLowerCase());
    if (hit) setField(hit);
  };
  // Fields can arrive after the AI's card: match its field then.
  useEffect(() => {
    if (!card || field || !fields.length) return;
    const wanted = String(card.then?.field || "").toLowerCase();
    const hit = fields.find((f) => f.label.toLowerCase() === wanted || f.display.toLowerCase() === wanted);
    if (hit) setField(hit);
  }, [fields, card, field]);

  const whoText = who === "every" ? `every ${stream} client` : client;
  const autoTitle = title.trim() || `${who === "one" ? short(client) : stream} ${field?.display || "skill"}`.slice(0, 255);
  const plain = `${field?.display || "The field"} = ${value} for ${whoText || "every client"} on ${stream} jobs - ${keep === "empty" ? "only when the documents leave it empty" : "always, even when the documents show another value"}.`;
  const form: SkillForm = {
    note_id: noteId, skill_id: card?.skill_id ?? skill?.skill_id ?? null, title: autoTitle, plain,
    template_id: templateId, stream, job_field: field?.label || "", job_field_display: field?.display || "",
    value: value.trim(), party_name: who === "one" ? client : "", only_if_empty: keep === "empty",
  };
  const sig = JSON.stringify([form.template_id, form.stream, form.job_field, form.value, form.party_name, form.only_if_empty, form.title]);

  // On reaching the card: save the draft and test it on the recent jobs, at once (and again after a change).
  const mounted = useRef(true);
  useEffect(() => { mounted.current = true; return () => { mounted.current = false; }; }, []);
  const saving = useRef(false);
  const [tick, setTick] = useState(0);
  const [failedSig, setFailedSig] = useState("");
  useEffect(() => {
    if (next !== "review" || saving.current || sig === savedSig || sig === failedSig) return;
    if (savedSig === "start") { setSavedSig(sig); return; }       // opened to change: nothing changed yet
    saving.current = true;
    setWorking("save"); setError("");
    const mySig = sig, myForm = form, id = saved?.id;
    (async () => {
      try {
        const r = id ? await api.changeMySkill(id, myForm) : await api.saveMySkill(myForm);
        if (!mounted.current) return;
        setSaved(r); setSavedSig(mySig);
        const t = await api.testMySkill(r.id);
        if (!mounted.current) return;
        setSaved(t.rule); setTest(t.result);
      } catch (e) {
        if (mounted.current) { setError(apiError(e, "Could not save the skill.")); setFailedSig(mySig); }
      } finally {
        saving.current = false;
        if (mounted.current) { setWorking(""); setTick((x) => x + 1); }   // an answer changed meanwhile: save again
      }
    })();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [next, sig, tick]);

  const send = async () => {
    if (!saved) return;
    setWorking("send"); setError("");
    try {
      if (!saved.tested_at && saved.testable) { const t = await api.testMySkill(saved.id); setTest(t.result); }
      await api.submitMySkill(saved.id, sendNote.trim());
      onDone(true);
    } catch (e) { setError(apiError(e, "Could not send the skill.")); } finally { setWorking(""); }
  };
  const drop = async () => {
    if (saved && !editing) {
      if (!window.confirm("Throw this skill away? It never ran on a job.")) return;
      setWorking("drop");
      try { await api.retireMySkill(saved.id, "thrown away while teaching"); } catch { /* the draft stays in To review */ }
      setWorking("");
      onDone(false);
      return;
    }
    onClose();
  };

  const path: { key: Key; label: string; value: string }[] = [
    ...(stream ? [{ key: "stream" as Key, label: "Work", value: stream }] : []),
    ...(who ? [{ key: "who" as Key, label: "Client", value: who === "every" ? "Every client" : client || "One client" }] : []),
    ...(said && text.trim() ? [{ key: "say" as Key, label: "You said", value: text.trim().length > 48 ? `${text.trim().slice(0, 48)}…` : text.trim() }] : []),
    ...(field ? [{ key: "field" as Key, label: "Field", value: field.display }] : []),
    ...(value.trim() ? [{ key: "value" as Key, label: "Value", value: value.trim() }] : []),
    ...(keep ? [{ key: "keep" as Key, label: "When", value: keep === "always" ? "Always" : "Only when empty" }] : []),
  ];

  const fieldList = useMemo(() => {
    const q = fieldQ.trim().toLowerCase();
    return q ? fields.filter((f) => f.display.toLowerCase().includes(q) || f.label.toLowerCase().includes(q)).slice(0, 30) : [];
  }, [fields, fieldQ]);
  const best = useMemo(() => bestFields(fields, text, String(card?.then?.field || "")).slice(0, 4), [fields, text, card]);

  return (
    <div className={`${box} border-violet-300 dark:border-violet-500/40`}>
      <div className="flex items-center gap-3">
        <h2 className="text-lg font-bold text-slate-900 dark:text-slate-50">{editing ? "Change the skill" : "Teach a skill"}</h2>
        <button type="button" className={`${btn} ml-auto`} onClick={onClose}>Close</button>
      </div>

      {path.length > 0 && (
        <div className="mt-3 flex flex-wrap items-center gap-1.5 text-sm">
          {path.map((p, i) => (
            <span key={p.key} className="flex items-center gap-1.5">
              {i > 0 && <span className="text-slate-300">›</span>}
              <button type="button" title={`Change: ${p.label}`} onClick={() => setAsking(p.key)}
                className={`rounded-full border px-2.5 py-0.5 hover:border-violet-400 ${asking === p.key ? "border-violet-500 bg-violet-50 dark:bg-violet-500/10" : "border-slate-200 dark:border-slate-700"}`}>
                <span className="text-xs text-slate-400">{p.label}: </span><b className="font-medium text-slate-800 dark:text-slate-100">{p.value}</b></button>
            </span>
          ))}
        </div>
      )}

      <div className="mt-5">
        {next === "stream" && (streams === null ? <p className="text-sm text-slate-400">Loading your work…</p> : (
          <Question title="Which work is this skill for?" hint="Your streams, busiest first."
            options={streams.map((s, i) => ({ key: s.stream, label: s.stream, sub: `${s.jobs.toLocaleString()} job${s.jobs === 1 ? "" : "s"}`, recommended: i === 0 && streams.length > 1 && s.jobs > 0 }))}
            onPick={(k) => answer(() => { if (k !== stream) { setStream(k); setClient(""); setClients(null); setField(null); } })} />
        ))}

        {next === "who" && (
          <Question title={`Which ${stream} clients should it apply to?`}
            options={[
              { key: "one", label: "One client", sub: `Pick the ${party} from your own jobs.`, recommended: true },
              { key: "every", label: `Every ${stream} client`, warn: `applies to all ${streamJobs.toLocaleString()} ${stream} jobs` },
            ]}
            onPick={(k) => { setError(""); setWho(k as "one" | "every"); if (k === "every") { setClient(""); setAsking(null); } else setAsking("client"); }} />
        )}

        {next === "client" && (
          <Question title={`Which client?`} hint={`The ${party}s on your ${stream} jobs, most jobs first.`}
            options={(clients?.list || []).slice(0, clientQ ? 9 : 6).map((c) => ({ key: c.name, label: c.name, sub: `${c.jobs} job${c.jobs === 1 ? "" : "s"}` }))}
            onPick={(k) => answer(() => { setWho("one"); setClient(k); })}
            extra={<>
              <input className={input} value={clientQ} onChange={(e) => setClientQ(e.target.value)} placeholder={`Search ${party === "importer" ? "an importer" : "an exporter"}… e.g. nok`} />
              {clients && clients.list.length === 0 && <p className="text-xs text-slate-500">No {party} on your {stream} jobs matches "{clientQ}".</p>}
            </>}
            other={(t) => answer(() => { setWho("one"); setClient(t); })} otherPlaceholder={`The ${party}'s name as on the documents`} />
        )}

        {next === "say" && (
          <div className="grid gap-3">
            <div>
              <h3 className="text-lg font-semibold text-slate-900 dark:text-slate-50">For {whoText}'s {stream} jobs, what should Cargora do?</h3>
              <p className="text-sm text-slate-500">Say it or type it, in English or Tamil.</p>
            </div>
            <textarea autoFocus value={text} onChange={(e) => setText(e.target.value)} rows={3} maxLength={5000} className={input}
              placeholder='e.g. "Insurance amount is always 2,500 rupees"'
              onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey && text.trim() && !reading) { e.preventDefault(); void read(); } }} />
            <div className="flex flex-wrap items-center gap-2">
              {rec.supported && (rec.recording
                ? <button type="button" className="rounded-lg border border-rose-200 bg-white px-3 py-1.5 text-sm font-semibold text-rose-700" onClick={rec.stop}>■ Stop ({rec.seconds}s)</button>
                : <button type="button" className={btn} disabled={rec.hearing || reading} onClick={rec.start}>{rec.hearing ? "Listening back…" : "🎙 Speak"}</button>)}
              <button type="button" className={btnPrimary} disabled={!text.trim() || reading || rec.recording || rec.hearing} onClick={() => void read()}>
                {reading ? "Reading…" : "Next"}</button>
              <span className="text-xs text-slate-400">Enter = next</span>
            </div>
          </div>
        )}

        {next === "card" && cards && (
          <Question title={`Cargora found ${cards.length} skills in that - which one is this?`} hint="Teach the others one at a time after this one."
            options={cards.slice(0, 9).map((c, i) => ({ key: String(i), label: c.title || c.plain, sub: c.plain }))}
            onPick={(k) => answer(() => { const c = cards[Number(k)]; setCard(c); applyCard(c); })} />
        )}

        {next === "field" && (
          <Question title="Which field on the job screen?" hint={best.length ? "Picked from what you said." : `Search the ${stream} fields.`}
            options={best.map((f, i) => ({ key: f.label, label: f.display, recommended: i === 0 }))}
            onPick={(k) => answer(() => { const f = fields.find((x) => x.label === k); if (f) setField(f); })}
            extra={<>
              <input className={input} value={fieldQ} onChange={(e) => setFieldQ(e.target.value)} placeholder="Search a field… e.g. insurance" />
              {fieldList.length > 0 && <div className="grid max-h-56 gap-1 overflow-y-auto rounded-lg border border-slate-100 p-1 dark:border-slate-800">
                {fieldList.map((f) => <button key={f.label} type="button" className="rounded-md px-3 py-1.5 text-left text-sm hover:bg-violet-50 dark:hover:bg-violet-500/10"
                  onClick={() => answer(() => setField(f))}>{f.display}</button>)}
              </div>}
            </>} />
        )}

        {next === "value" && (
          <Question title={`What value goes in ${field?.display}?`}
            options={value.trim() ? [{ key: value.trim(), label: value.trim(), sub: "From what you said", recommended: true }] : []}
            onPick={(k) => answer(() => setValue(k))}
            other={(t) => answer(() => setValue(t))} otherPlaceholder="The value, as the ERP should get it" />
        )}

        {next === "keep" && (
          <Question title={`If the documents show a different ${field?.display || "value"}?`}
            options={[
              { key: "always", label: `Use ${value} always`, sub: "Even when the documents show another value.", recommended: saidAlways },
              { key: "empty", label: "Keep the document's value", sub: `Use ${value} only when the documents leave it empty.`, recommended: !saidAlways },
            ]}
            onPick={(k) => answer(() => setKeep(k as "always" | "empty"))} />
        )}

        {next === "review" && (
          <div className="grid gap-4">
            <div className="rounded-xl bg-violet-50/70 p-4 dark:bg-violet-500/10">
              <p className="text-xs font-semibold uppercase tracking-wider text-violet-700 dark:text-violet-300">{stream} · {who === "every" ? "Every client" : client}</p>
              <p className="mt-1 text-lg text-slate-900 dark:text-slate-50">
                <button type="button" className="font-semibold underline decoration-dotted underline-offset-4" onClick={() => setAsking("field")}>{field?.display}</button>
                {" = "}
                <button type="button" className="font-mono font-semibold underline decoration-dotted underline-offset-4" onClick={() => setAsking("value")}>{value}</button>
                {", "}
                <button type="button" className="underline decoration-dotted underline-offset-4" onClick={() => setAsking("keep")}>{keep === "always" ? "always" : "only when the documents leave it empty"}</button>
              </p>
              {templateId && <p className="mt-1 text-xs text-slate-500">On one template only: {skill?.template_name}. Change the work to cover every {stream} template.</p>}
            </div>

            {working === "save" ? <p className="text-sm text-slate-500">Saving and testing on your recent {stream} jobs…</p>
              : test && test.testable ? <TestSummary res={test} value={value} who={who === "every" ? `${stream}` : `${short(client)} ${stream}`} keep={keep === "empty"} />
              : test && !test.testable ? <p className="text-sm text-amber-700">{test.reason}</p> : null}

            <div>
              <button type="button" className="text-xs font-semibold text-violet-600 hover:underline" onClick={() => setMore(!more)}>{more ? "Hide" : "More options"}</button>
              {more && <div className="mt-2 grid gap-3">
                <label className="text-sm"><span className="font-semibold text-slate-700 dark:text-slate-200">Name</span>
                  <input className={`${input} mt-1`} value={title} placeholder={autoTitle} maxLength={255} onChange={(e) => setTitle(e.target.value)} /></label>
                <p className="text-xs text-slate-500">In plain words: {plain}</p>
                {test && test.testable && <TestPanel res={test} />}
              </div>}
            </div>

            <div className="flex flex-wrap items-center gap-2 border-t border-slate-100 pt-4 dark:border-slate-800">
              <input className={`${input} max-w-md`} value={sendNote} onChange={(e) => setSendNote(e.target.value)} placeholder="Why is it right? (optional)" />
              <button type="button" className={btnPrimary} disabled={!saved || !!working || sig !== savedSig} onClick={() => void send()}>
                {working === "send" ? "Sending…" : head ? "Send for approval" : "Send to my admin"}</button>
              <button type="button" className={btn} disabled={!!working} onClick={() => onDone(false)}>Save for later</button>
              <button type="button" className="ml-auto text-xs font-semibold text-slate-500 hover:text-rose-600" disabled={!!working} onClick={() => void drop()}>
                {saved && !editing ? "Throw away" : "Cancel"}</button>
            </div>
            <p className="text-xs text-slate-400">{head ? "The Cargora team approves it; only then does it fill new jobs." : "Your Tenant Admin checks it and sends it to the Cargora team."}</p>
          </div>
        )}

        {error && <p className="mt-3 text-sm text-rose-600">{error}</p>}
        {asking && next !== "review" && answered(asking) && <button type="button" className="mt-3 text-xs font-semibold text-slate-500 hover:text-violet-600" onClick={() => setAsking(null)}>← Keep it as it was</button>}
      </div>
    </div>
  );
}

/** The test in one sentence: what would happen on the client's recent jobs. */
function TestSummary({ res, value, who, keep }: { res: TestResult; value: string; who: string; keep: boolean }) {
  const n = res.matched || 0;
  if (!n) return <p className="rounded-lg bg-slate-50 px-3 py-2 text-sm text-slate-600 dark:bg-slate-800/60 dark:text-slate-300">No {who} job yet to test on - it will be checked on the next ones.</p>;
  return (
    <div className="rounded-lg bg-slate-50 px-4 py-3 text-sm dark:bg-slate-800/60">
      <p className="font-semibold text-slate-800 dark:text-slate-100">On your last {n} {who} job{n === 1 ? "" : "s"}:</p>
      <ul className="mt-1 grid gap-0.5 text-slate-700 dark:text-slate-200">
        {!!res.fills && <li><b className="text-sky-700 dark:text-sky-300">{res.fills}</b> empty → would get <span className="font-mono">{value}</span></li>}
        {!!res.agrees && <li><b className="text-emerald-700 dark:text-emerald-300">{res.agrees}</b> already <span className="font-mono">{value}</span></li>}
        {!keep && !!res.differs && <li><b className="text-rose-700 dark:text-rose-300">{res.differs}</b> show another value → would change to <span className="font-mono">{value}</span></li>}
        {keep && !!res.keeps && <li><b>{res.keeps}</b> show another value → kept as the documents say</li>}
        <li className="text-slate-500">Other clients: not touched. Nothing was changed now.</li>
      </ul>
    </div>
  );
}
