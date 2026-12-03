import { useCallback, useEffect, useRef, useState } from "react";
import { useParams } from "react-router-dom";
import * as bondApi from "../../api/bond";
import type { BondPack, BondTyped } from "../../api/bond";

/* The bond document pack, as the three printed forms.
 *
 * A warehoused import moves to the importer's own private bonded warehouse on three forms that
 * are always submitted together - the broker's NOTE FOR ORDER, the transfer FORM of the
 * Warehoused Goods (Removal) Regulations (landscape, Part A and Part B), and the importer's
 * SPACE CERTIFICATE. They are reproduced here as they are printed, down to the Hindi, because
 * the Bond Section reads the paper and nothing else.
 *
 * Printing is the browser's own, exactly as the E-Docket does it: @page gives A4, the FORM
 * gets its own landscape page, and "Download PDF" is the same dialog with Save as PDF chosen.
 * No PDF library, so what is on screen and what comes out of the printer cannot drift apart.
 */

const EMPTY: BondTyped = {
  be_no: "", be_date: "", assessable_value: "", duty_amount: "", description_of_goods: "",
  marks_and_numbers: "", warehouse_code: "", tb_no: "", t_no: "", space_cert_ref: "",
  space_cert_date: "",
};

/** A blank on a customs form is a blank, not a dash or a placeholder: it gets written in. */
const or = (v: string | undefined | null) => (v || "").trim();

function money(v: string) {
  const n = or(v);
  return n ? `${n}/-` : "";
}

