import { useEffect, useMemo, useRef, useState } from "react";

import * as api from "../../api/mySkills";
import type { ClientCount, MySkill, SkillCardDraft, SkillForm, StreamCount } from "../../api/mySkills";
import type { TestResult } from "../../api/skills";
import { apiError } from "../../api/onboardingTemplate";
import { TestPanel } from "../skills/SkillStudio";
import teachHero from "../../assets/skills/teach-hero.jpg";

/** Teach a skill (2026-12-05, redesigned to the "Teach Cargora" mock-ups) - a 4-step wizard:
 *    1 Shipment Type (cards, busiest first)   2 Customer (one client from your own jobs, or every client)
 *    3 Skill Details: say or type it -> which field -> (value) -> always, or only when the documents leave it empty
 *    4 Review & Apply: what Cargora will do, tested on your recent jobs, "Send for approval".
 *  The intro ("Teach Cargora - how it works") is always the first page; "How it works" on step 1 opens it again.
 *  A skill made here covers every template of the shipment type (backend app/api/v1/my_skills.py _fill). */

type Key = "stream" | "client" | "say" | "card" | "field" | "value" | "keep";
type Field = { label: string; display: string };
const ORDER: Key[] = ["stream", "client", "say", "card", "field", "value", "keep"];
const EVERY = "__every__";
const MAX_SAY = 500;

const card = "rounded-2xl border border-slate-200 bg-white shadow-sm dark:border-slate-800 dark:bg-slate-900";
const btn = "inline-flex items-center gap-2 rounded-xl border border-slate-200 bg-white px-4 py-2.5 text-sm font-semibold text-slate-800 hover:bg-slate-50 disabled:opacity-50 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100 dark:hover:bg-slate-800";
const btnPrimary = "inline-flex items-center gap-2 rounded-xl bg-violet-600 px-5 py-2.5 text-sm font-semibold text-white shadow-sm hover:bg-violet-700 disabled:opacity-50";
const input = "w-full rounded-xl border border-slate-200 bg-white px-4 py-2.5 text-sm outline-none focus:border-violet-400 focus:ring-2 focus:ring-violet-100 dark:border-slate-700 dark:bg-slate-800 dark:focus:ring-violet-500/20";
const chip = "inline-flex items-center gap-1.5 rounded-xl bg-violet-50 px-3 py-1.5 text-sm text-slate-700 dark:bg-violet-500/10 dark:text-slate-200";
const ALWAYS_WORDS = /\b(always|every time|whatever|even if|override|regardless)\b/i;
const EXAMPLES = ["Insurance amount is always 2,500 rupees.", "Use INR as the currency.", "Set the IEC number to the client's IEC.", "For this client, select Branch as Chennai."];

