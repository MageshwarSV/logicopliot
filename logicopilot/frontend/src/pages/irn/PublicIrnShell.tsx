import type { ReactNode } from "react";
import { BrandLogo } from "../../components/BrandLogo";
import { sideLink } from "../../components/sideNav";
import { PORTAL_DEFAULT, shade } from "../../utils/portal";

const COLOUR = PORTAL_DEFAULT.operations;

/** Visual-only shell shared by the two standalone IRN Pending pages - the same sidebar +
 *  sticky header layout the real AppShell uses, hand-rolled here on purpose rather than
 *  imported: AppShell's rail carries live links to /operator, /jobs, etc. and a "Log out"
 *  button, all of which assume a real logged-in session. A visitor on this page never has
 *  one, so none of that belongs here - just the look. */
export function PublicIrnShell({
  title,
  subtitle,
  children,
}: {
  title: string;
  subtitle?: ReactNode;
  children?: ReactNode;
}) {
  return (
    <div className="flex h-svh overflow-hidden bg-slate-50">
      {/* No login here, so no saved colours: the Operations default (design system). */}
      <aside className="flex h-svh w-64 shrink-0 flex-col text-white"
        style={{ background: `linear-gradient(180deg, ${shade(COLOUR, 0.08)} 0%, ${COLOUR} 45%, ${shade(COLOUR, -0.25)} 100%)` }}>
        <div className="px-5 pb-2 pt-4">
          <BrandLogo dark size={38} />
          <span className="mt-3 inline-flex rounded-full bg-white/15 px-3 py-1 text-xs font-semibold text-white ring-1 ring-white/20">IRN Documents</span>
        </div>

        <div className="flex-1 overflow-y-auto px-3 py-4">
          <div className={sideLink(true)}>IRN Document Process</div>
        </div>

        <div className="border-t border-white/15 p-4 text-xs text-white/70">
          Shared link — no login required.
        </div>
      </aside>

      <div className="flex-1 overflow-y-auto">
        <header className="sticky top-0 z-20 flex items-center justify-between gap-4 border-b border-slate-200 bg-white/90 px-8 py-4 backdrop-blur-sm">
          <div>
            <h1 className="text-2xl font-bold tracking-tight text-ink">{title}</h1>
            {subtitle && <p className="mt-0.5 text-sm text-slate-500">{subtitle}</p>}
          </div>
        </header>
        <main className="p-8">{children}</main>
      </div>
    </div>
  );
}
