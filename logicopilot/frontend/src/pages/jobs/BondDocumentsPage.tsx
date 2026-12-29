import { useCallback, useEffect, useRef, useState } from "react";
import { useParams } from "react-router-dom";
import * as bondApi from "../../api/bond";
import type { BondPack, BondTyped } from "../../api/bond";

/* The bond document pack, as the three printed forms.
 *
 * A warehoused import moves to the importer's own private bonded warehouse on three forms that
 * are always submitted together - the broker's NOTE FOR ORDER, the transfer FORM of the
 * Warehoused Goods (Removal) Regulations (landscape, Part A and Part B), and the importer's
 * SPACE CERTIFICATE.
 *
 * ANYTHING A PERSON WRITES ON THE PAPER IS A BOX HERE. Nothing is hardcoded into the form -
 * not even the "N.A" answers, because the five real packs disagree about them: question 9 is
 * "YES" on Flextronics and blank on Foxconn and Yuzhan, question 13 is "N.A" on one and "N.Ap"
 * on another. A fixed answer would put words on a customs form that the importer never gave,
 * and nobody could change them. So every such value is typed on the form and kept on the job;
 * left empty it prints as an empty space to be written in by hand, exactly like the paper.
 *
 * Printing is the browser's own, as the E-Docket does it: @page gives A4, the FORM names its
 * own landscape page, and Download PDF is the same dialog with Save as PDF chosen.
 */

const EMPTY: BondTyped = {
  be_no: "", be_date: "", gross_weight: "", assessable_value: "", duty_amount: "", description_of_goods: "",
  marks_and_numbers: "", warehouse_code: "", tb_no: "", t_no: "", space_cert_ref: "",
  space_cert_date: "", letter_date: "", q9_same_importer: "", q10_other_importer: "",
  q11_bond_sale_file: "", q12_bond_sale_date: "", q13_eou_dta: "", q15_bank_guarantee: "",
  form_export_station: "", form_removal_at: "", form_transport: "", form_container_no: "",
  form_lock_no: "", form_tb_date: "", space_available: "", inbond_from: "",
};

const or = (v: string | undefined | null) => (v || "").trim();
const money = (v: string) => (or(v) ? `${or(v)}/-` : "");
/** Gross weight as the forms print it: the BE's own (ICEGATE first copy, KGS) when the pack has it,
 *  else the job's Gross Wt with its unit. */
const grossWt = (j: BondPack["job"], typed: BondTyped) =>
  or(typed.gross_weight) ? `${or(typed.gross_weight)} KGS`
    : or(j.gross_weight) ? `${or(j.gross_weight)} ${or(j.gross_weight_unit) || "KGS"}` : "";

