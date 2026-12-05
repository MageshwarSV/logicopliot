import { useEffect, useMemo, useRef, useState } from "react";
import axios from "axios";
import { PDFDocument } from "pdf-lib";
import * as jobsApi from "../../api/jobs";
import * as printingApi from "../../api/printing";
import { formatDateTime } from "../../utils/dateTime";
import type { AvailablePrinters } from "../../api/printing";
import type { JobDocument, VerificationRow } from "../../types/jobs";
import { addCrossVerificationPages, splitVerifications } from "./crossVerificationPdf";

const AUTO_STATUS: Record<string, string> = {
  preparing: "being prepared", queued: "waiting for the printer", printing: "printing now", printed: "printed",
  failed: "failed", expired: "not printed (waited too long)", cancelled: "cancelled",
};

// The office printer last used in this browser - preselected next time.
const OFFICE_PRINTER_KEY = "cargora-office-printer";
const CV_KEY = "cv:1";

// The E-Docket's two sheets (front, back) print first, ticked to start.
const A4 = { width: 595.28, height: 841.89 };

/** Render the job's saved E-Docket sheets as PNGs: the E-Docket page is loaded off-screen in
 *  embed mode and draws its own sheets (window.renderEDocketPages, EDocketPage.tsx). */
async function renderEDocket(jobId: string, pages: number[]): Promise<string[]> {
  const frame = document.createElement("iframe");
  Object.assign(frame.style, { position: "fixed", left: "-10000px", top: "0", width: "1000px", height: "3000px", border: "0" });
  frame.src = `/jobs/${jobId}/e-docket?embed=1`;
  document.body.appendChild(frame);
  try {
    const started = Date.now();
    for (;;) {
      const w = frame.contentWindow as (Window & { renderEDocketPages?: (p: number[]) => Promise<string[]> }) | null;
      if (w?.renderEDocketPages) return await w.renderEDocketPages(pages);
      if (Date.now() - started > 30000) throw new Error("The e-docket did not load in time.");
      await new Promise((r) => setTimeout(r, 250));
    }
  } finally {
    frame.remove();
  }
}

/** One PDF: the e-docket sheets first, then the Cross-Verification sheet, then the documents'
 *  PDF from the server. */
async function mergePdf(docketPngs: string[], serverPdf: Blob | null,
  cross: { reference: string; groupName: string; rows: VerificationRow[] } | null): Promise<Uint8Array> {
  const out = await PDFDocument.create();
  for (const png of docketPngs) {
    const img = await out.embedPng(png);
    const page = out.addPage([A4.width, A4.height]);
    page.drawImage(img, { x: 0, y: 0, width: A4.width, height: A4.height });
  }
  if (cross) await addCrossVerificationPages(out, cross);
  if (serverPdf) {
    const src = await PDFDocument.load(await serverPdf.arrayBuffer());
    for (const p of await out.copyPages(src, src.getPageIndices())) out.addPage(p);
  }
  return out.save();
}

/** Document Capture -> "Print pages...": for the occasional print that must leave out some
 *  pages. Every document's pages as thumbnails; every classified page is ticked to start -
 *  untick the pages not to print (Unclassified pages start unticked). Print only: the job's documents are not changed. */

type PageItem =
  | { kind: "doc"; key: string; docId: string; page: number }
  | { kind: "loose"; key: string; pageId: string };

function Thumb({ load, onOpen }: { load: () => Promise<string>; onOpen: (url: string) => void }) {
  const ref = useRef<HTMLDivElement | null>(null);
  const [url, setUrl] = useState<string | null>(null);
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    let done = false;
    const io = new IntersectionObserver((entries) => {
      if (done || !entries.some((e) => e.isIntersecting)) return;
      done = true;
      io.disconnect();
      load().then(setUrl).catch(() => setUrl(""));
    }, { rootMargin: "200px" });
    io.observe(el);
    return () => io.disconnect();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  return (
    <div ref={ref} className="relative flex h-32 w-24 items-center justify-center overflow-hidden rounded bg-slate-50 dark:bg-slate-800">
      {url ? <img src={url} alt="" className="h-full w-full object-contain" /> : <span className="text-[10px] text-slate-400">{url === "" ? "no image" : "…"}</span>}
      {url && (
        <span
          role="button"
          tabIndex={0}
          onClick={(e) => { e.stopPropagation(); onOpen(url); }}
          className="absolute bottom-1 right-1 rounded bg-white/90 px-1 text-[11px] shadow hover:bg-white dark:bg-slate-900/90"
          title="See the page full size"
        >
          🔍
        </span>
      )}
    </div>
  );
}