export function BondDocumentsPage() {
  const { jobId = "" } = useParams();
  const [pack, setPack] = useState<BondPack | null>(null);
  const [typed, setTyped] = useState<BondTyped>(EMPTY);
  const [error, setError] = useState<string | null>(null);
  const [savedAt, setSavedAt] = useState<string | null>(null);
  const saveTimer = useRef<number | null>(null);

  useEffect(() => {
    if (!jobId) return;
    bondApi.getBondPack(jobId)
      .then((p) => {
        setPack(p);
        setTyped({ ...EMPTY, ...p.typed });
        setSavedAt(p.saved_at);
      })
      .catch(() => setError("Could not load this job's bond pack."));
  }, [jobId]);

  /** Saves as it is edited, like the docket: a reprint weeks later gives the same paper. */
  const queueSave = useCallback((next: BondTyped) => {
    if (saveTimer.current) window.clearTimeout(saveTimer.current);
    saveTimer.current = window.setTimeout(() => {
      bondApi.saveBondPack(jobId, next)
        .then((p) => { setPack(p); setSavedAt(p.saved_at); setError(null); })
        .catch(() => setError("Could not save - your typing is still on screen."));
    }, 800);
  }, [jobId]);

  function set(key: keyof BondTyped, value: string) {
    const next = { ...typed, [key]: value };
    setTyped(next);
    queueSave(next);
  }

  if (error && !pack) return <div style={{ padding: 24, fontFamily: "sans-serif" }}>{error}</div>;
  if (!pack) return <div style={{ padding: 24, fontFamily: "sans-serif" }}>Loading…</div>;

  const p = pack.profile;
  const j = pack.job;
  const noWarehouse = !p.warehouse_code;

  return (
    <div style={{ background: "#f1f5f9", minHeight: "100vh", paddingBottom: 40 }} className="bond-print">
      <style>{PRINT_CSS}</style>

      <div className="no-print" style={BAR}>
        <div style={{ display: "flex", alignItems: "center", gap: 12, flexWrap: "wrap" }}>
          <strong style={{ fontSize: 15 }}>Bond documents · {j.reference}</strong>
          <span style={{ color: "#64748b", fontSize: 13 }}>{j.consignee || "no consignee on this job"}</span>
          {pack.warehouses.length > 1 && (
            <label style={{ fontSize: 13, display: "flex", gap: 6, alignItems: "center" }}>
              Warehouse
              <select
                value={typed.warehouse_code}
                onChange={(e) => set("warehouse_code", e.target.value)}
                style={INPUT}
              >
                {pack.warehouses.map((w) => (
                  <option key={w.warehouse_code} value={w.warehouse_code}>
                    {w.branch_label} ({w.warehouse_code})
                  </option>
                ))}
              </select>
            </label>
          )}
          <span style={{ marginLeft: "auto", display: "flex", gap: 8 }}>
            <button type="button" style={BTN} onClick={() => window.print()}
              title="Opens the print dialog — choose ‘Save as PDF’ as the destination to download">
              Download PDF
            </button>
            <button type="button" style={{ ...BTN, background: "#4f46e5", color: "#fff", borderColor: "#4f46e5" }}
              onClick={() => window.print()}>
              Print
            </button>
          </span>
        </div>

        {noWarehouse && (
          <p style={NOTE}>
            This customer has no bonded warehouse on file, so the bond number, warehouse code and
            licence print blank. Add it in <strong>Tenant Admin → Master Data → Bonded Warehouses</strong>.
          </p>
        )}

        <div style={GRID}>
          <Field label="Warehouse B/E No." value={typed.be_no} onChange={(v) => set("be_no", v)} />
          <Field label="B/E Date" value={typed.be_date} onChange={(v) => set("be_date", v)} placeholder="27.11.2026" />
          <Field label="Assessable Value" value={typed.assessable_value} onChange={(v) => set("assessable_value", v)} />
          <Field label="Duty Amount" value={typed.duty_amount} onChange={(v) => set("duty_amount", v)} />
          <Field label="Description of goods" value={typed.description_of_goods} onChange={(v) => set("description_of_goods", v)} wide />
          <Field label="Marks & numbers" value={typed.marks_and_numbers} onChange={(v) => set("marks_and_numbers", v)} placeholder="AS PER INVOICE" />
          <Field label="T. No." value={typed.t_no} onChange={(v) => set("t_no", v)} />
          <Field label="TB No." value={typed.tb_no} onChange={(v) => set("tb_no", v)} />
          <Field label="Space cert. Ref No." value={typed.space_cert_ref} onChange={(v) => set("space_cert_ref", v)} />
          <Field label="Space cert. date" value={typed.space_cert_date} onChange={(v) => set("space_cert_date", v)} />
        </div>
        <p style={{ fontSize: 12, color: "#64748b", margin: "8px 0 0" }}>
          These four — B/E number and date, assessable value and duty — come off the assessment after
          filing and exist nowhere else in Cargora. Everything else fills itself.
          {savedAt && <> Saved {new Date(savedAt).toLocaleString()}{pack.saved_by ? ` by ${pack.saved_by}` : ""}.</>}
          {error && <strong style={{ color: "#b91c1c" }}> {error}</strong>}
        </p>
      </div>

      <div style={{ display: "flex", flexDirection: "column", alignItems: "center", gap: 20, paddingTop: 20 }}>
        <NoteForOrder pack={pack} typed={typed} />
        <TransferForm pack={pack} typed={typed} />
        <SpaceCertificate pack={pack} typed={typed} />
      </div>
    </div>
  );
}

/* ------------------------------------------------------------------ form 1: NOTE FOR ORDER */