type Setter = (key: keyof BondTyped, value: string) => void;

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
      .then((p) => { setPack(p); setTyped({ ...EMPTY, ...p.typed }); setSavedAt(p.saved_at); })
      .catch(() => setError("Could not load this job's bond pack."));
  }, [jobId]);

  const queueSave = useCallback((next: BondTyped) => {
    if (saveTimer.current) window.clearTimeout(saveTimer.current);
    saveTimer.current = window.setTimeout(() => {
      bondApi.saveBondPack(jobId, next)
        .then((p) => { setPack(p); setSavedAt(p.saved_at); setError(null); })
        .catch(() => setError("Could not save — your typing is still on screen."));
    }, 800);
  }, [jobId]);

  // Print / Download PDF save the pack first (a saved pack is what is billed - 3 pages a job,
  // once): what prints is then also on file for a reprint. A failed save still prints.
  const printNow = () => {
    if (saveTimer.current) window.clearTimeout(saveTimer.current);
    bondApi.saveBondPack(jobId, typed)
      .then((p) => { setPack(p); setSavedAt(p.saved_at); })
      .catch(() => undefined)
      .finally(() => window.print());
  };

  const set: Setter = (key, value) => {
    const next = { ...typed, [key]: value };
    setTyped(next);
    queueSave(next);
  };

  if (error && !pack) return <div style={{ padding: 24, fontFamily: "sans-serif" }}>{error}</div>;
  if (!pack) return <div style={{ padding: 24, fontFamily: "sans-serif" }}>Loading…</div>;

  return (
    <div className="bond-print" style={{ background: "#f1f5f9", minHeight: "100vh", paddingBottom: 40 }}>
      <style>{PRINT_CSS}</style>

      <div className="no-print" style={BAR}>
        <strong style={{ fontSize: 15 }}>Bond documents · {pack.job.reference}</strong>
        <span style={{ color: "#64748b", fontSize: 13 }}>
          {pack.job.consignee || "no consignee on this job"}
        </span>
        {pack.warehouses.length > 0 && (
          <label style={{ fontSize: 13, display: "flex", gap: 6, alignItems: "center" }}>
            Warehouse
            <select value={typed.warehouse_code} onChange={(e) => set("warehouse_code", e.target.value)} style={INPUT}>
              <option value="">— pick one —</option>
              {pack.warehouses.map((w) => (
                <option key={w.warehouse_code} value={w.warehouse_code}>
                  {w.branch_label} ({w.warehouse_code})
                </option>
              ))}
            </select>
          </label>
        )}
        <span style={{ marginLeft: "auto", display: "flex", gap: 8 }}>
          <button type="button" style={BTN} onClick={printNow}
            title="Opens the print dialog — choose ‘Save as PDF’ as the destination to download">
            Download PDF
          </button>
          <button type="button" onClick={printNow}
            style={{ ...BTN, background: "#4f46e5", color: "#fff", borderColor: "#4f46e5" }}>
            Print
          </button>
        </span>
        <p style={{ flexBasis: "100%", margin: "8px 0 0", fontSize: 12, color: "#64748b" }}>
          Every <span style={{ background: "#fef9c3", padding: "0 4px" }}>shaded box</span> is yours to
          type in — nothing is filled in for you that the paper does not always say. Leave one empty and it
          prints as an empty space to write in by hand.
          {savedAt && <> Saved {new Date(savedAt).toLocaleString()}{pack.saved_by ? ` by ${pack.saved_by}` : ""}.</>}
          {error && <strong style={{ color: "#b91c1c" }}> {error}</strong>}
        </p>
        {!pack.profile.warehouse_code && (
          <p style={NOTE}>
            {pack.warehouses.length > 1
              ? "This customer has more than one bonded warehouse — pick which one above, or the bond number, warehouse code and licence print blank."
              : "No bonded warehouse on file for this customer, so the bond number, warehouse code and licence print blank. Add it in Tenant Admin → Master Data → Bonded Warehouses."}
          </p>
        )}
      </div>

      <div className="bond-sheets"
           style={{ display: "flex", flexDirection: "column", alignItems: "center", gap: 20,
                    paddingTop: 20, overflowX: "auto" }}>
        <NoteForOrder pack={pack} typed={typed} set={set} />
        <TransferForm pack={pack} typed={typed} set={set} />
        <SpaceCertificate pack={pack} typed={typed} set={set} />
      </div>
    </div>
  );
}

/* ------------------------------------------------------------------ form 1: NOTE FOR ORDER */

