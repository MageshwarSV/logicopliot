import { BRAND } from "../brand";

/** Cargora's logo, from the one brand source (src/brand.ts + public/brand/).
 *  - light (default): the full logo picture - mark, name and tagline.
 *  - dark: the mark with the name in white (the full logo's dark text would not read).
 *  `size` is the logo's height in pixels; `sub` is a small line under the name (dark only). */
export function BrandLogo({ dark = false, size = 40, sub }: { dark?: boolean; size?: number; sub?: string }) {
  if (!dark) {
    return <img src={BRAND.logo} alt={`${BRAND.name} - ${BRAND.tagline}`} style={{ height: size }} className="w-auto select-none" draggable={false} />;
  }
  return (
    <span className="flex items-center gap-2.5">
      <img src={BRAND.mark} alt="" style={{ height: size }} className="w-auto select-none" draggable={false} />
      <span className="sb-hide leading-tight">
        <span className="block text-xl font-semibold tracking-tight text-white">{BRAND.name}</span>
        {sub && <span className="block text-xs text-brand-100/80">{sub}</span>}
      </span>
    </span>
  );
}
