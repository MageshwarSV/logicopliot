import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { toPng } from "html-to-image";
import * as edocketApi from "../../api/edocket";
import type { EDocketSaved } from "../../api/edocket";
import type { JobDetail, JobFieldValue } from "../../types/jobs";
import { formatTime } from "../../utils/dateTime";
import { AEO_LOGO, CRISIL_LOGO, FOUR_S_LOGO, FTWZ_LOGO } from "./EDocketPage";
import { LetterheadBanner, LetterheadBox, letterheadImporter, letterheadShort } from "./DocketLetterhead";

/** The white paper forms, one per template (TemplateGroup.docket_format, set on Document
 *  Processing), reproduced from 4S's own papers (30 Nov 2026):
 *    sea_export  "SEA EXPORT DOCKET", front + back (checklist names, additional expenses,
 *                CFS / vendor charges)
 *    air_export  "AIR EXPORT BILLING TO", one sheet, under an "AIR EXPORT DOCKET" header
 *    air_import  "BILLING TO", one sheet (replaced the older two-page air docket), under an
 *                "AIR IMPORT DOCKET" header - both headers as on the Sea Import docket, white
 *  Sea Import keeps its own yellow docket (EDocketPage). Each form is data: its rows, where a
 *  row's starting value comes from (`from`), and which rows are typed by hand. Whatever the
 *  operator types is saved on the job (Job.edocket_state) and prints the same from Print pages
 *  and automatic printing. */

export type DocketFormat = "sea_export" | "air_export" | "air_import";

type Pick = (f: Finder) => string;
interface Row {
  key: string;
  label: string;
  from?: Pick;
  /** Two boxes on one row (Gross Weight | Net Weight). */
  pair?: { key: string; label: string; from?: Pick }[];
  /** Tick boxes before the text box (4S / Other transporter). */
  ticks?: string[];
}
interface HeadField { key: string; label: string; from?: Pick; ticks?: string[] }
interface Form {
  title: string;
  letterhead: boolean;
  /** The Sea Import docket's header (4S logo, title box, AEO / FTWZ / CRISIL, address) on a
   *  white page, with this title (Air Export / Air Import dockets, 1 Dec 2026). */
  bannerTitle?: string;
  billingTo?: boolean;
  head: HeadField[];
  rows: Row[];
  back?: boolean;
}

/** Field lookups on this job's values - first match with a value wins. */
class Finder {
  private fields: JobFieldValue[];
  job: JobDetail;
  constructor(fields: JobFieldValue[], job: JobDetail) {
    this.fields = fields;
    this.job = job;
  }
  first(...patterns: RegExp[]): string {
    const pool = this.fields.filter((f) => f.row_index == null);
    for (const p of patterns) {
      const hit = pool.find((f) => p.test(f.label_name.trim()) && (f.value ?? "").trim());
      if (hit) return (hit.value ?? "").trim();
    }
    return "";
  }
  join(sep: string, ...parts: string[]): string {
    return parts.map((p) => p.trim()).filter(Boolean).join(sep);
  }
}

const dmy = (iso: string | null | undefined) => {
  if (!iso) return "";
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? "" : `${String(d.getDate()).padStart(2, "0")}/${String(d.getMonth() + 1).padStart(2, "0")}/${d.getFullYear()}`;
};
const jobNo: Pick = (f) => {
  const c = f.job.erp_captured?.["ERP_Job_No"];
  const erp = typeof c === "object" && c ? c.value ?? "" : typeof c === "string" ? c : "";
  return (erp || f.job.reference || "").trim();
};
const receivedOn: Pick = (f) => dmy(f.job.created_at);
const exporter: Pick = (f) => f.first(/^exporter name$/i, /^exporter$/i, /^shipper$/i, /^shipper name$/i, /^consignor$/i);
const importer: Pick = (f) => letterheadImporter(f.job)
  || f.first(/^consignee$/i, /^consignee name$/i, /^importer$/i, /^importer name$/i);