function NoteForOrder({ pack, typed, set }: { pack: BondPack; typed: BondTyped; set: Setter }) {
  const p = pack.profile;
  const j = pack.job;
  const importer = or(p.importer_name) || or(j.consignee);
  const qty = [or(j.packages) && `${or(j.packages)} PKG`,
               grossWt(j, typed) && `GR. WT ${grossWt(j, typed)}`]
    .filter(Boolean).join("  / ");

  /** A numbered question: Hindi line, English line, and either a value or a box to type in. */
  const Q = ({ n, hi, en, children }: { n: string; hi?: string; en: string; children: React.ReactNode }) => (
    <tr style={{ verticalAlign: "top" }}>
      <td style={{ width: 22, padding: "3px 0" }}>{n}</td>
      <td style={{ width: "46%", padding: "3px 6px 3px 0", lineHeight: 1.35 }}>
        {hi && <div>{hi}</div>}
        <div>{en}</div>
      </td>
      <td style={{ padding: "3px 0", whiteSpace: "pre-line", lineHeight: 1.35 }}>: {children}</td>
    </tr>
  );

  return (
    <Sheet>
      <div style={{ textAlign: "center", fontWeight: 700, fontSize: 15, textDecoration: "underline" }}>
        आदेश हेतु टिप्पणी / NOTE FOR ORDER
      </div>

      <div style={{ display: "flex", justifyContent: "space-between", marginTop: 10, fontSize: 11 }}>
        <div>
          <div>सं.सं./T.No.: <Edit w={110} v={typed.t_no} on={(x) => set("t_no", x)} /></div>
          <div>बंधपत्र सं./ Bond No.: <b>{or(p.bond_no)}</b> DT: {or(p.bond_date)}</div>
        </div>
        <div style={{ textAlign: "right" }}>
          <div>Dated/दिनांक:</div>
          <div>TB No/टीबी सं.: <Edit w={110} v={typed.tb_no} on={(x) => set("tb_no", x)} /></div>
        </div>
      </div>

      <p style={{ fontSize: 10.5, margin: "8px 0 2px", lineHeight: 1.5 }}>
        कृपया नीचे दिये गये ब्यौरे के अनुसार सीमा शुल्क अधिनियम 1962 की धारा {or(p.request_section) || "65"} के
        अधीन भांडागारित माल के हस्तांतरण की माँग करते हुए मेसर्स से प्राप्त दिनांक का पत्र देखें।
      </p>
      <p style={{ fontSize: 10.5, margin: "0 0 10px", lineHeight: 1.5, textAlign: "justify" }}>
        Please see the letter dated <Edit w={90} v={typed.letter_date} on={(x) => set("letter_date", x)} />{" "}
        from <b>M/s {importer}</b> have already filed a General Bond under Sec.{" "}
        {or(p.bond_section) || "59(2)"} of C.A 62 for warehousing goods imported by us during the year{" "}
        {or(p.bond_year)}. We, therefore, request you to debit our General Bond for the following import
        and allow warehousing of the same at the following warehouse (for which we enclose space
        availability certificate)
      </p>

      <table style={{ width: "100%", fontSize: 10.5, borderCollapse: "collapse" }}>
        <tbody>
          <Q n="1." hi="भांडागार/सीएफएस का नाम जहाँ माल पड़ा है" en="Name of the Warehouse/CFS where goods are lying">
            {or(p.cfs_name)}
          </Q>
          <Q n="2." hi="आयतक के भाडागार का पता जहां माल भेजने हो" en="Address of the Importer W/H where goods are proposed">
            {[importer, or(p.warehouse_address)].filter(Boolean).join("\n")}
          </Q>
          <Q n="3." en="Description of goods">
            <Edit w={300} v={typed.description_of_goods} on={(x) => set("description_of_goods", x)} />
          </Q>
          <Q n="4." hi="भा. आ.बि.सं. व तारीख" en="WH B/E No. & date">
            <Edit w={120} v={typed.be_no} on={(x) => set("be_no", x)} /> /{" "}
            <Edit w={100} v={typed.be_date} on={(x) => set("be_date", x)} />
          </Q>
          <Q n="5." hi="हस्तांतरण करने के लिए प्रस्तावित मात्रा" en="Quantity proposed to be transferred">{qty}</Q>
          <Q n="6." hi="नि. के अ. माल का मूल्य" en="Value of goods U/r">
            <Edit w={150} v={typed.assessable_value} on={(x) => set("assessable_value", x)} suffix="/-" />
          </Q>
          <Q n="7." hi="शामिल शुल्क की राशि" en="Duty amount involved">
            <Edit w={150} v={typed.duty_amount} on={(x) => set("duty_amount", x)} suffix="/-" />
          </Q>
          <Q n="8." hi="आ.लि.के अनुसार मूल आयातक का नाम" en="Name of the original importer as per B/E">{importer}</Q>
          <Q n="9." hi="क्या माल को एक ही आयातक के दूसरे भांडागार में हस्तांतरित किया जाना है"
             en="Whether goods are to be transferred to Another Warehouse of the same importer?">
            <Edit w={160} v={typed.q9_same_importer} on={(x) => set("q9_same_importer", x)} />
          </Q>
          <Q n="10." hi="यदि क्र.सं.9 का उत्तर न है तो माल हस्तांतरित करने वाले आयातक का नाम"
             en="If answer to S.No.9 is NO, name of the Importer who intend to transfer the goods">
            <Edit w={220} v={typed.q10_other_importer} on={(x) => set("q10_other_importer", x)} />
          </Q>
          <Q n="11." hi="क्या इन बॉन्ड सेल स.आ. द्वारा अनुमोदित है । यदि हाँ तो फा.सं बताएं"
             en="Whether in bond Sale approved by AC. If yes, Please quote the File number">
            <Edit w={220} v={typed.q11_bond_sale_file} on={(x) => set("q11_bond_sale_file", x)} />
          </Q>
          <Q n="12." hi="स.आ. द्वारा इन बॉन्ड सेल के लिए दिये गये अनुमोदन की तारीख"
             en="Date of approval in bond sales by AC">
            <Edit w={160} v={typed.q12_bond_sale_date} on={(x) => set("q12_bond_sale_date", x)} />
          </Q>
          <Q n="13." hi="क्या आयातक के पास ईओयू या डीटीए इकाई है" en="Whether importer is having EOU or DTA unit">
            <Edit w={160} v={typed.q13_eou_dta} on={(x) => set("q13_eou_dta", x)} />
          </Q>
          <Q n="14." hi="खरीद प्रमाणपत्र/स्पेस प्रमाण पत्र सं. एवं जारी करने वाला प्राधिकारी"
             en="Procurement Certificate/Space Certificate No. and issuing authority:">
            <Edit w={300} v={typed.space_cert_ref} on={(x) => set("space_cert_ref", x)} />
          </Q>
          <Q n="15." hi="प्रस्तुत बैंक गारंटी / बीमा का ब्योरा" en="Details of Bank Guarantee / Insurance furnished">
            <Edit w={160} v={typed.q15_bank_guarantee} on={(x) => set("q15_bank_guarantee", x)} />
          </Q>
          <Q n="16." hi="पारगमन बीमा सं.& वैधता दिनांक" en="Transit Insurance Policy No. & Validity Date:">
            {[or(p.insurance_policy), or(p.insurance_valid_to) && `VT ${or(p.insurance_valid_to)}`]
              .filter(Boolean).join(" ")}
          </Q>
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

/* The fourteen columns, with the share of the width each one has on the paper form - measured
 * off the printed sheet, not guessed. Left to the browser they come out even, and (12)
 * Registration No., which is the widest box on the paper, ends up the same sliver as (8)
 * Value, which only ever holds a number. */
const PART_A_HEADS: [string, string][] = [
  ["Bill of Entry No. and date (if applicable).", "9.4%"],
  ["Warehouse code and address.", "7.5%"],
  ["Bond No. and date.", "5%"],
  ["Description of goods.", "6.9%"],
  ["Description and No. of packages.", "5.6%"],
  ["Marks and numbers on packages.", "5%"],
  ["Weight and quantity.", "5%"],
  ["Value.", "3.4%"],
  ["Deposit in another warehouse (Furnish warehouse", "7.2%"],
  ["For export by air or sea or land or post (Furnish details of customs station).", "9.1%"],
  ["Date and time of removal.", "5.3%"],
  ["Registration No. and details of means of transport.", "16%"],
  ["Container No. (if applicable).", "6.6%"],
  ["One- time- lock No.", "7.8%"],
];

function TransferForm({ pack, typed, set }: { pack: BondPack; typed: BondTyped; set: Setter }) {
  const p = pack.profile;
  const j = pack.job;
  const importer = or(p.importer_name) || or(j.consignee);

  const cells: React.ReactNode[] = [
    [or(typed.be_no), or(typed.be_date)].filter(Boolean).join(" / "),
    [or(p.warehouse_code), or(p.warehouse_address)].filter(Boolean).join("\n"),
    [or(p.bond_no), or(p.bond_date)].filter(Boolean).join(" / "),
    or(typed.description_of_goods),
    or(j.packages) && `${or(j.packages)} PKG`,
    <Edit key="marks" w={70} v={typed.marks_and_numbers} on={(x) => set("marks_and_numbers", x)} />,
    grossWt(j, typed),
    or(typed.assessable_value),
    [`A/o ${importer}`, or(p.licence_no), or(p.warehouse_address)].filter(Boolean).join("\n"),
    <Edit key="exp" w={80} v={typed.form_export_station} on={(x) => set("form_export_station", x)} />,
    <Edit key="rem" w={70} v={typed.form_removal_at} on={(x) => set("form_removal_at", x)} />,
    <Edit key="tra" w={120} v={typed.form_transport} on={(x) => set("form_transport", x)} />,
    <Edit key="cnt" w={70} v={typed.form_container_no} on={(x) => set("form_container_no", x)} />,
    <Edit key="lok" w={70} v={typed.form_lock_no} on={(x) => set("form_lock_no", x)} />,
  ];

  return (
    <Sheet landscape>
      {/* Top right, with room to write - the paper leaves a clear run after each dash. */}
      <div style={{ display: "flex", justifyContent: "flex-end", fontSize: 10, marginBottom: 2 }}>
        <div style={{ textAlign: "left", minWidth: 210 }}>
          <div style={{ display: "flex", gap: 6, alignItems: "baseline" }}>
            <span style={{ whiteSpace: "nowrap" }}>TB NO-</span>
            <Edit w={150} v={typed.tb_no} on={(x) => set("tb_no", x)} />
          </div>
          <div style={{ display: "flex", gap: 6, alignItems: "baseline", marginTop: 3 }}>
            <span style={{ whiteSpace: "nowrap" }}>DATE-</span>
            <Edit w={150} v={typed.form_tb_date} on={(x) => set("form_tb_date", x)} />
          </div>
        </div>
      </div>
      <div style={{ textAlign: "center", fontSize: 11, lineHeight: 1.4 }}>
        <div>FORM</div>
        <div>(See clause (iv) of sub-regulation (1) of regulation 2)</div>
        <div>Part A</div>
        <div>(to be filled at the dispatch warehouse)</div>
      </div>

      <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 8.5, marginTop: 6,
                      tableLayout: "fixed" }}>
        <colgroup>{PART_A_HEADS.map(([h, w]) => <col key={h} style={{ width: w }} />)}</colgroup>
        <thead>
          <tr>
            <Th span={1}>Import details</Th>
            <Th span={2}>Details of warehousing</Th>
            <Th span={5}>Goods</Th>
            <Th span={2}>Purpose of removal</Th>
            <Th span={4}>Details of despatch of goods</Th>
          </tr>
          <tr>{PART_A_HEADS.map(([h]) => <Th key={h}>{h}</Th>)}</tr>
          <tr>{PART_A_HEADS.map((_, i) => <Th key={i}>({i + 1})</Th>)}</tr>
        </thead>
        <tbody>
          <tr>
            {cells.map((c, i) => (
              <td key={i} style={{ ...CELL, height: 125, whiteSpace: "pre-line", verticalAlign: "top",
                                   wordBreak: "break-word" }}>{c}</td>
            ))}
          </tr>
        </tbody>
      </table>

      <div style={{ display: "flex", justifyContent: "space-between", fontSize: 9, marginTop: 4 }}>
        <span>For {importer}</span>
        <span>Signature of licensee or the warehouse keeper at the warehouse of despatch.<br />Date:</span>
      </div>

      <div style={{ textAlign: "center", fontSize: 11, marginTop: 14 }}>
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

      <div style={{ textAlign: "center", fontSize: 9, marginTop: 6, lineHeight: 1.6 }}>
        Signature of the licensee or the warehouse keeper at the warehouse of receipt with date.
        <div>Or</div>
        Signature of the proper officer at the customs station of export with date.
      </div>
      <div style={{ textAlign: "center", fontSize: 9, marginTop: 10 }}>
        (Ruchi Bisht)<br />Under Secretary to the Government of India.<br />
        <b>F. No: 484/03/2015-LC</b>
      </div>
    </Sheet>
  );
}

