/** Building blocks for the sales portal (pages/sales/SalesPortal.tsx): colours, badges, cards, the
 * bottom sheet used for every form, and the few icons the shared icon set does not have.
 * Purple = the main action, green = a good outcome, soft grey = secondary. */
import { type ReactNode, type SVGProps, useEffect, useState } from "react";
import { Drawer } from "vaul";
import type { Stage } from "../../api/sales";

// ------------------------------------------------------------------ look

export const STAGE_LABEL: Record<Stage, string> = {
  new: "New", called: "Called", qualified: "Qualified", appointment: "Meeting booked",
  demo: "Demo done", pilot: "Pilot", won: "Won", lost: "Lost",
};
const STAGE_CLS: Record<Stage, string> = {
  new: "bg-slate-100 text-slate-700", called: "bg-sky-50 text-sky-700", qualified: "bg-indigo-50 text-indigo-700",
  appointment: "bg-violet-50 text-violet-700", demo: "bg-fuchsia-50 text-fuchsia-700", pilot: "bg-teal-50 text-teal-700",
  won: "bg-emerald-50 text-emerald-700", lost: "bg-rose-50 text-rose-700",
};
const TEMP_CLS: Record<string, string> = {
  hot: "bg-rose-50 text-rose-600", warm: "bg-amber-50 text-amber-700", cold: "bg-sky-50 text-sky-700",
};

export const cx = (...c: (string | false | null | undefined)[]) => c.filter(Boolean).join(" ");
export const inputCls =
  "w-full rounded-xl border border-slate-200 bg-white px-3.5 py-3 text-base text-slate-900 placeholder:text-slate-400 focus:border-violet-500 focus:outline-none focus:ring-2 focus:ring-violet-100";
export const labelCls = "mb-1.5 block text-sm font-medium text-slate-700";
const btnBase = "inline-flex min-h-12 items-center justify-center gap-2 rounded-xl px-4 text-[15px] font-semibold transition disabled:opacity-50";
export const btnPrimary = `${btnBase} bg-violet-600 text-white shadow-sm hover:bg-violet-700 active:bg-violet-800`;
export const btnGood = `${btnBase} bg-emerald-50 text-emerald-700 hover:bg-emerald-100`;
export const btnBad = `${btnBase} bg-rose-50 text-rose-600 hover:bg-rose-100`;
export const btnSoft = `${btnBase} bg-slate-100 text-slate-800 hover:bg-slate-200`;
export const btnOutline = `${btnBase} border border-slate-200 bg-white text-slate-800 hover:bg-slate-50`;

/** ₹6.8 L / ₹1.2 Cr / ₹11,250 - the Indian way of saying money. */
export function money(n: number): string {
  if (n >= 1e7) return `₹${(n / 1e7).toFixed(n >= 1e8 ? 0 : 1)} Cr`;
  if (n >= 1e5) return `₹${(n / 1e5).toFixed(n >= 1e6 ? 0 : 1)} L`;
  return `₹${Math.round(n).toLocaleString("en-IN")}`;
}

export function StageBadge({ stage }: { stage: Stage }) {
  return <span className={cx("inline-flex items-center rounded-full px-2.5 py-0.5 text-xs font-semibold", STAGE_CLS[stage])}>{STAGE_LABEL[stage]}</span>;
}
export function TempBadge({ temp }: { temp: string }) {
  if (!temp) return null;
  return <span className={cx("inline-flex items-center rounded-md px-2 py-0.5 text-xs font-semibold capitalize", TEMP_CLS[temp])}>{temp}</span>;
}

export function Card({ children, className, title, action }: { children: ReactNode; className?: string; title?: ReactNode; action?: ReactNode }) {
  return (
    <section className={cx("rounded-2xl border border-slate-100 bg-white p-4 shadow-[0_1px_3px_rgba(15,23,42,0.06)]", className)}>
      {(title || action) && (
        <div className="mb-3 flex items-center justify-between gap-3">
          {title && <h2 className="text-base font-semibold text-slate-900">{title}</h2>}
          {action}
        </div>
      )}
      {children}
    </section>
  );
}

