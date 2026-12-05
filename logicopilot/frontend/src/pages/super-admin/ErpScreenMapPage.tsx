/** Skill Studio > ERP screen map (step 1, 2026-12-03; moved from Super Admin on 2026-12-04). What the ERP robot knows about WHERE things
 *  are in a customer's ERP: its screens (by menu path), each screen's fields and buttons, and where
 *  each screen leads. A person reviews it: the meaning of a screen, the Cargora standard field of a
 *  field, and whether a button is safe to press.
 *
 *  READ-ONLY by design. Nothing on this page connects to the ERP. The map is filled by a read-only
 *  explorer (step 2, not built yet) that never saves, submits, deletes, files, signs or sends, and
 *  never creates or changes a job. Backend: api/v1/erp_screen_map.py, app/core/erp_screen_map.py. */
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import axios from "axios";
import { Alert } from "../../components/ui/Alert";
import * as mapApi from "../../api/erpScreenMap";
import type { MapDetail, MapElement, MapMeta, ScreenDetail, ScreenMap, ScreenRow } from "../../api/erpScreenMap";
import { formatDateTime } from "../../utils/dateTime";
import {
  CheckCircleIcon, ChevronDownIcon, ExclamationTriangleIcon, LayersIcon, LockIcon, PlusIcon, SearchIcon, UploadIcon,
} from "../../components/ui/icons";

function errText(err: unknown, fallback: string): string {
  return axios.isAxiosError(err) && typeof err.response?.data?.detail === "string" ? err.response.data.detail : fallback;
}

const card = "rounded-2xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900";
const input = "rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-800 focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-500/20 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-100";
const btn = "inline-flex items-center gap-1.5 rounded-lg px-3 py-2 text-sm font-semibold transition disabled:opacity-50";
const btnPrimary = `${btn} bg-indigo-600 text-white hover:bg-indigo-700`;
const btnGhost = `${btn} border border-slate-300 bg-white text-slate-700 hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200`;
const label = "text-xs font-semibold uppercase tracking-wide text-slate-500";

const STATUS: Record<string, { text: string; cls: string }> = {
  discovered: { text: "Found", cls: "bg-sky-50 text-sky-700 ring-sky-600/20 dark:bg-sky-500/10 dark:text-sky-300" },
  reviewed: { text: "Reviewed", cls: "bg-emerald-50 text-emerald-700 ring-emerald-600/20 dark:bg-emerald-500/10 dark:text-emerald-300" },
  changed: { text: "Changed in ERP", cls: "bg-amber-50 text-amber-800 ring-amber-600/30 dark:bg-amber-500/10 dark:text-amber-300" },
  missing: { text: "Not seen last visit", cls: "bg-rose-50 text-rose-700 ring-rose-600/20 dark:bg-rose-500/10 dark:text-rose-300" },
};
const SAFETY: Record<string, { text: string; cls: string }> = {
  safe: { text: "Safe to open", cls: "bg-emerald-50 text-emerald-700 ring-emerald-600/20 dark:bg-emerald-500/10 dark:text-emerald-300" },
  blocked: { text: "Never pressed", cls: "bg-rose-50 text-rose-700 ring-rose-600/20 dark:bg-rose-500/10 dark:text-rose-300" },
  unknown: { text: "Not pressed (unsure)", cls: "bg-amber-50 text-amber-800 ring-amber-600/30 dark:bg-amber-500/10 dark:text-amber-300" },
};
const ACTION_KINDS = new Set(["button", "tab", "link", "menu"]);

function Chip({ text, cls }: { text: string; cls: string }) {
  return <span className={`inline-flex items-center rounded-full px-2 py-0.5 text-[11px] font-semibold ring-1 ring-inset ${cls}`}>{text}</span>;
}

function Stat({ title, value, tone = "text-slate-900 dark:text-slate-100" }: { title: string; value: number | string; tone?: string }) {
  return (
    <div className="rounded-xl border border-slate-200 bg-white px-4 py-3 dark:border-slate-800 dark:bg-slate-900">
      <div className={label}>{title}</div>
      <div className={`mt-1 text-2xl font-bold tabular-nums ${tone}`}>{value}</div>
    </div>
  );
}