export function PrintPagesModal({
  jobId,
  jobReference,
  slots,
  pages,
  files,
  docketPages = 2,
  onClose,
}: {
  jobId: string;
  jobReference: string;
  slots: { tdocId: string; name: string; files: JobDocument[] }[];
  pages: jobsApi.UnclassifiedPage[];
  files: jobsApi.UnclassifiedFile[];
  /** Sheets in this template's docket (DocketForms.docketPages): 0 = no docket, 1 or 2. */
  docketPages?: number;
  onClose: () => void;
}) {
  // The docket's sheets print first, ticked to start - as many as the template's docket has.
  const EDOCKET_KEYS = useMemo(() => Array.from({ length: docketPages }, (_, i) => `e:${i + 1}`), [docketPages]);
  const classified = useMemo(
    () => slots.map((s) => ({ ...s, files: s.files.filter((f) => f.is_uploaded) })).filter((s) => s.files.length > 0),
    [slots],
  );
  // Every printable page, in print order: slots in template order, each document's pages, then
  // the Unclassified pages in their on-screen order.
  const docItems = useMemo(() => classified.flatMap((s) => s.files.flatMap((f) =>
    f.source_kind === "excel" ? [] : Array.from({ length: f.page_count || 0 }, (_, i) => (
      { kind: "doc" as const, key: `${f.id}:${i + 1}`, docId: f.id, page: i + 1 }))),
  ), [classified]);
  const looseItems: PageItem[] = useMemo(() => pages.map((p) => ({ kind: "loose" as const, key: `u:${p.id}`, pageId: p.id })), [pages]);
  const excelDocIds = classified.flatMap((s) => s.files.filter((f) => f.source_kind === "excel").map((f) => f.id));

  // Starts with every page of every classified document ticked - untick what should not print.
  // Unclassified pages start unticked. Keys: page keys, Excel doc ids, "x:<file id>".
  // The Cross-Verification sheet (CV_KEY) is ticked from the start too; it only prints, and only
  // counts, when the job turns out to have checks.
  const [picked, setPicked] = useState<Set<string>>(() => new Set([...EDOCKET_KEYS, CV_KEY, ...docItems.map((i) => i.key), ...excelDocIds]));
  const [busy, setBusy] = useState<"print" | "download" | "office" | null>(null);
  // Office printing: the printers this job can go to (empty = feature off, button hidden).
  const [office, setOffice] = useState<AvailablePrinters | null>(null);
  const [officePrinter, setOfficePrinter] = useState("");
  const [sent, setSent] = useState<string | null>(null);
  useEffect(() => {
    printingApi.availableForJob(jobId).then((a) => {
      setOffice(a);
      let last = "";
      try { last = window.localStorage.getItem(OFFICE_PRINTER_KEY) ?? ""; } catch { /* storage blocked */ }
      const mine = a.my_setting?.printer_id ?? "";
      // Your own printer first (set by the Tenant Admin), then the one used last here, then the first.
      setOfficePrinter(a.printers.some((p) => p.id === mine) ? mine
        : a.printers.some((p) => p.id === last) ? last : (a.printers[0]?.id ?? ""));
    }).catch(() => setOffice(null));
  }, [jobId]);
  const showOffice = !!office?.allowed && office.can_send && office.printers.length > 0;
  const [error, setError] = useState<string | null>(null);
  // The error came from the E-Docket refusing to draw - show a link to the E-Docket page.
  const [docketError, setDocketError] = useState(false);
  const [big, setBig] = useState<string | null>(null);
  // Document Cross-Verification: one sheet after the E-Docket, ticked to start when the job has
  // checks - what needs checking first, then what matched (crossVerificationPdf.ts).
  const [cross, setCross] = useState<{ groupName: string; rows: VerificationRow[] } | null>(null);
  useEffect(() => {
    jobsApi.getJob(jobId).then((j) => {
      const rows = j.verifications ?? [];
      setCross({ groupName: j.group_name, rows });
    }).catch(() => setCross(null));
  }, [jobId]);
  const crossSplit = cross ? splitVerifications(cross.rows) : null;

  const flip = (keys: string[], on?: boolean) => {
    const n = new Set(picked);
    const turnOn = on ?? !keys.every((k) => n.has(k));
    keys.forEach((k) => (turnOn ? n.add(k) : n.delete(k)));
    setPicked(n);
  };
  const classifiedKeys = [...docItems.map((i) => i.key), ...excelDocIds];
  const unclassifiedKeys = [...looseItems.map((i) => i.key), ...files.map((f) => `x:${f.id}`)];
  const hasCross = !!cross?.rows.length;
  const pageCount = [...picked].filter((k) => k.includes(":") && !k.startsWith("x:") && (k !== CV_KEY || hasCross)).length;
  const sheetCount = [...picked].filter((k) => !k.includes(":") || k.startsWith("x:")).length;

  async function build(kind: "print" | "download" | "office") {
    if (pageCount + sheetCount === 0) {
      setError("Tick at least one page.");
      return;
    }
    setBusy(kind);
    setError(null);
    setDocketError(false);
    setSent(null);
    try {
      const documentPages: Record<string, number[]> = {};
      for (const it of docItems) {
        if (picked.has(it.key)) (documentPages[it.docId] ??= []).push(it.page);
      }
      const documents = classified.flatMap((s) => s.files.map((f) => f.id))
        .filter((id) => documentPages[id] || picked.has(id));
      const unclassifiedPages = looseItems.filter((i) => picked.has(i.key)).map((i) => (i as { pageId: string }).pageId);
      const unclassifiedFiles = files.filter((f) => picked.has(`x:${f.id}`)).map((f) => f.id);
      const docketPages = [1, 2].filter((n) => picked.has(`e:${n}`));
      const wantsServer = documents.length + unclassifiedPages.length + unclassifiedFiles.length > 0;
      const crossSheet = cross && hasCross && picked.has(CV_KEY)
        ? { reference: jobReference, groupName: cross.groupName, rows: cross.rows } : null;
      const [serverBlob, docketPngs] = await Promise.all([
        wantsServer
          ? jobsApi.printDocuments(jobId, { documents, document_pages: documentPages,
              unclassified_pages: unclassifiedPages, unclassified_files: unclassifiedFiles })
          : Promise.resolve(null),
        docketPages.length
          ? renderEDocket(jobId, docketPages).catch((err) => {
              // The e-docket refuses to draw when something on it is still unanswered, and
              // marks that refusal "E-Docket:". Show what it said - telling an operator the
              // docket "could not be drawn" when the real answer is "tick a scope" sends
              // them looking for a fault that is not there.
              // Not `instanceof Error`: the error is made inside the e-docket's own iframe, whose
              // Error is a different class from this window's - instanceof was always false, so
              // every refusal read "Could not draw the e-docket." (5 Dec 2026).
              const said = typeof (err as { message?: unknown })?.message === "string"
                ? (err as { message: string }).message : "";
              throw Object.assign(new Error(said.startsWith("E-Docket:")
                ? said.slice("E-Docket:".length).trim()
                : "Could not draw the e-docket."), { fromDocket: true });
            })
          : Promise.resolve([] as string[]),
      ]);
      const pdfBytes: BlobPart = docketPngs.length || crossSheet
        ? (await mergePdf(docketPngs, serverBlob, crossSheet)) as unknown as BlobPart
        : (serverBlob as Blob);
      if (kind === "office") {
        const r = await printingApi.sendJobToPrinter(jobId, officePrinter, new Blob([pdfBytes], { type: "application/pdf" }));
        try { window.localStorage.setItem(OFFICE_PRINTER_KEY, officePrinter); } catch { /* storage blocked */ }
        setSent(r.agent_online
          ? `Sent to ${r.printer} - ${r.print_job.pages} page${r.print_job.pages === 1 ? "" : "s"}.`
          : `Queued for ${r.printer}. Its print agent is offline - it prints as soon as the agent is back.`);
        return;
      }
      const url = URL.createObjectURL(new Blob([pdfBytes], { type: "application/pdf" }));
      if (kind === "download") {
        const a = document.createElement("a");
        a.href = url;
        a.download = `${jobReference}-pages.pdf`;
        a.click();
        setTimeout(() => URL.revokeObjectURL(url), 30000);
      } else {
        const frame = document.createElement("iframe");
        Object.assign(frame.style, { position: "fixed", width: "0", height: "0", border: "0" });
        frame.src = url;
        frame.onload = () => {
          try { frame.contentWindow?.focus(); frame.contentWindow?.print(); } catch { window.open(url, "_blank"); }
        };
        document.body.appendChild(frame);
        setTimeout(() => { frame.remove(); URL.revokeObjectURL(url); }, 5 * 60 * 1000);
      }
    } catch (err) {
      // The docket's own reason ("Tick a scope for ...") is shown as it is - it was matched on
      // the word "e-docket", which the real reason does not contain.
      let msg = (err as { fromDocket?: boolean })?.fromDocket ? (err as Error).message : "Could not build the PDF.";
      if (axios.isAxiosError(err) && err.response?.data instanceof Blob) {
        try { msg = JSON.parse(await err.response.data.text()).detail ?? msg; } catch { /* keep default */ }
      }
      setError(msg);
      setDocketError(!!(err as { fromDocket?: boolean })?.fromDocket);
    } finally {
      setBusy(null);
    }
  }

  // Click anywhere on a page to tick or untick it (the 🔍 opens it full size instead).
  const tile = (key: string, label: string, thumb: React.ReactNode) => {
    const on = picked.has(key);
    return (
      <div key={key} role="button" tabIndex={0} onClick={() => flip([key])}
        onKeyDown={(e) => { if (e.key === " " || e.key === "Enter") { e.preventDefault(); flip([key]); } }}
        className="flex cursor-pointer select-none flex-col items-center gap-1" title={on ? "Click to leave this page out" : "Click to print this page"}>
        <div className={`relative rounded border-2 ${on ? "border-indigo-500" : "border-slate-200 opacity-60 dark:border-slate-700"}`}>
          {thumb}
          {on && <span className="absolute left-1 top-1 rounded-full bg-indigo-600 px-1.5 text-[11px] font-bold text-white">✓</span>}
        </div>
        <span className="flex items-center gap-1 text-[11px] text-slate-600 dark:text-slate-300">
          <input type="checkbox" readOnly checked={on} className="pointer-events-none" /> {label}
        </span>
      </div>
    );
  };
  // A heading's tick box: ticked when everything under it is ticked; click to tick or clear it all.
  const headingBox = (keys: string[], label: string, big = false) => {
    const all = keys.length > 0 && keys.every((k) => picked.has(k));
    const some = !all && keys.some((k) => picked.has(k));
    return (
      <label className={`flex cursor-pointer items-center gap-2 ${big ? "text-xs font-semibold uppercase tracking-wider text-slate-600 dark:text-slate-300" : "text-xs font-semibold uppercase tracking-wider text-slate-500"}`}>
        <input type="checkbox" className="h-4 w-4" checked={all} disabled={keys.length === 0}
          ref={(el) => { if (el) el.indeterminate = some; }} onChange={() => flip(keys, !all)} />
        {label}
        <span className="font-normal normal-case tracking-normal text-slate-400">
          {keys.filter((k) => picked.has(k)).length} of {keys.length}
        </span>
      </label>
    );
  };
  const btn = "rounded-md border border-slate-200 px-2 py-1 hover:bg-slate-50 dark:border-slate-700 dark:hover:bg-slate-800";

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4" onClick={onClose}>
      <div className="flex max-h-[92vh] w-full max-w-5xl flex-col rounded-xl bg-white shadow-xl dark:bg-slate-900" onClick={(e) => e.stopPropagation()}>
        <div className="flex items-center justify-between border-b border-slate-200 px-5 py-3 dark:border-slate-700">
          <div>
            <h3 className="text-base font-semibold text-slate-900 dark:text-slate-50">Print pages</h3>
            <p className="text-xs text-slate-500">The E-Docket, the Cross-Verification sheet and all classified pages are ticked to start - untick any page you do not want. The E-Docket prints first, then the Cross-Verification. The job's documents are not changed.</p>
          </div>
          <button onClick={onClose} className="text-sm text-slate-500 hover:text-slate-800 dark:hover:text-slate-200">Close</button>
        </div>
        <div className="flex flex-wrap gap-2 border-b border-slate-200 px-5 py-2 text-xs dark:border-slate-700">
          <button onClick={() => flip([...EDOCKET_KEYS, ...(hasCross ? [CV_KEY] : []), ...classifiedKeys, ...unclassifiedKeys], true)} className={btn}>Select all</button>
          <button onClick={() => flip(classifiedKeys, true)} disabled={classifiedKeys.length === 0}
            title={classifiedKeys.length === 0 ? "Nothing classified on this job" : undefined}
            className={`${btn} disabled:cursor-not-allowed disabled:opacity-40`}>Select all classified</button>
          <button onClick={() => flip(unclassifiedKeys, true)} disabled={unclassifiedKeys.length === 0}
            title={unclassifiedKeys.length === 0 ? "Nothing unclassified on this job" : undefined}
            className={`${btn} disabled:cursor-not-allowed disabled:opacity-40`}>Select all unclassified</button>
          <button onClick={() => setPicked(new Set())} className="rounded-md px-2 py-1 text-slate-500 hover:bg-slate-50 dark:hover:bg-slate-800">Clear</button>
          <span className="ml-auto self-center text-slate-500">
            {pageCount} page{pageCount === 1 ? "" : "s"}{sheetCount ? ` + ${sheetCount} Excel` : ""} selected
          </span>
        </div>
        <div className="min-h-0 flex-1 overflow-y-auto px-5 py-3 text-sm">
          {(docketPages > 0 || hasCross) && <div className="mb-4 grid gap-3 md:grid-cols-2">
          {docketPages > 0 && <div className="rounded-lg border border-yellow-300 bg-yellow-50/60 p-3 dark:border-yellow-500/30 dark:bg-yellow-500/5">
            <div className="mb-2">{headingBox(EDOCKET_KEYS, "E-Docket · printed first", true)}</div>
            <div className="flex flex-wrap gap-3">
              {EDOCKET_KEYS.map((_k, i) => i + 1).map((n) => tile(`e:${n}`, `Page ${n}`,
                <div className="flex h-32 w-24 flex-col items-center justify-center gap-1 rounded border border-yellow-400 bg-[#f7f700] px-1 text-center text-[11px] font-semibold text-black">
                  <span>E-DOCKET</span><span className="font-normal">{n === 1 ? "front" : "back"}</span>
                </div>))}
            </div>
            <p className="mt-2 text-[11px] text-slate-500">As saved on the E-Docket page (its choices are saved automatically).</p>
          </div>}
          {hasCross && crossSplit && (
            <div className="rounded-lg border border-indigo-200 bg-indigo-50/50 p-3 dark:border-indigo-500/30 dark:bg-indigo-500/5">
              <div className="mb-2">{headingBox([CV_KEY], "Cross-Verification · after the E-Docket", true)}</div>
              <div className="flex flex-wrap gap-3">
                {tile(CV_KEY, "Cross-Verification",
                  <div className="flex h-32 w-24 flex-col items-center justify-center gap-1 rounded border border-indigo-200 bg-white px-1 text-center text-[11px] dark:border-indigo-500/30 dark:bg-slate-900">
                    <span className="font-semibold text-slate-800 dark:text-slate-100">CROSS-CHECK</span>
                    <span className="font-semibold text-rose-600">{crossSplit.toCheck.length} to check</span>
                    <span className="text-emerald-600">{crossSplit.matched.length} matched</span>
                  </div>)}
              </div>
              <p className="mt-2 text-[11px] text-slate-500">To check (mismatch, review, missing) at the top, then matched and accepted.</p>
            </div>
          )}
          </div>}
          {classified.length > 0 && <div className="mb-3 border-b border-slate-100 pb-2 dark:border-slate-800">{headingBox(classifiedKeys, "Classified", true)}</div>}
          {classified.map((s) => (
            <div key={s.tdocId} className="mb-4 ml-2">
              <div className="mb-1">{headingBox(s.files.flatMap((f) => f.source_kind === "excel" ? [f.id]
                : Array.from({ length: f.page_count || 0 }, (_, i) => `${f.id}:${i + 1}`)), s.name)}</div>
              {s.files.map((f) => {
                const keys = f.source_kind === "excel" ? [f.id]
                  : Array.from({ length: f.page_count || 0 }, (_, i) => `${f.id}:${i + 1}`);
                return (
                  <div key={f.id} className="mb-3 rounded-lg border border-slate-100 p-2 dark:border-slate-800">
                    <div className="mb-2 flex items-center gap-2">
                      <span className="min-w-0 truncate font-medium text-slate-700 dark:text-slate-200" title={f.original_name ?? ""}>{f.original_name ?? "Document"}</span>
                      <button onClick={() => flip(keys)} className="shrink-0 text-xs text-indigo-600 hover:underline">
                        {keys.every((k) => picked.has(k)) ? "Unselect pages" : "Select all pages"}
                      </button>
                    </div>
                    <div className="flex flex-wrap gap-3">
                      {f.source_kind === "excel"
                        ? tile(f.id, `Sheet ${f.sheet_name ?? ""}`, <div className="flex h-32 w-24 items-center justify-center rounded border border-emerald-200 bg-emerald-50 text-[11px] font-semibold text-emerald-700 dark:border-emerald-500/30 dark:bg-emerald-500/10 dark:text-emerald-300">Excel sheet</div>)
                        : keys.map((k, i) => tile(k, `Page ${i + 1}`,
                            <Thumb load={() => jobsApi.jobDocPageUrl(jobId, f.id, i + 1)} onOpen={setBig} />))}
                    </div>
                  </div>
                );
              })}
            </div>
          ))}
          {looseItems.length === 0 && files.length === 0 && classified.length > 0 && (
            <p className="text-xs text-slate-400"><span className="font-semibold uppercase tracking-wider">Unclassified</span> – none on this job.</p>
          )}
          {(looseItems.length > 0 || files.length > 0) && (
            <div className="mb-2">
              <div className="mb-2 border-b border-slate-100 pb-2 dark:border-slate-800">{headingBox(unclassifiedKeys, "Unclassified", true)}</div>
              <div className="flex flex-wrap gap-3">
                {pages.map((p) => tile(`u:${p.id}`, `${p.group_label ? `${p.group_label} · ` : ""}${p.original_filename.slice(0, 18)} p${p.page_number}`,
                  <Thumb load={() => jobsApi.unclassifiedPageImageUrl(jobId, p.id)} onOpen={setBig} />))}
                {files.map((f) => tile(`x:${f.id}`, f.original_filename.slice(0, 22),
                  <div className="flex h-32 w-24 items-center justify-center rounded border border-emerald-200 bg-emerald-50 px-1 text-center text-[11px] font-semibold text-emerald-700 dark:border-emerald-500/30 dark:bg-emerald-500/10 dark:text-emerald-300">Excel file</div>))}
              </div>
            </div>
          )}
          {classified.length === 0 && looseItems.length === 0 && files.length === 0 && (
            <p className="text-xs text-slate-400">No documents on this job yet.</p>
          )}
        </div>
        <div className="flex items-center justify-end gap-2 border-t border-slate-200 px-5 py-3 dark:border-slate-700">
          {error && (
            <p className="mr-auto text-xs text-rose-600">
              {error}
              {/* Same tab: the E-Docket's "Save & back to Print pages" returns here with this
                  dialog open again (?print=1 on the job page). */}
              {docketError && (
                <a href={`/jobs/${jobId}/e-docket?back=print`}
                  className="ml-2 font-medium text-indigo-600 underline hover:text-indigo-800">
                  Open E-Docket
                </a>
              )}
            </p>
          )}
          {!error && sent && <p className="mr-auto text-xs font-medium text-emerald-700 dark:text-emerald-300">✓ {sent}</p>}
          {!error && !sent && office?.auto_print && (
            <p className={`mr-auto text-xs ${office.auto_print.status === "failed" ? "text-rose-600" : "text-slate-600 dark:text-slate-300"}`}
              title={office.auto_print.error ?? undefined}>
              🖨 Printed automatically: {AUTO_STATUS[office.auto_print.status] ?? office.auto_print.status} on {office.auto_print.printer}
              {" · "}{formatDateTime(office.auto_print.printed_at ?? office.auto_print.created_at)}
              {office.auto_print.error ? " · see note" : ""}
            </p>
          )}
          {!error && !sent && !office?.auto_print && showOffice && office?.my_setting?.printer_id && (
            <p className="mr-auto text-xs text-slate-500" title="Set by your Tenant Admin">
              Your printer: {office.printers.find((p) => p.id === office.my_setting?.printer_id)?.name ?? "—"}
              {" · "}auto print {office.my_setting.auto_print && office.my_setting.auto_print_enabled
                ? printingApi.PRINT_WHEN_LABEL[office.my_setting.print_when].toLowerCase() : "off"}
            </p>
          )}
          <button onClick={() => build("download")} disabled={busy !== null}
            className="rounded-lg border border-slate-200 px-3 py-1.5 text-sm font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50 dark:border-slate-700 dark:text-slate-200 dark:hover:bg-slate-800">
            {busy === "download" ? "Building…" : "Download PDF"}
          </button>
          <button onClick={() => build("print")} disabled={busy !== null}
            className="rounded-lg bg-indigo-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-indigo-700 disabled:opacity-50">
            {busy === "print" ? "Building…" : "Print"}
          </button>
          {showOffice && (
            <div className="ml-2 flex items-center overflow-hidden rounded-lg border border-violet-300 dark:border-violet-500/40">
              <button onClick={() => build("office")} disabled={busy !== null || !officePrinter}
                title={office?.cover_sheet ? "Sends these pages to the office printer, with a cover sheet in front" : "Sends these pages to the office printer"}
                className="bg-violet-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-violet-700 disabled:opacity-50">
                {busy === "office" ? "Sending…" : "🖨 Send to office printer"}
              </button>
              <select value={officePrinter} onChange={(e) => setOfficePrinter(e.target.value)} disabled={busy !== null}
                aria-label="Office printer"
                className="max-w-[14rem] border-0 bg-white py-1.5 pl-2 pr-7 text-sm text-slate-700 focus:ring-0 dark:bg-slate-900 dark:text-slate-200">
                {office!.printers.map((p) => (
                  <option key={p.id} value={p.id}>{p.name}{p.online ? "" : " (offline)"}</option>
                ))}
              </select>
            </div>
          )}
        </div>
      </div>
      {big && (
        <div className="fixed inset-0 z-[60] flex items-center justify-center bg-black/70 p-6" onClick={(e) => { e.stopPropagation(); setBig(null); }}>
          <img src={big} alt="" className="max-h-full max-w-full rounded bg-white" />
        </div>
      )}
    </div>
  );
}