function NoteForOrder({ pack, typed }: { pack: BondPack; typed: BondTyped }) {
  const p = pack.profile;
  const j = pack.job;
  const importer = or(p.importer_name) || or(j.consignee);
  const qty = [or(j.packages) && `${or(j.packages)} PKG`,
               or(j.gross_weight) && `GR. WT ${or(j.gross_weight)} ${or(j.gross_weight_unit) || "KGS"}`]
    .filter(Boolean).join("  / ");

  const rows: [string, string, string][] = [
    ["1.", "भांडागार/सीएफएस का नाम जहाँ माल पड़ा है|Name of the Warehouse/CFS where goods are lying", or(p.cfs_name)],
    ["2.", "आयतक के भाडागार का पता जहां माल भेजने हो|Address of the Importer W/H where goods are proposed",
      [importer, or(p.warehouse_address)].filter(Boolean).join("\n")],
    ["3.", "|Description of goods", or(typed.description_of_goods)],
    ["4.", "भा. आ.बि.सं. व तारीख|WH B/E No. & date",
      [or(typed.be_no), or(typed.be_date) && `DT. ${or(typed.be_date)}`].filter(Boolean).join(" / ")],
    ["5.", "हस्तांतरण करने के लिए प्रस्तावित मात्रा|Quantity proposed to be transferred", qty],
    ["6.", "नि. के अ. माल का मूल्य|Value of goods U/r", money(typed.assessable_value)],
    ["7.", "शामिल शुल्क की राशि|Duty amount involved", money(typed.duty_amount)],
    ["8.", "आ.लि.के अनुसार मूल आयातक का नाम|Name of the original importer as per B/E", importer],
    ["9.", "क्या माल को एक ही आयातक के दूसरे भांडागार में हस्तांतरित किया जाना है|Whether goods are to be transferred to Another Warehouse of the same importer?", "YES"],
    ["10.", "यदि क्र.सं.9 का उत्तर न है तो माल हस्तांतरित करने वाले आयातक का नाम|If answer to S.No.9 is NO, name of the Importer who intend to transfer the goods", "N.A"],
    ["11.", "क्या इन बॉन्ड सेल स.आ. द्वारा अनुमोदित है । यदि हाँ तो फा.सं बताएं|Whether in bond Sale approved by AC. If yes, Please quote the File number", "N.A"],
    ["12.", "स.आ. द्वारा इन बॉन्ड सेल के लिए दिये गये अनुमोदन की तारीख|Date of approval in bond sales by AC", "N.A"],
    ["13.", "क्या आयातक के पास ईओयू या डीटीए इकाई है|Whether importer is having EOU or DTA unit", "N.A"],
    ["14.", "खरीद प्रमाणपत्र/स्पेस प्रमाण पत्र सं. एवं जारी करने वाला प्राधिकारी|Procurement Certificate/Space Certificate No. and issuing authority:", or(typed.space_cert_ref)],
    ["15.", "प्रस्तुत बैंक गारंटी / बीमा का ब्योरा|Details of Bank Guarantee / Insurance furnished", or(p.insurance_policy) ? "YES" : ""],
    ["16.", "पारगमन बीमा सं.& वैधता दिनांक|Transit Insurance Policy No. & Validity Date:",
      [or(p.insurance_policy), or(p.insurance_valid_to) && `VT ${or(p.insurance_valid_to)}`].filter(Boolean).join(" ")],
  ];

  return (
    <Sheet>
      <div style={{ textAlign: "center", fontWeight: 700, fontSize: 15, textDecoration: "underline" }}>
        आदेश हेतु टिप्पणी / NOTE FOR ORDER
      </div>

      <div style={{ display: "flex", justifyContent: "space-between", marginTop: 10, fontSize: 11 }}>
        <div>
          <div>सं.सं./T.No.: {or(typed.t_no)}</div>
          <div>बंधपत्र सं./ Bond No.: <b>{or(p.bond_no)}</b> DT: {or(p.bond_date)}</div>
        </div>
        <div style={{ textAlign: "right" }}>
          <div>Dated/दिनांक:</div>
          <div>TB No/टीबी सं.: {or(typed.tb_no)}</div>
        </div>
      </div>

      <p style={{ fontSize: 10.5, margin: "8px 0 2px", lineHeight: 1.5 }}>
        कृपया नीचे दिये गये ब्यौरे के अनुसार सीमा शुल्क अधिनियम 1962 की धारा {or(p.transfer_section) || "65"} के
        अधीन भांडागारित माल के हस्तांतरण की माँग करते हुए मेसर्स से प्राप्त दिनांक का पत्र देखें।
      </p>
      <p style={{ fontSize: 10.5, margin: "0 0 10px", lineHeight: 1.5, textAlign: "justify" }}>
        Please see the letter from <b>M/s {importer}</b> have already filed a General Bond under
        Sec. {or(p.bond_section) || "59(2)"} of C.A 62 for warehousing goods imported by us during the
        year {or(p.bond_year)}. We, therefore, request you to debit our General Bond for the following
        import and allow warehousing of the same at the following warehouse (for which we enclose
        space availability certificate)
      </p>

      <table style={{ width: "100%", fontSize: 10.5, borderCollapse: "collapse" }}>
        <tbody>
          {rows.map(([n, label, value]) => {
            const [hi, en] = label.split("|");
            return (
              <tr key={n} style={{ verticalAlign: "top" }}>
                <td style={{ width: 22, padding: "3px 0" }}>{n}</td>
                <td style={{ width: "46%", padding: "3px 6px 3px 0", lineHeight: 1.35 }}>
                  {hi && <div>{hi}</div>}
                  <div>{en}</div>
                </td>
                <td style={{ padding: "3px 0", whiteSpace: "pre-line", lineHeight: 1.35 }}>
                  {value ? `: ${value}` : ":"}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>

      <p style={{ fontSize: 10.5, marginTop: 10, lineHeight: 1.5 }}>
        आयातक द्वारा प्रस्तुत दस्तावेज सही है । यदि अनुमोदित है तो आवेदक की माँग के अनुसार धारा{" "}
        {or(p.transfer_section) || "65"} के अधीन माल के हस्तांतरण की अनुमति दी जाए । प्रस्तुत किया जाता है
      </p>
      <p style={{ fontSize: 10.5, margin: 0, lineHeight: 1.5 }}>
        This document furnished by the importer is in order. If approved, transfer of goods u/s{" "}
        {or(p.transfer_section) || "65"} may be permitted as requested by the applicant. Submitted please.
      </p>

      <div style={{ display: "flex", justifyContent: "space-between", marginTop: 46, fontSize: 10.5 }}>
        <span>क. स. /T.A. (बंधपत्र/BONDS)</span>
        <span>अधीक्षक/SUPDT(बंधपत्र/BONDS)</span>
        <span>स.आ./AC (बंधपत्र/BONDS)</span>
      </div>
    </Sheet>
  );
}

/* ------------------------------------------------- form 2: the transfer FORM, Part A and B */

const PART_A_HEADS = [
  "Bill of Entry No. and date (if applicable).", "Warehouse code and address.", "Bond No. and date.",
  "Description of goods.", "Description and No. of packages.", "Marks and numbers on packages.",
  "Weight and quantity.", "Value.",
  "Deposit in another warehouse (Furnish warehouse",
  "For export by air or sea or land or post (Furnish details of customs station).",
  "Date and time of removal.", "Registration No. and details of means of transport.",
  "Container No. (if applicable).", "One- time- lock No.",
];

function TransferForm({ pack, typed }: { pack: BondPack; typed: BondTyped }) {
  const p = pack.profile;
  const j = pack.job;
  const importer = or(p.importer_name) || or(j.consignee);
  const cells = [
    [or(typed.be_no), or(typed.be_date)].filter(Boolean).join(" / "),
    [or(p.warehouse_code), or(p.warehouse_address)].filter(Boolean).join("\n"),
    [or(p.bond_no), or(p.bond_date)].filter(Boolean).join(" / "),
    or(typed.description_of_goods),
    or(j.packages) && `${or(j.packages)} PKG`,
    or(typed.marks_and_numbers),
    or(j.gross_weight) && `${or(j.gross_weight)} ${or(j.gross_weight_unit) || "KGS"}`,
    or(typed.assessable_value),
    [`A/o ${importer}`, or(p.licence_no), or(p.warehouse_address)].filter(Boolean).join("\n"),
    "N/A", "", "", "N/A", "",
  ];

  return (
    <Sheet landscape>
      <div style={{ display: "flex", justifyContent: "flex-end", fontSize: 10 }}>
        <div style={{ textAlign: "left" }}>
          <div>TB NO- {or(typed.tb_no)}</div>
          <div>DATE-</div>
        </div>
      </div>
      <div style={{ textAlign: "center", fontSize: 11, lineHeight: 1.4 }}>
        <div>FORM</div>
        <div>(See clause (iv) of sub-regulation (1) of regulation 2)</div>
        <div>Part A</div>
        <div>(to be filled at the dispatch warehouse)</div>
      </div>

      <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 8.5, marginTop: 6 }}>
        <thead>
          <tr>
            <Th span={1}>Import details</Th>
            <Th span={2}>Details of warehousing</Th>
            <Th span={5}>Goods</Th>
            <Th span={2}>Purpose of removal</Th>
            <Th span={4}>Details of despatch of goods</Th>
          </tr>
          <tr>{PART_A_HEADS.map((h) => <Th key={h}>{h}</Th>)}</tr>
          <tr>{PART_A_HEADS.map((_, i) => <Th key={i}>({i + 1})</Th>)}</tr>
        </thead>
        <tbody>
          <tr>
            {cells.map((c, i) => (
              <td key={i} style={{ ...CELL, height: 110, whiteSpace: "pre-line", verticalAlign: "top" }}>{c}</td>
            ))}
          </tr>
        </tbody>
      </table>

      <div style={{ display: "flex", justifyContent: "space-between", fontSize: 9, marginTop: 4 }}>
        <span>For {importer}</span>
        <span>Signature of licensee or the warehouse keeper at the warehouse of despatch.<br />Date:</span>
      </div>

      <div style={{ textAlign: "center", fontSize: 11, marginTop: 24 }}>
        <div>Part B</div>
        <div>(to be filled by the recipient)</div>
      </div>
      <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 8.5, marginTop: 4 }}>
        <thead>
          <tr><Th span={4}>Details of receipt of goods</Th></tr>
          <tr>
            <Th>Date and time of receipt at the warehouse or customs station.</Th>
            <Th>Whether Registration No. of means of transport is matching with despatch?</Th>
            <Th>Whether the one-time-lock is found intact?</Th>
            <Th>Remarks</Th>
          </tr>
          <tr>{[1, 2, 3, 4].map((n) => <Th key={n}>({n})</Th>)}</tr>
        </thead>
        <tbody><tr>{[0, 1, 2, 3].map((n) => <td key={n} style={{ ...CELL, height: 44 }} />)}</tr></tbody>
      </table>

      <div style={{ textAlign: "center", fontSize: 9, marginTop: 10, lineHeight: 1.6 }}>
        Signature of the licensee or the warehouse keeper at the warehouse of receipt with date.
        <div>Or</div>
        Signature of the proper officer at the customs station of export with date.
      </div>
      <div style={{ textAlign: "center", fontSize: 9, marginTop: 18 }}>
        (Ruchi Bisht)<br />Under Secretary to the Government of India.<br />
        <b>F. No: 484/03/2015-LC</b>
      </div>
    </Sheet>
  );
}