/* ---------- icons (outline, 24px grid) ---------- */
const PATHS: Record<string, string> = {
  check: "M4.5 12.75l6 6 9-13.5",
  x: "M6 18L18 6M6 6l12 12",
  right: "M13.5 4.5L21 12m0 0l-7.5 7.5M21 12H3",
  left: "M10.5 19.5L3 12m0 0l7.5-7.5M3 12h18",
  search: "M21 21l-5.197-5.197m0 0A7.5 7.5 0 105.196 5.196a7.5 7.5 0 0010.607 10.607z",
  trash: "M14.74 9l-.346 9m-4.788 0L9.26 9m9.968-3.21c.342.052.682.107 1.022.166m-1.022-.165L18.16 19.673a2.25 2.25 0 01-2.244 2.077H8.084a2.25 2.25 0 01-2.244-2.077L4.772 5.79m14.456 0a48.108 48.108 0 00-3.478-.397m-12 .562c.34-.059.68-.114 1.022-.165m0 0a48.11 48.11 0 013.478-.397m7.5 0v-.916c0-1.18-.91-2.164-2.09-2.201a51.964 51.964 0 00-3.32 0c-1.18.037-2.09 1.022-2.09 2.201v.916m7.5 0a48.667 48.667 0 00-7.5 0",
  info: "M11.25 11.25l.041-.02a.75.75 0 011.063.852l-.708 2.836a.75.75 0 001.063.853l.041-.021M21 12a9 9 0 11-18 0 9 9 0 0118 0zm-9-3.75h.008v.008H12V8.25z",
  mic: "M12 18.75a6 6 0 006-6v-1.5m-6 7.5a6 6 0 01-6-6v-1.5m6 7.5v3.75m-3.75 0h7.5M12 15.75a3 3 0 01-3-3V4.5a3 3 0 116 0v8.25a3 3 0 01-3 3z",
  sparkles: "M9.813 15.904L9 18.75l-.813-2.846a4.5 4.5 0 00-3.09-3.09L2.25 12l2.846-.813a4.5 4.5 0 003.09-3.09L9 5.25l.813 2.846a4.5 4.5 0 003.09 3.09L15.75 12l-2.846.813a4.5 4.5 0 00-3.09 3.09zM18.259 8.715L18 9.75l-.259-1.035a3.375 3.375 0 00-2.455-2.456L14.25 6l1.036-.259a3.375 3.375 0 002.455-2.456L18 2.25l.259 1.035a3.375 3.375 0 002.456 2.456L21.75 6l-1.035.259a3.375 3.375 0 00-2.456 2.456z",
  users: "M15 19.128a9.38 9.38 0 002.625.372 9.337 9.337 0 004.121-.952 4.125 4.125 0 00-7.533-2.493M15 19.128v-.003c0-1.113-.285-2.16-.786-3.07M15 19.128v.106A12.318 12.318 0 018.624 21c-2.331 0-4.512-.645-6.374-1.766l-.001-.109a6.375 6.375 0 0111.964-3.07M12 6.375a3.375 3.375 0 11-6.75 0 3.375 3.375 0 016.75 0zm8.25 2.25a2.625 2.625 0 11-5.25 0 2.625 2.625 0 015.25 0z",
  chat: "M8.25 9h7.5m-7.5 3h4.5M21 12c0 4.556-4.03 8.25-9 8.25a9.764 9.764 0 01-2.555-.337A5.972 5.972 0 015.41 20.97a5.969 5.969 0 01-.474-.065 4.48 4.48 0 00.978-2.025c.09-.457-.133-.901-.467-1.226C3.93 16.178 3 14.189 3 12c0-4.556 4.03-8.25 9-8.25s9 3.694 9 8.25z",
  grid: "M3.75 6A2.25 2.25 0 016 3.75h12A2.25 2.25 0 0120.25 6v12A2.25 2.25 0 0118 20.25H6A2.25 2.25 0 013.75 18V6zM3.75 9.75h16.5M3.75 14.25h16.5M9.75 3.75v16.5M14.25 3.75v16.5",
  scale: "M12 3v17.25m0 0H8.25m3.75 0h3.75M4.5 7.5h15M4.5 7.5L2.25 13.5a3 3 0 004.5 0L4.5 7.5zm15 0l-2.25 6a3 3 0 004.5 0L19.5 7.5z",
  doc: "M19.5 14.25v-2.625a3.375 3.375 0 00-3.375-3.375h-1.5A1.125 1.125 0 0113.5 7.125v-1.5a3.375 3.375 0 00-3.375-3.375H8.25m0 12.75h7.5m-7.5 3H12M10.5 2.25H5.625c-.621 0-1.125.504-1.125 1.125v17.25c0 .621.504 1.125 1.125 1.125h12.75c.621 0 1.125-.504 1.125-1.125V11.25a9 9 0 00-9-9z",
  refresh: "M16.023 9.348h4.992v-.001M2.985 19.644v-4.992m0 0h4.992m-4.993 0l3.181 3.183a8.25 8.25 0 0013.803-3.7M4.031 9.865a8.25 8.25 0 0113.803-3.7l3.181 3.182m0-4.991v4.99",
  cap: "M4.26 10.147a60.436 60.436 0 00-.491 6.347A48.627 48.627 0 0112 20.904a48.627 48.627 0 018.232-4.41 60.46 60.46 0 00-.491-6.347m-15.482 0a50.57 50.57 0 00-2.658-.813A59.905 59.905 0 0112 3.493a59.902 59.902 0 0110.399 5.84c-.896.248-1.783.52-2.658.814m-15.482 0A50.697 50.697 0 0112 13.489a50.702 50.702 0 017.74-3.342M6.75 15a.75.75 0 100-1.5.75.75 0 000 1.5zm0 0v-3.675A55.378 55.378 0 0112 8.443m-7.007 11.55A5.981 5.981 0 006.75 15.75v-1.5",
  chart: "M3 13.125C3 12.504 3.504 12 4.125 12h2.25c.621 0 1.125.504 1.125 1.125v6.75C7.5 20.496 6.996 21 6.375 21h-2.25A1.125 1.125 0 013 19.875v-6.75zM9.75 8.625c0-.621.504-1.125 1.125-1.125h2.25c.621 0 1.125.504 1.125 1.125v11.25c0 .621-.504 1.125-1.125 1.125h-2.25a1.125 1.125 0 01-1.125-1.125V8.625zM16.5 4.125c0-.621.504-1.125 1.125-1.125h2.25C20.496 3 21 3.504 21 4.125v15.75c0 .621-.504 1.125-1.125 1.125h-2.25a1.125 1.125 0 01-1.125-1.125V4.125z",
  shield: "M9 12.75L11.25 15 15 9.75m-3-7.036A11.959 11.959 0 013.598 6 11.99 11.99 0 003 9.749c0 5.592 3.824 10.29 9 11.623 5.176-1.332 9-6.03 9-11.622 0-1.31-.21-2.571-.598-3.751h-.152c-3.196 0-6.1-1.248-8.25-3.285z",
  rocket: "M15.59 14.37a6 6 0 01-5.84 7.38v-4.8m5.84-2.58a14.98 14.98 0 006.16-12.12A14.98 14.98 0 009.631 8.41m5.96 5.96a14.926 14.926 0 01-5.841 2.58m-.119-8.54a6 6 0 00-7.381 5.84h4.8m2.581-5.84a14.927 14.927 0 00-2.58 5.84m2.699 2.7c-.103.021-.207.041-.311.06a15.09 15.09 0 01-2.448-2.448 14.9 14.9 0 01.06-.312m-2.24 2.39a4.493 4.493 0 00-1.757 4.306 4.493 4.493 0 004.306-1.758M16.5 9a1.5 1.5 0 11-3 0 1.5 1.5 0 013 0z",
  building: "M3.75 21h16.5M4.5 3h15M5.25 3v18m13.5-18v18M9 6.75h1.5m-1.5 3h1.5m-1.5 3h1.5m3-6H15m-1.5 3H15m-1.5 3H15M9 21v-3.375c0-.621.504-1.125 1.125-1.125h3.75c.621 0 1.125.504 1.125 1.125V21",
  case: "M20.25 14.15v4.25c0 1.094-.787 2.036-1.872 2.18-2.087.277-4.216.42-6.378.42s-4.291-.143-6.378-.42c-1.085-.144-1.872-1.086-1.872-2.18v-4.25m16.5 0a2.18 2.18 0 00.75-1.661V8.706c0-1.081-.768-2.015-1.837-2.175a48.114 48.114 0 00-3.413-.387m4.5 8.006c-.194.165-.42.295-.673.38A23.978 23.978 0 0112 15.75c-2.648 0-5.195-.429-7.577-1.22a2.016 2.016 0 01-.673-.38m0 0A2.18 2.18 0 013 12.489V8.706c0-1.081.768-2.015 1.837-2.175a48.111 48.111 0 013.413-.387m7.5 0V5.25A2.25 2.25 0 0013.5 3h-3a2.25 2.25 0 00-2.25 2.25v.894m7.5 0a48.667 48.667 0 00-7.5 0",
  plus: "M12 4.5v15m7.5-7.5h-15",
  sort: "M3 7.5L7.5 3m0 0L12 7.5M7.5 3v13.5m13.5 0L16.5 21m0 0L12 16.5m4.5 4.5V7.5",
  down: "M19.5 8.25l-7.5 7.5-7.5-7.5",
  bolt: "M3.75 13.5l10.5-11.25L12 10.5h8.25L9.75 21.75 12 13.5H3.75z",
  target: "M9 12.75L11.25 15 15 9.75M21 12a9 9 0 11-18 0 9 9 0 0118 0z",
  stack: "M6.429 9.75L2.25 12l4.179 2.25m0-4.5l5.571 3 5.571-3m-11.142 0L2.25 7.5 12 2.25l9.75 5.25-4.179 2.25m0 0L21.75 12l-4.179 2.25m0 0l4.179 2.25L12 21.75 2.25 16.5l4.179-2.25m11.142 0l-5.571 3-5.571-3",
  layers: "M6.429 9.75L2.25 12l4.179 2.25m0-4.5l5.571 3 5.571-3m-11.142 0L2.25 7.5 12 2.25l9.75 5.25-4.179 2.25",
  send: "M6 12L3.269 3.126A59.768 59.768 0 0121.485 12 59.77 59.77 0 013.27 20.876L5.999 12zm0 0h7.5",
  flight: "M21 16v-2l-8-5V3.5a1.5 1.5 0 00-3 0V9l-8 5v2l8-2.5V19l-2 1.5V22l3.5-1 3.5 1v-1.5L13 19v-5.5l8 2.5z",
  beaker: "M9.75 3.104v5.714a2.25 2.25 0 01-.659 1.591L5 14.5M9.75 3.104c-.251.023-.501.05-.75.082m.75-.082a24.301 24.301 0 014.5 0m0 0v5.714c0 .597.237 1.17.659 1.591L19.8 15.3M14.25 3.104c.251.023.501.05.75.082M19.8 15.3l-1.57.393A9.065 9.065 0 0112 15a9.065 9.065 0 00-6.23-.693L5 14.5m14.8.8l1.402 1.402c1.232 1.232.65 3.318-1.067 3.611A48.309 48.309 0 0112 21c-2.773 0-5.491-.235-8.135-.687-1.718-.293-2.3-2.379-1.067-3.61L5 14.5",
  calendar: "M6.75 3v2.25M17.25 3v2.25M3 18.75V7.5a2.25 2.25 0 012.25-2.25h13.5A2.25 2.25 0 0121 7.5v11.25m-18 0A2.25 2.25 0 005.25 21h13.5A2.25 2.25 0 0021 18.75m-18 0v-7.5A2.25 2.25 0 015.25 9h13.5A2.25 2.25 0 0121 11.25v7.5",
  dots: "M12 6.75a.75.75 0 110-1.5.75.75 0 010 1.5zM12 12.75a.75.75 0 110-1.5.75.75 0 010 1.5zM12 18.75a.75.75 0 110-1.5.75.75 0 010 1.5z",
  pencil: "M16.862 4.487l1.687-1.688a1.875 1.875 0 112.652 2.652L10.582 16.07a4.5 4.5 0 01-1.897 1.13L6 18l.8-2.685a4.5 4.5 0 011.13-1.897l8.932-8.931zm0 0L19.5 7.125M18 14v4.75A2.25 2.25 0 0115.75 21H5.25A2.25 2.25 0 013 18.75V8.25A2.25 2.25 0 015.25 6H10",
  coins: "M20.25 6.375c0 2.278-3.694 4.125-8.25 4.125S3.75 8.653 3.75 6.375m16.5 0c0-2.278-3.694-4.125-8.25-4.125S3.75 4.097 3.75 6.375m16.5 0v11.25c0 2.278-3.694 4.125-8.25 4.125s-8.25-1.847-8.25-4.125V6.375m16.5 0v3.75m-16.5-3.75v3.75m16.5 0v3.75C20.25 16.153 16.556 18 12 18s-8.25-1.847-8.25-4.125v-3.75m16.5 0c0 2.278-3.694 4.125-8.25 4.125s-8.25-1.847-8.25-4.125",
  globe: "M12 21a9.004 9.004 0 008.716-6.747M12 21a9.004 9.004 0 01-8.716-6.747M12 21c2.485 0 4.5-4.03 4.5-9S14.485 3 12 3m0 18c-2.485 0-4.5-4.03-4.5-9S9.515 3 12 3m0 0a8.997 8.997 0 017.843 4.582M12 3a8.997 8.997 0 00-7.843 4.582m15.686 0A11.953 11.953 0 0112 10.5c-2.998 0-5.74-1.1-7.843-2.918m15.686 0A8.959 8.959 0 0121 12c0 .778-.099 1.533-.284 2.253m0 0A17.919 17.919 0 0112 16.5c-3.162 0-6.133-.815-8.716-2.247m0 0A9.015 9.015 0 013 12c0-1.605.42-3.113 1.157-4.418",
  tag: "M9.568 3H5.25A2.25 2.25 0 003 5.25v4.318c0 .597.237 1.17.659 1.591l9.581 9.581c.699.699 1.78.872 2.607.33a18.095 18.095 0 005.223-5.223c.542-.827.369-1.908-.33-2.607L11.16 3.66A2.25 2.25 0 009.568 3zM6 6h.008v.008H6V6z",
  chevL: "M15.75 19.5L8.25 12l7.5-7.5",
  chevR: "M8.25 4.5l7.5 7.5-7.5 7.5",
  play: "M5.25 5.653c0-.856.917-1.398 1.667-.986l11.54 6.347a1.125 1.125 0 010 1.972l-11.54 6.347a1.125 1.125 0 01-1.667-.986V5.653z",
};
export function Icon({ name, className = "h-5 w-5" }: { name: string; className?: string }) {
  return <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.7} strokeLinecap="round" strokeLinejoin="round" className={className} aria-hidden><path d={PATHS[name]} /></svg>;
}
const Tile = ({ name, tone = "violet" }: { name: string; tone?: "violet" | "slate" }) => (
  <span className={`flex h-12 w-12 shrink-0 items-center justify-center rounded-2xl ${tone === "violet" ? "bg-violet-100 text-violet-700 dark:bg-violet-500/15 dark:text-violet-300" : "bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-300"}`}>
    <Icon name={name} className="h-6 w-6" /></span>
);
const Radio = ({ on }: { on: boolean }) => (
  <span className={`flex h-6 w-6 shrink-0 items-center justify-center rounded-full border-2 transition-colors ${on ? "border-violet-600" : "border-slate-300 group-hover:border-violet-500 dark:border-slate-600"}`}>
    {on ? <span className="h-3 w-3 rounded-full bg-violet-600" /> : <span className="h-3 w-3 rounded-full bg-violet-300 opacity-0 transition-opacity group-hover:opacity-100" />}</span>
);
const Recommended = () => <span className="rounded-md bg-violet-100 px-2 py-0.5 text-xs font-semibold text-violet-700 dark:bg-violet-500/15 dark:text-violet-300">Recommended</span>;

