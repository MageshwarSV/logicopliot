import { Fragment, type ComponentType } from "react";
import { createPortal } from "react-dom";
import {
  ArrowRight, Bell, Check, CircleCheck, Eye, FileText, Filter, Layers, Mail, MousePointerClick, Printer, Search,
  Settings, Sparkles, SquarePlus, Table2, TextPen, Trash2, X, Zap,
} from "lucide-react";
import type { Announcement } from "../api/announcements";
import { Button } from "./ui/Button";

/**
 * How an announcement file's text is drawn (format: docs/announcements/README.md).
 *  - Text before the first "### " line: the "how to find it" note.
 *  - "### icon | Title" + lines: one feature card ("add+delete" for two icons).
 *  - Inside a line: **bold**, [[Blue button]], [(Outline button)].
 *  - "- " lines: bullets.
 */

type Tone = "emerald" | "brand" | "violet" | "accent" | "rose" | "cyan" | "amber" | "slate";
const TILE: Record<Tone, string> = {
  emerald: "bg-emerald-50 text-emerald-600",
  brand: "bg-brand-50 text-brand-600",
  violet: "bg-violet-50 text-violet-600",
  accent: "bg-accent-50 text-accent-500",
  rose: "bg-rose-50 text-rose-600",
  cyan: "bg-cyan-50 text-cyan-600",
  amber: "bg-amber-50 text-amber-600",
  slate: "bg-slate-100 text-slate-600",
};
type Icon = ComponentType<{ className?: string }>;
const ICONS: Record<string, [Icon, Tone]> = {
  table: [Table2, "emerald"],
  bulk: [TextPen, "brand"],
  apply: [CircleCheck, "violet"],
  add: [SquarePlus, "accent"],
  delete: [Trash2, "rose"],
  layers: [Layers, "violet"],
  click: [MousePointerClick, "brand"],
  speed: [Zap, "amber"],
  eye: [Eye, "emerald"],
  print: [Printer, "slate"],
  bell: [Bell, "amber"],
  mail: [Mail, "cyan"],
  settings: [Settings, "slate"],
  search: [Search, "cyan"],
  filter: [Filter, "cyan"],
  file: [FileText, "brand"],
  new: [Sparkles, "accent"],
};
function iconOf(name: string): [Icon, Tone] {
  return ICONS[name.trim().toLowerCase()] ?? ICONS.new;
}

export function when(d: string): string {
  const dt = new Date(`${d}T00:00:00`);
  return Number.isNaN(dt.getTime()) ? d : dt.toLocaleDateString("en-IN", { day: "numeric", month: "short" });
}

/** **bold**, [[Blue button]], [(Outline button)] inside a line. */
export function Inline({ text }: { text: string }) {
  const parts = text.split(/(\*\*[^*]+\*\*|\[\[[^\]]+\]\]|\[\([^)]+\)\])/g);
  return (
    <>
      {parts.map((p, i) => {
        if (/^\*\*[^*]+\*\*$/.test(p)) return <strong key={i} className="font-semibold text-slate-800">{p.slice(2, -2)}</strong>;
        if (/^\[\[[^\]]+\]\]$/.test(p))
          return (
            <span key={i} className="mx-0.5 inline-flex items-center gap-1 rounded-lg bg-brand-600 px-2.5 py-0.5 font-semibold text-white shadow-sm">
              {p.slice(2, -2)}
            </span>
          );
        if (/^\[\([^)]+\)\]$/.test(p))
          return (
            <span key={i} className="mx-0.5 inline-flex items-center gap-1 rounded-lg border border-slate-300 bg-white px-2.5 py-0.5 font-semibold text-slate-700">
              <Check className="h-3.5 w-3.5" /> {p.slice(2, -2)}
            </span>
          );
        return <Fragment key={i}>{p}</Fragment>;
      })}
    </>
  );
}

function Lines({ lines }: { lines: string[] }) {
  const blocks: { bullets: boolean; lines: string[] }[] = [];
  for (const line of lines) {
    const bullet = /^[-*]\s+/.test(line);
    const clean = line.replace(/^[-*]\s+/, "");
    const last = blocks[blocks.length - 1];
    if (last && last.bullets === bullet) last.lines.push(clean);
    else blocks.push({ bullets: bullet, lines: [clean] });
  }
  return (
    <>
      {blocks.map((b, i) =>
        b.bullets ? (
          <ul key={i} className="list-disc space-y-1 pl-5">
            {b.lines.map((l, j) => <li key={j}><Inline text={l} /></li>)}
          </ul>
        ) : (
          b.lines.map((l, j) => <p key={`${i}-${j}`}><Inline text={l} /></p>)
        ),
      )}
    </>
  );
}

interface Card { icons: string[]; title: string; lines: string[] }