/* ------------------------------------------------------------ form 3: the SPACE CERTIFICATE */

function SpaceCertificate({ pack, typed }: { pack: BondPack; typed: BondTyped }) {
  const p = pack.profile;
  const j = pack.job;
  const importer = or(p.importer_name) || or(j.consignee);
  const asTable = or(p.space_cert_style) === "table";
  const qty = [or(j.packages) && `${or(j.packages)} PKG`,
               or(j.gross_weight) && `Gross Weight: ${or(j.gross_weight)} ${or(j.gross_weight_unit) || "KGS"}`]
    .filter(Boolean).join("  ");

  return (
    <Sheet>
      {!asTable && (
        <div style={{ textAlign: "center", fontWeight: 700, fontSize: 13, marginBottom: 14 }}>
          SPACE CERTIFICATE
        </div>
      )}
      <div style={{ fontSize: 11, display: "flex", justifyContent: "space-between" }}>
        <span>Ref No: {or(typed.space_cert_ref)}</span>
        <span>Dated: {or(typed.space_cert_date)}</span>
      </div>

      <div style={{ fontSize: 11, marginTop: 16, whiteSpace: "pre-line", lineHeight: 1.6 }}>
        {"To\n" + (or(p.space_cert_to) || "The Deputy/Asst Commissioner of Customs\nBond Section\n")}
      </div>

      <p style={{ fontSize: 11, marginTop: 14 }}>Dear Sir,</p>

      {asTable ? (
        <>
          <p style={{ fontSize: 11, lineHeight: 1.6 }}>
            We have no objections to receiving the stocks as per the details below for the bonding of
            import cargo covering the below shipments.
          </p>
          <p style={{ fontSize: 11 }}>CHA Name: {or(p.cha_name)}</p>
          <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 9.5, marginTop: 8 }}>
            <thead>
              <tr>{["SL NO", "BOE NO", "DATE", "AWB/BL NO", "DESCRIPTION", "PKG", "WT", "VALUE", "DUTY"]
                .map((h) => <Th key={h}>{h}</Th>)}</tr>
            </thead>
            <tbody>
              <tr>
                {["1", or(typed.be_no), or(typed.be_date), or(j.hbl_no), or(typed.description_of_goods),
                  or(j.packages), or(j.gross_weight), or(typed.assessable_value), or(typed.duty_amount)]
                  .map((c, i) => <td key={i} style={{ ...CELL, height: 34 }}>{c}</td>)}
              </tr>
            </tbody>
          </table>
          <p style={{ fontSize: 11, marginTop: 16, lineHeight: 1.7, textAlign: "justify" }}>
            We further certified that there is sufficient space of storing in our Bonding warehouse
            under section 58/65 of customs Act, 1962 and manufacture and other Operation in warehouse
            regulation 2019 vide warehouse License no.{or(p.licence_no)} &amp; ware house code
            No. {or(p.warehouse_code)}
          </p>
        </>
      ) : (
        <>
          <p style={{ fontSize: 11, lineHeight: 1.6 }}>
            Sub: - Space availability certificate in favor of M/s {importer}, –Reg
          </p>
          <p style={{ fontSize: 11, lineHeight: 1.6, textAlign: "justify" }}>
            This is to inform that M/s. {importer}, Private bonded warehouse {or(p.licence_no)}
            {or(p.licence_date) && ` Dt ${or(p.licence_date)}`}, {or(p.warehouse_address)} have been
            accorded permission for in Bond Manufacture under Section 65 of Customs Act, 1962.
          </p>
          <p style={{ fontSize: 11, lineHeight: 1.6, textAlign: "justify" }}>
            It is hereby certified that there is sufficient space in the licensed area of the Private
            Bonded Warehouse for storing the imported goods as given below.
          </p>
          <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 10.5, marginTop: 8 }}>
            <tbody>
              {([
                ["Importer’s name", `M/s ${importer}`],
                ["IEC No & Warehouse Code", [or(p.iec_no), or(p.warehouse_code)].filter(Boolean).join(" / ")],
                ["Description of goods", or(typed.description_of_goods)],
                ["Quantity", qty],
                ["Warehouse Bill of Entry No & Date",
                  [or(typed.be_no), or(typed.be_date) && `DT ${or(typed.be_date)}`].filter(Boolean).join(" ")],
                ["Import Invoice & Date",
                  [or(j.invoice_no), or(j.invoice_date) && `Dt: ${or(j.invoice_date)}`].filter(Boolean).join(" ")],
                ["HBL No.", or(j.hbl_no)],
                ["Available Space & Space required", ""],
                ["Assessable Value", money(typed.assessable_value)],
                ["Duty Value (Duty + IGST)", money(typed.duty_amount)],
              ] as [string, string][]).map(([k, v]) => (
                <tr key={k}>
                  <td style={{ ...CELL, width: "42%" }}>{k}</td>
                  <td style={CELL}>{v}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <p style={{ fontSize: 11, marginTop: 10, lineHeight: 1.6, textAlign: "justify" }}>
            Hence, the In-bond movement of the imported goods may be permitted from the Warehouse to
            the Private Bonded Warehouse of M/s {importer} at {or(p.warehouse_address)}.
          </p>
        </>
      )}

      <p style={{ fontSize: 11, marginTop: 22 }}>Thanking you,</p>
      <p style={{ fontSize: 11, margin: 0 }}>Yours faithfully,</p>
      <p style={{ fontSize: 11, marginTop: 36 }}>for <b>{importer}</b></p>
      <p style={{ fontSize: 11, marginTop: 30 }}><b>Authorized Signatory</b></p>

      {or(p.letterhead_footer) && (
        <div style={{ borderTop: "1px solid #94a3b8", marginTop: 26, paddingTop: 6, fontSize: 9,
                      textAlign: "center", whiteSpace: "pre-line", color: "#334155" }}>
          {or(p.letterhead_footer)}
        </div>
      )}
    </Sheet>
  );
}