/* ------------------------------------------------------------ form 3: the SPACE CERTIFICATE */

function SpaceCertificate({ pack, typed, set }: { pack: BondPack; typed: BondTyped; set: Setter }) {
  const p = pack.profile;
  const j = pack.job;
  const importer = or(p.importer_name) || or(j.consignee);
  const asTable = or(p.space_cert_style) === "table";
  const qty = [or(j.packages) && `${or(j.packages)} PKG`,
               grossWt(j, typed) && `Gross Weight: ${grossWt(j, typed)}`]
    .filter(Boolean).join("  ");

  const letterhead = or(p.letterhead_footer);

  return (
    <Sheet>
      {letterhead && p.letterhead_at_top && (
        <div style={{ borderBottom: "2px solid #94a3b8", paddingBottom: 6, marginBottom: 16,
                      fontSize: 9, textAlign: "right", whiteSpace: "pre-line", color: "#334155" }}>
          {letterhead}
        </div>
      )}
      {!asTable && (
        <div style={{ textAlign: "center", fontWeight: 700, fontSize: 13, marginBottom: 14 }}>
          SPACE CERTIFICATE
        </div>
      )}
      <div style={{ fontSize: 11, display: "flex", justifyContent: "space-between" }}>
        <span>Ref No: <Edit w={200} v={typed.space_cert_ref} on={(x) => set("space_cert_ref", x)} /></span>
        <span>Dated: <Edit w={110} v={typed.space_cert_date} on={(x) => set("space_cert_date", x)} /></span>
      </div>

      <div style={{ fontSize: 11, marginTop: 16, whiteSpace: "pre-line", lineHeight: 1.6 }}>
        {"To\n" + (or(p.space_cert_to) || "The Deputy/Asst Commissioner of Customs\nBond Section")}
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
                  or(j.packages), or(typed.gross_weight) || or(j.gross_weight), or(typed.assessable_value), or(typed.duty_amount)]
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
            {or(p.licence_date) && ` Dt ${or(p.licence_date)}`}, {or(p.warehouse_address)}{" "}
            {or(p.permission_text)}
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
                ["Available Space & Space required", null],
                ["Assessable Value", money(typed.assessable_value)],
                ["Duty Value (Duty + IGST)", money(typed.duty_amount)],
              ] as [string, string | null][]).map(([k, v]) => (
                <tr key={k}>
                  <td style={{ ...CELL, width: "42%" }}>{k}</td>
                  <td style={CELL}>
                    {v === null
                      ? <Edit w={240} v={typed.space_available} on={(x) => set("space_available", x)} />
                      : v}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <p style={{ fontSize: 11, marginTop: 10, lineHeight: 1.6, textAlign: "justify" }}>
            Hence, the In-bond movement of the imported goods may be permitted from the Warehouse at{" "}
            <Edit w={110} v={typed.inbond_from} on={(x) => set("inbond_from", x)} /> to the Private Bonded
            Warehouse of M/s {importer} at {or(p.warehouse_address)}.
          </p>
        </>
      )}

      <p style={{ fontSize: 11, marginTop: 22 }}>Thanking you,</p>
      <p style={{ fontSize: 11, margin: 0 }}>Yours faithfully,</p>
      <p style={{ fontSize: 11, marginTop: 36 }}>for <b>{importer}</b></p>
      <p style={{ fontSize: 11, marginTop: 30 }}><b>Authorized Signatory</b></p>

      {letterhead && !p.letterhead_at_top && (
        <div style={{ borderTop: "1px solid #94a3b8", marginTop: 26, paddingTop: 6, fontSize: 9,
                      textAlign: "center", whiteSpace: "pre-line", color: "#334155" }}>
          {letterhead}
        </div>
      )}
    </Sheet>
  );
}