export function parse(body: string): { intro: string[]; cards: Card[] } {
  const intro: string[] = [];
  const cards: Card[] = [];
  for (const raw of body.split("\n")) {
    const line = raw.trim();
    if (!line) continue;
    const h = line.match(/^###\s+(?:([a-z+\s]+)\|\s*)?(.+)$/i);
    if (h) {
      cards.push({ icons: (h[1] ?? "new").split("+").map((s) => s.trim()).filter(Boolean), title: h[2].trim(), lines: [] });
      continue;
    }
    if (cards.length) cards[cards.length - 1].lines.push(line);
    else intro.push(line);
  }
  return { intro, cards };
}

export function Picture({ name, title, className = "" }: { name: string; title: string; className?: string }) {
  if (!name) return null;
  const src = `/whats-new/${encodeURIComponent(name)}`;
  return (
    <a href={src} target="_blank" rel="noreferrer" title="Open the picture full size" className="block">
      <img
        src={src}
        alt={title}
        className={`w-full rounded-xl border border-slate-200 bg-white shadow-sm ${className}`}
        onError={(e) => { e.currentTarget.style.display = "none"; }}
      />
    </a>
  );
}

function Tiles({ icons, size = "md" }: { icons: string[]; size?: "sm" | "md" }) {
  const box = size === "md" ? "h-12 w-12 rounded-xl" : "h-8 w-8 rounded-lg";
  const ic = size === "md" ? "h-6 w-6" : "h-4 w-4";
  return (
    <div className="flex shrink-0 gap-1">
      {icons.map((n, i) => {
        const [I, tone] = iconOf(n);
        return (
          <div key={i} className={`flex items-center justify-center ${box} ${TILE[tone]}`}>
            <I className={ic} />
          </div>
        );
      })}
    </div>
  );
}

/** An announcement in the header list - the same parts, smaller. */
export function ListEntry({ a }: { a: Announcement }) {
  const { intro, cards } = parse(a.body);
  return (
    <div className="space-y-2 text-sm leading-relaxed text-slate-600">
      {intro.length > 0 && <div className="space-y-1"><Lines lines={intro} /></div>}
      {cards.map((c, i) => (
        <div key={i} className="flex gap-2.5">
          <Tiles icons={c.icons.slice(0, 1)} size="sm" />
          <div className="min-w-0">
            <p className="font-semibold text-slate-800">{c.title}</p>
            <Lines lines={c.lines} />
          </div>
        </div>
      ))}
    </div>
  );
}

/** The one-time popup for a major announcement. */
export function AnnouncementPopup({ a, onClose, onShowMe }: { a: Announcement; onClose: () => void; onShowMe?: () => void }) {
  const { intro, cards } = parse(a.body);
  const [HeadIcon] = iconOf(a.icon || "new");
  return createPortal(
    <div className="fixed inset-0 z-50 flex items-start justify-center p-4 sm:items-center">
      <div className="absolute inset-0 bg-slate-900/50 backdrop-blur-sm" onClick={onClose} aria-hidden="true" />
      <div className="relative flex max-h-[calc(100vh-2rem)] w-full max-w-2xl flex-col overflow-hidden rounded-3xl bg-white shadow-2xl">
        <div className="relative flex shrink-0 items-center gap-4 overflow-hidden bg-gradient-to-r from-brand-700 via-brand-600 to-brand-500 px-6 py-5 text-white">
          <div className="pointer-events-none absolute -right-16 -top-20 h-56 w-56 rounded-full bg-cyan-400/30 blur-2xl" />
          <div className="relative flex h-14 w-14 shrink-0 items-center justify-center rounded-2xl bg-white/15 ring-1 ring-white/30">
            <HeadIcon className="h-7 w-7" />
          </div>
          <div className="relative min-w-0 flex-1">
            <h2 className="text-2xl font-bold leading-tight">{a.title}</h2>
            {a.subtitle && <p className="mt-0.5 text-base text-brand-50">{a.subtitle}</p>}
          </div>
          <button type="button" onClick={onClose} aria-label="Close" className="relative rounded-lg p-1.5 text-white/90 hover:bg-white/15">
            <X className="h-6 w-6" />
          </button>
        </div>

        <div className="min-h-0 flex-1 space-y-4 overflow-y-auto bg-slate-50 px-6 py-5">
          <span className="inline-flex items-center gap-2 rounded-full bg-accent-50 px-3 py-1 text-sm font-bold uppercase tracking-wide text-accent-600">
            <Sparkles className="h-4 w-4" /> What's New · {when(a.date)}
          </span>
          <Picture name={a.image} title={a.title} />
          {intro.length > 0 && (
            <div className="flex items-start gap-3 rounded-2xl border border-brand-100 bg-brand-50 px-4 py-3 text-base leading-relaxed text-slate-700">
              <MousePointerClick className="mt-0.5 h-6 w-6 shrink-0 text-brand-600" />
              <div className="space-y-1"><Lines lines={intro} /></div>
            </div>
          )}
          {cards.map((c, i) => (
            <div key={i} className="flex items-start gap-4 rounded-2xl border border-slate-200 bg-white px-4 py-3.5 shadow-sm">
              <Tiles icons={c.icons} />
              <div className="min-w-0 space-y-1 text-sm leading-relaxed text-slate-600">
                <p className="text-base font-bold text-slate-900">{c.title}</p>
                <Lines lines={c.lines} />
              </div>
            </div>
          ))}
        </div>

        <div className="flex shrink-0 justify-end gap-2 border-t border-slate-200 bg-white px-6 py-3">
          {onShowMe ? (
            <>
              <Button variant="secondary" onClick={onClose}>Got it</Button>
              <Button onClick={onShowMe}>Show me <ArrowRight className="h-4 w-4" /></Button>
            </>
          ) : (
            <Button onClick={onClose}>Got it</Button>
          )}
        </div>
      </div>
    </div>,
    document.body,
  );
}
