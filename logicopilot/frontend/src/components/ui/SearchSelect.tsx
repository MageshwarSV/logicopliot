import { useEffect, useId, useMemo, useRef, useState } from "react";
import { ChevronDown, Search, X } from "lucide-react";

export interface SearchOption {
  value: string;
  label: string;
  /** Small grey text under the label - e.g. "89 jobs" or the screen a field is on. */
  hint?: string;
  /** Options with the same group are listed together under that heading. */
  group?: string;
}

interface SearchSelectProps {
  label: string;
  value: string;
  options: SearchOption[];
  onChange: (value: string) => void;
  placeholder?: string;
  /** Called (debounce it yourself if needed) as the person types - for options searched on the server. */
  onQuery?: (q: string) => void;
  /** Keep what was typed even when it is not one of the options (a new client name, a branch). */
  allowFree?: boolean;
  emptyText?: string;
  disabled?: boolean;
  /** The small label and height of a FilterField, to stand in a filter row. */
  compact?: boolean;
}

/** A labelled box you type into to search a long list, then pick one (light mode only, styled like
 *  Input). Matches every word typed, in the label, hint or group. Arrow keys + Enter pick; Escape closes. */
export function SearchSelect({
  label, value, options, onChange, placeholder, onQuery, allowFree = false, emptyText = "Nothing found", disabled, compact = false,
}: SearchSelectProps) {
  const id = useId();
  const box = useRef<HTMLDivElement>(null);
  const [open, setOpen] = useState(false);
  const [q, setQ] = useState("");
  const [hi, setHi] = useState(0);
  const chosen = options.find((o) => o.value === value);
  const shown = open ? q : (chosen?.label ?? value);

  const list = useMemo(() => {
    const words = q.toLowerCase().split(/\s+/).filter(Boolean);
    return options.filter((o) => {
      const text = `${o.label} ${o.hint ?? ""} ${o.group ?? ""} ${o.value}`.toLowerCase();
      return words.every((w) => text.includes(w));
    }).slice(0, 200);
  }, [options, q]);

  useEffect(() => {
    if (!open) return;
    const close = (e: MouseEvent) => { if (box.current && !box.current.contains(e.target as Node)) finish(); };
    document.addEventListener("mousedown", close);
    return () => document.removeEventListener("mousedown", close);
  });

  function finish() {
    if (allowFree && q.trim() && q.trim() !== (chosen?.label ?? value)) onChange(q.trim());
    setOpen(false);
  }
  function pick(o: SearchOption) {
    onChange(o.value);
    setQ("");
    setOpen(false);
  }
  function type(text: string) {
    setQ(text);
    setHi(0);
    setOpen(true);
    onQuery?.(text);
  }

  let lastGroup: string | undefined;
  return (
    <div className="flex flex-col gap-1.5" ref={box}>
      <label htmlFor={id} className={compact ? "text-xs font-medium text-slate-600" : "text-sm font-medium text-slate-700"}>{label}</label>
      <div className="relative w-full">
        <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
        <input
          id={id}
          role="combobox"
          aria-expanded={open}
          autoComplete="off"
          disabled={disabled}
          className={`${compact ? "py-2" : "py-2.5"} w-full rounded-lg border border-slate-200 bg-white pl-9 pr-16 text-sm text-slate-900 placeholder:text-slate-400 outline-none transition-shadow focus:border-brand-500 focus:ring-2 focus:ring-brand-500/30 disabled:bg-slate-50`}
          placeholder={open && (chosen?.label || value) ? (chosen?.label ?? value) : placeholder}
          value={shown}
          onFocus={() => { setQ(""); setOpen(true); onQuery?.(""); }}
          onChange={(e) => type(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "ArrowDown") { e.preventDefault(); setOpen(true); setHi((h) => Math.min(h + 1, list.length - 1)); }
            else if (e.key === "ArrowUp") { e.preventDefault(); setHi((h) => Math.max(h - 1, 0)); }
            else if (e.key === "Enter") { e.preventDefault(); if (list[hi]) pick(list[hi]); else finish(); }
            else if (e.key === "Escape") { setQ(""); setOpen(false); }
          }}
        />
        <div className="absolute inset-y-0 right-2 flex items-center gap-1 text-slate-400">
          {value && !disabled && (
            <button type="button" aria-label={`Clear ${label}`} className="rounded p-1 hover:text-slate-600"
              onClick={() => { onChange(""); setQ(""); }}>
              <X className="h-3.5 w-3.5" />
            </button>
          )}
          <ChevronDown className="h-4 w-4" />
        </div>
        {open && (
          <div className="absolute z-30 mt-1 max-h-72 w-full overflow-auto rounded-lg border border-slate-200 bg-white py-1 shadow-lg" role="listbox">
            {list.length === 0 && (
              <p className="px-3 py-2 text-sm text-slate-500">
                {allowFree && q.trim() ? `Press Enter to use "${q.trim()}"` : emptyText}
              </p>
            )}
            {list.map((o, i) => {
              const head = o.group && o.group !== lastGroup ? o.group : null;
              lastGroup = o.group;
              return (
                <div key={`${o.group ?? ""}|${o.value}`}>
                  {head && <p className="px-3 pb-1 pt-2 text-[11px] font-semibold uppercase tracking-wide text-slate-500">{head}</p>}
                  <div
                    role="option"
                    aria-selected={o.value === value}
                    className={`cursor-pointer px-3 py-2 text-sm ${i === hi ? "bg-brand-50" : ""} ${o.value === value ? "font-semibold text-brand-700" : "text-slate-900"}`}
                    onMouseEnter={() => setHi(i)}
                    onMouseDown={(e) => { e.preventDefault(); pick(o); }}
                  >
                    {o.label}
                    {o.hint && <span className="block text-xs font-normal text-slate-500">{o.hint}</span>}
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </div>
    </div>
  );
}
