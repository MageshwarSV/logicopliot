import { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import axios from "axios";
import {
  Box, Building2, Check, CheckCircle2, ChevronLeft, ChevronRight, CirclePlus, Copy, Eye, FileText, GripVertical,
  Info, Layers, List, Network, Plus, RotateCcw, Rows3, Tag, Trash2, Type, X,
} from "lucide-react";
import * as jobsApi from "../../api/jobs";
import { Button } from "../../components/ui/Button";
import { Alert } from "../../components/ui/Alert";

// Combined Description Configuration - saved directly against a consignee (independent of any
// one job): the field order, the text before and after each field, and any fixed text, all
// reused automatically on that consignee's next job. See save_composite_field_config in
// app/api/v1/jobs.py for the backend half of this.
//
// A job can carry SEVERAL sets: one format over lines 1-3, another over 4-6, and so on, since
// a shipment can hold products that genuinely need different descriptions.
//
// Set 1 is the one the consignee REMEMBERS. The others apply to the open job and nowhere
// else, and that is forced by what they are keyed on rather than chosen: a line range is
// positional, and positions do not survive to the next job, where lines 1-3 are different
// products entirely.
//
// What is SAVED is unchanged (20 Dec 2026 redesign): a list of pieces - a field's label_name or
// {fixed: text} - and one separator per piece, inserted before it only when there is already
// text to separate it from. The screen shows those pieces as rows of "Before - Field - After":
//   * a fixed piece right before a field is that field's Before, a fixed piece right after it
//     (a closing bracket, or text no other field follows) its After;
//   * a field's separator is shown at the start of its Before;
//   * any other fixed piece is a Fixed Text row.
// Going back: Before's leading joining marks (spaces , - / ; : | .) are the separator - they
// print only between two pieces - and the rest of it is a fixed piece before the field; After is
// a fixed piece after it. A row nobody edits is saved back exactly as it was read (`raw`), so
// opening a saved format and pressing Save & Apply never changes what it produces.

interface RowView {
  kind: "field" | "fixed";
  field: string;
  text: string;
  before: string;
  after: string;
}
interface BuilderRow extends RowView {
  id: string;
  /** The saved pieces this row was read from, and how it looked then. */
  raw?: { pieces: jobsApi.CompositePiece[]; seps: string[]; view: RowView };
}

/** One format, plus the stretch of the open job's product lines it is for. */
interface FormatSet {
  id: string;
  rows: BuilderRow[];
  /** Blank on Set 1 means "every product line". Required on any other set. */
  from: string;
  to: string;
}

function newId(): string {
  return Math.random().toString(36).slice(2);
}

const isField = (p: jobsApi.CompositePiece): p is string => typeof p === "string";
const fixedOf = (p: jobsApi.CompositePiece) => (typeof p === "string" ? "" : p.fixed ?? "");
const isCloser = (t: string) => /^\s*[)\]}]/.test(t);

/** Saved pieces -> builder rows (see the note at the top). */
function decode(pieces: jobsApi.CompositePiece[], separators: string[] | null | undefined): BuilderRow[] {
  // The server's own default: no separators saved = a single space before every piece.
  const sep = (i: number) => (separators && separators.length ? (i < separators.length ? separators[i] : " ") : " ");
  const rows: BuilderRow[] = [];
  let i = 0;
  while (i < pieces.length) {
    const start = i;
    const p = pieces[i];
    let view: RowView;
    if (!isField(p) && i + 1 < pieces.length && isField(pieces[i + 1]) && !isCloser(fixedOf(p))) {
      view = { kind: "field", field: pieces[i + 1] as string, text: "", before: sep(i) + fixedOf(p) + sep(i + 1), after: "" };
      i += 2;
    } else if (isField(p)) {
      view = { kind: "field", field: p, text: "", before: sep(i), after: "" };
      i += 1;
    } else {
      view = { kind: "fixed", field: "", text: fixedOf(p), before: "", after: "" };
      i += 1;
    }
    if (view.kind === "field" && i < pieces.length && !isField(pieces[i])) {
      const next = pieces[i];
      const nextIsBefore = i + 1 < pieces.length && isField(pieces[i + 1]) && !isCloser(fixedOf(next));
      if (!nextIsBefore) {
        view.after = sep(i) + fixedOf(next);
        i += 1;
      }
    }
    const seps = pieces.slice(start, i).map((_, k) => sep(start + k));
    rows.push({ ...view, id: newId(), raw: { pieces: pieces.slice(start, i), seps, view: { ...view } } });
  }
  return rows;
}

const JOIN = /^[\s,\-–—/;:|.+]*/;
/** "  - (" -> [" - ", "("]: the joining marks at the start, and the rest. */
function splitLead(t: string): [string, string] {
  const lead = (t.match(JOIN) ?? [""])[0];
  return [lead, t.slice(lead.length)];
}

function unchanged(r: BuilderRow): boolean {
  const v = r.raw?.view;
  return !!v && v.kind === r.kind && v.field === r.field && v.text === r.text && v.before === r.before && v.after === r.after;
}

/** One builder row -> its saved pieces and their separators. */
function encodeRow(r: BuilderRow): { pieces: jobsApi.CompositePiece[]; seps: string[] } {
  if (r.raw && unchanged(r)) return { pieces: r.raw.pieces, seps: r.raw.seps };
  // A fixed row keeps the separator it was read with.
  if (r.kind === "fixed") return { pieces: [{ fixed: r.text }], seps: [r.raw?.seps[0] ?? ""] };
  const pieces: jobsApi.CompositePiece[] = [];
  const seps: string[] = [];
  const [lead, rest] = splitLead(r.before);
  if (rest.trim()) {
    // "( " -> "(" then the field after a space: spaces at the end of Before go between the
    // text and the field, so they print only when the field has a value.
    const body = rest.trimEnd();
    pieces.push({ fixed: body }, r.field);
    seps.push(lead, rest.slice(body.length));
  } else {
    pieces.push(r.field);
    seps.push(lead);
  }
  if (r.after.trim()) {
    const [aLead, aRest] = splitLead(r.after);
    if (aRest.trim()) {
      pieces.push({ fixed: aRest });
      seps.push(aLead);
    } else {
      pieces.push({ fixed: r.after.trim() });
      seps.push("");
    }
  }
  return { pieces, seps };
}