const quotation: Pick = (f) => f.first(/^erp entry name$/i, /^quotation name$/i);
// "package[ _]count", not "package_count": the two IMPORT templates spell it with an
// underscore and the two EXPORT templates with a space, so matching only the underscore left
// PKG / WEIGHT showing the weight alone on both export sheets (checked on SIT 2026-11-30).
const pkgs: Pick = (f) => f.join(" ", f.first(/^package[ _]count$/i, /^no\.? of (pkgs|packages)$/i, /^packages$/i), f.first(/^package unit$/i));
const gross: Pick = (f) => f.first(/^gross wt\.?$/i, /^gross weight$/i);
const net: Pick = (f) => f.join(" ", f.first(/^net weight$/i, /^net wt\.?$/i), f.first(/^net weight unit$/i));
const pkgWeight: Pick = (f) => f.join(" / ", pkgs(f), gross(f));
const mawb: Pick = (f) => f.join(" / ", f.first(/^mawb (number|no\.?)$/i, /^mawb$/i), f.first(/^mawb date$/i));
const hawb: Pick = (f) => f.join(" / ", f.first(/^hawb (number|no\.?)$/i, /^hbl no\.?$/i, /^hawb$/i), f.first(/^hawb date$/i, /^hbl date$/i));
const invoiceNo: Pick = (f) => f.first(/^invoice (no\.?|number)$/i, /^invoice_number$/i, /^inv no\.?$/i);
const invoiceNoDate: Pick = (f) => f.join(" / ", invoiceNo(f), f.first(/^invoice date$/i, /^inv date$/i));
const sbNoDate: Pick = (f) => f.join(" / ", f.first(/^shipping bill (no\.?|number)$/i, /^sb no\.?$/i), f.first(/^shipping bill date$/i, /^sb date$/i));
const beNoDate: Pick = (f) => f.join(" / ", f.first(/^bill of entry (no\.?|number)$/i, /^boe no\.?$/i, /^be no\.?$/i), f.first(/^bill of entry date$/i, /^boe date$/i, /^be date$/i));
const portDischarge: Pick = (f) => f.first(/^port of discharge$/i, /^port_of_discharge$/i, /^destination port$/i);
const portDestCountry: Pick = (f) => f.join(" / ", portDischarge(f), f.first(/^final destination$/i, /^place of delivery$/i), f.first(/^destination country$/i, /^country of destination$/i));
const exchangeInco: Pick = (f) => f.join(" / ", f.first(/^exchange rate$/i), f.first(/^toi$/i, /^incoterms?$/i, /^terms of invoice$/i));
const container: Pick = (f) => f.first(/^container (no\.?|number)s?$/i, /^container$/i);
const seal: Pick = (f) => f.first(/^seal (no\.?|number)s?$/i);
const fclLcl: Pick = (f) => {
  const v = f.first(/^consignment type$/i, /^fcl\/lcl$/i).toUpperCase().replace(/[^A-Z]/g, "");
  return v === "FCL" || v === "LCL" ? v : "";
};
const assessable: Pick = (f) => f.first(/^assessable value$/i, /^ass(\.|essable)? value$/i);