/* ----------------------------------------------------------------------------- small pieces */

function Sheet({ children, landscape }: { children: React.ReactNode; landscape?: boolean }) {
  return (
    <div className={landscape ? "bond-sheet bond-sheet-landscape" : "bond-sheet"} style={SHEET}>
      {children}
    </div>
  );
}

function Th({ children, span }: { children: React.ReactNode; span?: number }) {
  return <th colSpan={span} style={{ ...CELL, fontWeight: 400, textAlign: "center" }}>{children}</th>;
}

function Field({ label, value, onChange, placeholder, wide }: {
  label: string; value: string; onChange: (v: string) => void; placeholder?: string; wide?: boolean;
}) {
  return (
    <label style={{ display: "flex", flexDirection: "column", gap: 3, gridColumn: wide ? "span 2" : undefined }}>
      <span style={{ fontSize: 11, color: "#475569" }}>{label}</span>
      <input value={value} placeholder={placeholder} onChange={(e) => onChange(e.target.value)} style={INPUT} />
    </label>
  );
}

const SHEET: React.CSSProperties = {
  background: "#fff", width: "210mm", minHeight: "297mm", padding: "14mm 14mm",
  boxShadow: "0 1px 6px rgba(15,23,42,.18)", fontFamily: "'Noto Sans', Arial, sans-serif",
  color: "#000", boxSizing: "border-box",
};
const CELL: React.CSSProperties = { border: "1px solid #000", padding: "3px 4px", verticalAlign: "top" };
const BAR: React.CSSProperties = {
  position: "sticky", top: 0, zIndex: 5, background: "#fff", padding: "12px 18px",
  borderBottom: "1px solid #e2e8f0", fontFamily: "sans-serif",
};
const GRID: React.CSSProperties = {
  display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(160px, 1fr))", gap: 10, marginTop: 10,
};
const INPUT: React.CSSProperties = {
  border: "1px solid #cbd5e1", borderRadius: 6, padding: "5px 8px", fontSize: 13, minWidth: 0,
};
const BTN: React.CSSProperties = {
  border: "1px solid #cbd5e1", background: "#fff", borderRadius: 8, padding: "7px 14px",
  fontSize: 13, cursor: "pointer",
};
const NOTE: React.CSSProperties = {
  margin: "10px 0 0", fontSize: 12.5, background: "#fef3c7", border: "1px solid #fcd34d",
  borderRadius: 6, padding: "7px 10px", color: "#78350f",
};

/* The FORM is landscape and the other two are portrait, so each sheet names its own @page.
 * Everything that is screen furniture is dropped: what prints is the three forms alone. */
const PRINT_CSS = `
@page { size: A4 portrait; margin: 0; }
@page bondLandscape { size: A4 landscape; margin: 0; }
@media print {
  html, body { margin: 0 !important; padding: 0 !important; background: #fff !important; }
  .no-print { display: none !important; }
  .bond-print { background: #fff !important; padding: 0 !important; }
  .bond-sheet {
    box-shadow: none !important; margin: 0 !important; width: 210mm; min-height: 297mm;
    break-after: page; page-break-after: always;
  }
  .bond-sheet-landscape { page: bondLandscape; width: 297mm; min-height: 210mm; }
  .bond-sheet:last-child { break-after: auto; page-break-after: auto; }
  body { -webkit-print-color-adjust: exact; print-color-adjust: exact; }
}
`;