/* ---------------------------------------------------------------- start a map */
function NewMapForm({ meta, onCreated, onCancel }: { meta: MapMeta | null; onCreated: (m: ScreenMap) => void; onCancel: () => void }) {
  const [erpName, setErpName] = useState("Live IMPEX Pro");
  const [site, setSite] = useState("");
  const [tenantId, setTenantId] = useState("");
  const [streams, setStreams] = useState("Air Import");
  const [modules, setModules] = useState("Import");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const split = (s: string) => s.split(",").map((x) => x.trim()).filter(Boolean);

  async function save() {
    setBusy(true);
    setError("");
    try {
      onCreated(await mapApi.createMap({ erp_name: erpName.trim(), site_label: site.trim(), tenant_id: tenantId || null,
        streams: split(streams), modules: split(modules) }));
    } catch (err) {
      setError(errText(err, "Could not start the map"));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className={card}>
      <h2 className="text-base font-bold text-slate-900 dark:text-slate-100">Start a map</h2>
      <p className="mt-1 text-sm text-slate-500">One map per ERP site. Add shipment types one by one, starting with Air Import.</p>
      {error && <div className="mt-3"><Alert>{error}</Alert></div>}
      <div className="mt-4 grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
        <label className="flex flex-col gap-1"><span className={label}>ERP</span>
          <input className={input} value={erpName} onChange={(e) => setErpName(e.target.value)} /></label>
        <label className="flex flex-col gap-1"><span className={label}>Site name</span>
          <input className={input} value={site} onChange={(e) => setSite(e.target.value)} placeholder="e.g. 4S Logistics" /></label>
        <label className="flex flex-col gap-1"><span className={label}>Customer</span>
          <select className={input} value={tenantId} onChange={(e) => setTenantId(e.target.value)}>
            <option value="">Not tied to one customer</option>
            {meta?.customers.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
          </select></label>
        <label className="flex flex-col gap-1"><span className={label}>Shipment types (comma separated)</span>
          <input className={input} value={streams} onChange={(e) => setStreams(e.target.value)} /></label>
        <label className="flex flex-col gap-1"><span className={label}>ERP modules to explore</span>
          <input className={input} value={modules} onChange={(e) => setModules(e.target.value)} /></label>
      </div>
      <div className="mt-4 flex gap-2">
        <button type="button" className={btnPrimary} disabled={busy || !erpName.trim()} onClick={save}><PlusIcon className="h-4 w-4" />Start map</button>
        <button type="button" className={btnGhost} onClick={onCancel}>Cancel</button>
      </div>
    </section>
  );
}

/* ---------------------------------------------------------------- one element row */
function ElementRow({ el, meta, onSaved }: { el: MapElement; meta: MapMeta | null; onSaved: (e: MapElement) => void }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const isAction = ACTION_KINDS.has(el.kind);

  async function save(body: Parameters<typeof mapApi.patchElement>[1]) {
    setBusy(true);
    setError("");
    try {
      onSaved(await mapApi.patchElement(el.id, body));
    } catch (err) {
      setError(errText(err, "Could not save"));
    } finally {
      setBusy(false);
    }
  }

  return (
    <tr className={`border-t border-slate-100 align-top dark:border-slate-800 ${el.status === "missing" ? "opacity-50" : ""}`}>
      <td className="px-3 py-2">
        <div className="font-medium text-slate-800 dark:text-slate-100">{el.label || <span className="italic text-slate-400">no label</span>}</div>
        <div className="text-[11px] text-slate-400">{el.kind}{el.input_type ? ` · ${el.input_type}` : ""}{el.section ? ` · ${el.section}` : ""}</div>
        {el.options.length > 0 && (
          <div className="mt-1 text-[11px] text-slate-500" title={el.options.join(", ")}>
            {el.options.length} option(s): {el.options.slice(0, 4).join(", ")}{el.options.length > 4 ? " …" : ""}
          </div>
        )}
        {el.meaning && (
          <div className="mt-1 text-xs text-slate-600 dark:text-slate-300">
            {el.meaning}
            {el.status !== "reviewed" && el.review_note.startsWith("AI suggestion") && (
              <span className="ml-1.5" title={el.review_note}>
                <Chip text="AI suggestion" cls="bg-amber-50 text-amber-700 ring-amber-600/20 dark:bg-amber-500/10 dark:text-amber-300" />
              </span>
            )}
          </div>
        )}
        {error && <div className="mt-1 text-xs text-rose-600">{error}</div>}
      </td>
      <td className="px-3 py-2">
        {el.mandatory && <Chip text="Mandatory" cls="bg-indigo-50 text-indigo-700 ring-indigo-600/20 dark:bg-indigo-500/10 dark:text-indigo-300" />}
        {el.read_only && <span className="ml-1"><Chip text="Read-only" cls="bg-slate-100 text-slate-600 ring-slate-400/20 dark:bg-slate-800 dark:text-slate-300" /></span>}
        {el.status === "missing" && <span className="ml-1"><Chip {...STATUS.missing} /></span>}
      </td>
      <td className="px-3 py-2">
        {isAction ? (
          <div className="flex flex-wrap items-center gap-1.5">
            <Chip {...(SAFETY[el.action_safety] ?? SAFETY.unknown)} />
            {el.action_safety !== "safe" ? (
              <button type="button" disabled={busy} className="text-xs font-semibold text-emerald-700 hover:underline dark:text-emerald-400"
                onClick={() => { if (window.confirm(`Mark "${el.label}" safe? The explorer may then press it. Only for buttons that just open or show something.`)) void save({ action_safety: "safe" }); }}>
                Mark safe
              </button>
            ) : (
              <button type="button" disabled={busy} className="text-xs font-semibold text-rose-700 hover:underline dark:text-rose-400" onClick={() => save({ action_safety: "blocked" })}>
                Block
              </button>
            )}
          </div>
        ) : (
          <select className={`${input} w-full py-1 text-xs`} disabled={busy} value={el.standard_field}
            onChange={(e) => save({ standard_field: e.target.value })}>
            <option value="">— not linked —</option>
            {meta && Object.entries(meta.standard_fields).map(([k, v]) => <option key={k} value={k}>{k} · {v}</option>)}
          </select>
        )}
      </td>
      <td className="px-3 py-2 text-right">
        <button type="button" disabled={busy} onClick={() => save({ reviewed: el.status !== "reviewed" })}
          className={`text-xs font-semibold ${el.status === "reviewed" ? "text-emerald-700 dark:text-emerald-400" : "text-slate-500 hover:text-indigo-600"}`}>
          {el.status === "reviewed" ? "✓ Reviewed" : "Mark reviewed"}
        </button>
      </td>
    </tr>
  );
}

/* ---------------------------------------------------------------- one screen */
function ScreenPanel({ screenId, meta, onOpen, onChanged }: { screenId: string; meta: MapMeta | null; onOpen: (id: string) => void; onChanged: () => void }) {
  const [screen, setScreen] = useState<ScreenDetail | null>(null);
  const [meaning, setMeaning] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let live = true;
    setScreen(null);
    mapApi.getScreen(screenId).then((s) => { if (live) { setScreen(s); setMeaning(s.meaning); } })
      .catch((err) => live && setError(errText(err, "Could not load the screen")));
    return () => { live = false; };
  }, [screenId]);

  async function saveScreen(body: Parameters<typeof mapApi.patchScreen>[1]) {
    setBusy(true);
    setError("");
    try {
      const s = await mapApi.patchScreen(screenId, body);
      setScreen(s);
      setMeaning(s.meaning);
      onChanged();
    } catch (err) {
      setError(errText(err, "Could not save"));
    } finally {
      setBusy(false);
    }
  }

  const sections = useMemo(() => {
    const groups: { name: string; items: MapElement[] }[] = [];
    for (const kindGroup of [false, true]) {
      const items = (screen?.elements ?? []).filter((e) => ACTION_KINDS.has(e.kind) === kindGroup);
      if (items.length) groups.push({ name: kindGroup ? "Buttons, tabs and links" : "Fields", items });
    }
    return groups;
  }, [screen]);

  if (error && !screen) return <Alert>{error}</Alert>;
  if (!screen) return <div className="p-6 text-sm text-slate-500">Loading…</div>;

  return (
    <div className="space-y-4">
      <div>
        <div className="text-xs text-slate-500">{screen.menu_path.join("  ›  ") || screen.module}</div>
        <div className="mt-1 flex flex-wrap items-center gap-2">
          <h2 className="text-lg font-bold text-slate-900 dark:text-slate-100">{screen.title}</h2>
          <Chip {...(STATUS[screen.status] ?? STATUS.discovered)} />
          <Chip text={screen.screen_type} cls="bg-slate-100 text-slate-600 ring-slate-400/20 dark:bg-slate-800 dark:text-slate-300" />
          {screen.needs_job_data && <Chip text="Shows inside a job" cls="bg-violet-50 text-violet-700 ring-violet-600/20 dark:bg-violet-500/10 dark:text-violet-300" />}
          {screen.streams.map((s) => <Chip key={s} text={s} cls="bg-sky-50 text-sky-700 ring-sky-600/20 dark:bg-sky-500/10 dark:text-sky-300" />)}
        </div>
        <div className="mt-1 text-xs text-slate-400">
          First seen {formatDateTime(screen.first_seen_at) || "—"} · last seen {formatDateTime(screen.last_seen_at) || "—"}
          {screen.reviewed_by_name ? ` · reviewed by ${screen.reviewed_by_name}` : ""}
        </div>
      </div>
      {error && <Alert>{error}</Alert>}
      {screen.status === "changed" && (
        <div className="flex items-start gap-2 rounded-lg bg-amber-50 px-3 py-2 text-sm text-amber-800 dark:bg-amber-500/10 dark:text-amber-300">
          <ExclamationTriangleIcon className="mt-0.5 h-4 w-4 shrink-0" />
          The ERP shows this screen differently from the last visit (a field or button was added, removed or renamed). Check it, then mark it reviewed.
        </div>
      )}

      <div className="flex flex-col gap-1">
        <span className={label}>What this screen is for</span>
        <textarea className={`${input} min-h-[3.5rem]`} value={meaning} onChange={(e) => setMeaning(e.target.value)} placeholder="e.g. Fetch the IGM details for the job" />
        <div className="flex flex-wrap gap-2">
          <button type="button" className={btnGhost} disabled={busy || meaning === screen.meaning} onClick={() => saveScreen({ meaning })}>Save meaning</button>
          <button type="button" className={screen.status === "reviewed" ? btnGhost : btnPrimary} disabled={busy}
            onClick={() => saveScreen({ reviewed: screen.status !== "reviewed" })}>
            <CheckCircleIcon className="h-4 w-4" />{screen.status === "reviewed" ? "Undo reviewed" : "Mark screen reviewed"}
          </button>
        </div>
      </div>

      {screen.has_screenshot && (
        <details className="rounded-xl border border-slate-200 dark:border-slate-800">
          <summary className="cursor-pointer px-3 py-2 text-sm font-semibold text-slate-700 dark:text-slate-200">Screenshot from the explorer</summary>
          <a href={mapApi.screenshotUrl(screen.id)} target="_blank" rel="noreferrer">
            <img src={mapApi.screenshotUrl(screen.id)} alt={`Screenshot of ${screen.title}`} className="w-full rounded-b-xl" />
          </a>
        </details>
      )}

      {sections.length === 0 && <div className="text-sm text-slate-500">No fields or buttons recorded for this screen.</div>}
      {sections.map((g) => (
        <div key={g.name} className="overflow-x-auto rounded-xl border border-slate-200 dark:border-slate-800">
          <table className="min-w-full text-sm">
            <thead className="bg-slate-50 text-left text-[11px] uppercase tracking-wide text-slate-500 dark:bg-slate-800/60">
              <tr>
                <th className="px-3 py-2">{g.name} ({g.items.length})</th>
                <th className="px-3 py-2">Notes</th>
                <th className="px-3 py-2">{g.name === "Fields" ? "Cargora standard field" : "Explorer may press?"}</th>
                <th className="px-3 py-2" />
              </tr>
            </thead>
            <tbody>
              {g.items.map((el) => (
                <ElementRow key={el.id} el={el} meta={meta}
                  onSaved={(ne) => setScreen((s) => (s ? { ...s, elements: s.elements.map((x) => (x.id === ne.id ? ne : x)) } : s))} />
              ))}
            </tbody>
          </table>
        </div>
      ))}

      {(screen.parent_id || screen.comes_from.length > 0 || screen.leads_to.length > 0) && (
        <div className="grid gap-3 sm:grid-cols-2">
          <div>
            <div className={label}>Reached from</div>
            <ul className="mt-1 space-y-1 text-sm">
              {screen.parent_id && <li><button type="button" className="text-indigo-600 hover:underline" onClick={() => onOpen(screen.parent_id!)}>{screen.parent_title}</button> <span className="text-xs text-slate-400">(part of)</span></li>}
              {screen.comes_from.map((l, i) => (
                <li key={i}><button type="button" className="text-indigo-600 hover:underline" onClick={() => onOpen(l.screen_id)}>{l.title}</button> <span className="text-xs text-slate-400">{l.action}{l.label ? ` "${l.label}"` : ""}</span></li>
              ))}
            </ul>
          </div>
          <div>
            <div className={label}>Leads to</div>
            <ul className="mt-1 space-y-1 text-sm">
              {screen.leads_to.length === 0 && <li className="text-slate-400">—</li>}
              {screen.leads_to.map((l, i) => (
                <li key={i}><button type="button" className="text-indigo-600 hover:underline" onClick={() => onOpen(l.screen_id)}>{l.title}</button> <span className="text-xs text-slate-400">{l.action}{l.label ? ` "${l.label}"` : ""}</span></li>
              ))}
            </ul>
          </div>
        </div>
      )}
    </div>
  );
}