/* ----------------------------------------------------------------------------- small pieces */

/** A box on the printed form. Shaded on screen so it is obvious what can be typed; on paper it
 *  is the value alone, and an empty one is an empty space to write in - like the paper pack. */
function Edit({ v, on, w, suffix }: { v: string; on: (x: string) => void; w: number; suffix?: string }) {
  return (
    <>
      <input
        value={v}
        onChange={(e) => on(e.target.value)}
        className="bond-edit"
        style={{ width: w, maxWidth: "100%", font: "inherit", color: "inherit", padding: "0 2px",
                 border: "none", borderBottom: "1px dotted #94a3b8", background: "#fef9c3",
                 outline: "none" }}
      />
      {suffix && v.trim() ? suffix : ""}
    </>
  );
}

/** A4. The FORM is landscape and has to BE landscape on screen too, not only in the print
 *  stylesheet: squeezed into a portrait sheet its fourteen columns wrap into unreadable
 *  slivers, and what you are checking before you print is then not what prints. */
function Sheet({ children, landscape }: { children: React.ReactNode; landscape?: boolean }) {
  return (
    <div
      className={landscape ? "bond-sheet bond-sheet-landscape" : "bond-sheet"}
      style={landscape
        ? { ...SHEET, width: "297mm", minHeight: "210mm", padding: "10mm" }
        : SHEET}
    >
      {children}
    </div>
  );
}