/** What a shipment type is, in words, with its picture (Air Import -> plane, "Import shipments by air (into India)"). */
function describe(stream: string) {
  const s = stream.toLowerCase();
  const by = s.includes("air") ? "air" : s.includes("sea") || s.includes("ocean") ? "sea" : s.includes("road") || s.includes("land") || s.includes("truck") ? "road" : "";
  const dir = s.includes("export") ? "export" : s.includes("import") ? "import" : "";
  const pic = by === "air" ? "✈️" : by === "sea" ? "🚢" : by === "road" ? "🚚" : "📦";
  const text = dir && by ? `${dir === "import" ? "Import" : "Export"} shipments by ${by} (${dir === "import" ? "into" : "from"} India)`
    : dir ? `${dir === "import" ? "Import" : "Export"} shipments` : "Your jobs of this shipment type";
  return { pic, text, tone: dir === "export" ? "bg-sky-50 dark:bg-sky-500/10" : "bg-violet-50 dark:bg-violet-500/10" };
}

/** Number keys pick an option, Enter goes on (not while typing in a box). */
function useKeys(keys: string[], pick: (k: string) => void, onEnter: () => void) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const el = e.target as HTMLElement | null;
      if (el && (el.tagName === "INPUT" || el.tagName === "TEXTAREA" || el.tagName === "SELECT" || el.isContentEditable)) return;
      if (e.key === "Enter") { e.preventDefault(); onEnter(); return; }
      const n = Number(e.key);
      if (n >= 1 && n <= keys.length) { e.preventDefault(); pick(keys[n - 1]); }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [keys, pick, onEnter]);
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
const money = (v: string) => (/^\d{4,}(\.\d+)?$/.test(v) ? Number(v).toLocaleString("en-IN") : v);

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

/* ---------- intro ("Teach Cargora - how it works"), 3 slides ---------- */
const HOW = [
  { icon: "mic", title: "Tell", text: "Share what your team does by voice or text." },
  { icon: "sparkles", title: "Understand", text: "Cargora learns the skill from your instruction." },
  { icon: "chart", title: "Test", text: "It tries the skill on your past jobs." },
  { icon: "shield", title: "Approve", text: "You review it; the Cargora team approves it." },
  { icon: "rocket", title: "Use", text: "The skill goes live and runs on future jobs." },
];
const HOW_TONES = ["bg-fuchsia-50/70", "bg-sky-50/70", "bg-amber-50/70", "bg-emerald-50/70", "bg-violet-50/70"];

/** Always the first page of Teach a skill. Sized to fit the browser window at 100% (no scrolling on a laptop). */
function Intro({ head, onStart, onClose }: { head: boolean; onStart: () => void; onClose: () => void }) {
  const [slide, setSlide] = useState(0);
  return (
    <div className={`${card} grid overflow-hidden lg:max-h-[calc(100svh-9.5rem)] lg:grid-cols-[minmax(0,1fr)_minmax(0,1.9fr)]`}>
      <div className="relative hidden bg-[#f8f5fe] lg:block dark:bg-violet-500/10">
        <img src={teachHero} alt="Teaching Cargora by voice: “For Nokia Air Import, Oragadam branch jobs, quotation name should be Kuehne+Nagel only.”" className="absolute inset-0 h-full w-full object-cover object-[60%_50%]" />
      </div>
      <div className="flex min-h-0 flex-col gap-4 overflow-y-auto p-6 xl:p-8 [@media(max-height:820px)]:gap-3 [@media(max-height:820px)]:py-5">
        <div className="flex items-start gap-3">
          <span className="flex w-fit items-center gap-2 rounded-full bg-violet-100 px-3 py-1 text-sm font-semibold text-violet-700 dark:bg-violet-500/15 dark:text-violet-300">
            <span className="rounded-full bg-violet-600 px-2 text-xs text-white">New</span><Icon name="mic" className="h-4 w-4" />Teach by Voice</span>
          <button type="button" className={`${btn} ml-auto py-2`} onClick={onClose}><Icon name="x" className="h-4 w-4" />Close</button>
        </div>
        <div>
          <h2 className="text-4xl font-extrabold tracking-tight text-slate-900 xl:text-5xl dark:text-slate-50 [@media(max-height:820px)]:text-3xl">Teach Cargora</h2>
          <p className="mt-2 text-base text-slate-600 xl:text-lg dark:text-slate-300">Tell Cargora how your team works. It learns from your instructions, tests them on real jobs, and uses them in future jobs as a <span className="rounded-lg bg-violet-100 px-1.5 font-semibold text-violet-700 dark:bg-violet-500/15 dark:text-violet-300">skill</span>.</p>
        </div>
        <div className={`${card} p-4 xl:p-5`}>
          {slide === 0 && <>
            <h3 className="text-xl font-bold text-slate-900 dark:text-slate-50">How it works</h3>
            <div className="mt-3 grid gap-2 sm:grid-cols-5">
              {HOW.map((h, i) => (
                <div key={h.title} className={`rounded-2xl p-3 text-center dark:bg-slate-800/60 ${HOW_TONES[i]}`}>
                  <span className={`mx-auto flex h-7 w-7 items-center justify-center rounded-full text-sm font-bold text-white ${i === 1 ? "bg-blue-600" : i === 3 ? "bg-emerald-600" : "bg-violet-600"}`}>{i + 1}</span>
                  <span className={`mt-2 flex justify-center ${i === 3 ? "text-emerald-600" : "text-violet-600"}`}><Icon name={h.icon} className="h-8 w-8" /></span>
                  <p className="mt-1 font-bold text-slate-900 dark:text-slate-50">{h.title}</p>
                  <p className="text-xs text-slate-600 dark:text-slate-300">{h.text}</p>
                </div>
              ))}
            </div>
          </>}
          {slide === 1 && <>
            <h3 className="text-xl font-bold text-slate-900 dark:text-slate-50">What you can teach</h3>
            <ul className="mt-3 grid gap-2 text-slate-700 dark:text-slate-200">
              <li>• A value a field always gets for one customer - <i>"For Masimo, Amount is 2,500"</i>.</li>
              <li>• A value for every job of a shipment type - <i>"Sea Import currency is INR"</i>.</li>
              <li>• Only when the documents leave it empty - or always, even when they show another value.</li>
            </ul>
            <p className="mt-3 text-sm text-slate-500">You pick the shipment type and the customer first; Cargora asks the rest one question at a time.</p>
          </>}
          {slide === 2 && <>
            <h3 className="text-xl font-bold text-slate-900 dark:text-slate-50">Nothing changes until it is approved</h3>
            <ul className="mt-3 grid gap-2 text-slate-700 dark:text-slate-200">
              <li>• Cargora tests the skill on your recent jobs and shows what would change - nothing is changed then.</li>
              <li>• {head ? "You send it" : "Your Tenant Admin sends it"} to the Cargora team, who give the final approval.</li>
              <li>• A skill that goes wrong on new jobs stops itself and comes back to you to check.</li>
            </ul>
          </>}
        </div>
        <div className={`${card} flex items-center gap-3 px-5 py-3`}>
          <p className="shrink-0 font-bold leading-tight text-slate-900 dark:text-slate-50">Benefits<br />for your team</p>
          {[["bolt", "Faster job handling"], ["target", "Fewer errors"], ["stack", "Reusable skills across jobs"]].map(([i, t]) => (
            <span key={t} className="flex min-w-0 flex-1 items-center gap-2 border-l border-slate-200 pl-3 text-sm font-medium leading-tight text-slate-700 dark:border-slate-700 dark:text-slate-200">
              <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-violet-50 text-violet-600 dark:bg-violet-500/15"><Icon name={i} /></span>{t}</span>
          ))}
        </div>
        <div className="mt-auto flex items-center">
          <div className="mx-auto flex gap-2">
            {[0, 1, 2].map((i) => <button key={i} type="button" aria-label={`Slide ${i + 1}`} onClick={() => setSlide(i)}
              className={`h-3 w-3 rounded-full ${slide === i ? "bg-violet-600 ring-4 ring-violet-200 dark:ring-violet-500/30" : "bg-slate-300 dark:bg-slate-600"}`} />)}
          </div>
          <button type="button" autoFocus className={`${btnPrimary} px-6 py-3 text-base`} onClick={onStart}>Let's Teach a Skill <Icon name="right" /></button>
        </div>
      </div>
    </div>
  );
}

