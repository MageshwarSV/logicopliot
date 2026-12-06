import type { ReactNode } from "react";

/** What a page or card shows when there is nothing yet: an icon, one line saying why, and the
 *  one action that fixes it (design system). */
export function EmptyState({ icon, title, text, action }: {
  icon?: ReactNode;
  title: string;
  text?: ReactNode;
  action?: ReactNode;
}) {
  return (
    <div className="flex flex-col items-center justify-center gap-2 px-6 py-14 text-center">
      {icon && <span className="mb-1 flex h-12 w-12 items-center justify-center rounded-full bg-brand-50 text-brand-600 [&>svg]:h-6 [&>svg]:w-6">{icon}</span>}
      <p className="text-base font-semibold text-ink">{title}</p>
      {text && <p className="max-w-md text-sm text-slate-500">{text}</p>}
      {action && <div className="mt-2">{action}</div>}
    </div>
  );
}