export function PageTitle({ title, sub, right }: { title: string; sub?: string; right?: ReactNode }) {
  return (
    <div className="mb-4 flex items-start justify-between gap-3">
      <div className="min-w-0">
        <h1 className="text-2xl font-bold tracking-tight text-slate-900">{title}</h1>
        {sub && <p className="mt-0.5 text-sm text-slate-500">{sub}</p>}
      </div>
      {right}
    </div>
  );
}

export function Chip({ active, onClick, children }: { active: boolean; onClick: () => void; children: ReactNode }) {
  return (
    <button type="button" onClick={onClick}
            className={cx("inline-flex h-10 shrink-0 items-center rounded-full px-4 text-sm font-medium transition",
              active ? "bg-violet-600 text-white shadow-sm" : "border border-slate-200 bg-white text-slate-700 hover:bg-slate-50")}>
      {children}
    </button>
  );
}

export function ErrorLine({ msg }: { msg: string | null }) {
  return msg ? <p className="rounded-xl bg-rose-50 px-4 py-3 text-sm text-rose-700">{msg}</p> : null;
}
export function Loading() {
  return (
    <div className="space-y-3 py-2" aria-label="Loading">
      {[0, 1, 2].map((i) => <div key={i} className="h-20 animate-pulse rounded-2xl bg-slate-100" />)}
    </div>
  );
}
export function Empty({ children }: { children: ReactNode }) {
  return <p className="rounded-xl bg-slate-50 px-4 py-5 text-center text-sm text-slate-500">{children}</p>;
}

function useIsPhone(): boolean {
  const q = "(max-width: 639px)";
  const [phone, setPhone] = useState(() => typeof window !== "undefined" && window.matchMedia(q).matches);
  useEffect(() => {
    const m = window.matchMedia(q);
    const f = () => setPhone(m.matches);
    m.addEventListener("change", f);
    return () => m.removeEventListener("change", f);
  }, []);
  return phone;
}

/** A form that slides up from the bottom on a phone (Vaul: swipe down to close) and sits in the
 * middle on a tablet / desktop. Same props everywhere it is used. */
export function Sheet({ open, onClose, title, children }: { open: boolean; onClose: () => void; title: string; children: ReactNode }) {
  const phone = useIsPhone();
  const head = (Title: (p: { className: string; children: ReactNode }) => ReactNode) => (
    <div className="mb-4 flex items-center justify-between gap-3">
      <Title className="text-lg font-semibold text-slate-900">{title}</Title>
      <button type="button" onClick={onClose} className="grid h-10 w-10 place-items-center rounded-full text-slate-500 hover:bg-slate-100" aria-label="Close">
        <XIcon />
      </button>
    </div>
  );
  if (phone) {
    return (
      <Drawer.Root open={open} onOpenChange={(o) => { if (!o) onClose(); }} repositionInputs={false}>
        <Drawer.Portal>
          <Drawer.Overlay className="fixed inset-0 z-50 bg-slate-900/40" />
          <Drawer.Content aria-describedby={undefined}
                          className="fixed inset-x-0 bottom-0 z-50 flex max-h-[92dvh] flex-col rounded-t-3xl bg-white outline-none">
            <div className="mx-auto mt-3 h-1.5 w-10 shrink-0 rounded-full bg-slate-200" />
            <div className="overflow-y-auto px-5 pb-[calc(1.25rem+env(safe-area-inset-bottom))] pt-3">
              {head(({ className, children: c }) => <Drawer.Title className={className}>{c}</Drawer.Title>)}
              {children}
            </div>
          </Drawer.Content>
        </Drawer.Portal>
      </Drawer.Root>
    );
  }
  return <CenterSheet open={open} onClose={onClose} title={title}>{head(({ className, children: c }) => <h2 className={className}>{c}</h2>)}{children}</CenterSheet>;
}