function Th({ children, span }: { children: React.ReactNode; span?: number }) {
  return <th colSpan={span} style={{ ...CELL, fontWeight: 400, textAlign: "center" }}>{children}</th>;
}

const SHEET: React.CSSProperties = {
  background: "#fff", width: "210mm", minHeight: "297mm", padding: "14mm 14mm",
  boxShadow: "0 1px 6px rgba(15,23,42,.18)", fontFamily: "'Noto Sans', Arial, sans-serif",
  color: "#000", boxSizing: "border-box",
};
const CELL: React.CSSProperties = { border: "1px solid #000", padding: "3px 4px", verticalAlign: "top" };
const BAR: React.CSSProperties = {
  position: "sticky", top: 0, zIndex: 5, background: "#fff", padding: "12px 18px",
  borderBottom: "1px solid #e2e8f0", fontFamily: "sans-serif", display: "flex",
  alignItems: "center", gap: 12, flexWrap: "wrap",
};
const INPUT: React.CSSProperties = {
  border: "1px solid #cbd5e1", borderRadius: 6, padding: "5px 8px", fontSize: 13, minWidth: 0,
};
const BTN: React.CSSProperties = {
  border: "1px solid #cbd5e1", background: "#fff", borderRadius: 8, padding: "7px 14px",
  fontSize: 13, cursor: "pointer",
};
const NOTE: React.CSSProperties = {
  flexBasis: "100%", margin: "6px 0 0", fontSize: 12.5, background: "#fef3c7",
  border: "1px solid #fcd34d", borderRadius: 6, padding: "7px 10px", color: "#78350f",
};