function encode(rows: BuilderRow[]): { pieces: jobsApi.CompositePiece[]; separators: string[] } {
  const parts = rows.map(encodeRow);
  return { pieces: parts.flatMap((p) => p.pieces), separators: parts.flatMap((p) => p.seps) };
}

const OPEN_TO_CLOSE: Record<string, string> = { "(": ")", "[": "]", "{": "}" };

/** One product line's description, exactly as the server builds it (_drop_empty_wrappers and
 *  _join_composite_pieces in jobs.py): an empty field takes the brackets round it with it, a
 *  piece with nothing for this line is skipped with its separator, and a separator prints only
 *  once there is text before it. */
function preview(rows: BuilderRow[], sample: Record<string, string>): string {
  const { pieces, separators } = encode(rows);
  const values = pieces.map((p) => (isField(p) ? sample[p] ?? "" : fixedOf(p)));
  pieces.forEach((p, i) => {
    if (!isField(p) || values[i] || i === 0 || i + 1 >= pieces.length) return;
    const b = pieces[i - 1];
    const a = pieces[i + 1];
    if (isField(b) || isField(a)) return;
    const bt = fixedOf(b).trim();
    const at = fixedOf(a).trim();
    const opener = [...bt].find((ch) => ch in OPEN_TO_CLOSE);
    if (opener && at === OPEN_TO_CLOSE[opener] && bt.split(opener).length > bt.split(at).length) values[i - 1] = values[i + 1] = "";
  });
  let out = "";
  values.forEach((v, i) => {
    if (!v) return;
    if (out) out += separators[i] ?? " ";
    out += v;
  });
  return out;
}

const BADGE = ["bg-brand-100 text-brand-700", "bg-emerald-100 text-emerald-700", "bg-amber-100 text-amber-700", "bg-violet-100 text-violet-700"];

interface Props {
  open: boolean;
  onClose: () => void;
  groupId: string;
  /** Pre-selects this consignee on open (e.g. the open job's own consignee) - still changeable
   *  via the search, since this screen can configure ANY consignee, not just one job's. */
  defaultConsignee?: string;
  /** The open job's own ERP branch - marked in the Branch list. The list still opens on
   *  "All branches", so a save keeps applying to every branch unless one is picked. */
  jobBranch?: string;
  /** Opens on this branch's format (with defaultConsignee) - Settings > Combined Descriptions'
   *  Edit. Without it the list opens on "All branches", as before. */
  defaultBranch?: string;
  /** Settings > Combined Descriptions' Add: the saved ones are already listed on that page, so the
   *  importer box only searches (no list of saved names before anything is typed). */
  searchOnly?: boolean;
  /** When set, Save & Apply also recomputes THIS job immediately and hands back its updated
   *  field values - opened from a job screen rather than a standalone configuration entry. */
  jobId?: string;
  /** How many product lines the open job has. Without it there is nothing to range over, so
   *  the per-set line ranges and the "add another set" button are not offered at all. */
  productCount?: number;
  /** The name a source field is SHOWN under in the field dropdown (e.g. "Item Material Code"
   *  for item_material_code) - the job screen passes the same names its product cards use.
   *  Display only: the option value, and so what is saved, stays the field's label_name. */
  fieldName?: (label: string) => string;
  /** The boxes of the job's product card, in the card's order and under the card's names -
   *  when given, these are the fields offered (instead of every per-line field of the template). */
  cardFields?: { label: string; name: string }[];
  /** The open job's own products, each line's values by field name - the Live Preview goes
   *  through these (instead of earlier jobs' lines) when the window is opened from a job. */
  previewLines?: Record<string, string>[];
  onSaved?: (fieldValues: jobsApi.CompositeFieldConfigSaveResult["field_values"]) => void;
}