/* ---------- wizard pieces ---------- */
type StepState = "done" | "current" | "todo";
function Stepper({ steps }: { steps: { label: string; sub?: string; state: StepState; onClick?: () => void }[] }) {
  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-2 border-b border-slate-100 px-6 py-4 dark:border-slate-800">
      {steps.map((s, i) => (
        <div key={s.label + i} className="flex min-w-0 flex-1 items-center gap-3">
          <button type="button" disabled={!s.onClick} onClick={s.onClick} title={s.onClick ? `Change: ${s.label}` : undefined}
            className={`flex min-w-0 items-center gap-3 rounded-full py-1.5 pl-1.5 pr-4 text-left ${s.state === "current" ? "bg-violet-50 dark:bg-violet-500/10" : ""} ${s.onClick ? "hover:bg-violet-50/70 dark:hover:bg-violet-500/10" : ""}`}>
            <span className={`flex h-9 w-9 shrink-0 items-center justify-center rounded-full text-sm font-bold ${s.state === "current" ? "bg-violet-600 text-white"
              : s.state === "done" ? "border-2 border-violet-500 text-violet-600" : "border border-slate-200 bg-slate-50 text-slate-500 dark:border-slate-700 dark:bg-slate-800"}`}>
              {s.state === "done" ? <Icon name="check" className="h-4 w-4" /> : i + 1}</span>
            <span className="min-w-0">
              <span className={`block truncate font-semibold ${s.state === "current" ? "text-violet-700 dark:text-violet-300" : s.state === "done" ? "text-slate-900 dark:text-slate-50" : "text-slate-500"}`}>{s.label}</span>
              {s.sub && <span className="block max-w-[14rem] truncate text-xs text-slate-500">{s.sub}</span>}
            </span>
          </button>
          {i < steps.length - 1 && <span className="hidden flex-1 items-center text-slate-300 md:flex"><span className="h-px flex-1 bg-slate-200 dark:bg-slate-700" /><Icon name="right" className="h-4 w-4 -ml-1" /></span>}
        </div>
      ))}
    </div>
  );
}

function StepHead({ icon, title, sub, right, onClose }: { icon: string; title: string; sub?: React.ReactNode; right?: React.ReactNode; onClose?: () => void }) {
  return (
    <div className="flex flex-wrap items-start gap-4">
      <Tile name={icon} />
      <div className="min-w-0 flex-1">
        <h3 className="text-xl font-bold text-slate-900 dark:text-slate-50">{title}</h3>
        {sub && <p className="text-sm text-slate-500 dark:text-slate-400">{sub}</p>}
      </div>
      <div className="flex flex-wrap items-center gap-2">
        {right}
        {onClose && <button type="button" className={btn} onClick={onClose}><Icon name="x" className="h-4 w-4" />Close</button>}
      </div>
    </div>
  );
}

function Footer({ onBack, children }: { onBack?: () => void; children: React.ReactNode }) {
  return (
    <div className="mt-6 flex flex-wrap items-center gap-3 border-t border-slate-100 pt-5 dark:border-slate-800">
      {onBack && <button type="button" className={btn} onClick={onBack}><Icon name="left" className="h-4 w-4" />Back</button>}
      <div className="ml-auto flex flex-wrap items-center gap-3">{children}</div>
    </div>
  );
}

function Instruction({ text, right }: { text: string; right?: React.ReactNode }) {
  return (
    <div className="flex flex-wrap items-center gap-4 rounded-2xl bg-violet-50/70 px-5 py-4 dark:bg-violet-500/10">
      <span className="flex h-10 w-10 items-center justify-center rounded-xl bg-violet-100 text-xl font-black text-violet-600 dark:bg-violet-500/20">❝</span>
      <b className="text-slate-900 dark:text-slate-50">Your instruction</b>
      <span className="hidden h-6 w-px bg-slate-300 sm:block dark:bg-slate-600" />
      <span className="min-w-0 flex-1 truncate text-slate-700 dark:text-slate-200" title={text}>{text || "-"}</span>
      {right}
    </div>
  );
}

function OptionRow({ on, onClick, icon, title, sub, rec, num, warn, mono }: {
  on: boolean; onClick: () => void; icon?: React.ReactNode; title: string; sub?: string; rec?: boolean; num?: number; warn?: string; mono?: boolean;
}) {
  return (
    <button type="button" onClick={onClick}
      className={`group flex w-full items-center gap-4 rounded-2xl border px-4 py-3 text-left transition-colors ${on ? "border-violet-500 bg-violet-50 ring-1 ring-violet-500 dark:bg-violet-500/15" : "border-slate-200 hover:border-violet-400 hover:bg-violet-50/70 hover:shadow-sm dark:border-slate-700 dark:hover:bg-violet-500/10"}`}>
      {num != null && <span className={`flex h-8 w-8 shrink-0 items-center justify-center rounded-lg text-sm font-bold transition-colors ${on ? "bg-violet-600 text-white" : "bg-slate-100 text-slate-600 group-hover:bg-violet-200 group-hover:text-violet-800 dark:bg-slate-800 dark:text-slate-300"}`}>{num}</span>}
      {icon}
      <span className="min-w-0 flex-1">
        <span className="flex flex-wrap items-center gap-3">
          <span className={`font-semibold transition-colors ${on ? "text-violet-800 dark:text-violet-200" : "text-slate-900 group-hover:text-violet-800 dark:text-slate-50 dark:group-hover:text-violet-200"} ${mono ? "uppercase" : ""}`}>{title}</span>
          {sub && num != null && <span className="inline-flex items-center gap-1 rounded-lg bg-slate-100 px-2 py-0.5 text-sm text-slate-600 dark:bg-slate-800 dark:text-slate-300"><Icon name="case" className="h-4 w-4" />{sub}</span>}
          {rec && <Recommended />}
        </span>
        {sub && num == null && <span className="block text-sm text-slate-500">{sub}</span>}
        {warn && <span className="block text-xs font-semibold text-amber-700 dark:text-amber-300">⚠ {warn}</span>}
      </span>
      <Radio on={on} />
    </button>
  );
}