export const FORMS: Record<DocketFormat, Form> = {
  sea_export: {
    title: "SEA EXPORT DOCKET",
    letterhead: true,
    back: true,
    head: [
      { key: "date", label: "DATE", from: receivedOn },
      { key: "job_no", label: "JOB No.", from: jobNo },
      { key: "from_forwarder", label: "Dockets Receive from Forwarder Name" },
      { key: "received_on", label: "Dockets Receive on", from: receivedOn },
      { key: "fcl_lcl", label: "FCL / LCL", ticks: ["FCL", "LCL"], from: fclLcl },
      { key: "seal_no", label: "SEAL No.", from: seal },
      { key: "container_no", label: "CONTAINER No.", from: container },
      { key: "size", label: "SIZE (e.g. 1 x 40' & 1 x 20')" },
      { key: "quotation", label: "Quotation Name", from: quotation },
    ],
    rows: [
      { key: "exporter", label: "EXPORTER NAME", from: exporter },
      { key: "pkgs", label: "NO. OF PKGS.", from: pkgs },
      { key: "gross", label: "WEIGHT / GROSS / NET", pair: [{ key: "gross", label: "GROSS WEIGHT", from: gross }, { key: "net", label: "NET WEIGHT", from: net }] },
      { key: "invoice", label: "INVOICE NO. & DATE", from: invoiceNoDate },
      { key: "exchange", label: "EXCHANGE RATE / INCOTERMS", from: exchangeInco },
      { key: "sb_type", label: "TYPE OF SHIPPING BILLS / SCHEME CODE" },
      { key: "sb_no", label: "SB NO & DATE", from: sbNoDate },
      { key: "port", label: "PORT OF DISCHARGES / FINAL DESTINATION / COUNTRY", from: portDestCountry },
      { key: "agent", label: "STEAMER AGENT / FORWARDERS / CO LOADER" },
      { key: "stuffing", label: "STUFFING DATE / CFS" },
      { key: "transporter", label: "TRANSPORTER NAME", ticks: ["4S LOGISTICSOLUTION PVT LTD", "OTHER TRANSPORTER"] },
    ],
  },
  air_export: {
    title: "AIR EXPORT  BILLING TO:",
    letterhead: false,
    bannerTitle: "AIR EXPORT DOCKET",
    billingTo: true,
    head: [
      { key: "job_no", label: "JOB NO.", from: jobNo },
      { key: "date", label: "DATE", from: receivedOn },
    ],
    rows: [
      { key: "exporter", label: "EXPORTER", from: exporter },
      { key: "mawb", label: "MAWB NO.", from: mawb },
      { key: "hawb", label: "HAWB NO.", from: hawb },
      { key: "pkg_weight", label: "PKG / WEIGHT", from: pkgWeight },
      { key: "sb_no", label: "SB NO. / DATE", from: sbNoDate },
      { key: "invoice", label: "INVOICE NO", from: invoiceNo },
      { key: "port", label: "PORT OF DISCHARGE", from: portDischarge },
      { key: "fumigation", label: "FUMIGATION / ADC" },
      { key: "tsp", label: "TSP AMT." },
      { key: "aai", label: "AAI PASS" },
      { key: "edi", label: "EDI" },
      { key: "sb_type", label: "TYPE OF SB" },
      { key: "cleared", label: "CLEARED ON" },
      { key: "transport", label: "TRANSPORT" },
    ],
  },
  air_import: {
    title: "BILLING TO:",
    letterhead: false,
    bannerTitle: "AIR IMPORT DOCKET",
    billingTo: true,
    head: [
      { key: "job_no", label: "JOB NO.", from: jobNo },
      { key: "date", label: "DATE", from: receivedOn },
    ],
    rows: [
      { key: "importer", label: "IMPORTER", from: importer },
      { key: "mawb", label: "MAWB NO.", from: mawb },
      { key: "hawb", label: "HAWB NO.", from: hawb },
      { key: "pkg_weight", label: "PKG / WEIGHT", from: pkgWeight },
      { key: "be_no", label: "BE NO. / DATE", from: beNoDate },
      { key: "assessable", label: "ASSBL. VALUE", from: assessable },
      { key: "duty", label: "DUTY VALUE" },
      { key: "survey", label: "ON ARRIVAL / PH / JOINT SURVEY" },
      { key: "pims", label: "PIMS NO. / CHIMS NO. AMT." },
      { key: "do", label: "DO CHARGES" },
      { key: "cleared", label: "CLEARED ON" },
      { key: "transport", label: "TRANSPORT" },
      { key: "bill_no", label: "BILL NO." },
      { key: "eway", label: "EWAY BILL NO." },
    ],
  },
};

/** How many sheets a template's docket prints (Print pages, automatic printing). */
export function docketPages(format: string | null | undefined): number {
  if (!format) return 0;
  if (format === "sea_import") return 2;
  return FORMS[format as DocketFormat]?.back ? 2 : 1;
}

const REMARK_LINES = [
  ["checklist_by", "CREATE THE CHECKLIST STAFF NAME"],
  ["verified_by", "CHECKLIST VERIFIED & APPROVED BY NAME"],
  ["customer_ok", "CHECKLIST APPROVED BY CUSTOMER"],
  ["delay", "REMARKS - REASON FOR DELAY IN PROCESSING"],
] as const;
const EXPENSES = [
  "OPEN EXAMINATION CHARGES FOR LCL / 20' OR 40'",
  "ON WHEEL EXAMINATION CHARGES - 20' OR 40'",
  "STUFFING CHARGES 20' OR 40'",
  "CUSTOMS SEAL CHARGES",
  "TRANSHIPMENTS CHARGES",
  "IN CASE OF MERCHANT EXPORTER FOR ANY ADDITIONAL EXP.",
  "IN CASE OF SHUT OUT / LEO CANCELLATION CHARGES",
  "MOT CHARGES",
  "BELOW REMARKS DETAILS FOR STATUS BILLING",
];
const PAY_ROWS = ["CFS CHARGES", "VENDOR CHARGES", "VENDOR CHARGES", "VENDOR CHARGES"];
const PAY_COLS = [["amount", "AMOUNT"], ["cheque", "CHEQUE NO / DD"], ["cheque_date", "CHEQUE DATE / DD"], ["paid_by", "PAID BY / ON"]] as const;

