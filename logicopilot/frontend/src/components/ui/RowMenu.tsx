import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { MoreVertical } from "lucide-react";

export interface RowMenuItem {
  label: string;
  onSelect: () => void;
  danger?: boolean;
  disabled?: boolean;
}

const MENU_WIDTH = 176;

/** The three-dots menu at the end of a list row: the less used actions of that row, so only the
 *  main one stays as a button. Drawn into document.body, so a Card or a scrolling table around
 *  the row never cuts it off. Closes on a choice, Escape, a click outside or a scroll. */
export function RowMenu({ label, items }: { label: string; items: RowMenuItem[] }) {
  const [open, setOpen] = useState(false);
  const [pos, setPos] = useState({ top: 0, left: 0 });
  const buttonRef = useRef<HTMLButtonElement>(null);
  const menuRef = useRef<HTMLDivElement>(null);

  useLayoutEffect(() => {
    if (!open || !buttonRef.current || !menuRef.current) return;
    const b = buttonRef.current.getBoundingClientRect();
    const height = menuRef.current.offsetHeight;
    // Opens upwards when there is no room below the button.
    const below = b.bottom + 4 + height <= window.innerHeight;
    setPos({ top: below ? b.bottom + 4 : Math.max(4, b.top - 4 - height), left: Math.max(4, b.right - MENU_WIDTH) });
    menuRef.current.querySelector<HTMLButtonElement>("button:not(:disabled)")?.focus({ preventScroll: true });
  }, [open]);

  useEffect(() => {
    if (!open) return;
    const close = () => setOpen(false);
    const onPointer = (e: PointerEvent) => {
      const t = e.target as Node;
      if (!menuRef.current?.contains(t) && !buttonRef.current?.contains(t)) close();
    };
    document.addEventListener("pointerdown", onPointer);
    window.addEventListener("scroll", close, true);
    window.addEventListener("resize", close);
    return () => {
      document.removeEventListener("pointerdown", onPointer);
      window.removeEventListener("scroll", close, true);
      window.removeEventListener("resize", close);
    };
  }, [open]);

  function onMenuKey(e: React.KeyboardEvent) {
    if (e.key === "Escape" || e.key === "Tab") {
      e.preventDefault();
      setOpen(false);
      buttonRef.current?.focus();
      return;
    }
    if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
    e.preventDefault();
    const all = [...(menuRef.current?.querySelectorAll<HTMLButtonElement>("button:not(:disabled)") ?? [])];
    const at = all.indexOf(document.activeElement as HTMLButtonElement);
    all[(at + (e.key === "ArrowDown" ? 1 : all.length - 1)) % all.length]?.focus();
  }

  return (
    <>
      <button ref={buttonRef} type="button" aria-label={label} aria-haspopup="menu" aria-expanded={open}
        onClick={() => setOpen((o) => !o)}
        className="inline-flex h-8 w-8 items-center justify-center rounded-lg text-slate-500 transition-colors hover:bg-slate-100 hover:text-ink">
        <MoreVertical size={16} strokeWidth={1.75} />
      </button>
      {open && createPortal(
        <div ref={menuRef} role="menu" aria-label={label} onKeyDown={onMenuKey}
          className="z-50 w-44 rounded-xl border border-slate-200 bg-white p-1 shadow-lg"
          style={{ position: "fixed", top: pos.top, left: pos.left }}>
          {items.map((i) => (
            <button key={i.label} type="button" role="menuitem" disabled={i.disabled}
              onClick={() => { setOpen(false); i.onSelect(); }}
              className={`block w-full rounded-lg px-3 py-2 text-left text-sm outline-none transition-colors disabled:cursor-not-allowed disabled:opacity-50 ${i.danger
                ? "text-rose-600 hover:bg-rose-50 focus:bg-rose-50"
                : "text-slate-700 hover:bg-slate-50 focus:bg-slate-50"}`}>
              {i.label}
            </button>
          ))}
        </div>,
        document.body,
      )}
    </>
  );
}