/* ---------- the flow ---------- */
export function TeachSkillFlow({ skill, head, onClose, onDone }: {
  skill: MySkill | null; head: boolean; onClose: () => void; onDone: (sent: boolean) => void;
}) {
  const editing = !!skill;
  const [intro, setIntro] = useState(!skill);             // the intro is always the first page of a new skill
  const [streams, setStreams] = useState<StreamCount[] | null>(null);
  const [stream, setStream] = useState(skill?.stream || "");
  const [who, setWho] = useState<"" | "one" | "every">(skill ? (skill.party_name ? "one" : "every") : "");
  const [client, setClient] = useState(skill?.party_name || "");
  const [clients, setClients] = useState<{ list: ClientCount[]; party: string } | null>(null);
  const [clientQ, setClientQ] = useState("");
  const [sortBy, setSortBy] = useState<"jobs" | "name">("jobs");
  const [typingClient, setTypingClient] = useState(false);
  const [otherClient, setOtherClient] = useState("");
  const [text, setText] = useState(skill?.note?.transcript || "");
  const [noteId, setNoteId] = useState<string | null>(skill?.note_id ?? null);
  const [said, setSaid] = useState(editing);            // the sentence was read by Cargora
  const lastRead = useRef(editing ? (skill?.note?.transcript || "") : "");
  const [reading, setReading] = useState(false);
  const [cards, setCards] = useState<SkillCardDraft[] | null>(null);
  const [cardPick, setCardPick] = useState<SkillCardDraft | null>(null);
  const [saidAlways, setSaidAlways] = useState(false);
  const [fields, setFields] = useState<Field[]>([]);
  const [fieldQ, setFieldQ] = useState("");
  const [field, setField] = useState<Field | null>(skill?.job_field ? { label: skill.job_field, display: skill.job_field_display || skill.job_field } : null);
  const [value, setValue] = useState(skill?.then?.value != null ? String(skill.then.value) : "");
  const [valueDraft, setValueDraft] = useState("");
  const [keep, setKeep] = useState<"" | "always" | "empty">(skill ? (skill.then?.only_if_empty ? "empty" : "always") : "");
  const [title, setTitle] = useState(skill?.title || "");
  const [asking, setAsking] = useState<Key | null>(null);
  const [pick, setPick] = useState("");                 // the option chosen on this screen, before "Next"
  const [more, setMore] = useState(false);
  const [error, setError] = useState("");
  const [saved, setSaved] = useState<MySkill | null>(skill);
  const [savedSig, setSavedSig] = useState(skill ? "start" : "");
  const [test, setTest] = useState<TestResult | null>(skill?.test_result || null);
  const [working, setWorking] = useState<"" | "save" | "send" | "drop">("");
  const [sendNote, setSendNote] = useState("");
  const rec = useRecorder((t, id) => { setText((x) => (x.trim() ? `${x.trim()}\n${t}` : t).slice(0, MAX_SAY)); setNoteId(id); }, setError);

  // A skill made before shipment-type skills (one template) keeps its template; everything else covers the whole shipment type.
  const templateId = skill?.template_id && skill.stream === stream ? skill.template_id : "";

  useEffect(() => { api.getMyStreams().then(setStreams).catch((e) => setError(apiError(e, "Could not load your shipment types."))); }, []);
  useEffect(() => {
    if (!stream) { setFields([]); return; }
    api.getMyJobFields(templateId, stream).then(setFields).catch(() => setFields([]));
  }, [stream, templateId]);
  useEffect(() => {
    if (!stream) return;
    const t = window.setTimeout(() => {
      api.getMyClients(stream, clientQ).then((r) => setClients({ list: r.clients, party: r.party })).catch(() => setClients({ list: [], party: "importer" }));
    }, clientQ ? 250 : 0);
    return () => window.clearTimeout(t);
  }, [stream, clientQ]);

  const party = clients?.party || (stream.toLowerCase().includes("export") ? "exporter" : "importer");
  const streamJobs = streams?.find((s) => s.stream === stream)?.jobs || 0;

  // The screen shown: the one being changed, else the first not answered yet.
  const next: Key | "review" = asking
    || (!stream ? "stream" : !who ? "client" : !said ? "say"
      : cards && cards.length > 1 && !cardPick ? "card" : !field ? "field" : !value.trim() ? "value" : !keep ? "keep" : "review");

  const answered = (k: Key) => ({ stream: !!stream, client: !!who, say: said, card: !!cardPick, field: !!field, value: !!value.trim(), keep: !!keep })[k];
  const shown = (k: Key) => k === "card" ? !!cards && cards.length > 1 : k !== "value" || !value.trim();
  /** After answering k: go to the next screen. When changing an earlier answer, walk through the
   *  later ones already answered (so Back / Next feels like a wizard); `reset` = later answers were cleared. */
  const go = (k: Key, reset = false) => {
    setError("");
    if (reset) { setAsking(null); return; }
    const later = ORDER.slice(ORDER.indexOf(k) + 1).find((x) => x !== "value" && shown(x));
    setAsking(later && answered(later) ? later : null);
  };
  const back = (k: Key | "review") => {
    setError("");
    const before = (k === "review" ? ORDER : ORDER.slice(0, ORDER.indexOf(k))).filter((x) => shown(x));
    const prev = [...before].reverse().find((x) => x !== "value");
    if (prev) setAsking(prev);
  };

  const read = async () => {
    const t = text.trim();
    if (said && t === lastRead.current) { go("say"); return; }       // nothing new to read
    setReading(true); setError("");
    try {
      const out = await api.teachMySkill(t, noteId, { stream, party_name: who === "one" ? client : "" });
      setNoteId(out.note_id);
      setCards(out.cards);
      setSaidAlways(!!out.said_always || ALWAYS_WORDS.test(t));
      const only = out.cards.length === 1 ? out.cards[0] : null;
      setCardPick(only);
      if (only) applyCard(only);
      setSaid(true);
      lastRead.current = t;
      setAsking(out.cards.length > 1 ? null : "field");            // confirm the field Cargora picked
    } catch (e) {
      setError(apiError(e, "Cargora could not read it - answer the next questions yourself."));
      setSaidAlways(ALWAYS_WORDS.test(t)); setCards([]); setSaid(true); lastRead.current = t; setAsking("field");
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
    if (!cardPick || field || !fields.length) return;
    const wanted = String(cardPick.then?.field || "").toLowerCase();
    const hit = fields.find((f) => f.label.toLowerCase() === wanted || f.display.toLowerCase() === wanted);
    if (hit) setField(hit);
  }, [fields, cardPick, field]);

  const fieldList = useMemo(() => {
    const q = fieldQ.trim().toLowerCase();
    return q ? fields.filter((f) => f.display.toLowerCase().includes(q) || f.label.toLowerCase().includes(q)).slice(0, 30) : [];
  }, [fields, fieldQ]);
  const best = useMemo(() => {
    const b = bestFields(fields, text, String(cardPick?.then?.field || "")).slice(0, 4);
    return field && !b.some((f) => f.label === field.label) ? [field, ...b.slice(0, 3)] : b;
  }, [fields, text, cardPick, field]);
  const clientList = useMemo(() => {
    const l = [...(clients?.list || [])].slice(0, clientQ ? 12 : 8);
    return sortBy === "name" ? l.sort((a, b) => a.name.localeCompare(b.name)) : l;
  }, [clients, clientQ, sortBy]);

  // The option pre-chosen on each screen: the current answer, else the recommended one.
  useEffect(() => {
    if (next === "stream") setPick(stream || streams?.[0]?.stream || "");
    else if (next === "client") setPick(who === "every" ? EVERY : client);
    else if (next === "field") setPick(field?.label || "");
    else if (next === "keep") setPick(keep || (saidAlways ? "always" : "empty"));
    else if (next === "card") setPick("");
    else if (next === "value") setValueDraft(value);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [next, streams]);
  useEffect(() => { if (next === "field" && !pick && best[0]) setPick(best[0].label); }, [next, pick, best]);

  const whoText = who === "every" ? `every ${stream} customer` : client;
  const autoTitle = title.trim() || `${who === "one" ? short(client) : stream} ${field?.display || "skill"}`.slice(0, 255);
  const plain = `${field?.display || "The field"} = ${value} for ${whoText || "every customer"} on ${stream} jobs - ${keep === "empty" ? "only when the documents leave it empty" : "always, even when the documents show another value"}.`;
  const form: SkillForm = {
    note_id: noteId, skill_id: cardPick?.skill_id ?? skill?.skill_id ?? null, title: autoTitle, plain,
    template_id: templateId, stream, job_field: field?.label || "", job_field_display: field?.display || "",
    value: value.trim(), party_name: who === "one" ? client : "", only_if_empty: keep === "empty",
  };
  const sig = JSON.stringify([form.template_id, form.stream, form.job_field, form.value, form.party_name, form.only_if_empty, form.title]);

  // On reaching Review & Apply: save the draft and test it on the recent jobs, at once (and again after a change).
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

  /* ---- the "Next" of each screen ---- */
  const nextStream = () => {
    if (!pick) return;
    const changed = pick !== stream;
    if (changed) { setStream(pick); setWho(""); setClient(""); setClients(null); setClientQ(""); setField(null); }
    go("stream", changed);
  };
  const nextClient = () => {
    if (!pick) return;
    const nowWho = pick === EVERY ? "every" : "one";
    const changed = nowWho !== who || (nowWho === "one" && pick !== client);
    setWho(nowWho); setClient(nowWho === "one" ? pick : "");
    go("client", changed && !said);
  };
  const nextField = () => { const f = fields.find((x) => x.label === pick) || (field?.label === pick ? field : null); if (f) { setField(f); go("field"); } };
  const nextKeep = () => { if (pick === "always" || pick === "empty") { setKeep(pick); go("keep"); } };

  const keysFor: Record<string, string[]> = {
    stream: (streams || []).map((s) => s.stream),
    client: [...clientList.map((c) => c.name), EVERY],
    field: best.map((f) => f.label),
    keep: ["always", "empty"],
  };
  const enterFor: Record<string, () => void> = { stream: nextStream, client: nextClient, field: nextField, keep: nextKeep };
  const noop = () => undefined;
  useKeys(intro ? [] : keysFor[next] || [], setPick, intro ? noop : enterFor[next] || noop);

  if (intro) return <Intro head={head} onClose={onClose} onStart={() => setIntro(false)} />;

  const at = next === "review" ? 4 : next === "stream" ? 1 : next === "client" ? 2 : 3;
  const step3Label = next === "field" ? "Map Field" : next === "value" ? "Value" : next === "keep" ? "Keep or replace" : "Skill Details";
  const allDone = !!stream && !!who && said && !!field && !!value.trim() && !!keep;
  const steps = [
    { label: "Shipment Type", sub: stream || undefined, state: (at === 1 ? "current" : stream ? "done" : "todo") as StepState, onClick: at !== 1 && stream ? () => setAsking("stream") : undefined },
    { label: "Customer", sub: who === "every" ? `Every ${stream} customer` : client || undefined, state: (at === 2 ? "current" : who ? "done" : "todo") as StepState, onClick: at !== 2 && who ? () => setAsking("client") : undefined },
    { label: at === 3 ? step3Label : "Skill Details", sub: at !== 3 && field ? `${field.display} = ${money(value)}` : undefined, state: (at === 3 ? "current" : allDone ? "done" : "todo") as StepState, onClick: at !== 3 && said ? () => setAsking("say") : undefined },
    { label: "Review & Apply", state: (at === 4 ? "current" : "todo") as StepState, onClick: at !== 4 && allDone ? () => setAsking(null) : undefined },
  ];
  const streamChip = stream ? <span className={chip}><span aria-hidden>{describe(stream).pic}</span>Shipment Type: <b>{stream}</b></span> : null;

  return (
    <div className={`${card} overflow-hidden`}>
      <Stepper steps={steps} />
      <div className="p-6">
        {next === "stream" && (streams === null ? <p className="text-sm text-slate-400">Loading your shipment types…</p> : <>
          <StepHead icon="cap" title="Which Shipment Type is this skill for?" sub="Select the type of customs clearance work you want to teach."
            right={!editing ? <button type="button" className="text-sm font-semibold text-violet-600 hover:underline" onClick={() => setIntro(true)}>How it works</button> : undefined} onClose={onClose} />
          {streams.length === 0 ? <p className="mt-5 text-sm text-slate-500">No shipment types yet - your templates have no shipment type set.</p> : (
            <div className="mt-5 grid gap-4 md:grid-cols-2">
              {streams.map((s, i) => {
                const d = describe(s.stream);
                const on = pick === s.stream;
                return (
                  <button key={s.stream} type="button" onClick={() => setPick(s.stream)} onDoubleClick={() => { setPick(s.stream); }}
                    className={`group flex items-center gap-4 rounded-2xl border p-4 text-left transition-colors ${on ? "border-violet-500 bg-violet-50 ring-1 ring-violet-500 dark:bg-violet-500/15" : "border-slate-200 hover:border-violet-400 hover:bg-violet-50/70 hover:shadow-sm dark:border-slate-700 dark:hover:bg-violet-500/10"}`}>
                    <span className={`flex h-20 w-24 shrink-0 items-center justify-center rounded-2xl text-5xl ${d.tone}`} aria-hidden>{d.pic}</span>
                    <span className="min-w-0 flex-1">
                      <span className="flex flex-wrap items-center gap-2"><span className="text-lg font-bold text-slate-900 dark:text-slate-50">{s.stream}</span>{i === 0 && streams.length > 1 && s.jobs > 0 && <Recommended />}</span>
                      <span className="block text-sm text-slate-500">{d.text}</span>
                      <span className={`mt-2 inline-block rounded-lg px-2.5 py-0.5 text-sm font-semibold ${on ? "bg-violet-100 text-violet-700 dark:bg-violet-500/20 dark:text-violet-300" : "bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-300"}`}>
                        {s.jobs.toLocaleString()} job{s.jobs === 1 ? "" : "s"}</span>
                    </span>
                    <Radio on={on} />
                  </button>
                );
              })}
            </div>
          )}
          <Footer>
            <button type="button" className={btn} onClick={onClose}>Cancel</button>
            <button type="button" className={btnPrimary} disabled={!pick} onClick={nextStream}>Next: Select Customer <Icon name="right" className="h-4 w-4" /></button>
          </Footer>
        </>)}

        {next === "client" && <>
          <StepHead icon="users" title="Select the Client" sub={`Choose the ${party} for this ${stream} skill.`} right={streamChip} onClose={onClose} />
          <div className="mt-5 flex flex-wrap gap-3">
            <label className="relative min-w-[16rem] flex-1">
              <Icon name="search" className="pointer-events-none absolute left-4 top-1/2 h-5 w-5 -translate-y-1/2 text-slate-400" />
              <input className={`${input} pl-11`} value={clientQ} onChange={(e) => setClientQ(e.target.value)} placeholder="Search a client… (e.g., Flextronics, Nokia)" />
            </label>
            <label className="relative">
              <Icon name="sort" className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-500" />
              <select className={`${input} appearance-none pl-9 pr-9 font-semibold`} value={sortBy} onChange={(e) => setSortBy(e.target.value as "jobs" | "name")}>
                <option value="jobs">Sort by: Most Jobs</option>
                <option value="name">Sort by: Name</option>
              </select>
              <Icon name="down" className="pointer-events-none absolute right-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-500" />
            </label>
          </div>
          <div className="mt-4 grid gap-2">
            {clients === null ? <p className="text-sm text-slate-400">Loading your {stream} {party}s…</p>
              : clientList.length === 0 ? <p className="text-sm text-slate-500">{clientQ ? `No ${party} on your ${stream} jobs matches "${clientQ}".` : `No ${party} found on your ${stream} jobs yet.`}</p>
              : clientList.map((c, i) => (
                <OptionRow key={c.name} num={i + 1} on={pick === c.name} onClick={() => setPick(c.name)} title={c.name} sub={`${c.jobs} job${c.jobs === 1 ? "" : "s"}`} />
              ))}
            {client && who === "one" && !clientList.some((c) => c.name === client) && (
              <OptionRow num={clientList.length + 1} on={pick === client} onClick={() => setPick(client)} title={client} sub="typed" />
            )}
            <OptionRow on={pick === EVERY} onClick={() => setPick(EVERY)} icon={<Tile name="building" tone="slate" />} title={`Every ${stream} customer`}
              sub="One skill for all your customers of this shipment type." warn={`applies to all ${streamJobs.toLocaleString()} ${stream} jobs`} />
            {typingClient ? (
              <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); const t = otherClient.trim(); if (t) { setPick(t); setClient(t); setWho("one"); setTypingClient(false); go("client", !said); } }}>
                <input autoFocus className={input} value={otherClient} onChange={(e) => setOtherClient(e.target.value)} placeholder={`The ${party}'s name as on the documents`} />
                <button type="submit" className={btn} disabled={!otherClient.trim()}>Use</button>
              </form>
            ) : (
              <button type="button" onClick={() => setTypingClient(true)} className="flex items-center gap-3 rounded-2xl border border-dashed border-violet-300 px-4 py-3 text-left transition-colors hover:border-violet-500 hover:bg-violet-50/70 dark:border-violet-500/40 dark:hover:bg-violet-500/10">
                <span className="flex h-8 w-8 items-center justify-center rounded-full bg-violet-50 text-violet-600 dark:bg-violet-500/15"><Icon name="plus" className="h-4 w-4" /></span>
                <span><b className="text-violet-700 dark:text-violet-300">Other client…</b> <span className="text-violet-600 dark:text-violet-300">type your own</span></span>
              </button>
            )}
          </div>
          <Footer onBack={() => back("client")}>
            <button type="button" className={btnPrimary} disabled={!pick} onClick={nextClient}>Next: Add Skill Details <Icon name="right" className="h-4 w-4" /></button>
          </Footer>
        </>}

        {next === "say" && <>
          <StepHead icon="chat" title="Tell Cargora what to do" sub={`For ${who === "every" ? `every ${stream} customer's` : `${client}'s`} ${stream} jobs, describe the skill, step or instruction.`}
            right={<>{stream && <span className={chip}><span aria-hidden>{describe(stream).pic}</span><b>{stream}</b></span>}
              <span className={`${chip} max-w-[18rem]`}><Icon name="building" className="h-4 w-4 shrink-0" /><b className="truncate">{who === "every" ? "Every customer" : client}</b></span></>} />
          <textarea autoFocus value={text} onChange={(e) => setText(e.target.value.slice(0, MAX_SAY))} rows={4} maxLength={MAX_SAY}
            className={`${input} mt-5 resize-y border-violet-300 text-base`} placeholder="Type the instruction in English or Tamil…"
            onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey && text.trim() && !reading) { e.preventDefault(); void read(); } }} />
          <p className="mt-1 text-right text-xs text-slate-400">{text.length} / {MAX_SAY}</p>
          <div className="flex flex-wrap items-center gap-3">
            {rec.supported && (rec.recording
              ? <button type="button" className={`${btn} border-rose-200 text-rose-700`} onClick={rec.stop}>■ Stop ({rec.seconds}s)</button>
              : <button type="button" className={btn} disabled={rec.hearing || reading} onClick={rec.start}><Icon name="mic" className="h-5 w-5 text-violet-600" />{rec.hearing ? "Listening back…" : "Speak (Voice)"}</button>)}
            <span className={chip}>You can also speak in English or Tamil.</span>
          </div>
          <div className="mt-5 rounded-2xl bg-violet-50/60 p-4 dark:bg-violet-500/10">
            <p className="flex items-center gap-2 font-bold text-slate-900 dark:text-slate-50"><Icon name="sparkles" className="h-5 w-5 text-violet-600" />Examples you can try</p>
            <div className="mt-3 flex flex-wrap gap-2">
              {EXAMPLES.map((x) => <button key={x} type="button" onClick={() => setText(x)}
                className="rounded-xl border border-violet-200 bg-white px-3 py-1.5 text-sm text-slate-700 hover:border-violet-400 dark:border-violet-500/30 dark:bg-slate-900 dark:text-slate-200">{x}</button>)}
            </div>
          </div>
          <Footer onBack={() => back("say")}>
            <button type="button" className={btnPrimary} disabled={!text.trim() || reading || rec.recording || rec.hearing} onClick={() => void read()}>
              {reading ? "Reading…" : <>Next: Map Field <Icon name="right" className="h-4 w-4" /></>}</button>
          </Footer>
        </>}

        {next === "card" && cards && <>
          <StepHead icon="sparkles" title={`Cargora found ${cards.length} skills in that - which one is this?`} sub="Teach the others one at a time after this one." onClose={onClose} />
          <div className="mt-5 grid gap-2">
            {cards.slice(0, 9).map((c, i) => <OptionRow key={i} on={pick === String(i)} onClick={() => setPick(String(i))} title={c.title || c.plain} sub={c.title ? c.plain : undefined} />)}
          </div>
          <Footer onBack={() => back("card")}>
            <button type="button" className={btnPrimary} disabled={pick === ""} onClick={() => { const c = cards[Number(pick)]; if (c) { setCardPick(c); applyCard(c); go("card"); } }}>Next <Icon name="right" className="h-4 w-4" /></button>
          </Footer>
        </>}

        {next === "field" && <>
          <StepHead icon="grid" title="Which field on the job screen?" sub="Select the field where this information should go." onClose={onClose} />
          <div className="mt-5"><Instruction text={text.trim()} right={value.trim() ? <span className="flex items-center gap-2 rounded-xl border border-slate-200 bg-white px-3 py-1.5 text-sm dark:border-slate-700 dark:bg-slate-900"><Icon name="layers" className="h-4 w-4 text-violet-600" />Value to apply: <b className="text-violet-700 dark:text-violet-300">{money(value)}</b></span> : undefined} /></div>
          <div className="mt-4 grid gap-2">
            {best.map((f, i) => <OptionRow key={f.label} on={pick === f.label} onClick={() => setPick(f.label)} icon={<Tile name="grid" tone="slate" />}
              title={f.display} sub={f.label !== f.display ? f.label : undefined} rec={i === 0 && !!cardPick} />)}
            {fieldList.filter((f) => !best.some((b) => b.label === f.label)).map((f) => (
              <OptionRow key={f.label} on={pick === f.label} onClick={() => setPick(f.label)} title={f.display} sub={f.label !== f.display ? f.label : undefined} />
            ))}
          </div>
          <label className="relative mt-4 block">
            <Icon name="search" className="pointer-events-none absolute left-4 top-1/2 h-5 w-5 -translate-y-1/2 text-slate-400" />
            <input className={`${input} pl-11`} value={fieldQ} onChange={(e) => setFieldQ(e.target.value)} placeholder="Search a field… e.g., insurance, amount" />
          </label>
          {!best.length && !fieldList.length && <p className="mt-2 text-xs text-slate-500">Search the {stream} fields{fields.length ? ` (${fields.length})` : ""}.</p>}
          <Footer onBack={() => back("field")}>
            <button type="button" className={btnPrimary} disabled={!pick} onClick={nextField}>{value.trim() ? "Next: Keep or replace" : "Next: Value"} <Icon name="right" className="h-4 w-4" /></button>
          </Footer>
        </>}

        {next === "value" && <>
          <StepHead icon="layers" title={`What value goes in ${field?.display}?`} sub="As the ERP should get it." onClose={onClose} />
          <div className="mt-5"><Instruction text={text.trim()} /></div>
          <form className="mt-4" onSubmit={(e) => { e.preventDefault(); if (valueDraft.trim()) { setValue(valueDraft.trim()); go("value"); } }}>
            <input autoFocus className={`${input} text-base`} value={valueDraft} onChange={(e) => setValueDraft(e.target.value)} placeholder="e.g. 2500" />
            <Footer onBack={() => back("value")}>
              <button type="submit" className={btnPrimary} disabled={!valueDraft.trim()}>Next: Keep or replace <Icon name="right" className="h-4 w-4" /></button>
            </Footer>
          </form>
        </>}

        {next === "keep" && <>
          <StepHead icon="scale" title={`If the documents show a different ${field?.display || "value"}, what should Cargora do?`}
            sub={`Choose what happens when the ${(field?.display || "value").toLowerCase()} in the documents is not ${money(value)}.`} />
          <div className="mt-5"><Instruction text={text.trim()} right={<>
            <button type="button" onClick={() => setAsking("field")} className="flex items-center gap-2 rounded-xl bg-white px-3 py-1.5 text-sm hover:ring-1 hover:ring-violet-300 dark:bg-slate-900"><Icon name="layers" className="h-4 w-4 text-violet-600" />Field: <b>{field?.display}</b></button>
            <button type="button" onClick={() => setAsking("value")} className="rounded-xl bg-white px-3 py-1.5 text-sm hover:ring-1 hover:ring-violet-300 dark:bg-slate-900">Value: <b className="text-violet-700 dark:text-violet-300">{money(value)}</b></button>
          </>} /></div>
          <div className="mt-4 grid gap-3">
            <OptionRow on={pick === "always"} onClick={() => setPick("always")} icon={<Tile name="refresh" tone="slate" />} title={`Use ${money(value)} always`}
              sub={`Set the ${field?.display || "field"} as ${money(value)} even if the documents show another value.`} rec={saidAlways} />
            <OptionRow on={pick === "empty"} onClick={() => setPick("empty")} icon={<Tile name="doc" tone="slate" />} title="Keep the document's value"
              sub={`Use ${money(value)} only when the documents leave it empty.`} rec={!saidAlways} />
          </div>
          <Footer onBack={() => back("keep")}>
            <button type="button" className={btnPrimary} disabled={!pick} onClick={nextKeep}>Next: Review & Apply <Icon name="right" className="h-4 w-4" /></button>
          </Footer>
        </>}

        {next === "review" && <>
          <StepHead icon="sparkles" title="Review & Apply" sub="Check the skill Cargora learned from you and decide if you want to send it." onClose={onClose} />
          <div className="mt-5 rounded-2xl bg-violet-50/70 px-6 py-5 dark:bg-violet-500/10">
            <p className="text-sm font-bold uppercase tracking-wider text-violet-700 dark:text-violet-300">{stream} • {who === "every" ? `Every ${stream} customer` : client}</p>
            <p className="mt-3 flex flex-wrap items-center gap-2 text-2xl text-slate-900 dark:text-slate-50">
              <b>Set</b>
              <button type="button" title="Change the field" className="rounded-lg bg-white px-2 font-semibold underline decoration-dotted underline-offset-4 dark:bg-slate-900" onClick={() => setAsking("field")}>{field?.display}</button>
              <b>=</b>
              <button type="button" title="Change the value" className="rounded-lg bg-violet-100 px-2 font-bold dark:bg-violet-500/20" onClick={() => setAsking("value")}>{money(value)}</button>
              <button type="button" title="Change" className="rounded-lg bg-white px-2 text-lg dark:bg-slate-900" onClick={() => setAsking("keep")}>{keep === "always" ? "always." : "only when the documents leave it empty."}</button>
            </p>
            {templateId && <p className="mt-2 text-xs text-slate-500">On one template only: {skill?.template_name}. Change the shipment type to cover every {stream} template.</p>}
          </div>

          <div className="mt-4 flex flex-wrap gap-6 rounded-2xl bg-slate-50 px-6 py-5 dark:bg-slate-800/60">
            <p className="flex items-center gap-3 border-slate-200 pr-6 font-bold text-slate-900 sm:border-r dark:border-slate-700 dark:text-slate-50"><Icon name="chart" className="h-6 w-6 text-violet-600" />How it was tested</p>
            <div className="min-w-0 flex-1">
              {working === "save" ? <p className="text-sm text-slate-500">Saving and testing on your recent {stream} jobs…</p>
                : test && test.testable ? <TestSummary res={test} value={money(value)} field={field?.display || "the field"} who={who === "every" ? stream : `${short(client)} – ${stream}`} keep={keep === "empty"} />
                : test && !test.testable ? <p className="text-sm text-amber-700">{test.reason}</p>
                : <p className="text-sm text-slate-500">Not tested yet.</p>}
            </div>
          </div>

          <div className="mt-4 border-b border-slate-100 pb-4 dark:border-slate-800">
            <button type="button" className="flex items-center gap-2 font-semibold text-violet-700 hover:underline dark:text-violet-300" onClick={() => setMore(!more)}>
              <Icon name="down" className={`h-4 w-4 transition ${more ? "rotate-180" : ""}`} />{more ? "Fewer options" : "More options"}</button>
            {more && <div className="mt-3 grid gap-3">
              <label className="text-sm"><span className="font-semibold text-slate-700 dark:text-slate-200">Name</span>
                <input className={`${input} mt-1`} value={title} placeholder={autoTitle} maxLength={255} onChange={(e) => setTitle(e.target.value)} /></label>
              <p className="text-xs text-slate-500">In plain words: {plain}</p>
              {test && test.testable && <TestPanel res={test} />}
            </div>}
          </div>

          <div className="mt-5 flex flex-wrap items-center gap-3">
            <label className="relative min-w-[16rem] flex-1">
              <Icon name="chat" className="pointer-events-none absolute left-4 top-1/2 h-5 w-5 -translate-y-1/2 text-slate-400" />
              <input className={`${input} pl-11`} value={sendNote} onChange={(e) => setSendNote(e.target.value)} placeholder="Why is this skill needed? (optional)" />
            </label>
            <button type="button" className={btnPrimary} disabled={!saved || !!working || sig !== savedSig} onClick={() => void send()}>
              <Icon name="check" className="h-4 w-4" />{working === "send" ? "Sending…" : head ? "Send for approval" : "Send to my admin"}</button>
            <button type="button" className={btn} disabled={!!working} onClick={() => onDone(false)}><Icon name="doc" className="h-4 w-4" />Save for later</button>
            <button type="button" className="inline-flex items-center gap-2 px-2 text-sm font-semibold text-slate-600 hover:text-rose-600 disabled:opacity-50 dark:text-slate-300" disabled={!!working} onClick={() => void drop()}>
              <Icon name="trash" className="h-4 w-4" />{saved && !editing ? "Throw away" : "Cancel"}</button>
          </div>
          <p className="mt-3 flex items-center gap-2 text-sm text-slate-500"><Icon name="info" className="h-4 w-4" />{head ? "The Cargora team approves it; only then does it fill new jobs." : "Your Tenant Admin checks it and sends it to the Cargora team."}</p>
        </>}

        {error && <p className="mt-3 text-sm text-rose-600">{error}</p>}
      </div>
    </div>
  );
}