/* ---------------------------------------------------------------- page */
export function ErpScreenMapView() {
  const [meta, setMeta] = useState<MapMeta | null>(null);
  const [maps, setMaps] = useState<ScreenMap[]>([]);
  const [mapId, setMapId] = useState("");
  const [detail, setDetail] = useState<MapDetail | null>(null);
  const [screenId, setScreenId] = useState("");
  const [showNew, setShowNew] = useState(false);
  const [q, setQ] = useState("");
  const [collapsed, setCollapsed] = useState<Record<string, boolean>>({});
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const fileRef = useRef<HTMLInputElement>(null);
  const importRef = useRef<HTMLInputElement>(null);
  const [moving, setMoving] = useState("");

  useEffect(() => {
    Promise.all([mapApi.getMeta(), mapApi.listMaps()])
      .then(([m, list]) => { setMeta(m); setMaps(list); if (list.length) setMapId(list[0].id); })
      .catch((err) => setError(errText(err, "Could not load the screen maps")));
  }, []);

  const loadDetail = useCallback(() => {
    if (!mapId) { setDetail(null); return; }
    mapApi.getMap(mapId).then(setDetail).catch((err) => setError(errText(err, "Could not load the map")));
  }, [mapId]);
  useEffect(() => { setScreenId(""); loadDetail(); }, [loadDetail]);

  const totals = useMemo(() => {
    const s = detail?.screen_list ?? [];
    const sum = (k: keyof ScreenRow) => s.reduce((a, r) => a + (Number(r[k]) || 0), 0);
    return {
      screens: s.length, fields: sum("fields"), mandatory: sum("mandatory"), blocked: sum("blocked"), mapped: sum("mapped"),
      reviewed: s.filter((r) => r.status === "reviewed").length, changed: s.filter((r) => r.status === "changed" || r.status === "missing").length,
    };
  }, [detail]);

  // Screens grouped by module, indented by menu depth; a search filters by title / menu path.
  const groups = useMemo(() => {
    const term = q.trim().toLowerCase();
    const out = new Map<string, ScreenRow[]>();
    for (const s of detail?.screen_list ?? []) {
      if (term && !`${s.title} ${s.menu_path.join(" ")}`.toLowerCase().includes(term)) continue;
      const k = s.module || "Other";
      out.set(k, [...(out.get(k) ?? []), s]);
    }
    return [...out.entries()];
  }, [detail, q]);

  async function onExport() {
    if (!mapId) return;
    setError(""); setNotice(""); setMoving("export");
    try {
      const { blob, filename } = await mapApi.exportMap(mapId);
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url; a.download = filename; a.click();
      setTimeout(() => URL.revokeObjectURL(url), 2000);
      setNotice(`Downloaded ${filename}. On the other server open ERP screen map > Import a map and choose this file.`);
    } catch (err) {
      setError(errText(err, "Could not export the map"));
    } finally {
      setMoving("");
    }
  }

  async function onImport(file: File | undefined) {
    if (importRef.current) importRef.current.value = "";
    if (!file) return;
    if (!window.confirm("Load this map? If this server already has a map for the same ERP, site and customer, its screens, fields, meanings and work paths are replaced by the file's.")) return;
    setError(""); setNotice(""); setMoving("import");
    try {
      const r = await mapApi.importMap(file);
      const c = r.counts;
      setNotice(`${r.replaced ? "Map replaced" : "Map added"}: ${c.screens} screens, ${c.elements} fields / buttons, ${c.links} links, ${c.work_paths} work paths, ${c.screenshots} screenshots.`
        + (r.customer_missing ? " The customer in the file is not on this server, so the map is not tied to a customer." : r.customer ? ` Customer: ${r.customer}.` : ""));
      const list = await mapApi.listMaps();
      setMaps(list);
      setMapId(r.map_id);
      if (r.map_id === mapId) loadDetail();
    } catch (err) {
      setError(errText(err, "Could not import the map"));
    } finally {
      setMoving("");
    }
  }

  async function onFile(file: File | undefined) {
    if (!file || !mapId) return;
    setError("");
    setNotice("");
    try {
      const snap = JSON.parse(await file.text());
      const r = await mapApi.loadSnapshot(mapId, snap);
      const c = r.counts;
      setNotice(`Snapshot loaded: ${c.screens_added ?? 0} new screen(s), ${c.screens_changed ?? 0} changed, ${c.elements_added ?? 0} new field(s) / button(s).`);
      loadDetail();
      setMaps(await mapApi.listMaps());
    } catch (err) {
      setError(err instanceof SyntaxError ? "That file is not valid JSON" : errText(err, "Could not load the snapshot"));
    } finally {
      if (fileRef.current) fileRef.current.value = "";
    }
  }

  return (
      <div className="space-y-5">
        <div>
          <h2 className="text-2xl font-bold text-slate-900 dark:text-slate-50">ERP screen map</h2>
          <p className="mt-1 text-sm text-slate-500">Where everything is in the customer's ERP - screens, fields, buttons and how they connect. The ERP robot's map.</p>
        </div>
        <div className="flex items-start gap-3 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-900 dark:border-emerald-500/20 dark:bg-emerald-500/10 dark:text-emerald-200">
          <LockIcon className="mt-0.5 h-5 w-5 shrink-0" />
          <div>
            <b>Read-only.</b> This page never connects to the ERP. The explorer that fills the map only looks: it never saves,
            submits, deletes, files, signs or sends, and never creates or changes a job. A button is pressed only when it is marked
            <i> Safe to open</i>.
          </div>
        </div>
        {error && <Alert>{error}</Alert>}
        {notice && <div className="rounded-lg bg-sky-50 px-3.5 py-2.5 text-sm text-sky-800 dark:bg-sky-500/10 dark:text-sky-200">{notice}</div>}

        <section className={card}>
          <div className="flex flex-wrap items-end gap-4">
            <label className="flex min-w-[18rem] flex-1 flex-col gap-1">
              <span className={label}>Map</span>
              <select className={`${input} py-2.5 text-base`} value={mapId} onChange={(e) => setMapId(e.target.value)}>
                {maps.length === 0 && <option value="">No map yet</option>}
                {maps.map((m) => (
                  <option key={m.id} value={m.id}>
                    {m.erp_name}{m.site_label ? ` — ${m.site_label}` : ""}{m.streams.length ? ` · ${m.streams.join(", ")}` : ""} · {m.screens} screen(s)
                  </option>
                ))}
              </select>
            </label>
            <button type="button" className={btnGhost} onClick={() => setShowNew((v) => !v)}><PlusIcon className="h-4 w-4" />Start a map</button>
            <button type="button" className={btnGhost} disabled={!!moving} onClick={() => importRef.current?.click()}
                    title="Load a map exported from another Cargora server (e.g. SIT)">
              <UploadIcon className="h-4 w-4" />{moving === "import" ? "Importing…" : "Import a map"}
            </button>
            <input ref={importRef} type="file" accept=".zip,application/zip" className="hidden" onChange={(e) => onImport(e.target.files?.[0])} />
            {mapId && (
              <button type="button" className={btnGhost} disabled={!!moving} onClick={onExport}
                      title="Download this map (screens, fields, meanings, screenshots) to load on another Cargora server">
                <LayersIcon className="h-4 w-4" />{moving === "export" ? "Exporting…" : "Export"}
              </button>
            )}
            {mapId && (
              <>
                <button type="button" className={btnGhost} onClick={() => fileRef.current?.click()} title="Load a snapshot JSON file (the explorer's output format)">
                  <UploadIcon className="h-4 w-4" />Load snapshot
                </button>
                <input ref={fileRef} type="file" accept="application/json,.json" className="hidden" onChange={(e) => onFile(e.target.files?.[0])} />
              </>
            )}
          </div>
          {detail && (
            <div className="mt-3 flex flex-wrap gap-x-6 gap-y-1 text-xs text-slate-500">
              <span>Customer: <b className="text-slate-700 dark:text-slate-200">{detail.tenant_name || "—"}</b></span>
              <span>Shipment types: <b className="text-slate-700 dark:text-slate-200">{detail.streams.join(", ") || "—"}</b></span>
              <span>Modules: <b className="text-slate-700 dark:text-slate-200">{detail.modules.join(", ") || "—"}</b></span>
              <span>Started by {detail.created_by_name || "—"} · {formatDateTime(detail.created_at)}</span>
            </div>
          )}
        </section>

        {showNew && (
          <NewMapForm meta={meta} onCancel={() => setShowNew(false)}
            onCreated={(m) => { setMaps((list) => [m, ...list]); setMapId(m.id); setShowNew(false); }} />
        )}

        {detail && (
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-4 lg:grid-cols-7">
            <Stat title="Screens" value={totals.screens} />
            <Stat title="Fields" value={totals.fields} />
            <Stat title="Mandatory" value={totals.mandatory} tone="text-indigo-700 dark:text-indigo-300" />
            <Stat title="Linked to Cargora" value={totals.mapped} tone="text-sky-700 dark:text-sky-300" />
            <Stat title="Buttons never pressed" value={totals.blocked} tone="text-rose-700 dark:text-rose-300" />
            <Stat title="Screens reviewed" value={totals.reviewed} tone="text-emerald-700 dark:text-emerald-300" />
            <Stat title="Changed / missing" value={totals.changed} tone="text-amber-700 dark:text-amber-300" />
          </div>
        )}

        {detail && detail.screen_list.length === 0 && (
          <section className={`${card} text-center`}>
            <LayersIcon className="mx-auto h-10 w-10 text-slate-300" />
            <h3 className="mt-2 font-semibold text-slate-800 dark:text-slate-100">No screens yet</h3>
            <p className="mx-auto mt-1 max-w-xl text-sm text-slate-500">
              The read-only explorer (step 2) fills this map: it logs in with its own ERP user, walks the menus of the modules above and
              records every screen, field and button, without saving anything.
            </p>
          </section>
        )}

        {detail && detail.screen_list.length > 0 && (
          <div className="grid gap-5 lg:grid-cols-[22rem_1fr]">
            <section className={`${card} p-3`}>
              <div className="relative mb-2">
                <SearchIcon className="pointer-events-none absolute left-2.5 top-2.5 h-4 w-4 text-slate-400" />
                <input className={`${input} w-full pl-8`} placeholder="Find a screen" value={q} onChange={(e) => setQ(e.target.value)} />
              </div>
              <div className="max-h-[70vh] overflow-y-auto">
                {groups.map(([mod, rows]) => (
                  <div key={mod} className="mb-2">
                    <button type="button" onClick={() => setCollapsed((c) => ({ ...c, [mod]: !c[mod] }))}
                      className="flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-left text-sm font-bold text-slate-800 hover:bg-slate-50 dark:text-slate-100 dark:hover:bg-slate-800">
                      <ChevronDownIcon className={`h-4 w-4 text-slate-400 transition-transform ${collapsed[mod] ? "-rotate-90" : ""}`} />
                      {mod} <span className="text-xs font-normal text-slate-400">{rows.length}</span>
                    </button>
                    {!collapsed[mod] && rows.map((s) => (
                      <button key={s.id} type="button" onClick={() => setScreenId(s.id)}
                        style={{ paddingLeft: `${0.75 + Math.max(0, s.menu_path.length - 1) * 0.9}rem` }}
                        className={`flex w-full items-center gap-2 rounded-md py-1.5 pr-2 text-left text-sm ${screenId === s.id ? "bg-indigo-50 text-indigo-800 dark:bg-indigo-500/10 dark:text-indigo-200" : "text-slate-700 hover:bg-slate-50 dark:text-slate-300 dark:hover:bg-slate-800"}`}>
                        <span className={`h-2 w-2 shrink-0 rounded-full ${s.status === "reviewed" ? "bg-emerald-500" : s.status === "changed" ? "bg-amber-500" : s.status === "missing" ? "bg-rose-500" : "bg-sky-400"}`} />
                        <span className="min-w-0 flex-1 truncate">{s.title}</span>
                        <span className="text-[11px] text-slate-400">{s.fields}f · {s.actions}b</span>
                      </button>
                    ))}
                  </div>
                ))}
                {groups.length === 0 && <div className="p-3 text-sm text-slate-500">No screen matches.</div>}
              </div>
            </section>
            <section className={card}>
              {screenId
                ? <ScreenPanel screenId={screenId} meta={meta} onOpen={setScreenId} onChanged={loadDetail} />
                : <div className="py-16 text-center text-sm text-slate-500">Choose a screen on the left to see its fields and buttons.</div>}
            </section>
          </div>
        )}

        {detail && detail.runs.length > 0 && (
          <section className={card}>
            <h2 className="text-base font-bold text-slate-900 dark:text-slate-100">Visits</h2>
            <div className="mt-3 overflow-x-auto">
              <table className="min-w-full text-sm">
                <thead className="text-left text-[11px] uppercase tracking-wide text-slate-500">
                  <tr><th className="py-2 pr-4">When</th><th className="py-2 pr-4">By</th><th className="py-2 pr-4">Scope</th><th className="py-2 pr-4">Result</th><th className="py-2 pr-4">Buttons not pressed</th></tr>
                </thead>
                <tbody>
                  {detail.runs.map((r) => (
                    <tr key={r.id} className="border-t border-slate-100 dark:border-slate-800">
                      <td className="py-2 pr-4">{formatDateTime(r.finished_at || r.started_at)}</td>
                      <td className="py-2 pr-4">{r.source === "explorer" ? "Explorer" : `Snapshot · ${r.started_by_name}`}</td>
                      <td className="py-2 pr-4">{r.scope || "—"}</td>
                      <td className="py-2 pr-4 text-slate-600 dark:text-slate-300">
                        {r.status === "failed" ? <span className="text-rose-600">Failed: {r.error}</span> : (
                          `${r.counts.screens_added ?? 0} new · ${r.counts.screens_changed ?? 0} changed · ${r.counts.screens_missing ?? 0} missing screen(s); ${r.counts.elements_added ?? 0} new field(s) / button(s)`
                        )}
                      </td>
                      <td className="py-2 pr-4">{(r.counts.actions_blocked ?? 0) + r.blocked_skipped}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        )}
      </div>
  );
}
