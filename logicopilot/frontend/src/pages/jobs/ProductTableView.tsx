import { useEffect, useMemo, useRef, useState, type KeyboardEvent as ReactKeyboardEvent, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { Check, FileText, Filter, ListPlus, Search, TableProperties, TextPen, Trash2 } from "lucide-react";
import * as jobsApi from "../../api/jobs";
import { getMasterList, type MasterEntry } from "../../api/erpRules";
import { BrandLogo } from "../../components/BrandLogo";
import { Button } from "../../components/ui/Button";
import { Pagination } from "../../components/ui/Pagination";
import type { JobFieldValue } from "../../types/jobs";
import type { BulkInvoice, BulkLine } from "./BulkUpdateParts";

/** One row of the list: a product line and the invoice it is on. */
interface Row extends BulkLine {
  key: string;
  inv: string;
  invLabel: string;
}

/** Product Details (job screen, Required Details Review; the header's Product Table button,
 *  next to Print pages): a full-screen popup with the products of every invoice of the job
 *  (All invoices, the default, with an Invoice column) or of one invoice, picked at the top.
 *  The bulk updates start on the same choice.
 *
 *  The list: Sr No, then the template's own Combined Description, Quantity, Unit, Unit Price,
 *  Amount, CTH, Dump CTH, Document CTH and Country of Origin fields (each found by the field's own name, headed by
 *  its display name; a column the template has no field for is left out). Every cell saves
 *  itself when it is left - there is no draft and no Save button - except Dump CTH and Document
 *  CTH, the two sources the CTH picker chooses between (picked on the product card). Enter saves
 *  and moves down the column. Search, a filter (needs a value / no CTH), 20-50-100 rows a page,
 *  and the job screen's own bulk updates, each opened by the blue icon beside its column heading
 *  (Description, Unit, CTH, Country, IGST Levy Sr No). The tick boxes
 *  mark rows for the operator's own checking; nothing acts on them.
 *
 *  A click on a Sr No opens that product's own card underneath - the very same card as on the
 *  job screen (renderCard), with every field and everything it can do there: the CTH picker,
 *  tariff search, dropdowns, Delete, Insert below. */
export function ProductTableView({
  jobRef,
  onClose,
  invoices,
  activeInvoiceId,
  onOpenInvoice,
  columns,
  readOnly,
  isFlagged,
  renderCard,
  bulk,
  reload,
  extraColumns,
  onDeleteRow,
  onInsertBelow,
}: {
  jobRef: string;
  onClose: () => void;
  /** Every invoice of the job with its product lines (own values, looked-up CTH values, typed
   *  per-line values). */
  invoices: BulkInvoice[];
  /** The invoice open on the job screen - the only one whose product card can be drawn. */
  activeInvoiceId: string;
  /** Open another invoice on the job screen (behind the popup), for its product card. */
  onOpenInvoice: (id: string) => void;
  /** The product card's fields: label_name and the name shown for it. */
  columns: { label: string; name: string }[];
  readOnly: boolean;
  /** Mandatory and blank, or named by an ERP failure - red, as on a card. */
  isFlagged: (fv: JobFieldValue) => boolean;
  /** The job screen's own product card for one line of the open invoice. */
  renderCard: (row: [number, JobFieldValue[]]) => ReactNode;
  /** The job screen's own bulk dialogs, opened on an invoice choice ("all" or an invoice id):
   *  Bulk Update PQU, Apply CTH, Apply Country, a per-line field; Combined Description is the
   *  open invoice's own. */
  bulk?: {
    pqu: (scope: string) => void;
    descriptions: () => void;
    cth?: (scope: string) => void;
    country?: (scope: string) => void;
    /** Per-line typed fields with their own bulk update (IGST Levy Sr No). */
    lineFields?: { label: string; name: string; open: (scope: string) => void }[];
  };
  /** Per-line typed fields shown as extra columns (Additional Details' "one value per product
   *  line" fields the table also carries - IGST Levy Sr No). */
  extraColumns?: { label: string; name: string }[];
  reload: () => Promise<void>;
  /** The product card's own Delete and + Insert below, for any invoice's line (invoice id,
   *  product number). Left out when the job can't be changed. */
  onDeleteRow?: (invoiceId: string, n: number) => void;
  onInsertBelow?: (invoiceId: string, n: number) => void;
}) {
  // Which invoices are listed: "all" (the default) or one invoice's id.
  const multi = invoices.length > 1;
  const [scope, setScope] = useState("all");
  useEffect(() => {
    if (scope !== "all" && !invoices.some((i) => i.id === scope)) setScope("all");
  }, [scope, invoices]);
  const showInvoice = multi && scope === "all";
  const rows = useMemo<Row[]>(
    () => (scope === "all" ? invoices : invoices.filter((i) => i.id === scope)).flatMap((i) =>
      i.lines.map((l) => ({ ...l, key: `${i.id}:${l.n}`, inv: i.id, invLabel: i.label }))),
    [invoices, scope],
  );
  const [selected, setSelected] = useState<string | null>(null);
  const selectedIdx = selected == null ? -1 : rows.findIndex((r) => r.key === selected);
  const selectedRow = selectedIdx === -1 ? undefined : rows[selectedIdx];
  // A product deleted from its card (lines renumber) closes the card rather than show another.
  useEffect(() => {
    if (selected != null && selectedIdx === -1) setSelected(null);
  }, [selected, selectedIdx]);
  // A product of another invoice: that invoice opens on the job screen behind the popup, so its
  // card below is the job screen's own.
  const select = (r: Row | undefined) => {
    if (!r) return setSelected(null);
    if (r.inv !== activeInvoiceId) onOpenInvoice(r.inv);
    setSelected(r.key);
  };
  const [ticked, setTicked] = useState<Set<string>>(new Set());
  const [query, setQuery] = useState("");
  const [filter, setFilter] = useState<"all" | "attention" | "nocth">("all");
  const [filterOpen, setFilterOpen] = useState(false);
  // Column filters, the way a spreadsheet does them: pick the values you want to see in a
  // column and only those rows are listed, so a whole set - every line on one CTH, say - can
  // be worked through and its IGST or unit put right together (4S, 23 Dec 2026).
  const [colFilters, setColFilters] = useState<Record<string, string[]>>({});
  const [openFilterCol, setOpenFilterCol] = useState<string | null>(null);
  const [valueQuery, setValueQuery] = useState("");
  const [pageSize, setPageSize] = useState(20);
  const [page, setPage] = useState(1);
  const listRef = useRef<HTMLDivElement>(null);

  // Esc closes the card first, then the popup - never while a box is being typed in, and
  // never while one of the bulk dialogs is open on top.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      const t = e.target as HTMLElement | null;
      if (t && (t.tagName === "INPUT" || t.tagName === "SELECT" || t.tagName === "TEXTAREA")) return;
      // Another popup (a Modal is drawn at the body's top level too) opened over this one.
      const popups = Array.from(document.body.children).filter((el) => el.classList.contains("fixed") && el.classList.contains("inset-0"));
      if (popups.length > 1) return;
      if (openFilterCol) setOpenFilterCol(null);
      else if (filterOpen) setFilterOpen(false);
      else if (selected != null) setSelected(null);
      else onClose();
    };
    window.addEventListener("keydown", onKey);
    const overflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => {
      window.removeEventListener("keydown", onKey);
      document.body.style.overflow = overflow;
    };
  }, [onClose, selected, filterOpen, openFilterCol]);

  // The list's columns, in the ERP's order, each found by the template field's own name.
  const norm = (x: string) => x.toLowerCase().replace(/[_\s]+/g, " ").trim();
  const columnFor = (names: string[]) => {
    for (const want of names) {
      const hit = columns.find((c) => norm(c.label) === want);
      if (hit) return hit;
    }
    return undefined;
  };
  const listColumns = [
    columnFor(["combined description", "combined product description", "product description", "description"]),
    columnFor(["item quantity", "quantity", "product quantity"]),
    columnFor(["product quantity unit", "product quantity type", "quantity unit", "unit"]),
    columnFor(["unit price", "item unit price", "rate"]),
    columnFor(["product amount", "amount", "item amount"]),
    columnFor(["cth"]),
    columnFor(["dump cth number", "dump cth"]),
    columnFor(["document cth"]),
    columnFor(["countryoforigincode", "country of origin code", "country of origin"]),
    ...(extraColumns ?? []),
  ].filter((c): c is { label: string; name: string } => !!c);
  // The CTH picker's two sources: shown, but chosen on the product card, not typed over.
  const pickerSource = (label: string) => /^(dump cth( number)?|document cth)$/.test(norm(label));
  const isCth = (label: string) => norm(label) === "cth";
  const numeric = (label: string) => {
    const l = norm(label);
    return /quantity|price|amount|rate/.test(l) && !/(unit|type)$/.test(l);
  };

  const valueOf = (r: BulkLine, label: string) =>
    r.cells.find((fv) => fv.label_name === label) ??
    r.lookedUp.find((fv) => fv.label_name === label && !fv.standalone_multi_value) ??
    r.ask.find((fv) => fv.label_name === label);

  /** A column's value for the list and for its filter: "" when the row has none. */
  const cellText = (r: BulkLine, label: string) => (valueOf(r, label)?.value ?? "").trim();
  const BLANK = "\u2014 blank \u2014";
  /** Does this row pass every column filter but `except` (that one is left out so a column's
   *  own list still offers all of its values, the way a spreadsheet does it)? */
  const passesColumns = (r: BulkLine, except: string | null) => {
    for (const [label, wanted] of Object.entries(colFilters)) {
      if (!wanted.length || label === except) continue;
      const v = cellText(r, label) || BLANK;
      if (!wanted.includes(v)) return false;
    }
    return true;
  };
  /** Every value this column holds, with how many rows have it - narrowed by the OTHER
   *  columns' filters, so the choices never offer something that would show nothing. */
  const valuesIn = (label: string) => {
    const count = new Map<string, number>();
    for (const r of rows) {
      if (!passesColumns(r, label)) continue;
      const v = cellText(r, label) || BLANK;
      count.set(v, (count.get(v) ?? 0) + 1);
    }
    return [...count.entries()].sort((a, b) =>
      a[0] === BLANK ? 1 : b[0] === BLANK ? -1 : a[0].localeCompare(b[0], undefined, { numeric: true }));
  };
  const activeFilters = Object.entries(colFilters).filter(([, v]) => v.length);
  const clearColumn = (label: string) =>
    setColFilters((f) => {
      const next = { ...f };
      delete next[label];
      return next;
    });

  const shown = useMemo(() => {
    const q = query.trim().toLowerCase();
    const cthCol = listColumns.find((c) => isCth(c.label));
    return rows.filter((r) => {
      const vals = listColumns.map((c) => valueOf(r, c.label));
      if (q && !String(r.n).startsWith(q) && !(showInvoice && r.invLabel.toLowerCase().includes(q))
        && !vals.some((fv) => (fv?.value ?? "").toLowerCase().includes(q))) return false;
      if (filter === "attention" && !vals.some((fv) => fv && isFlagged(fv))) return false;
      if (filter === "nocth" && cthCol && (valueOf(r, cthCol.label)?.value ?? "").trim()) return false;
      return passesColumns(r, null);
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [rows, query, filter, colFilters, columns, isFlagged, showInvoice]);
  const lastPage = Math.max(1, Math.ceil(shown.length / pageSize));
  useEffect(() => setPage(1), [query, filter, colFilters, pageSize, scope]);
  useEffect(() => {
    if (page > lastPage) setPage(lastPage);
  }, [page, lastPage]);
  const pageRows = shown.slice((page - 1) * pageSize, page * pageSize);
  const allTicked = pageRows.length > 0 && pageRows.every((r) => ticked.has(r.key));

  // Update: the box being typed in saves when it is left - leave it, then move on.
  const confirmTyping = () => (document.activeElement as HTMLElement | null)?.blur?.();
  const go = (idx: number) => {
    confirmTyping();
    const row = rows[idx];
    if (!row) return;
    select(row);
    const at = shown.findIndex((r) => r.key === row.key);
    if (at !== -1) setPage(Math.floor(at / pageSize) + 1);
    setTimeout(() => listRef.current?.querySelector(`[data-pt-row="${row.key}"]`)?.scrollIntoView({ block: "nearest" }), 0);
  };

  // A column's bulk update, opened by the blue icon beside its heading (on the table's own
  // invoice choice): Description = Combined Description, Unit = PQU, CTH, Country, a per-line
  // typed field (IGST Levy Sr No).
  const bulkFor = (label: string, idx: number): { tip: string; open: () => void } | undefined => {
    if (readOnly || !bulk) return undefined;
    const l = norm(label);
    if (idx === 0 && /description/.test(l)) return { tip: "Bulk edit Description - how each product's description is put together", open: bulk.descriptions };
    if (/(unit|type)$/.test(l) && /quantity|unit/.test(l) && !/price/.test(l)) return { tip: "Bulk edit Unit (PQU) - all products, a range, or every product with one unit", open: () => bulk.pqu(scope) };
    if (isCth(label) && bulk.cth) return { tip: "Bulk edit CTH - all products, a range, or every product on one code", open: () => bulk.cth?.(scope) };
    if (/countryoforigin|country of origin/.test(l) && bulk.country) return { tip: "Bulk edit Country - all products, a range, or every product of one country", open: () => bulk.country?.(scope) };
    const f = (bulk.lineFields ?? []).find((x) => x.label === label);
    if (f) return { tip: `Bulk edit ${f.name} - all products, a range, or every product with one value`, open: () => f.open(scope) };
    return undefined;
  };

  const filterLabels = { all: "All products", attention: "Needs a value", nocth: "No CTH yet" } as const;

  return createPortal(
    <div className="fixed inset-0 z-50 flex flex-col bg-slate-50" role="dialog" aria-modal="true" aria-label="Product Details">
      {/* Top bar: brand, what this is, the bulk updates, Close. */}
      <div className="flex items-center justify-between gap-4 border-b border-slate-200 bg-white px-6 py-3">
        <div className="flex min-w-0 items-center gap-5">
          <BrandLogo size={30} />
          <div className="h-10 w-px bg-slate-200" />
          <div className="min-w-0">
            <p className="text-lg font-semibold text-ink">Product Details</p>
            <p className="truncate text-xs text-slate-500">
              Job: {jobRef}
              <span className="mx-2 text-slate-300">|</span>
              {scope === "all"
                ? (multi ? `All ${invoices.length} invoices` : `Invoice: ${invoices[0]?.label ?? ""}`)
                : `Invoice: ${invoices.find((i) => i.id === scope)?.label ?? ""}`}
            </p>
          </div>
        </div>
        <div className="flex shrink-0 items-center gap-2">
          <Button variant="secondary" onClick={onClose} className="ml-2">
            Close
          </Button>
        </div>
      </div>

      {/* Count, how-to, search, filter. */}
      <div className="flex flex-wrap items-center justify-between gap-3 px-6 py-3">
        <div className="flex flex-wrap items-center gap-4">
          {multi && (
            <label className="inline-flex items-center gap-2 text-sm font-semibold text-ink">
              <FileText className="h-4 w-4 text-brand-600" />
              Invoice:
              <select
                value={scope}
                onChange={(e) => {
                  confirmTyping();
                  setSelected(null);
                  setScope(e.target.value);
                }}
                className="rounded-lg border border-brand-200 bg-white px-2.5 py-1.5 text-sm font-medium text-ink outline-none focus:border-brand-500"
              >
                <option value="all">All invoices ({invoices.length})</option>
                {invoices.map((i) => (
                  <option key={i.id} value={i.id}>{i.label} ({i.lines.length})</option>
                ))}
              </select>
            </label>
          )}
          <span className="inline-flex items-center gap-2 rounded-lg bg-brand-50 px-3 py-1.5 text-sm font-semibold text-ink">
            <TableProperties className="h-4 w-4 text-brand-600" />
            Products
            <span className="rounded-md bg-brand-100 px-1.5 text-brand-700">{rows.length}</span>
          </span>
          {ticked.size > 0 && (
            <span className="text-xs text-slate-500">
              {ticked.size} ticked ·{" "}
              <button type="button" className="text-brand-600 hover:underline" onClick={() => setTicked(new Set())}>
                clear
              </button>
            </span>
          )}
          <p className="text-xs text-slate-500">
            {readOnly ? "View only" : "Type in a cell to edit"}
            <span className="mx-2 text-slate-300">|</span>
            Enter to next product
            <span className="mx-2 text-slate-300">|</span>
            Click Sr No. to view full product
          </p>
        </div>
        <div className="relative flex items-center gap-2">
          <label className="flex w-72 items-center gap-2 rounded-lg border border-slate-200 bg-white px-3 py-1.5 focus-within:border-brand-500">
            <Search className="h-4 w-4 text-slate-400" />
            <input
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Search description, CTH..."
              className="w-full bg-transparent text-sm outline-none placeholder:text-slate-400"
            />
          </label>
          <button
            type="button"
            onClick={() => setFilterOpen((o) => !o)}
            title={`Filter: ${filterLabels[filter]}`}
            className={`rounded-lg border p-2 ${filter === "all" ? "border-slate-200 bg-white text-slate-500" : "border-brand-300 bg-brand-50 text-brand-700"} hover:bg-slate-50`}
          >
            <Filter className="h-4 w-4" />
          </button>
          {filterOpen && (
            <div className="absolute right-0 top-full z-30 mt-1 w-48 rounded-lg border border-slate-200 bg-white py-1 shadow-lg">
              {(Object.keys(filterLabels) as (keyof typeof filterLabels)[]).map((k) => (
                <button
                  key={k}
                  type="button"
                  onClick={() => {
                    setFilter(k);
                    setFilterOpen(false);
                  }}
                  className="flex w-full items-center justify-between px-3 py-1.5 text-left text-sm text-slate-700 hover:bg-slate-50"
                >
                  {filterLabels[k]}
                  {filter === k && <Check className="h-4 w-4 text-brand-600" />}
                </button>
              ))}
            </div>
          )}
        </div>
      </div>

      {activeFilters.length > 0 && (
        <div className="mx-6 mb-2 flex flex-wrap items-center gap-2">
          <span className="text-xs font-medium text-slate-500">Showing only:</span>
          {activeFilters.map(([label, values]) => {
            const col = listColumns.find((c) => c.label === label);
            return (
              <span key={label} className="inline-flex items-center gap-1 rounded-full border border-brand-200 bg-brand-50 px-2.5 py-1 text-xs text-brand-700">
                {col?.name ?? label}: {values.length === 1 ? values[0] : `${values.length} values`}
                <button
                  type="button"
                  onClick={() => clearColumn(label)}
                  aria-label={`Stop filtering by ${col?.name ?? label}`}
                  className="ml-0.5 rounded-full px-1 text-brand-500 hover:bg-brand-100 hover:text-brand-800"
                >
                  &times;
                </button>
              </span>
            );
          })}
          <button type="button" onClick={() => setColFilters({})} className="text-xs text-slate-500 underline hover:text-slate-700">
            Clear all
          </button>
          <span className="text-xs text-slate-500">{shown.length} of {rows.length} products</span>
        </div>
      )}

      <div className={`mx-6 flex min-h-0 flex-col rounded-xl border border-slate-200 bg-white shadow-sm ${selected == null ? "flex-1" : ""}`}>
        <div ref={listRef} className="min-h-0 flex-1 overflow-auto rounded-t-xl" style={selected == null ? undefined : { maxHeight: "34vh" }}>
          <table className="min-w-full border-separate border-spacing-0 text-left text-sm">
            <thead>
              <tr>
                <th className="sticky top-0 z-10 w-10 border-b border-slate-200 bg-slate-50 px-3 py-2.5">
                  <input
                    type="checkbox"
                    aria-label="Tick every product on this page"
                    checked={allTicked}
                    onChange={() =>
                      setTicked((t) => {
                        const next = new Set(t);
                        pageRows.forEach((r) => (allTicked ? next.delete(r.key) : next.add(r.key)));
                        return next;
                      })
                    }
                    className="h-4 w-4 rounded border-slate-300 accent-brand-600"
                  />
                </th>
                {showInvoice && (
                  <th className="sticky top-0 z-10 whitespace-nowrap border-b border-slate-200 bg-slate-50 px-3 py-2.5 text-xs font-semibold text-ink">Invoice</th>
                )}
                <th className="sticky top-0 z-10 border-b border-slate-200 bg-slate-50 px-3 py-2.5 text-xs font-semibold text-ink">Sr No</th>
                {listColumns.map((c, idx) => {
                  const b = bulkFor(c.label, idx);
                  return (
                    <th
                      key={c.label}
                      className={`sticky top-0 z-10 whitespace-nowrap border-b border-l border-slate-200 bg-slate-50 px-3 py-2.5 text-xs font-semibold text-ink ${numeric(c.label) ? "text-right" : ""}`}
                    >
                      <span className="relative inline-flex items-center gap-2">
                        {c.name}
                        <button
                          type="button"
                          onClick={() => {
                            confirmTyping();
                            setValueQuery("");
                            setOpenFilterCol((o) => (o === c.label ? null : c.label));
                          }}
                          title={`Filter by ${c.name}`}
                          aria-label={`Filter by ${c.name}`}
                          className={`inline-flex h-7 w-7 items-center justify-center rounded-md border transition-colors ${
                            (colFilters[c.label] ?? []).length
                              ? "border-brand-300 bg-brand-100 text-brand-700"
                              : "border-slate-200 bg-white text-slate-400 hover:bg-slate-100 hover:text-slate-600"
                          }`}
                        >
                          <Filter className="h-3.5 w-3.5" />
                        </button>
                        {openFilterCol === c.label && (
                          <div className="absolute left-0 top-full z-30 mt-1 w-64 rounded-lg border border-slate-200 bg-white p-2 shadow-lg">
                            <div className="mb-2 flex items-center gap-1 rounded-md border border-slate-200 px-2 py-1">
                              <Search className="h-3.5 w-3.5 text-slate-400" />
                              <input
                                autoFocus
                                value={valueQuery}
                                onChange={(e) => setValueQuery(e.target.value)}
                                placeholder="Find a value"
                                className="w-full text-xs font-normal outline-none"
                              />
                            </div>
                            <div className="mb-2 flex items-center justify-between text-xs font-normal">
                              <button
                                type="button"
                                className="text-brand-600 hover:underline"
                                onClick={() =>
                                  setColFilters((f) => ({
                                    ...f,
                                    [c.label]: valuesIn(c.label)
                                      .filter(([v]) => v.toLowerCase().includes(valueQuery.trim().toLowerCase()))
                                      .map(([v]) => v),
                                  }))
                                }
                              >
                                Select all
                              </button>
                              <button type="button" className="text-slate-500 hover:underline" onClick={() => clearColumn(c.label)}>
                                Clear
                              </button>
                            </div>
                            <div className="max-h-60 overflow-auto">
                              {valuesIn(c.label)
                                .filter(([v]) => v.toLowerCase().includes(valueQuery.trim().toLowerCase()))
                                .map(([v, n]) => {
                                  const on = (colFilters[c.label] ?? []).includes(v);
                                  return (
                                    <label key={v} className="flex cursor-pointer items-center gap-2 rounded px-1 py-1 text-xs font-normal hover:bg-slate-50">
                                      <input
                                        type="checkbox"
                                        checked={on}
                                        onChange={() =>
                                          setColFilters((f) => {
                                            const cur = f[c.label] ?? [];
                                            const next = on ? cur.filter((x) => x !== v) : [...cur, v];
                                            return { ...f, [c.label]: next };
                                          })
                                        }
                                        className="h-3.5 w-3.5 rounded border-slate-300 accent-brand-600"
                                      />
                                      <span className="flex-1 truncate" title={v}>{v}</span>
                                      <span className="text-slate-400">{n}</span>
                                    </label>
                                  );
                                })}
                              {valuesIn(c.label).length === 0 && (
                                <p className="px-1 py-2 text-xs font-normal text-slate-500">Nothing to filter by.</p>
                              )}
                            </div>
                          </div>
                        )}
                        {b && (
                          <button
                            type="button"
                            onClick={() => {
                              confirmTyping();
                              b.open();
                            }}
                            title={b.tip}
                            aria-label={b.tip}
                            className="inline-flex h-7 w-7 items-center justify-center rounded-md border border-brand-200 bg-brand-50 text-brand-600 transition-colors hover:bg-brand-100 hover:text-brand-700"
                          >
                            <TextPen className="h-4 w-4" />
                          </button>
                        )}
                      </span>
                    </th>
                  );
                })}
                {(onDeleteRow || onInsertBelow) && (
                  <th className="sticky top-0 z-10 border-b border-l border-slate-200 bg-slate-50 px-3 py-2.5 text-xs font-semibold text-ink">Actions</th>
                )}
              </tr>
            </thead>
            <tbody>
              {pageRows.map((r, rowIdx) => {
                const { n, key } = r;
                const on = key === selected || ticked.has(key);
                return (
                  <tr key={key} data-pt-row={key} className={on ? "bg-brand-50" : "hover:bg-slate-50"}>
                    <td className="border-b border-slate-100 px-3 py-1">
                      <input
                        type="checkbox"
                        aria-label={`Tick product ${n}`}
                        checked={ticked.has(key)}
                        onChange={() =>
                          setTicked((t) => {
                            const next = new Set(t);
                            if (next.has(key)) next.delete(key);
                            else next.add(key);
                            return next;
                          })
                        }
                        className="h-4 w-4 rounded border-slate-300 accent-brand-600"
                      />
                    </td>
                    {showInvoice && (
                      <td className="max-w-[12rem] truncate whitespace-nowrap border-b border-slate-100 px-3 py-1 text-xs text-slate-600" title={r.invLabel}>
                        {r.invLabel}
                      </td>
                    )}
                    <td className="border-b border-slate-100 px-1 py-1">
                      <button
                        type="button"
                        onClick={() => {
                          confirmTyping();
                          select(key === selected ? undefined : r);
                        }}
                        title={`Open product ${n} - every field`}
                        className={`rounded px-2 py-1 font-semibold hover:bg-brand-100 hover:underline ${key === selected ? "text-brand-700" : "text-brand-600"}`}
                      >
                        {n}
                      </button>
                    </td>
                    {listColumns.map((c, colIdx) => {
                      const fv = valueOf(r, c.label);
                      return (
                        <td key={c.label} className="border-b border-l border-slate-100 px-1.5 py-1">
                          {fv ? (
                            <TableCell
                              key={fv.id}
                              fv={fv}
                              editable={!readOnly && !pickerSource(c.label)}
                              flagged={isFlagged(fv)}
                              numeric={numeric(c.label)}
                              digitsOnly={isCth(c.label)}
                              wide={colIdx === 0}
                              cellId={`${rowIdx}:${colIdx}`}
                              reload={reload}
                            />
                          ) : (
                            <span className="block px-2 text-center text-slate-300">—</span>
                          )}
                        </td>
                      );
                    })}
                    {(onDeleteRow || onInsertBelow) && (
                      <td className="whitespace-nowrap border-b border-l border-slate-100 px-2 py-1">
                        {onDeleteRow && (
                          <button
                            type="button"
                            onClick={() => { confirmTyping(); onDeleteRow(r.inv, n); }}
                            disabled={(invoices.find((i) => i.id === r.inv)?.lines.length ?? 0) < 2}
                            title={`Delete product ${n}${multi ? ` of ${r.invLabel}` : ""}`}
                            aria-label={`Delete product ${n}`}
                            className="rounded-md p-1.5 text-slate-400 hover:bg-rose-50 hover:text-rose-600 disabled:opacity-30"
                          >
                            <Trash2 className="h-4 w-4" />
                          </button>
                        )}
                        {onInsertBelow && (
                          <button
                            type="button"
                            onClick={() => { confirmTyping(); onInsertBelow(r.inv, n); }}
                            title={`Insert product lines below product ${n}${multi ? ` of ${r.invLabel}` : ""}`}
                            aria-label={`Insert below product ${n}`}
                            className="rounded-md p-1.5 text-slate-400 hover:bg-brand-50 hover:text-brand-600"
                          >
                            <ListPlus className="h-4 w-4" />
                          </button>
                        )}
                      </td>
                    )}
                  </tr>
                );
              })}
              {pageRows.length === 0 && (
                <tr>
                  <td colSpan={listColumns.length + (showInvoice ? 3 : 2) + (onDeleteRow || onInsertBelow ? 1 : 0)} className="px-6 py-10 text-center text-sm text-slate-500">
                    No product matches {query.trim() ? `"${query.trim()}"` : ""} {filter !== "all" ? `(${filterLabels[filter]})` : ""}
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
        <div className="flex items-center gap-4 rounded-b-xl border-t border-slate-100 px-4 py-3">
          <label className="flex shrink-0 items-center gap-2 text-sm text-slate-500">
            Rows per page:
            <select
              value={pageSize}
              onChange={(e) => setPageSize(Number(e.target.value))}
              className="rounded-lg border border-slate-200 bg-white px-2 py-1 text-sm text-ink"
            >
              {[20, 50, 100].map((k) => (
                <option key={k} value={k}>
                  {k}
                </option>
              ))}
            </select>
          </label>
          <div className="min-w-0 flex-1 [&>div]:border-t-0 [&>div]:pt-0">
            <Pagination page={page} pageSize={pageSize} total={shown.length} onPageChange={setPage} noun="products" />
          </div>
        </div>
      </div>

      {selectedRow && (
        <div className="mt-3 flex min-h-0 flex-1 flex-col border-t border-slate-200 bg-white">
          <div className="flex items-center justify-between gap-3 border-b border-slate-200 px-6 py-2">
            <p className="text-sm font-semibold text-ink">
              Product {selectedRow.n}
              {multi && <span className="font-normal text-slate-500"> · {selectedRow.invLabel}</span>}
              <span className="font-normal text-slate-500"> · {selectedIdx + 1} of {rows.length} · every field · saves as you go</span>
            </p>
            <div className="flex items-center gap-2">
              <Button size="sm" variant="secondary" disabled={selectedIdx === 0} onClick={() => go(selectedIdx - 1)}>
                Previous
              </Button>
              <Button size="sm" variant="secondary" disabled={selectedIdx === rows.length - 1} onClick={() => go(selectedIdx + 1)}>
                Next
              </Button>
              <Button
                size="sm"
                variant="secondary"
                onClick={() => {
                  confirmTyping();
                  setSelected(null);
                }}
              >
                Close product
              </Button>
            </div>
          </div>
          <div className="min-h-0 flex-1 overflow-auto bg-slate-50 p-4">
            <div className="mx-auto max-w-5xl rounded-lg bg-white">
              {selectedRow.inv === activeInvoiceId ? (
                renderCard([selectedRow.n, selectedRow.cells])
              ) : (
                <p className="px-6 py-10 text-center text-sm text-slate-500">Opening {selectedRow.invLabel}...</p>
              )}
            </div>
          </div>
        </div>
      )}
      {selected == null && <div className="h-4 shrink-0" />}
    </div>,
    document.body,
  );
}

/** Enter: on to the same column of the next product that has an editable cell there. */
function focusBelow(cellId: string): boolean {
  const [row, col] = cellId.split(":").map(Number);
  const next = Array.from(document.querySelectorAll<HTMLElement>(`[data-pt-col="${col}"]`))
    .map((el) => ({ el, row: Number(el.dataset.ptRow) }))
    .filter((x) => x.row > row)
    .sort((a, b) => a.row - b.row)[0];
  if (!next) return false;
  next.el.focus();
  if (next.el instanceof HTMLInputElement) next.el.select();
  return true;
}

/** One list cell: the value, typed over in place and saved when the cell is left - the same
 *  save as a card box (corrected_value). A fixed list stays a dropdown. */
function TableCell({
  fv,
  editable,
  flagged,
  numeric,
  digitsOnly,
  wide,
  cellId,
  reload,
}: {
  fv: JobFieldValue;
  editable: boolean;
  flagged: boolean;
  numeric: boolean;
  /** CTH: digits only, at most 8, as on the card. */
  digitsOnly: boolean;
  /** The description column - room for a long line. */
  wide: boolean;
  /** "row:column" in the list, for Enter's move down. */
  cellId: string;
  reload: () => Promise<void>;
}) {
  const saved = fv.value ?? "";
  const [draft, setDraft] = useState(saved);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState(false);
  const [typing, setTyping] = useState(false);
  // A box feeding an ERP country / currency code (Country of Origin): the ERP's own list, as the
  // card's box offers it - a code the ERP knows, never free text.
  const [masterList, setMasterList] = useState<MasterEntry[] | null>(null);
  useEffect(() => {
    if (!editable || !fv.erp_master) return;
    let live = true;
    getMasterList(fv.erp_master).then((l) => { if (live) setMasterList(l); }).catch(() => undefined);
    return () => { live = false; };
  }, [editable, fv.erp_master]);
  // Esc puts the saved value back: the blur that follows must not save what was typed.
  const discard = useRef(false);
  // A reload (this cell's own save, the card, Apply CTH ...) brings the new value in.
  useEffect(() => setDraft(saved), [saved]);

  const tone = flagged
    ? "border-rose-300 bg-rose-50 text-rose-800"
    : error
      ? "border-amber-300 bg-amber-50 text-amber-900"
      : "border-transparent text-slate-700";
  const align = numeric ? "text-right tabular-nums" : "";
  const size = wide ? "min-w-[28rem]" : numeric ? "min-w-[7rem]" : "min-w-[6rem]";

  if (!editable) {
    return (
      <div className={`truncate rounded border px-2 py-1 ${tone} ${align} ${size}`} title={saved || "Picked on the product card"}>
        {saved || <span className="text-slate-300">—</span>}
      </div>
    );
  }

  const commit = async (next: string) => {
    if (next === saved) return;
    setSaving(true);
    setError(false);
    try {
      await jobsApi.correctFieldValue(fv.id, next);
      await reload();
    } catch {
      setError(true);
    } finally {
      setSaving(false);
    }
  };
  const [ptRow, ptCol] = cellId.split(":");
  const nav = { "data-pt-row": ptRow, "data-pt-col": ptCol };
  const box = `w-full rounded border px-2 py-1 outline-none hover:border-slate-300 focus:border-brand-500 focus:bg-white ${tone} ${align} ${size} ${saving ? "opacity-60" : ""}`;

  if (fv.fixed_options?.length || masterList) {
    const parsed = masterList
      ? masterList.map((m) => ({ value: m.code, label: `${m.code} - ${m.name}` }))
      : (fv.fixed_options ?? []).map((o) => {
      const i = o.indexOf(":");
      return i === -1 ? { value: o, label: o } : { value: o.slice(0, i).trim(), label: o.slice(i + 1).trim() };
    });
    return (
      <select
        {...nav}
        className={box}
        value={draft}
        disabled={saving}
        title={error ? "Could not save - try again" : undefined}
        onChange={(e) => {
          setDraft(e.target.value);
          void commit(e.target.value);
        }}
        onKeyDown={(e: ReactKeyboardEvent<HTMLSelectElement>) => {
          if (e.key === "Enter") {
            e.preventDefault();
            focusBelow(cellId);
          }
        }}
      >
        <option value="" />
        {draft && !parsed.some((o) => o.value === draft) && <option value={draft}>{draft} (not in the list)</option>}
        {parsed.map((o) => (
          <option key={o.value} value={o.value}>
            {o.label}
          </option>
        ))}
      </select>
    );
  }
  return (
    <input
      {...nav}
      className={box}
      value={numeric && !typing ? grouped(draft) : draft}
      disabled={saving}
      onFocus={() => setTyping(true)}
      inputMode={digitsOnly ? "numeric" : undefined}
      title={error ? "Could not save - try again" : flagged ? "Mandatory - needs a value" : draft || undefined}
      onChange={(e) => setDraft(digitsOnly ? e.target.value.replace(/\D/g, "").slice(0, 8) : e.target.value)}
      onBlur={() => {
        setTyping(false);
        if (discard.current) {
          discard.current = false;
          return;
        }
        void commit(draft.trim() === saved.trim() ? saved : draft);
      }}
      onKeyDown={(e: ReactKeyboardEvent<HTMLInputElement>) => {
        if (e.key === "Enter") {
          e.preventDefault();
          // Leaving the cell saves it (onBlur); the next product's cell takes the focus.
          if (!focusBelow(cellId)) (e.target as HTMLInputElement).blur();
        }
        if (e.key === "Escape") {
          discard.current = true;
          setDraft(saved);
          (e.target as HTMLInputElement).blur();
        }
      }}
    />
  );
}

/** 223112.60 -> 223,112.60 for reading; only while the cell is not being typed in, and never
 *  saved that way - the value itself is untouched. Anything that is not a plain number stays. */
function grouped(v: string): string {
  const m = /^(-?)(\d+)(\.\d+)?$/.exec(v.trim());
  if (!m) return v;
  return `${m[1]}${m[2].replace(/\B(?=(\d{3})+(?!\d))/g, ",")}${m[3] ?? ""}`;
}
