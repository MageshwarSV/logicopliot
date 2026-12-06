import type { ReactNode } from "react";

/** A card or section heading: a Lucide icon in the primary colour, the title, and optional
 *  actions on the right (design system). */
export function SectionHeading({ icon, title, actions, className = "mb-3" }: {
  icon?: ReactNode;
  title: ReactNode;
  actions?: ReactNode;
  className?: string;
}) {
  return (
    <div className={`flex items-center justify-between gap-3 ${className}`}>
      <h3 className="flex items-center gap-2 text-base font-semibold text-ink">
        {icon && <span className="text-brand-600 [&>svg]:h-5 [&>svg]:w-5">{icon}</span>}
        {title}
      </h3>
      {actions && <div className="flex items-center gap-2">{actions}</div>}
    </div>
  );
}
