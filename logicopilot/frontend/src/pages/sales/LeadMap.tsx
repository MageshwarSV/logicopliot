/** Sales > Leads > Map, in a window of its own (2026-12-26): the filtered leads as numbered pins, the same numbers in the
 *  list beside it, grouped by the part of the city. Our customers (won / being set up) are gold and always shown, whatever the
 *  filters. A pin's place comes from the lead's address (the API's `geo`); a salesperson at the office sets the exact one. */
import { type ReactNode, useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import maplibregl, { type GeoJSONSource, type Map as MapGl } from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";
import { ArrowLeft, Crosshair, LocateFixed, MapPin, MessageCircle, Navigation, Phone, Star, X } from "lucide-react";
import * as S from "../../api/sales";
import { Button } from "../../components/ui/Button";
import { JobsBadge, ErpPill, ErrorText, StagePill, apiError, telOf, useLoad, waOf } from "./crm";
import { LeadFilterBar, useLeadFilters } from "./leadFilters";

type Spot = { lat: number; lng: number };
type Box = [number, number, number, number];                       // south, west, north, east
const OURS = "Our customers";
const GOLD = "#b7791f";
const ZONE_COLOURS = ["#d9480f", "#9c36b5", "#1c5fd4", "#0e7490", "#0b7a5a", "#c2255c", "#4d7c0f"];
const OTHER = "#475569";
const STYLE = "https://tiles.openfreemap.org/styles/bright";      // OpenStreetMap; needs no key
const HOW: Record<S.Geo["how"], string> = { pin: "Exact place, pinned by the team", plus_code: "From the address's plus code",
  street: "Near this street - not the exact building", area: "Near this area - not the exact street", pin_code: "Near this PIN code - not the exact street" };

const km = (a: Spot, b: Spot) => {
  const r = Math.PI / 180, x = (b.lng - a.lng) * r * Math.cos(((a.lat + b.lat) / 2) * r), y = (b.lat - a.lat) * r;
  return Math.sqrt(x * x + y * y) * 6371;
};
const far = (n: number) => (n < 1 ? `${Math.max(50, Math.round(n * 20) * 50)} m` : `${n.toFixed(1)} km`);
/** Google Maps: straight to an exact pin; otherwise Google finds the company by its name and address. */
const googleUrl = (l: S.Lead) => l.geo?.how === "pin"
  ? `https://www.google.com/maps/dir/?api=1&destination=${l.geo.lat},${l.geo.lng}`
  : `https://www.google.com/maps/search/?api=1&query=${encodeURIComponent([l.company, l.address || l.area, l.city].filter(Boolean).join(", "))}`;
const whereAmI = () => new Promise<Spot>((ok, no) => {
  if (!navigator.geolocation) return no(new Error("This browser cannot give your location."));
  navigator.geolocation.getCurrentPosition((p) => ok({ lat: p.coords.latitude, lng: p.coords.longitude }),
    () => no(new Error("Could not get your location. Allow location for this site and try again.")), { enableHighAccuracy: true, timeout: 15000 });
});

const STEM = 22;                                                  // a customer's star stands this far above its place, clear of a group's number
/** One pin, drawn once per number and colour: a filled circle with its number, or a star for a customer. */
function pinImage(id: string): ImageData {
  const [, text, colour, open] = id.split("|");
  const r = text.length > 2 ? 15 : 13, big = open === "1" ? 5 : 0, n = (r + big + 5) * 2, k = 2;
  const star = text === "★", c = document.createElement("canvas"); c.width = n * k; c.height = n * k;
  const g = c.getContext("2d")!; g.scale(k, k); g.translate(n / 2, n / 2);
  g.shadowColor = "rgba(9,21,58,.45)"; g.shadowBlur = 5; g.shadowOffsetY = 2;
  g.fillStyle = "#fff"; g.beginPath(); g.arc(0, 0, r + big, 0, 7); g.fill();
  g.shadowColor = "transparent"; g.fillStyle = colour; g.beginPath(); g.arc(0, 0, r + big - 2.5, 0, 7); g.fill();
  g.fillStyle = "#fff"; g.textAlign = "center"; g.textBaseline = "middle"; g.font = `700 ${star ? 15 : 12.5 + big / 2}px system-ui, sans-serif`; g.fillText(text, 0, 1);
  return g.getImageData(0, 0, c.width, c.height);
}

/** The stem from a customer's star down to its place, on a white edge. It is drawn under the groups, so their numbers stay readable. */
function stemImage(): ImageData {
  const c = document.createElement("canvas"); c.width = 20; c.height = (STEM + 14) * 2;
  const g = c.getContext("2d")!; g.scale(2, 2);
  for (const [w, colour] of [[5, "#fff"], [2.5, GOLD]] as const) {
    g.strokeStyle = g.fillStyle = colour; g.lineWidth = w; g.beginPath(); g.moveTo(5, 0); g.lineTo(5, STEM + 10); g.stroke();
    g.beginPath(); g.arc(5, STEM + 10, w / 2 + 1.5, 0, 7); g.fill();
  }
  return g.getImageData(0, 0, c.width, c.height);
}

export default function LeadMap() {
  const f = useLeadFilters();
  const { data, error, reload } = useLoad(() => S.listLeads(f.filters), [JSON.stringify(f.filters)]);
  const ours = useLoad(() => Promise.all([S.listLeads({ stage: "won" }), S.listLeads({ stage: "implementation_pending" })]).then((r) => r.flatMap((x) => x.leads)));
  const changed = () => { reload(); ours.reload(); };
  const own = !window.opener;                                       // opened in place (a phone): there is a page to go back to
  const box = useRef<HTMLDivElement>(null);
  const map = useRef<MapGl | null>(null);
  const [ready, setReady] = useState(false);
  const [openId, setOpenId] = useState<string | null>(null);
  const [placing, setPlacing] = useState<string | null>(null);
  const [me, setMe] = useState<Spot | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const placingRef = useRef<string | null>(null);
  useEffect(() => { placingRef.current = placing; }, [placing]);
  useEffect(() => { const t = document.title; document.title = "Leads map - Cargora"; return () => { document.title = t; }; }, []);

  const customers = useMemo(() => ours.data ?? [], [ours.data]);
  const leads = useMemo(() => { const c = new Set(customers.map((l) => l.id)); return (data?.leads ?? []).filter((l) => !c.has(l.id)); }, [data, customers]);
  const zones = data?.map.zones;
  // the list, in the order it is numbered: by part of the city, or by distance after Near me
  const { groups, placed, missing, label } = useMemo(() => {
    const zoneNames = zones ?? [], colour = (z: string) => ZONE_COLOURS[zoneNames.indexOf(z)] ?? OTHER;
    const on = leads.filter((l) => l.geo), at = customers.filter((l) => l.geo);
    const lots: { name: string; colour: string; rows: S.Lead[] }[] = me
      ? [{ name: "Nearest first", colour: OTHER, rows: [...on].sort((a, b) => km(me, a.geo!) - km(me, b.geo!)) }]
      : [...zoneNames, ""].map((z) => ({ name: z || "Elsewhere", colour: colour(z), rows: on.filter((l) => (zoneNames.includes(l.geo!.zone) ? l.geo!.zone : "") === z).sort((a, b) => a.company.localeCompare(b.company)) }));
    const num: Record<string, { text: string; colour: string }> = {};
    let n = 0;
    lots.forEach((g) => g.rows.forEach((l) => { num[l.id] = { text: String(++n), colour: colour(l.geo!.zone) }; }));
    at.forEach((l) => { num[l.id] = { text: "★", colour: GOLD }; });
    return { groups: [{ name: OURS, colour: GOLD, rows: at }, ...lots].filter((g) => g.rows.length), placed: [...on, ...at], missing: [...customers, ...leads].filter((l) => !l.geo), label: num };
  }, [leads, customers, zones, me]);
  const all = [...customers, ...leads];
  const lead = all.find((l) => l.id === openId) ?? null;
  const target = all.find((l) => l.id === placing) ?? null;

  const save = async (id: string, at: Spot | null) => {
    setBusy(true); setErr(null);
    try { await (at ? S.setLeadPin(id, at) : S.clearLeadPin(id)); setPlacing(null); setOpenId(id); changed(); }
    catch (e) { setErr(apiError(e, "Could not save the place.")); } finally { setBusy(false); }
  };
  const saveRef = useRef(save);
  useEffect(() => { saveRef.current = save; });
  const locate = async (then: (s: Spot) => void) => {
    setErr(null); setBusy(true);
    try { then(await whereAmI()); } catch (e) { setErr((e as Error).message); } finally { setBusy(false); }
  };

  useEffect(() => {
    if (!box.current) return;
    let m: MapGl;
    try { m = new maplibregl.Map({ container: box.current, style: STYLE, center: [80.2, 13.08], zoom: 10.5, attributionControl: { compact: true } }); }
    catch { setErr("This browser cannot show the map. The list still works."); return; }
    map.current = m;
    m.addControl(new maplibregl.NavigationControl({ showCompass: false }), "bottom-right");
    m.touchZoomRotate.disableRotation();
    m.on("styleimagemissing", (e) => { if (e.id.startsWith("pin|") && !m.hasImage(e.id)) m.addImage(e.id, pinImage(e.id), { pixelRatio: 2 }); });
    m.on("load", () => {
      const none = { type: "FeatureCollection" as const, features: [] };
      m.addSource("leads", { type: "geojson", data: none, cluster: true, clusterRadius: 24, clusterMaxZoom: 14,
        clusterProperties: { lo: ["min", ["get", "zone"]], hi: ["max", ["get", "zone"]] } });
      m.addSource("ours", { type: "geojson", data: none });
      const colour = ["case", ["==", ["get", "lo"], ["get", "hi"]], ["match", ["get", "lo"], ...ZONE_COLOURS.flatMap((c, i) => [i, c]), OTHER], "#09153a"] as unknown as string;
      m.addImage("stem", stemImage(), { pixelRatio: 2 });
      m.addLayer({ id: "stems", type: "symbol", source: "ours", layout: { "icon-image": "stem", "icon-anchor": "bottom", "icon-offset": [0, 4], "icon-allow-overlap": true, "icon-ignore-placement": true } });
      m.addLayer({ id: "groups", type: "circle", source: "leads", filter: ["has", "point_count"],
        paint: { "circle-color": colour, "circle-stroke-color": "#fff", "circle-stroke-width": 3, "circle-radius": ["step", ["get", "point_count"], 17, 10, 21, 30, 26] } });
      const counts = { id: "counts", type: "symbol", source: "leads", filter: ["has", "point_count"], paint: { "text-color": "#fff" },
        layout: { "text-field": ["get", "point_count_abbreviated"], "text-font": ["Noto Sans Bold"], "text-size": 15, "text-allow-overlap": true } } as const;
      const pin = { "icon-image": ["get", "pin"] as unknown as string, "icon-allow-overlap": true, "text-field": ["get", "name"] as unknown as string, "text-font": ["Noto Sans Bold"], "text-size": 12.5,
        "text-offset": [0, 1.35] as [number, number], "text-anchor": "top" as const, "text-max-width": 9, "text-optional": true };
      // Room is given from the last layer to the first: stars, then the numbers, then the customers' names. A name takes a
      // free side of its star, and waits for a closer zoom when there is none, so it never covers a number or another name.
      m.addLayer({ id: "our-names", type: "symbol", source: "ours", paint: { "text-color": "#744210", "text-halo-color": "#fff", "text-halo-width": 2.5 },
        layout: { "text-field": ["get", "name"], "text-font": ["Noto Sans Bold"], "text-size": 12.5, "text-max-width": 12, "text-justify": "auto", "text-padding": 4,
          "text-variable-anchor-offset": ["left", [2.1, -3.2], "right", [-2.1, -3.2], "bottom", [0, -5.3]] } });
      m.addLayer({ id: "dots", type: "symbol", source: "leads", filter: ["!", ["has", "point_count"]], layout: { ...pin, "text-field": ["step", ["zoom"], "", 17.2, ["get", "name"]] },
        paint: { "text-color": "#09153a", "text-halo-color": "#fff", "text-halo-width": 2 } });
      m.addLayer(counts as unknown as Parameters<MapGl["addLayer"]>[0]);
      m.addLayer({ id: "ours", type: "symbol", source: "ours", layout: { "icon-image": ["get", "pin"], "icon-allow-overlap": true, "icon-anchor": "bottom", "icon-offset": [0, -STEM] } });
      const hits = ["ours", "our-names", "dots", "groups"];
      m.on("click", (e) => {
        if (placingRef.current) { void saveRef.current(placingRef.current, e.lngLat); return; }
        const hit = m.queryRenderedFeatures([[e.point.x - 6, e.point.y - 6], [e.point.x + 6, e.point.y + 6]], { layers: hits })[0];
        if (!hit) return setOpenId(null);
        if (hit.layer.id !== "groups") return setOpenId(String(hit.properties.id));
        const at = (hit.geometry as GeoJSON.Point).coordinates as [number, number];
        void (m.getSource("leads") as GeoJSONSource).getClusterExpansionZoom(Number(hit.properties.cluster_id)).then((zoom) => m.easeTo({ center: at, zoom: zoom + .3 }));
      });
      for (const id of hits) {
        m.on("mouseenter", id, () => { if (!placingRef.current) m.getCanvas().style.cursor = "pointer"; });
        m.on("mouseleave", id, () => { if (!placingRef.current) m.getCanvas().style.cursor = ""; });
      }
      setReady(true);
    });
    return () => { m.remove(); map.current = null; };
  }, []);

  useEffect(() => {
    if (!ready || !map.current) return;
    const dot = (l: S.Lead) => ({ type: "Feature" as const, geometry: { type: "Point" as const, coordinates: [l.geo!.lng, l.geo!.lat] },
      properties: { id: l.id, name: l.company, zone: ZONE_COLOURS.indexOf(label[l.id].colour), pin: `pin|${label[l.id].text}|${label[l.id].colour}|${l.id === openId ? 1 : 0}` } });
    const put = (id: string, rows: S.Lead[]) => (map.current!.getSource(id) as GeoJSONSource).setData({ type: "FeatureCollection", features: rows.map(dot) });
    put("leads", placed.filter((l) => label[l.id].text !== "★")); put("ours", placed.filter((l) => label[l.id].text === "★"));
  }, [ready, placed, label, openId]);

  const fit = (rows: S.Lead[], maxZoom = 16.7) => {
    if (!map.current || !rows.length) return;
    const b = new maplibregl.LngLatBounds();
    rows.forEach((l) => b.extend([l.geo!.lng, l.geo!.lat]));
    map.current.fitBounds(b, { padding: 60, maxZoom, duration: 500 });
  };
  const jump = ([s, w, n, e]: Box) => { setOpenId(null); map.current?.fitBounds([[w, s], [e, n]], { padding: 24, duration: 600 }); };
  // Fit only when the set of leads changes (a filter), not when a pin moves or "Near me" sorts the list.
  const shown = useMemo(() => leads.filter((l) => l.geo), [leads]);
  const setKey = useMemo(() => shown.map((l) => l.id).sort().join(), [shown]);
  useEffect(() => {
    if (!ready || !shown.length || openId) return;
    const near = shown.filter((l) => km(l.geo!, mid(shown)) < 60);        // the city with the most leads
    fit(near.length ? near : shown);
  }, [ready, setKey]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => { if (map.current) map.current.getCanvas().style.cursor = placing ? "crosshair" : ""; }, [placing]);
  useEffect(() => {
    if (!ready || !map.current || !me) return;
    const el = document.createElement("div");
    el.className = "h-4 w-4 rounded-full border-2 border-white bg-rose-600 shadow";
    el.title = "You are here";
    const k = new maplibregl.Marker({ element: el }).setLngLat([me.lng, me.lat]).addTo(map.current);
    map.current.easeTo({ center: [me.lng, me.lat], zoom: 14 });
    return () => { k.remove(); };
  }, [ready, me]);

  const show = (l: S.Lead) => { setOpenId(l.id); map.current?.easeTo({ center: [l.geo!.lng, l.geo!.lat], zoom: Math.max(map.current.getZoom(), 17),
    offset: window.innerWidth < 1024 ? [0, -110] : [0, -60] }); };      // clear of the card
  const place = (id: string) => { setOpenId(null); setErr(null); setPlacing(id); };
  const wa = lead ? waOf(lead.phone) : "";
  const jumps = (data?.map.jumps ?? []).filter(({ box: [s, w, n, e] }) => placed.some((l) => l.geo!.lat >= s && l.geo!.lat <= n && l.geo!.lng >= w && l.geo!.lng <= e));
  const isOurs = (l: S.Lead) => customers.some((c) => c.id === l.id);

  return (
    <div className="flex h-dvh flex-col bg-white text-ink">
      <header className="relative z-20 flex items-center gap-3 border-b border-slate-200 px-3 py-2.5 lg:px-4">
        {own && <Link to={`/sales/leads${window.location.search}`} aria-label="Back to Leads" className="grid h-10 w-10 shrink-0 place-items-center rounded-lg text-slate-600 hover:bg-slate-100"><ArrowLeft className="h-5 w-5" /></Link>}
        <h1 className="hidden w-[20.5rem] shrink-0 text-lg font-bold lg:block">Leads map</h1>
        <LeadFilterBar f={f} data={data} viewPick />
      </header>
      <div className="flex min-h-0 flex-1 flex-col lg:flex-row">
        <aside className="order-2 flex min-h-0 flex-1 flex-col border-slate-200 lg:order-1 lg:w-[23rem] lg:flex-none lg:border-r">
          <div className="flex items-center gap-2 border-b border-slate-200 px-4 py-2.5 text-sm text-slate-600">
            <span className="mr-auto">{data ? <><b className="text-ink">{data.leads.filter((l) => l.geo).length}</b> of {data.total} on the map</> : "Loading…"}</span>
            {me ? <Button size="sm" variant="secondary" onClick={() => setMe(null)}><X className="h-4 w-4" />By area</Button>
              : <Button size="sm" variant="secondary" isLoading={busy && !target} onClick={() => void locate((s) => { setOpenId(null); setMe(s); })}><Crosshair className="h-4 w-4" />Near me</Button>}
          </div>
          <div key={me ? "near" : "area"} className="min-h-0 flex-1 overflow-y-auto pb-4">
            {(error || err) && <div className="p-3"><ErrorText msg={error || err} /></div>}
            {groups.map((g) => (
              <section key={g.name}>
                <button type="button" onClick={() => { setOpenId(null); fit(g.rows, 16); }} title="Show these on the map"
                  className="sticky top-0 z-10 flex w-full items-center justify-between border-b border-slate-100 bg-white px-4 pb-2 pt-3 text-left text-sm font-bold hover:bg-slate-50">
                  <span style={{ color: g.colour }}>{g.name}</span><span className="font-semibold text-slate-500">{g.rows.length}</span>
                </button>
                {g.rows.map((l) => (
                  <button key={l.id} type="button" onClick={() => show(l)} className={`flex w-full items-start gap-3 px-4 py-2.5 text-left hover:bg-slate-50 ${l.id === openId ? "bg-brand-50" : ""}`}>
                    <Bubble colour={label[l.id].colour}>{label[l.id].text === "★" ? <Star className="h-3.5 w-3.5 fill-current" /> : label[l.id].text}</Bubble>
                    <span className="min-w-0 flex-1"><span className="block text-sm font-semibold">{l.company} <JobsBadge id={l.id} /></span>
                      <span className="mt-0.5 block text-[13px] leading-snug text-slate-500">{l.address || [l.area, l.city].filter(Boolean).join(", ")}</span></span>
                    {me && <span className="shrink-0 pt-0.5 text-xs font-medium text-slate-600">{l.geo!.how === "pin" || l.geo!.how === "plus_code" ? "" : "~"}{far(km(me, l.geo!))}</span>}
                  </button>))}
              </section>))}
            {missing.length > 0 && (
              <section>
                <p className="sticky top-0 z-10 flex justify-between border-b border-slate-100 bg-white px-4 pb-2 pt-3 text-sm font-bold text-slate-600"><span>No address yet</span><span className="font-semibold text-slate-500">{missing.length}</span></p>
                {missing.map((l) => (
                  <div key={l.id} className="flex items-center gap-2 px-4 py-1.5">
                    <span className="min-w-0 flex-1 text-sm"><a href={`/sales/lead/${l.id}`} target={own ? undefined : "_blank"} rel="noreferrer" className="font-medium hover:underline">{l.company}</a> <JobsBadge id={l.id} />
                      <span className="block text-xs text-slate-500">{[l.city || "No city", isOurs(l) && "customer"].filter(Boolean).join(", ")}</span></span>
                    <Button size="sm" variant="ghost" onClick={() => place(l.id)}>Set place</Button>
                  </div>))}
              </section>)}
            {data && !leads.length && <p className="px-4 py-6 text-sm text-slate-500">No leads match these filters.</p>}
          </div>
        </aside>
        <main className="relative order-1 h-[52dvh] shrink-0 lg:order-2 lg:h-auto lg:min-w-0 lg:flex-1">
          <div ref={box} className="h-full w-full" role="application" aria-label="Map of leads" />
          <div className="absolute left-3 top-3 z-10 flex gap-1 rounded-xl bg-white p-1 shadow-md">
            {jumps.map((j) => <button key={j.name} type="button" onClick={() => jump(j.box)} className="rounded-lg px-3 py-1.5 text-sm font-semibold hover:bg-slate-100">{j.name}</button>)}
          </div>
          {target && (
            <div className="absolute inset-x-3 bottom-3 z-10 rounded-xl bg-ink p-4 text-sm text-white shadow-lg sm:left-3 sm:right-auto sm:w-96">
              <p className="font-semibold">{target.company}</p>
              <p className="mt-0.5 text-slate-200">Tap the map where this office is. If you are at the office now, use your location.</p>
              <div className="mt-3 flex gap-2">
                <Button size="sm" isLoading={busy} onClick={() => void locate((s) => void save(target.id, s))}><LocateFixed className="h-4 w-4" />I am here now</Button>
                <Button size="sm" variant="secondary" onClick={() => setPlacing(null)}>Cancel</Button>
              </div>
            </div>
          )}
          {lead && !target && (
            <div className="absolute inset-x-3 bottom-3 z-10 rounded-xl border border-slate-200 bg-white p-4 shadow-lg sm:left-3 sm:right-auto sm:w-96">
              <div className="flex items-start gap-2">
                {label[lead.id] && <Bubble colour={label[lead.id].colour}>{label[lead.id].text === "★" ? <Star className="h-3.5 w-3.5 fill-current" /> : label[lead.id].text}</Bubble>}
                <a href={`/sales/lead/${lead.id}`} target={own ? undefined : "_blank"} rel="noreferrer" className="mr-auto font-semibold hover:text-brand-700 hover:underline">{lead.company} <JobsBadge id={lead.id} /></a>
                <button type="button" aria-label="Close" className="rounded-lg p-1 text-slate-500 hover:bg-slate-100" onClick={() => setOpenId(null)}><X className="h-4 w-4" /></button>
              </div>
              <p className="mt-0.5 text-sm text-slate-600">{lead.address || [lead.area, lead.city].filter(Boolean).join(", ")}</p>
              <div className="mt-2 flex flex-wrap items-center gap-2">{isOurs(lead) && <span className="rounded-full bg-amber-100 px-2.5 py-0.5 text-xs font-semibold text-amber-900">Customer</span>}<StagePill stage={lead.stage} />{lead.erp && <ErpPill erp={lead.erp} fit={lead.erp_fit} />}</div>
              {lead.geo && <p className="mt-2 text-xs text-slate-500">{HOW[lead.geo.how]}</p>}
              <div className="mt-3 flex flex-wrap gap-2">
                <a href={googleUrl(lead)} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1.5 rounded-lg bg-brand-600 px-3 py-1.5 text-sm font-semibold text-white hover:bg-brand-700"><Navigation className="h-4 w-4" />Google Maps</a>
                {lead.phone && <a href={telOf(lead.phone)} aria-label="Call" title="Call" className="grid h-8 w-8 place-items-center rounded-lg border border-slate-200 text-emerald-600 hover:bg-slate-50"><Phone className="h-4 w-4" /></a>}
                {wa && <a href={wa} target="_blank" rel="noreferrer" aria-label="WhatsApp" title="WhatsApp" className="grid h-8 w-8 place-items-center rounded-lg border border-slate-200 text-emerald-600 hover:bg-slate-50"><MessageCircle className="h-4 w-4" /></a>}
                <Button size="sm" variant="secondary" onClick={() => place(lead.id)}><MapPin className="h-4 w-4" />{lead.geo?.how === "pin" ? "Move pin" : "Set exact place"}</Button>
                {lead.geo?.how === "pin" && <Button size="sm" variant="ghost" isLoading={busy} onClick={() => void save(lead.id, null)}>Remove pin</Button>}
              </div>
            </div>
          )}
        </main>
      </div>
    </div>
  );
}

const Bubble = ({ colour, children }: { colour: string; children: ReactNode }) =>
  <span className="grid h-7 min-w-7 shrink-0 place-items-center rounded-full border-2 border-white px-0.5 text-xs font-bold text-white shadow" style={{ background: colour }}>{children}</span>;

/** The middle lead (by latitude and longitude), so one lead in another city does not pull it away. */
function mid(rows: S.Lead[]): Spot {
  const of = (k: "lat" | "lng") => rows.map((l) => l.geo![k]).sort((a, b) => a - b)[Math.floor(rows.length / 2)];
  return { lat: of("lat"), lng: of("lng") };
}