/** The test in plain words: what would happen on the client's recent jobs. */
function TestSummary({ res, value, field, who, keep }: { res: TestResult; value: string; field: string; who: string; keep: boolean }) {
  const n = res.matched || 0;
  if (!n) return <p className="text-sm text-slate-600 dark:text-slate-300">No {who} job yet to test on - it will be checked on the next ones.</p>;
  return (
    <div className="text-sm">
      <p className="flex items-center gap-2 text-base font-semibold text-slate-900 dark:text-slate-50">
        <span className="flex h-6 w-6 items-center justify-center rounded-full bg-emerald-500 text-white"><Icon name="check" className="h-4 w-4" /></span>
        Checked on your last {n} {who} job{n === 1 ? "" : "s"}.</p>
      <ul className="mt-2 grid list-disc gap-1 pl-10 text-slate-700 dark:text-slate-200">
        {!!res.fills && <li>{res.fills} job{res.fills === 1 ? "" : "s"} with it empty would get {field} = <b>{value}</b>.</li>}
        {!!res.agrees && <li>{res.agrees} already {res.agrees === 1 ? "has" : "have"} {value}.</li>}
        {!keep && !!res.differs && <li><b className="text-rose-700 dark:text-rose-300">{res.differs}</b> show another value and would change to <b>{value}</b>.</li>}
        {keep && !!res.keeps && <li>{res.keeps} show another value - kept as the documents say.</li>}
        <li className="text-slate-500">Other clients: not changed. Nothing was changed now.</li>
      </ul>
    </div>
  );
}