/* The FORM is landscape and the other two are portrait, so each sheet names its own @page.
 * The typing boxes lose their shading and their rule on paper: what prints is the value, or
 * the blank space somebody writes into. */
const PRINT_CSS = `
@page { size: A4 portrait; margin: 0; }
@page bondLandscape { size: A4 landscape; margin: 0; }
@media print {
  html, body { margin: 0 !important; padding: 0 !important; background: #fff !important; }
  .no-print { display: none !important; }
  .bond-print { background: #fff !important; padding: 0 !important; }
  /* On screen the sheets are stacked with a gap and a top padding. Left in place when
     printing, those few millimetres push every sheet past the bottom of its own page: the
     download came back as six pages - a blank one after the Note for Order, and the foot of
     the FORM and of the certificate each stranded on a page of their own. Measured, not
     guessed: printing the same markup through headless Chrome gives 6 pages with this rule
     missing and 3 with it, nothing clipped. */
  .bond-sheets { display: block !important; gap: 0 !important; padding: 0 !important;
                 overflow: visible !important; align-items: initial !important; }
  /* min-height is dropped for print. 297mm is 793.7 CSS px, which rounds UP to 794 - one
     pixel TALLER than the page it is sitting on - so every sheet shed a sliver onto a page of
     its own: first a blank one, then the FORM's "(Ruchi Bisht)" footer. Measured: with the
     forcing off, the three sheets are 260.3mm, 196.3mm and 236.8mm against pages of 297, 210
     and 297, so each is comfortably inside its own page and break-after does the rest. */
  .bond-sheet {
    box-shadow: none !important; margin: 0 !important; width: 210mm;
    min-height: 0 !important; height: auto !important;
    break-after: page; page-break-after: always;
  }
  .bond-sheet-landscape { page: bondLandscape; width: 297mm; padding: 10mm !important; }
  .bond-sheet:last-child { break-after: auto; page-break-after: auto; }
  .bond-edit { background: transparent !important; border: none !important; }
  body { -webkit-print-color-adjust: exact; print-color-adjust: exact; }
}
`;