function CenterSheet({ open, onClose, title, children }: { open: boolean; onClose: () => void; title: string; children: ReactNode }) {
  useEffect(() => {
    if (!open) return;
    const esc = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", esc);
    const prev = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => { window.removeEventListener("keydown", esc); document.body.style.overflow = prev; };
  }, [open, onClose]);
  if (!open) return null;
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4" role="dialog" aria-modal="true" aria-label={title}>
      <button type="button" aria-label="Close" className="absolute inset-0 bg-slate-900/40" onClick={onClose} />
      <div className="relative max-h-[90dvh] w-full max-w-lg overflow-y-auto rounded-3xl bg-white p-5 shadow-xl">{children}</div>
    </div>
  );
}

// ------------------------------------------------------------------ icons (24x24 outline, currentColor)

function I({ children, className = "h-5 w-5", ...rest }: SVGProps<SVGSVGElement>) {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.9} strokeLinecap="round" strokeLinejoin="round" className={className} aria-hidden="true" {...rest}>
      {children}
    </svg>
  );
}
type P = SVGProps<SVGSVGElement>;
export const PhoneIcon = (p: P) => <I {...p}><path d="M5 4h3l2 5-2.5 1.5a11 11 0 0 0 6 6L15 14l5 2v3a2 2 0 0 1-2 2A16 16 0 0 1 3 6a2 2 0 0 1 2-2" /></I>;
export const WhatsAppIcon = (p: P) => <I {...p}><path d="M3.5 20.5l1.3-4.2A8.5 8.5 0 1 1 8 19.4z" /><path d="M9 8.5c0 3.5 3 6.5 6.5 6.5l1-1.5-2-1-1 .8a5 5 0 0 1-2.3-2.3l.8-1-1-2z" /></I>;
export const HomeIcon = (p: P) => <I {...p}><path d="M3 11l9-7 9 7" /><path d="M5 10v10h5v-6h4v6h5V10" /></I>;
export const ListIcon = (p: P) => <I {...p}><path d="M8 6h13M8 12h13M8 18h13M3.5 6h.01M3.5 12h.01M3.5 18h.01" /></I>;
export const CalIcon = (p: P) => <I {...p}><rect x="3" y="5" width="18" height="16" rx="2" /><path d="M16 3v4M8 3v4M3 10h18" /></I>;
export const ChartIcon = (p: P) => <I {...p}><path d="M4 20V10M10 20V4M16 20v-7M21 20H3" /></I>;
export const BoardIcon = (p: P) => <I {...p}><rect x="3" y="4" width="5" height="16" rx="1.5" /><rect x="10" y="4" width="5" height="11" rx="1.5" /><rect x="17" y="4" width="4" height="7" rx="1.5" /></I>;
export const UploadIcon = (p: P) => <I {...p}><path d="M12 16V4M7 9l5-5 5 5M4 20h16" /></I>;
export const PlusIcon = (p: P) => <I {...p}><path d="M12 5v14M5 12h14" /></I>;
export const ChevronRight = (p: P) => <I {...p}><path d="M9 6l6 6-6 6" /></I>;
export const ArrowLeft = (p: P) => <I {...p}><path d="M19 12H5M11 6l-6 6 6 6" /></I>;
export const SearchIcon = (p: P) => <I {...p}><circle cx="11" cy="11" r="7" /><path d="M20 20l-3.5-3.5" /></I>;
export const PinIcon = (p: P) => <I {...p}><path d="M12 21s-7-6.2-7-11a7 7 0 1 1 14 0c0 4.8-7 11-7 11z" /><circle cx="12" cy="10" r="2.5" /></I>;
export const UsersIcon = (p: P) => <I {...p}><circle cx="9" cy="8" r="3.5" /><path d="M2.5 20a6.5 6.5 0 0 1 13 0M16 4.5a3.5 3.5 0 0 1 0 7M18 14a6 6 0 0 1 3.5 6" /></I>;
export const AlarmIcon = (p: P) => <I {...p}><circle cx="12" cy="13" r="7.5" /><path d="M12 9.5V13l2.5 2M4 4l3-2M20 4l-3-2" /></I>;
export const SparkIcon = (p: P) => <I {...p}><path d="M12 3v4M12 17v4M3 12h4M17 12h4M6 6l2.5 2.5M15.5 15.5L18 18M6 18l2.5-2.5M15.5 8.5L18 6" /></I>;
export const TrophyIcon = (p: P) => <I {...p}><path d="M8 4h8v5a4 4 0 0 1-8 0zM8 6H4a3 3 0 0 0 4 4M16 6h4a3 3 0 0 1-4 4M12 13v4M8 21h8M9 17h6" /></I>;
export const WalletIcon = (p: P) => <I {...p}><rect x="3" y="6" width="18" height="14" rx="2.5" /><path d="M3 10h18M16 15h2M7 3h10" /></I>;
export const CheckIcon = (p: P) => <I {...p}><path d="M5 12.5l4.5 4.5L19 7" /></I>;
export const XIcon = (p: P) => <I {...p}><path d="M6 6l12 12M18 6L6 18" /></I>;
export const PencilIcon = (p: P) => <I {...p}><path d="M4 20h4L19 9l-4-4L4 16zM13.5 6.5l4 4" /></I>;
export const NoteIcon = (p: P) => <I {...p}><path d="M5 4h14v12l-4 4H5z" /><path d="M15 20v-4h4M8 9h8M8 13h5" /></I>;
export const LogoutIcon = (p: P) => <I {...p}><path d="M15 4h4v16h-4M10 8l-4 4 4 4M6 12h10" /></I>;
export const BriefIcon = (p: P) => <I {...p}><rect x="3" y="7" width="18" height="13" rx="2" /><path d="M9 7V5h6v2M3 12h18" /></I>;
export const PlaneIcon = (p: P) => <I {...p}><path d="M10.5 13.5L3 11l1.5-1.5 8 1 4-4.5a2 2 0 0 1 3 3L15 13l1 8-1.5 1.5-2.5-7.5-3 3v2.5L7.5 22 6 18l-4-1.5L3.5 15H6z" /></I>;
export const BarsIcon = (p: P) => <I {...p}><path d="M5 20v-6M10 20V9M15 20v-9M20 20V5" /></I>;
export const MonitorIcon = (p: P) => <I {...p}><rect x="3" y="4" width="18" height="12" rx="2" /><path d="M8 20h8M12 16v4" /></I>;
export const BellIcon = (p: P) => <I {...p}><path d="M6 16V11a6 6 0 0 1 12 0v5l1.5 2h-15z" /><path d="M10 20.5a2 2 0 0 0 4 0" /></I>;
export const StarIcon = (p: P) => <I {...p}><path d="M12 3.5l2.6 5.3 5.9.9-4.25 4.1 1 5.8L12 16.9l-5.25 2.7 1-5.8L3.5 9.7l5.9-.9z" /></I>;
export const TargetIcon = (p: P) => <I {...p}><circle cx="12" cy="12" r="8.5" /><circle cx="12" cy="12" r="5" /><circle cx="12" cy="12" r="1.5" /></I>;
export const PersonIcon = (p: P) => <I {...p}><circle cx="12" cy="8" r="4" /><path d="M4 21a8 8 0 0 1 16 0" /></I>;

export function Logo({ className = "h-8 w-8" }: { className?: string }) {
  return (
    <svg viewBox="0 0 32 32" className={className} aria-hidden="true">
      <path d="M13 3h6l11 26h-6.5l-2.2-5.5H10.7L8.5 29H2z" fill="#7c3aed" />
      <path d="M12.6 18.5h6.8L16 9.8z" fill="#fff" />
    </svg>
  );
}
