/** Menu styles for a module's own menu inside AppShell's coloured sidebar (AppShell `menu` prop) -
 *  the same look as the role menus, so every portal's sidebar reads the same (design system). */
export const sideLink = (active: boolean) =>
  `flex w-full items-center gap-2.5 rounded-xl px-3 py-2.5 text-left text-sm transition ${active
    ? "bg-white/20 font-semibold text-white shadow-sm"
    : "font-medium text-white/85 hover:bg-white/10 hover:text-white"}`;

export const sideSubLink = (active: boolean) =>
  `ml-7 flex w-[calc(100%-1.75rem)] items-center gap-2 rounded-lg px-3 py-1.5 text-left text-[13px] transition ${active
    ? "bg-white/15 font-semibold text-white"
    : "text-white/80 hover:bg-white/10 hover:text-white"}`;

export const sideHead = "px-3 pb-1 pt-4 text-xs font-semibold uppercase tracking-wider text-white/60";

/** A count on a menu item; `alert` = something waits for this person (amber). */
export const sideCount = (alert = false) =>
  `rounded-full px-1.5 text-xs font-semibold tabular-nums ${alert ? "bg-amber-400 text-amber-950" : "bg-white/15 text-white/80"}`;