export function CombinedDescriptionConfigModal({
  open, onClose, groupId, defaultConsignee, jobBranch, defaultBranch, searchOnly, jobId, productCount, fieldName, cardFields, previewLines, onSaved,
}: Props) {
  const cardName = new Map((cardFields ?? []).map((f) => [f.label, f.name]));
  const nameOf = (label: string) => cardName.get(label) ?? (fieldName ? fieldName(label) : label);
  const [consignees, setConsignees] = useState<string[]>([]);
  const [consignee, setConsignee] = useState("");
  // "ERP Importer" on the imports, "ERP Exporter" on the exports (from the template), and the
  // names that already have a saved format. The list itself is a search over the whole ERP list.
  const [partyLabel, setPartyLabel] = useState("ERP Importer / Exporter");
  const [configured, setConfigured] = useState<string[]>([]);
  const [search, setSearch] = useState("");
  const [searchOpen, setSearchOpen] = useState(false);
  // The importer's ERP branch the format is for; "" = All branches (every format saved before
  // branches existed is an All branches one).
  const [branch, setBranch] = useState("");
  const [branches, setBranches] = useState<string[]>([]);
  const [branchConfigured, setBranchConfigured] = useState<string[]>([]);
  const [labelName, setLabelName] = useState("Combined Description");
  const [sets, setSets] = useState<FormatSet[]>([]);
  const [activeSetId, setActiveSetId] = useState<string>("");
  // What was read from the server, for Reset.
  const [loaded, setLoaded] = useState<{ pieces: jobsApi.CompositePiece[]; separators: string[] } | null>(null);
  const [availableLabels, setAvailableLabels] = useState<string[]>([]);
  const [sampleRows, setSampleRows] = useState<Record<string, string>[]>([]);
  const [sampleIdx, setSampleIdx] = useState(0);
  const [loadingConsignees, setLoadingConsignees] = useState(false);
  const [loadingConfig, setLoadingConfig] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [savedNote, setSavedNote] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  const [closing, setClosing] = useState(false);
  const [view, setView] = useState<"wrap" | "row">("wrap");
  const [dragFrom, setDragFrom] = useState<number | null>(null);
  // The left panel's "Add to Description".
  const [addKind, setAddKind] = useState<"field" | "fixed">("field");
  const [addField, setAddField] = useState("");
  const [addText, setAddText] = useState("");
  const [addBefore, setAddBefore] = useState("");
  const [addAfter, setAddAfter] = useState("");

  const canRange = !!jobId && (productCount ?? 0) > 0;

  useEffect(() => {
    if (!open) return;
    setConsignee(defaultConsignee ?? "");
    setSavedNote(null);
    setError(null);
    setSearch(defaultConsignee ?? "");
    jobsApi.getCompositeParty(groupId)
      .then((p) => { setPartyLabel(p.label); setConfigured(p.configured); })
      .catch(() => setConfigured([]));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, groupId]);

  // Search the whole ERP list as the user types (2+ letters); empty = the configured ones.
  useEffect(() => {
    if (!open) return;
    const term = search.trim();
    if (term.length < 2) {
      setConsignees(searchOnly ? [] : configured);
      return;
    }
    setLoadingConsignees(true);
    const t = window.setTimeout(() => {
      jobsApi.getKnownConsignees(groupId, term)
        .then(setConsignees)
        .catch(() => setConsignees([]))
        .finally(() => setLoadingConsignees(false));
    }, 250);
    return () => window.clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, groupId, search, configured]);

  useEffect(() => {
    setBranch(consignee && consignee === defaultConsignee ? defaultBranch ?? "" : "");
    if (!open || !consignee) {
      setBranches([]);
      setBranchConfigured([]);
      return;
    }
    jobsApi.getCompositeBranches(groupId, consignee)
      .then((b) => { setBranches(b.branches); setBranchConfigured(b.configured); })
      .catch(() => { setBranches([]); setBranchConfigured([]); });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, groupId, consignee]);

  function startFrom(cfg: { pieces: jobsApi.CompositePiece[]; separators: string[] }) {
    // Always back to ONE set. A range left over from last time would otherwise silently skip
    // most of the job on the next save.
    const id = newId();
    setSets([{ id, rows: decode(cfg.pieces, cfg.separators), from: "", to: "" }]);
    setActiveSetId(id);
  }

  useEffect(() => {
    if (!open || !consignee) {
      setSets([]);
      setLoaded(null);
      setAvailableLabels([]);
      setSampleRows([]);
      return;
    }
    setLoadingConfig(true);
    setError(null);
    // Changing the importer also resets the branch, so two loads can overlap - only the
    // latest one may fill the screen.
    let alive = true;
    jobsApi.getCompositeFieldConfig(groupId, consignee, labelName, branch)
      .then((cfg) => {
        if (!alive) return;
        setLoaded({ pieces: cfg.pieces, separators: cfg.separators });
        startFrom(cfg);
        // The template's own combined field, which may be named differently (Sea/Air Export:
        // "Combined Product Description") - the server says which one it opened.
        if (cfg.label_name) setLabelName(cfg.label_name);
        setAvailableLabels(cfg.available_labels);
        setSampleRows(cfg.sample_rows);
        setSampleIdx(0);
      })
      .catch((err) => {
        if (!alive) return;
        setError(
          axios.isAxiosError(err)
            ? (err.response?.data?.detail as string | undefined) ?? "Could not load this ERP importer / exporter's format."
            : "Could not load this ERP importer / exporter's format.",
        );
      })
      .finally(() => { if (alive) setLoadingConfig(false); });
    return () => { alive = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, groupId, consignee, branch]);

  // Esc closes - unless a box is being typed in.
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      const t = e.target as HTMLElement | null;
      if (t && (t.tagName === "INPUT" || t.tagName === "SELECT" || t.tagName === "TEXTAREA")) return;
      e.stopPropagation();
      onClose();
    };
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  }, [open, onClose]);

  // This job's own products when opened from a job; else lines of this importer's earlier jobs.
  const samples = previewLines && previewLines.length ? previewLines : sampleRows;
  const sample = samples[Math.min(sampleIdx, Math.max(0, samples.length - 1))] ?? {};
  // What can go in: the product card's own boxes (same order, same names) when the job screen
  // sent them, else every per-line field of the template; never the combined field itself.
  const offered: { label: string; name: string }[] = (cardFields && cardFields.length
    ? cardFields
    : availableLabels.map((l) => ({ label: l, name: nameOf(l) }))).filter((f) => f.label !== labelName);
  const active = sets.find((s) => s.id === activeSetId) ?? sets[0];
  const activeIdx = active ? sets.indexOf(active) : 0;

  // ---- editing the open set --------------------------------------------------------------
  function patchSet(id: string, patch: Partial<FormatSet>) {
    setSets((arr) => arr.map((s) => (s.id === id ? { ...s, ...patch } : s)));
  }
  function editRows(fn: (rows: BuilderRow[]) => BuilderRow[]) {
    if (!active) return;
    setSavedNote(null);
    setSets((arr) => arr.map((s) => (s.id === active.id ? { ...s, rows: fn(s.rows) } : s)));
  }
  const patchRow = (i: number, patch: Partial<BuilderRow>) => editRows((rows) => rows.map((r, k) => (k === i ? { ...r, ...patch } : r)));
  const removeRow = (i: number) => editRows((rows) => rows.filter((_, k) => k !== i));
  const copyRow = (i: number) => editRows((rows) => [...rows.slice(0, i + 1), { ...rows[i], id: newId() }, ...rows.slice(i + 1)]);
  function moveRow(from: number, to: number) {
    editRows((rows) => {
      if (from === to || to < 0 || to >= rows.length) return rows;
      const next = [...rows];
      const [r] = next.splice(from, 1);
      next.splice(to, 0, r);
      return next;
    });
  }
  function addToBuilder() {
    setError(null);
    if (addKind === "fixed") {
      if (!addText.trim()) return setError("Type the fixed text first.");
      editRows((rows) => [...rows, { id: newId(), kind: "fixed", field: "", text: addText, before: "", after: "" }]);
      setAddText("");
      return;
    }
    const field = addField || offered[0]?.label;
    if (!field) return setError("Pick a field first.");
    editRows((rows) => [...rows, { id: newId(), kind: "field", field, text: "", before: addBefore, after: addAfter }]);
    setAddBefore("");
    setAddAfter("");
  }
  function addBlankRow() {
    const used = (active?.rows ?? []).filter((r) => r.kind === "field").map((r) => r.field);
    const field = offered.map((f) => f.label).find((l) => !used.includes(l)) ?? offered[0]?.label ?? "";
    editRows((rows) => [...rows, field
      ? { id: newId(), kind: "field", field, text: "", before: rows.length ? " " : "", after: "" }
      : { id: newId(), kind: "fixed", field: "", text: "", before: "", after: "" }]);
  }
  function reset() {
    setError(null);
    setSavedNote(null);
    if (loaded) startFrom(loaded);
  }

  // ---- adding and removing whole sets ------------------------------------------------
  function addSet() {
    setError(null);
    const id = newId();
    setSets((arr) => {
      // Start the new set where the last one left off, so "1-3, then 4-6" needs two numbers
      // typed instead of four, and cannot accidentally overlap. It starts as a copy of set 1:
      // a second format is usually set 1 with a piece or two changed.
      const last = arr[arr.length - 1];
      const lastTo = last ? Number(last.to) : NaN;
      const nextFrom = Number.isFinite(lastTo) && last?.to.trim() ? String(lastTo + 1) : "";
      const rows = (arr[0]?.rows ?? []).map((r) => ({ ...r, id: newId() }));
      return [...arr, { id, rows, from: nextFrom, to: "" }];
    });
    setActiveSetId(id);
  }
  function removeSet(id: string) {
    setError(null);
    setSets((arr) => arr.filter((s) => s.id !== id));
    setActiveSetId(sets[0]?.id ?? "");
  }

  // ---- saving ------------------------------------------------------------------------
  /** Expand one set's from/to into line numbers, or report what is wrong with it. */
  function rangeOf(s: FormatSet, setNo: number, required: boolean): number[] | null | string {
    const blank = !s.from.trim() && !s.to.trim();
    if (blank) {
      if (required) return `Set ${setNo}: enter the first and last product number.`;
      return null;                       // Set 1 with no range = every product line
    }
    const from = Number(s.from);
    const to = Number(s.to);
    if (!s.from.trim() || !s.to.trim() || !Number.isFinite(from) || !Number.isFinite(to)) {
      return `Set ${setNo}: enter both the first and last product number.`;
    }
    if (from < 1 || to > (productCount ?? 0)) {
      return `Set ${setNo}: product numbers must be between 1 and ${productCount}.`;
    }
    if (from > to) return `Set ${setNo}: "from" (${from}) cannot be after "to" (${to}).`;
    const out: number[] = [];
    for (let i = from; i <= to; i++) out.push(i);
    return out;
  }

  async function handleSave(): Promise<boolean> {
    if (!consignee.trim()) {
      setError(`Pick an ${partyLabel} first.`);
      return false;
    }
    if (sets.length === 0 || sets[0].rows.length === 0) {
      setError("Add at least one field to set 1.");
      return false;
    }
    // Everything is checked BEFORE anything is sent: a job left half-reformatted, some lines
    // in the new shape and some in the old, is worse than a save that was refused.
    for (let n = 0; n < sets.length; n++) {
      const s = sets[n];
      if (s.rows.length === 0) {
        setError(`Set ${n + 1} has nothing in it.`);
        return false;
      }
      for (const row of s.rows) {
        if (row.kind === "fixed" && !row.text.trim()) {
          setError(`Set ${n + 1}: a fixed-text row cannot be empty.`);
          return false;
        }
        if (row.kind === "field" && !row.field) {
          setError(`Set ${n + 1}: choose a field for every row, or remove it.`);
          return false;
        }
      }
    }

    const ranges: (number[] | null)[] = [];
    if (canRange) {
      for (let n = 0; n < sets.length; n++) {
        const r = rangeOf(sets[n], n + 1, n > 0);
        if (typeof r === "string") {
          setError(r);
          return false;
        }
        ranges.push(r);
      }
      // Two sets both claiming a line have no defined answer for it.
      const claimed = new Map<number, number>();
      for (let n = 0; n < ranges.length; n++) {
        for (const line of ranges[n] ?? []) {
          const owner = claimed.get(line);
          if (owner !== undefined && owner !== n) {
            setError(`Set ${owner + 1} and set ${n + 1} both cover product ${line}. Give each set its own products.`);
            return false;
          }
          claimed.set(line, n);
        }
      }
    } else {
      sets.forEach(() => ranges.push(null));
    }

    setSaving(true);
    setError(null);
    setSavedNote(null);
    try {
      const first = encode(sets[0].rows);
      const result = await jobsApi.saveCompositeFieldConfig(groupId, {
        consignee: consignee.trim(),
        branch,
        labelName,
        pieces: first.pieces,
        separators: first.separators,
        jobId,
        rowIndexes: ranges[0] ?? undefined,
        extraSets: sets.slice(1).map((s, i) => {
          const e = encode(s.rows);
          return { pieces: e.pieces, separators: e.separators, rowIndexes: ranges[i + 1] ?? [] };
        }),
      });
      const forWhom = `${consignee.trim()} (${branch || "all branches"})`;
      const applied = sets
        .map((s, i) => (ranges[i] ? `set ${i + 1} to products ${s.from}-${s.to}` : null))
        .filter(Boolean)
        .join(", ");
      // Say WHICH lines moved: "Saved" alone, after choosing ranges, reads as if the whole job
      // was rewritten.
      setSavedNote(applied ? `Saved for ${forWhom} - applied ${applied}.` : `Saved for ${forWhom}.`);
      setLoaded(first);
      onSaved?.(result.field_values);
      setConfigured((arr) => (arr.includes(consignee.trim()) ? arr : [...arr, consignee.trim()].sort()));
      setBranchConfigured((arr) => (arr.includes(branch) ? arr : [...arr, branch]));
      return true;
    } catch (err) {
      setError(
        axios.isAxiosError(err)
          ? (err.response?.data?.detail as string | undefined) ?? "Could not save this format."
          : "Could not save this format.",
      );
      return false;
    } finally {
      setSaving(false);
    }
  }

  const liveOutput = active ? preview(active.rows, sample) : "";
  // Fields of the format this product has nothing for - their Before / After cannot show here.
  const emptyHere = active
    ? [...new Set(active.rows.filter((r) => r.kind === "field" && r.field && !(sample[r.field] ?? "").trim()).map((r) => nameOf(r.field)))]
    : [];
  async function copyOutput() {
    try {
      await navigator.clipboard.writeText(liveOutput);
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } catch {
      // Clipboard access can be blocked - nothing worth an error for a convenience button.
    }
  }

  if (!open) return null;
  const fieldTitle = cardName.get(labelName) ?? nameOf(labelName);
  const fieldIcon = (label: string) =>
    /desc/i.test(label) ? <FileText className="h-4 w-4" /> : /code|cth|material/i.test(label) && !/part/i.test(label) ? <Layers className="h-4 w-4" /> : <Box className="h-4 w-4" />;
  const fieldSelect = (value: string, onChange: (v: string) => void, id: string, big = false) => (
    <select
      id={id}
      value={value}
      onChange={(e) => onChange(e.target.value)}
      className={`w-full truncate rounded-lg border border-slate-200 bg-white px-3 text-sm font-semibold text-ink outline-none focus:border-brand-500 ${big ? "py-2.5" : "py-2"}`}
    >
      {value && !offered.some((f) => f.label === value) && <option value={value}>{nameOf(value)}</option>}
      {offered.map((f) => <option key={f.label} value={f.label}>{f.name}</option>)}
    </select>
  );
  const textBox = (value: string, onChange: (v: string) => void, label: string, placeholder = "") => (
    <input
      aria-label={label}
      value={value}
      onChange={(e) => onChange(e.target.value)}
      placeholder={placeholder}
      className="w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm text-ink outline-none focus:border-brand-500"
    />
  );

  return createPortal(
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
      <div className="absolute inset-0 bg-slate-900/50 backdrop-blur-sm" onClick={onClose} aria-hidden="true" />
      <div role="dialog" aria-modal="true" aria-label="Combined Description Configuration"
        className="relative flex max-h-[calc(100vh-2rem)] w-full max-w-6xl flex-col overflow-hidden rounded-2xl bg-white shadow-xl">
        {/* Header */}
        <div className="flex shrink-0 items-start gap-4 border-b border-slate-100 px-6 py-4">
          <span className="flex h-12 w-12 shrink-0 items-center justify-center rounded-xl bg-brand-600 text-white shadow-sm">
            <Layers className="h-6 w-6" />
          </span>
          <div className="min-w-0 flex-1">
            <h2 className="text-xl font-bold text-ink">Combined Description Configuration</h2>
            <p className="text-sm text-slate-500">
              Build product {fieldTitle === labelName ? "Description" : fieldTitle} by combining fields with optional text before and after each field.
            </p>
          </div>
          <button type="button" onClick={onClose} aria-label="Close" className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-600">
            <X className="h-5 w-5" />
          </button>
        </div>

        <div className="min-h-0 flex-1 overflow-y-auto">
          {/* ERP Importer, Branch, Field */}
          <div className="grid grid-cols-1 gap-4 border-b border-slate-100 px-6 py-4 md:grid-cols-[1.6fr_1fr_1fr]">
            <div className="relative">
              <label htmlFor="cd-party" className="mb-1.5 block text-sm font-semibold text-ink">
                {partyLabel} <span className="text-rose-500">*</span>
              </label>
              <div className="flex items-center gap-2 rounded-lg border border-slate-200 bg-white px-3 focus-within:border-brand-500">
                <Building2 className="h-4 w-4 shrink-0 text-slate-400" />
                <input
                  id="cd-party"
                  value={search}
                  onChange={(e) => { setSearch(e.target.value); setSearchOpen(true); }}
                  onFocus={() => setSearchOpen(true)}
                  onBlur={() => setTimeout(() => setSearchOpen(false), 150)}
                  placeholder="Type 2 or more letters to search"
                  className="w-full bg-transparent py-2.5 text-sm font-medium text-ink outline-none"
                />
              </div>
              {searchOpen && search !== consignee && (consignees.length > 0 || loadingConsignees) && (
                <div className="absolute left-0 right-0 top-full z-20 mt-1 max-h-56 overflow-y-auto rounded-lg border border-slate-200 bg-white py-1 shadow-lg">
                  {loadingConsignees && <p className="px-3 py-1.5 text-xs text-slate-500">Searching…</p>}
                  {consignees.map((c) => (
                    <button key={c} type="button"
                      onMouseDown={(e) => e.preventDefault()}
                      onClick={() => { setConsignee(c); setSearch(c); setSearchOpen(false); }}
                      className="flex w-full items-center justify-between px-3 py-1.5 text-left text-sm hover:bg-brand-50">
                      <span className="truncate">{c}</span>
                      {configured.includes(c) && <span className="ml-2 shrink-0 text-[11px] text-emerald-600">saved format</span>}
                    </button>
                  ))}
                </div>
              )}
              <p className="mt-1 text-xs text-slate-500">
                {consignee
                  ? (configured.includes(consignee) ? "Has a saved format" : "No saved format yet - a job gets the description only")
                  : `${configured.length} with a saved format - search to pick any`}
              </p>
            </div>
            <div>
              <label htmlFor="cd-branch" className="mb-1.5 block text-sm font-semibold text-ink">Branch</label>
              <div className="flex items-center gap-2 rounded-lg border border-slate-200 bg-white px-3 focus-within:border-brand-500">
                <Network className="h-4 w-4 shrink-0 text-slate-400" />
                <select id="cd-branch" value={branch} onChange={(e) => setBranch(e.target.value)} disabled={!consignee}
                  className="w-full bg-transparent py-2.5 text-sm font-medium text-ink outline-none disabled:text-slate-400">
                  <option value="">All branches{branchConfigured.includes("") ? " ✓" : ""}</option>
                  {branches.map((b) => (
                    <option key={b} value={b}>
                      {b}{branchConfigured.includes(b) ? " ✓" : ""}{jobBranch && b.toUpperCase() === jobBranch.trim().toUpperCase() ? " (this job)" : ""}
                    </option>
                  ))}
                </select>
              </div>
              <p className="mt-1 text-xs text-slate-500">
                {!consignee ? "Pick the importer first"
                  : branch ? (branchConfigured.includes(branch) ? "Has its own format" : "No own format yet - showing what it uses now")
                  : "Used for every branch without its own format"}
              </p>
            </div>
            <div>
              <label htmlFor="cd-label" className="mb-1.5 block text-sm font-semibold text-ink">Field (Internal Name)</label>
              <div className="flex items-center gap-2 rounded-lg border border-slate-200 bg-white px-3 focus-within:border-brand-500">
                <Tag className="h-4 w-4 shrink-0 text-slate-400" />
                <input id="cd-label" value={labelName} onChange={(e) => setLabelName(e.target.value)} placeholder="Combined Description"
                  className="w-full bg-transparent py-2.5 text-sm font-medium text-ink outline-none" />
              </div>
              {fieldTitle !== labelName && <p className="mt-1 text-xs text-slate-500">Shown on the product card as "{fieldTitle}"</p>}
            </div>
          </div>

          {!consignee ? (
            <p className="m-6 rounded-xl border border-dashed border-slate-300 p-8 text-center text-sm text-slate-500">
              Pick an {partyLabel} above to set their Combined Description format. With no saved format, a job gets the description only.
            </p>
          ) : loadingConfig ? (
            <p className="p-6 text-sm text-slate-500">Loading…</p>
          ) : (
            <div className="grid grid-cols-1 gap-5 p-6 lg:grid-cols-[19rem_1fr]">
              {/* Add to Description */}
              <aside className="h-fit rounded-2xl border border-slate-100 bg-slate-50 p-5">
                <div className="mb-4 flex items-center gap-3">
                  <CirclePlus className="h-7 w-7 shrink-0 fill-emerald-500 text-white" />
                  <p className="text-lg font-bold text-ink">Add to Description</p>
                </div>
                <div className="mb-4 grid grid-cols-2 rounded-xl border border-slate-200 bg-white p-1">
                  {([["field", "Field", <Box key="b" className="h-4 w-4" />], ["fixed", "Fixed Text", <Type key="t" className="h-4 w-4" />]] as const).map(([k, l, icon]) => (
                    <button key={k} type="button" onClick={() => setAddKind(k)}
                      className={`flex items-center justify-center gap-2 rounded-lg px-3 py-2 text-sm font-semibold transition-colors ${addKind === k ? "bg-brand-600 text-white shadow-sm" : "text-ink hover:bg-slate-50"}`}>
                      {icon}{l}
                    </button>
                  ))}
                </div>
                {addKind === "field" ? (
                  <div className="flex flex-col gap-3">
                    <div>
                      <label htmlFor="cd-add-field" className="mb-1.5 block text-sm font-semibold text-ink">Select Field</label>
                      {fieldSelect(addField || offered[0]?.label || "", setAddField, "cd-add-field", true)}
                    </div>
                    <p className="text-sm font-semibold text-ink">Add Text <span className="font-normal text-slate-500">(Optional)</span></p>
                    <div>
                      <p className="mb-1 text-sm font-medium text-slate-700">Before</p>
                      {textBox(addBefore, setAddBefore, "Text before the field", "e.g. (")}
                    </div>
                    <div>
                      <p className="mb-1 text-sm font-medium text-slate-700">After</p>
                      {textBox(addAfter, setAddAfter, "Text after the field", "e.g. )")}
                    </div>
                  </div>
                ) : (
                  <div>
                    <p className="mb-1 text-sm font-semibold text-ink">Fixed Text</p>
                    {textBox(addText, setAddText, "Fixed text", "e.g. (TRANSMISSION PARTS)")}
                    <p className="mt-1.5 text-xs text-slate-500">The same text on every product.</p>
                  </div>
                )}
                <Button className="mt-5 w-full" onClick={addToBuilder}>
                  <Plus className="h-4 w-4" /> Add to Builder
                </Button>
                {offered.length === 0 && <p className="mt-2 text-xs text-slate-500">No product fields found on this template.</p>}
              </aside>

              {/* Description Builder */}
              <section className="min-w-0 rounded-2xl border border-slate-100 p-5">
                <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
                  <h3 className="text-lg font-bold text-ink">Description Builder</h3>
                  <div className="flex items-center gap-2">
                    <div className="inline-flex rounded-lg border border-slate-200 bg-white p-0.5">
                      {([["wrap", "Wrap View", <List key="w" className="h-4 w-4" />], ["row", "Single Row", <Rows3 key="r" className="h-4 w-4" />]] as const).map(([k, l, icon]) => (
                        <button key={k} type="button" onClick={() => setView(k)}
                          className={`flex items-center gap-1.5 rounded-md px-3 py-1.5 text-sm font-medium ${view === k ? "bg-brand-600 text-white" : "text-ink hover:bg-slate-50"}`}>
                          {icon}{l}
                        </button>
                      ))}
                    </div>
                    <Button variant="secondary" size="sm" onClick={reset} title="Back to the saved format">
                      <RotateCcw className="h-4 w-4" /> Reset
                    </Button>
                  </div>
                </div>

                {/* Sets: only on a job, where a set can take a range of its products. */}
                {canRange && (
                  <div className="mb-3 flex flex-wrap items-center gap-2">
                    {sets.map((s, i) => (
                      <button key={s.id} type="button" onClick={() => setActiveSetId(s.id)}
                        className={`rounded-full border px-3 py-1 text-xs font-semibold ${s.id === active?.id ? "border-brand-600 bg-brand-600 text-white" : "border-slate-200 bg-white text-slate-600 hover:bg-slate-50"}`}>
                        Set {i + 1}{i === 0 ? " · future jobs" : s.from && s.to ? ` · products ${s.from}-${s.to}` : " · this job"}
                      </button>
                    ))}
                    <button type="button" onClick={addSet}
                      className="rounded-full border border-dashed border-brand-300 px-3 py-1 text-xs font-semibold text-brand-600 hover:bg-brand-50">
                      + Add set
                    </button>
                  </div>
                )}

                {active && (
                  <>
                    {view === "wrap" ? (
                      <div className="flex flex-col divide-y divide-slate-100 rounded-xl border border-slate-100 bg-slate-50/60">
                        {active.rows.length === 0 && (
                          <p className="p-6 text-center text-sm text-slate-500">Add a field from the left to start.</p>
                        )}
                        {active.rows.map((row, i) => (
                          <div key={row.id}
                            draggable
                            onDragStart={() => setDragFrom(i)}
                            onDragEnd={() => setDragFrom(null)}
                            onDragOver={(e) => e.preventDefault()}
                            onDrop={() => { if (dragFrom !== null) moveRow(dragFrom, i); setDragFrom(null); }}
                            className={`grid grid-cols-[auto_auto_minmax(10rem,1.3fr)_1fr_1fr_auto] items-end gap-3 px-3 py-3 ${dragFrom === i ? "opacity-40" : ""}`}>
                            <GripVertical className="mb-2.5 h-5 w-5 cursor-grab text-slate-400" aria-label="Drag to reorder" />
                            <span className={`mb-1.5 flex h-8 w-8 items-center justify-center rounded-lg text-sm font-bold ${BADGE[i % BADGE.length]}`}>{i + 1}</span>
                            {row.kind === "field" ? (
                              <>
                                <div className="flex items-center gap-2 rounded-lg border border-slate-200 bg-white pl-3">
                                  <span className="text-brand-600">{fieldIcon(row.field)}</span>
                                  <select aria-label={`Field ${i + 1}`} value={row.field} onChange={(e) => patchRow(i, { field: e.target.value })}
                                    className="w-full truncate bg-transparent py-2 pr-2 text-sm font-semibold text-ink outline-none">
                                    {row.field && !offered.some((f) => f.label === row.field) && <option value={row.field}>{nameOf(row.field)}</option>}
                                    {offered.map((f) => <option key={f.label} value={f.label}>{f.name}</option>)}
                                  </select>
                                </div>
                                <div>
                                  <p className="mb-1 text-xs font-semibold text-slate-600">Before</p>
                                  {textBox(row.before, (v) => patchRow(i, { before: v }), `Text before field ${i + 1}`)}
                                </div>
                                <div>
                                  <p className="mb-1 text-xs font-semibold text-slate-600">After</p>
                                  {textBox(row.after, (v) => patchRow(i, { after: v }), `Text after field ${i + 1}`)}
                                </div>
                              </>
                            ) : (
                              <div className="col-span-3">
                                <p className="mb-1 flex items-center gap-1.5 text-xs font-semibold text-violet-700"><Type className="h-3.5 w-3.5" />Fixed Text</p>
                                {textBox(row.text, (v) => patchRow(i, { text: v }), `Fixed text ${i + 1}`)}
                              </div>
                            )}
                            <div className="mb-0.5 flex items-center gap-1">
                              <button type="button" onClick={() => moveRow(i, i - 1)} disabled={i === 0} title="Move up" aria-label="Move up"
                                className="rounded-lg p-1.5 text-slate-400 hover:bg-white hover:text-brand-600 disabled:opacity-30"><ChevronLeft className="h-4 w-4 rotate-90" /></button>
                              <button type="button" onClick={() => moveRow(i, i + 1)} disabled={i === active.rows.length - 1} title="Move down" aria-label="Move down"
                                className="rounded-lg p-1.5 text-slate-400 hover:bg-white hover:text-brand-600 disabled:opacity-30"><ChevronRight className="h-4 w-4 rotate-90" /></button>
                              <button type="button" onClick={() => copyRow(i)} title="Copy this row" aria-label="Copy this row"
                                className="rounded-lg border border-slate-200 bg-white p-2 text-brand-600 hover:bg-brand-50"><Copy className="h-4 w-4" /></button>
                              <button type="button" onClick={() => removeRow(i)} title="Delete this row" aria-label="Delete this row"
                                className="rounded-lg p-2 text-rose-600 hover:bg-rose-50"><Trash2 className="h-4 w-4" /></button>
                            </div>
                          </div>
                        ))}
                      </div>
                    ) : (
                      <div className="flex items-center gap-2 overflow-x-auto rounded-xl border border-slate-100 bg-slate-50/60 p-3">
                        {active.rows.length === 0 && <p className="w-full p-4 text-center text-sm text-slate-500">Add a field from the left to start.</p>}
                        {active.rows.map((row, i) => (
                          <div key={row.id}
                            draggable
                            onDragStart={() => setDragFrom(i)}
                            onDragEnd={() => setDragFrom(null)}
                            onDragOver={(e) => e.preventDefault()}
                            onDrop={() => { if (dragFrom !== null) moveRow(dragFrom, i); setDragFrom(null); }}
                            className={`flex shrink-0 cursor-grab items-center gap-1.5 rounded-xl border border-slate-200 bg-white py-1.5 pl-2 pr-1 shadow-sm ${dragFrom === i ? "opacity-40" : ""}`}>
                            <span className={`flex h-6 w-6 items-center justify-center rounded-md text-xs font-bold ${BADGE[i % BADGE.length]}`}>{i + 1}</span>
                            {row.kind === "field" ? (
                              <>
                                <input aria-label={`Text before field ${i + 1}`} value={row.before} onChange={(e) => patchRow(i, { before: e.target.value })}
                                  size={Math.max(2, row.before.length + 1)} className="rounded-md border border-slate-200 px-1.5 py-1 text-sm text-ink" />
                                <span className="text-sm font-semibold text-ink">{nameOf(row.field)}</span>
                                <input aria-label={`Text after field ${i + 1}`} value={row.after} onChange={(e) => patchRow(i, { after: e.target.value })}
                                  size={Math.max(2, row.after.length + 1)} className="rounded-md border border-slate-200 px-1.5 py-1 text-sm text-ink" />
                              </>
                            ) : (
                              <input aria-label={`Fixed text ${i + 1}`} value={row.text} onChange={(e) => patchRow(i, { text: e.target.value })}
                                size={Math.max(4, row.text.length + 1)} className="rounded-md border border-violet-200 px-1.5 py-1 text-sm font-medium text-violet-700" />
                            )}
                            <button type="button" onClick={() => removeRow(i)} title="Delete" aria-label="Delete"
                              className="rounded p-1 text-slate-400 hover:bg-rose-50 hover:text-rose-600"><X className="h-4 w-4" /></button>
                          </div>
                        ))}
                      </div>
                    )}

                    <button type="button" onClick={addBlankRow}
                      className="mt-3 flex w-full items-center justify-center gap-2 rounded-xl border border-dashed border-brand-300 bg-white py-3 text-sm font-semibold text-brand-600 hover:bg-brand-50">
                      <CirclePlus className="h-5 w-5" /> Add Field or Fixed Text
                    </button>

                    {canRange && (
                      <div className="mt-3 flex flex-wrap items-center gap-3 rounded-xl bg-slate-50 px-4 py-3 text-sm">
                        <span className="font-semibold text-ink">Set {activeIdx + 1} for products</span>
                        <input type="number" min={1} max={productCount} value={active.from} aria-label="From product"
                          onChange={(e) => patchSet(active.id, { from: e.target.value })} placeholder="from"
                          className="w-20 rounded-lg border border-slate-200 bg-white px-2 py-1.5 text-sm" />
                        <span className="text-slate-500">to</span>
                        <input type="number" min={1} max={productCount} value={active.to} aria-label="To product"
                          onChange={(e) => patchSet(active.id, { to: e.target.value })} placeholder="to"
                          className="w-20 rounded-lg border border-slate-200 bg-white px-2 py-1.5 text-sm" />
                        <span className="text-xs text-slate-500">
                          of {productCount}{activeIdx === 0 ? " - leave blank for every product" : ""}
                        </span>
                        {activeIdx > 0 && (
                          <button type="button" onClick={() => removeSet(active.id)} className="ml-auto text-xs font-semibold text-rose-600 hover:underline">
                            Delete set {activeIdx + 1}
                          </button>
                        )}
                      </div>
                    )}

                    <div className="mt-4 rounded-2xl border border-emerald-100 bg-emerald-50 p-4">
                      <div className="mb-2 flex items-center justify-between gap-2">
                        <p className="flex items-center gap-2 text-base font-semibold text-emerald-700"><Eye className="h-5 w-5" />Live Preview</p>
                        {samples.length > 1 && (
                          <div className="flex items-center gap-1 text-xs text-emerald-700">
                            <button type="button" aria-label="Previous product" disabled={sampleIdx === 0} onClick={() => setSampleIdx((n) => n - 1)}
                              className="rounded p-1 hover:bg-emerald-100 disabled:opacity-30"><ChevronLeft className="h-4 w-4" /></button>
                            {previewLines && previewLines.length ? "Product" : "Earlier product"} {sampleIdx + 1} of {samples.length}
                            <button type="button" aria-label="Next product" disabled={sampleIdx >= samples.length - 1} onClick={() => setSampleIdx((n) => n + 1)}
                              className="rounded p-1 hover:bg-emerald-100 disabled:opacity-30"><ChevronRight className="h-4 w-4" /></button>
                          </div>
                        )}
                      </div>
                      <div className="flex items-center gap-3 rounded-xl border border-emerald-100 bg-white px-4 py-3">
                        <span className="flex-1 break-all text-base font-semibold text-ink">{liveOutput || "—"}</span>
                        <button type="button" onClick={copyOutput}
                          className="flex shrink-0 items-center gap-1.5 rounded-lg border border-emerald-300 bg-white px-3 py-1.5 text-sm font-medium text-emerald-700 hover:bg-emerald-50">
                          {copied ? <><Check className="h-4 w-4" />Copied</> : <><Copy className="h-4 w-4" />Copy</>}
                        </button>
                      </div>
                      {emptyHere.length > 0 && (
                        <p className="mt-2 text-xs text-emerald-800">
                          Empty on this product (left out, with its Before / After): {emptyHere.join(", ")}
                        </p>
                      )}
                    </div>
                  </>
                )}
              </section>
            </div>
          )}
        </div>

        {/* Footer */}
        <div className="shrink-0 border-t border-slate-100 px-6 py-4">
          {error && <div className="mb-3"><Alert>{error}</Alert></div>}
          {savedNote && (
            <div className="mb-3 flex items-center gap-2 rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-sm text-emerald-700">
              <CheckCircle2 className="h-4 w-4 shrink-0" /> {savedNote}
            </div>
          )}
          <div className="flex flex-wrap items-center justify-between gap-3">
            <p className="flex items-center gap-2 text-sm text-slate-600">
              <Info className="h-4 w-4 shrink-0 text-brand-600" />
              Set 1 will be used for future {partyLabel} jobs.{canRange ? " You can create more sets for different product groups if needed." : ""}
            </p>
            <div className="flex gap-2">
              <Button variant="secondary" onClick={onClose}>Cancel</Button>
              <Button variant="secondary" onClick={() => { setClosing(false); void handleSave(); }} isLoading={saving && !closing} disabled={loadingConfig || !consignee || saving}
                title="Save, apply to this job and keep the window open">
                <Check className="h-4 w-4" /> Save &amp; Apply
              </Button>
              <Button onClick={() => { setClosing(true); void handleSave().then((ok) => { if (ok) onClose(); }); }}
                isLoading={saving && closing} disabled={loadingConfig || !consignee || saving}
                title="Save, apply to this job and close the window">
                <CheckCircle2 className="h-4 w-4" /> Save, Apply &amp; Close
              </Button>
            </div>
          </div>
        </div>
      </div>
    </div>,
    document.body,
  );
}
