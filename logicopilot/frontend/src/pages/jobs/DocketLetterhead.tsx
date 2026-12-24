// The company at the top of a job's docket, when the customer has its own (Tenant.docket_letterhead,
// e.g. 5WAY's "Amaana Logistics"). Without one, each docket keeps its built-in letterhead exactly as
// before - these pieces are only ever drawn in place of it.
import type { DocketLetterhead, JobDetail } from "../../types/jobs";

/** The importer name from the customer's own choice of fields (docket_letterhead.importer_fields,
 *  e.g. the Party the operator picked), first one holding a value. "" = none set or none filled:
 *  the docket then keeps its own rule (the document's consignee). */
export function letterheadImporter(job: JobDetail | null | undefined): string {
  const names = job?.docket_letterhead?.importer_fields ?? [];
  for (const name of names) {
    const want = name.trim().toLowerCase();
    const hit = (job?.field_values ?? []).find(
      (f) => f.row_index == null && f.label_name.trim().toLowerCase() === want && (f.value ?? "").trim(),
    );
    if (hit) return (hit.value ?? "").trim();
  }
  return "";
}

/** Logo + name | title box | address, e-mail, website, phone - the Sea Import docket's header
 *  layout, without the built-in letterhead's AEO / FTWZ / CRISIL badges. */
export function LetterheadBanner({ lh, title }: { lh: DocketLetterhead; title: string }) {
  return (
    <div
      className="mb-2 grid items-center gap-x-3 gap-y-1 border-b-2 border-black pb-2"
      style={{ gridTemplateColumns: "175px 1fr 210px" }}
    >
      <div className="text-center">
        {lh.logo && <img src={lh.logo} alt={lh.name || "Logo"} className="mx-auto h-16 w-auto object-contain" />}
        {lh.name && <p className="mt-0.5 text-xs font-bold">{lh.name}</p>}
      </div>
      <div className="border-2 border-black py-1.5 text-center text-lg font-bold tracking-wide">{title}</div>
      <LetterheadContact lh={lh} />
    </div>
  );
}

/** Logo | title + name + address in one line - the white forms' boxed letterhead. */
export function LetterheadBox({ lh, title }: { lh: DocketLetterhead; title: string }) {
  return (
    <div className="mb-4 grid items-center gap-3 border-2 border-black p-3" style={{ gridTemplateColumns: "150px 1fr" }}>
      {lh.logo ? <img src={lh.logo} alt={lh.name || "Logo"} className="h-14 w-auto object-contain" /> : <span />}
      <div>
        <div className="mb-1 inline-block border-2 border-black px-3 py-1 text-lg font-bold tracking-wide">{title}</div>
        {lh.name && <p className="text-base font-bold">{lh.name}</p>}
        <p className="text-[11px] leading-snug">{(lh.address_lines ?? []).join(", ")}</p>
      </div>
    </div>
  );
}

function LetterheadContact({ lh }: { lh: DocketLetterhead }) {
  const lines = lh.address_lines ?? [];
  return (
    <div className="self-start leading-snug" style={{ fontSize: 11 }}>
      {lines.map((l, i) => (
        <p key={i} className={i === 0 ? "font-semibold" : undefined}>{l}</p>
      ))}
      {lh.email && <p>E-mail : {lh.email}</p>}
      {lh.website && <p>Website : {lh.website}</p>}
      {lh.phone && <p>Phone : {lh.phone}</p>}
    </div>
  );
}

/** The company's short name for the docket's own wording ("<name> Scope", the transporter tick). */
export function letterheadShort(lh: DocketLetterhead | null | undefined): string | null {
  if (!lh) return null;
  return (lh.short_name || lh.name || "").trim() || null;
}