const cell = "border border-black px-2 py-1.5 align-middle";

export function DocketForm({ job, format, saved, embed }: {
  job: JobDetail; format: DocketFormat; saved: EDocketSaved | null; embed: boolean;
}) {
  const form = FORMS[format];
  const [values, setValues] = useState<Record<string, string>>({});
  const [filled, setFilled] = useState(false);
  const [saveNote, setSaveNote] = useState<string | null>(null);

  // Starting values from the job, then what was saved for this form on top.
  useEffect(() => {
    const f = new Finder(job.field_values ?? [], job);
    const start: Record<string, string> = {};
    for (const h of form.head) if (h.from) start[h.key] = h.from(f);
    for (const r of form.rows) {
      if (r.pair) for (const p of r.pair) { if (p.from) start[p.key] = p.from(f); }
      else if (r.from) start[r.key] = r.from(f);
    }
    const st = (saved?.state ?? null) as { format?: string; values?: Record<string, string> } | null;
    // A state saved for a different form (the template's docket was changed) is not applied.
    const mine = st && st.format === format && st.values && typeof st.values === "object" ? st.values : {};
    setValues({ ...start, ...mine });
    setFilled(true);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [job, format]);

  const snapshot = useMemo(() => JSON.stringify({ format, values }), [format, values]);
  const baseline = useRef<string | null>(null);
  useEffect(() => {
    if (!filled || embed) return;
    if (baseline.current === null) {
      baseline.current = snapshot;
      if (saved?.saved_at) setSaveNote(`Saved${saved.saved_by ? ` by ${saved.saved_by}` : ""}`);
      return;
    }
    if (snapshot === baseline.current) return;
    setSaveNote("Saving…");
    const t = setTimeout(() => {
      edocketApi.saveEDocket(job.id, JSON.parse(snapshot))
        .then(() => { baseline.current = snapshot; setSaveNote(`Saved ${formatTime(new Date())}`); })
        .catch(() => setSaveNote("Not saved - check your connection"));
    }, 1200);
    return () => clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [snapshot, filled]);

  // Print pages and automatic printing draw these sheets (same call the Sea Import docket offers).
  useEffect(() => {
    if (!embed || !filled) return;
    const w = window as unknown as { renderEDocketPages?: (pages: number[]) => Promise<string[]> };
    w.renderEDocketPages = async (pages: number[]) => {
      await document.fonts?.ready;
      const sheets = Array.from(document.querySelectorAll<HTMLElement>(".docket-sheet"));
      const out: string[] = [];
      for (const p of pages) {
        const el = sheets[p - 1];
        if (el) out.push(await toPng(el, { pixelRatio: 2, backgroundColor: "#ffffff", cacheBust: true }));
      }
      return out;
    };
    document.body.dataset.edocketReady = "1";
    return () => { delete w.renderEDocketPages; delete document.body.dataset.edocketReady; };
  }, [embed, filled]);

  const set = (k: string, v: string) => setValues((x) => ({ ...x, [k]: v }));
  const box = (k: string, cls = "") => (
    <input value={values[k] ?? ""} onChange={(e) => set(k, e.target.value)} aria-label={k}
      className={`w-full bg-transparent font-mono text-[13px] outline-none focus:bg-yellow-50 ${cls}`} />
  );
  // The built-in transporter tick names 4S; a customer with its own letterhead sees its own name
  // (the saved value stays the option's key, so nothing already saved changes).
  const own = letterheadShort(job.docket_letterhead);
  const tickLabel = (option: string) =>
    own && option === "4S LOGISTICSOLUTION PVT LTD" ? (job.docket_letterhead?.name || own).toUpperCase() : option;
  const tick = (k: string, option: string) => (
    <label key={option} className="mr-4 inline-flex cursor-pointer items-center gap-1.5 whitespace-nowrap">
      <input type="checkbox" checked={values[k] === option} onChange={() => set(k, values[k] === option ? "" : option)}
        className="h-3.5 w-3.5 accent-black" />
      <span className="text-[12px] font-medium">{tickLabel(option)}</span>
    </label>
  );

  const sheet = (children: ReactNode, key: string) => (
    <div key={key} className="docket-sheet mx-auto mb-6 bg-white p-[12mm] shadow-md print:mb-0 print:shadow-none"
      style={{ width: "210mm", minHeight: "297mm", boxSizing: "border-box" }}>
      <div className="font-sans text-[13px] text-black">{children}</div>
    </div>
  );

  const front = (
    <>
      {form.letterhead && job.docket_letterhead && <LetterheadBox lh={job.docket_letterhead} title={form.title} />}
      {form.bannerTitle && job.docket_letterhead && <LetterheadBanner lh={job.docket_letterhead} title={form.bannerTitle} />}
      {form.letterhead && !job.docket_letterhead && (
        <div className="mb-4 grid items-center gap-3 border-2 border-black p-3" style={{ gridTemplateColumns: "150px 1fr" }}>
          <img src={FOUR_S_LOGO} alt="4S Logisticsolutions" className="h-14 w-auto" />
          <div>
            <div className="mb-1 inline-block border-2 border-black px-3 py-1 text-lg font-bold tracking-wide">{form.title}</div>
            <p className="text-base font-bold">4S Logisticsolutions Pvt. Ltd.</p>
            <p className="text-[11px] leading-snug">Old No. 53, 54, &amp; 55, First &amp; Second Floor, Rowther Chambers, Rajaji Salai, Chennai - 600 001, India</p>
          </div>
        </div>
      )}
      {form.bannerTitle && !job.docket_letterhead && (
        <div className="mb-2 grid items-center gap-x-3 gap-y-1 border-b-2 border-black pb-2"
          style={{ gridTemplateColumns: "175px 1fr 210px", gridTemplateRows: "repeat(2, auto)" }}>
          <div className="text-center" style={{ gridColumn: "1", gridRow: "1 / span 2" }}>
            <img src={FOUR_S_LOGO} alt="4S Logisticsolutions" className="mx-auto h-16 w-auto" />
            <p className="mt-0.5 whitespace-nowrap text-xs font-bold">4S Logisticsolutions Pvt Ltd</p>
          </div>
          <div className="border-2 border-black py-1.5 text-center text-lg font-bold tracking-wide" style={{ gridColumn: "2", gridRow: "1" }}>
            {form.bannerTitle}
          </div>
          <div className="self-start leading-snug" style={{ fontSize: 11, gridColumn: "3", gridRow: "1 / span 2" }}>
            <p className="font-semibold">Old No. 53, 54, &amp; 55, First &amp; Second Floor,</p>
            <p>Rowther Chambers, Rajaji Salai, Chennai - 600 001.</p>
            <p>E-mail : imports@4slogistics.com</p>
            <p>Website : www.4slogistics.com</p>
          </div>
          <div className="flex items-center justify-center gap-2.5" style={{ gridColumn: "2", gridRow: "2" }}>
            <img src={AEO_LOGO} alt="AEO Indian Customs" className="h-9 w-auto" />
            <img src={FTWZ_LOGO} alt="FTWZ" className="h-6 w-auto" />
            <img src={CRISIL_LOGO} alt="CRISIL Verified" className="h-9 w-auto" />
          </div>
        </div>
      )}
      {form.billingTo && (
        <div className="mb-6 mt-4 flex items-center justify-center gap-2">
          <span className="text-sm font-bold tracking-wide">{form.title}</span>
          <div className="w-72 border-b border-black">{box("billing_to")}</div>
        </div>
      )}
      {form.billingTo ? (
        <div className="mb-4 flex justify-between gap-8">
          {form.head.map((h) => (
            <div key={h.key} className="flex w-64 items-center gap-2">
              <span className="whitespace-nowrap text-[12px] font-bold">{h.label} :</span>
              <div className="flex-1 border-b border-black">{box(h.key)}</div>
            </div>
          ))}
        </div>
      ) : (
        <div className="mb-4 space-y-2">
          {form.head.map((h) => (
            <div key={h.key} className="flex items-center gap-2">
              <span className="w-72 shrink-0 text-[12px] font-medium">{h.label} :</span>
              {h.ticks && <span className="shrink-0">{h.ticks.map((o) => tick(h.key, o))}</span>}
              {!h.ticks && <div className="flex-1 border-b border-dotted border-black">{box(h.key)}</div>}
            </div>
          ))}
        </div>
      )}
      <table className="w-full border-collapse">
        <tbody>
          {form.rows.map((r) => (
            <tr key={r.key}>
              <td className={`${cell} font-medium ${form.billingTo ? "text-center text-[12px]" : "text-[12px]"}`} style={{ width: form.billingTo ? "32%" : "38%", height: form.billingTo ? 44 : undefined }}>
                {r.label}
              </td>
              {r.pair ? (
                r.pair.map((p) => (
                  <td key={p.key} className={cell}>
                    <div className="text-[10px] font-semibold text-black/70">{p.label}</div>{box(p.key)}
                  </td>
                ))
              ) : (
                <td className={cell} colSpan={2}>
                  {r.ticks && <div className="mb-1">{r.ticks.map((o) => tick(`${r.key}_pick`, o))}</div>}
                  {box(r.key)}
                </td>
              )}
            </tr>
          ))}
        </tbody>
      </table>
    </>
  );

  const back = form.back && (
    <>
      <p className="mb-2 text-sm font-bold">REMARKS :</p>
      <div className="mb-5 space-y-2">
        {REMARK_LINES.map(([k, label]) => (
          <div key={k} className="flex items-center gap-2">
            <span className="w-80 shrink-0 text-[12px] font-medium">{label} -</span>
            <span className="shrink-0 text-[12px]">Mr. / Ms.</span>
            <div className="flex-1 border-b border-dotted border-black">{box(`rem_${k}`)}</div>
          </div>
        ))}
      </div>
      <p className="mb-3 text-center text-sm font-bold underline">ADDITIONAL EXPENSES DETAILS</p>
      <div className="mb-5 space-y-2">
        {EXPENSES.map((label, i) => (
          <div key={label} className="flex items-center gap-2">
            <span className="w-6 shrink-0 text-[12px]">{i + 1}.</span>
            <span className="flex-1 text-[12px] font-medium">{label}</span>
            <span className="shrink-0 text-[12px]">Rs.</span>
            <div className="w-32 border-b border-dotted border-black">{box(`exp_${i}`, "text-right")}</div>
          </div>
        ))}
      </div>
      <table className="mb-5 w-full border-collapse">
        <tbody>
          <tr>
            <td className={`${cell} w-[34%] text-[12px] font-medium`}>❖ Re-Marks for pending / Status of the billing receipted or approval pending / Shipper / Forwarders / Vendor</td>
            <td className={cell}>
              <textarea value={values.billing_remarks ?? ""} onChange={(e) => set("billing_remarks", e.target.value)} rows={3}
                aria-label="billing remarks" className="w-full resize-none bg-transparent font-mono text-[13px] outline-none" />
            </td>
          </tr>
        </tbody>
      </table>
      <table className="w-full border-collapse">
        <thead>
          <tr>
            <th className={`${cell} text-[12px]`}>SR NO</th>
            {PAY_COLS.map(([k, label]) => <th key={k} className={`${cell} text-[12px]`}>{label}</th>)}
          </tr>
        </thead>
        <tbody>
          {PAY_ROWS.map((label, i) => (
            <tr key={i}>
              <td className={`${cell} text-[12px] font-medium`}>• {label}</td>
              {PAY_COLS.map(([k]) => (
                <td key={k} className={cell}>
                  {k === "paid_by" && <div className="text-center text-[10px] font-medium">{job.docket_letterhead?.name || "4S Logistic Solution Pvt. Ltd."} Or</div>}
                  {box(`pay_${i}_${k}`)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </>
  );

  return (
    <div className={`min-h-screen ${embed ? "bg-white" : "bg-slate-200"} print:bg-white`}>
      <style>{`@page { size: A4; margin: 0; } @media print { html, body { margin: 0 !important; padding: 0 !important; } .no-print { display: none !important; } .docket-sheet { page-break-after: always; break-after: page; } .docket-sheet:last-child { page-break-after: auto; break-after: auto; } }`}</style>
      {embed && <style>{`.docket-sheet { margin: 0 !important; box-shadow: none !important; height: 297mm; overflow: hidden; }`}</style>}
      {!embed && (
        <div className="no-print mx-auto flex max-w-[210mm] items-center justify-end gap-2 py-3">
          {saveNote && <span className="mr-2 text-xs text-black/60">{saveNote}</span>}
          <button type="button" onClick={() => window.print()} title="Opens the print dialog - choose ‘Save as PDF’ to download"
            className="rounded-lg border-2 border-black bg-white px-4 py-2 text-sm font-medium hover:bg-black/5">Download PDF</button>
          <button type="button" onClick={() => window.print()} className="rounded-lg bg-black px-4 py-2 text-sm font-medium text-white hover:bg-slate-800">Print</button>
        </div>
      )}
      {sheet(front, "front")}
      {back && sheet(back, "back")}
    </div>
  );
}
