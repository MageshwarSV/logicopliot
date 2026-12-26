/** Sales > Leads > Map (2026-12-26): the filtered leads on a map. A lead's dot comes from its address (the API's `geo`);
 *  a salesperson standing at the office - or tapping the map - sets the exact pin. Loaded only when the map is opened. */
import { useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import maplibregl, { type GeoJSONSource, type Map as MapGl } from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";
import { Crosshair, LocateFixed, MapPin, MessageCircle, Navigation, Phone, X } from "lucide-react";
import * as S from "../../api/sales";
import { Button } from "../../components/ui/Button";
import { Card } from "../../components/ui/Card";
import { ErpPill, ErrorText, StagePill, apiError, telOf, waOf } from "./crm";

type Spot = { lat: number; lng: number };
type Group = "new" | "working" | "won" | "closed";
const GROUP: Record<S.Stage, Group> = { new: "new", discussion: "working", demo_scheduled: "working", decision_pending: "working",
  implementation_pending: "working", won: "won", on_hold: "closed", lost: "closed" };
const COLOUR: Record<Group, string> = { new: "#2563eb", working: "#d97706", won: "#059669", closed: "#64748b" };
const LEGEND: [Group, string][] = [["new", "New"], ["working", "In progress"], ["won", "Won"], ["closed", "On hold / Lost"]];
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

export default function LeadMap({ leads, onChanged }: { leads: S.Lead[]; onChanged: () => void }) {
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

  const [placed, missing] = useMemo(() => {
    const on = leads.filter((l) => l.geo), off = leads.filter((l) => !l.geo);
    if (me) on.sort((a, b) => km(me, a.geo!) - km(me, b.geo!));
    return [on, off];
  }, [leads, me]);
  const lead = leads.find((l) => l.id === openId) ?? null;
  const target = leads.find((l) => l.id === placing) ?? null;

  const save = async (id: string, at: Spot | null) => {
    setBusy(true); setErr(null);
    try { await (at ? S.setLeadPin(id, at) : S.clearLeadPin(id)); setPlacing(null); setOpenId(id); onChanged(); }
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
    try { m = new maplibregl.Map({ container: box.current, style: STYLE, center: [80.24, 13.06], zoom: 10.5, attributionControl: { compact: true } }); }
    catch { setErr("This browser cannot show the map. The list still works."); return; }
    map.current = m;
    m.addControl(new maplibregl.NavigationControl({ showCompass: false }), "top-right");
    m.touchZoomRotate.disableRotation();
    m.on("load", () => {
      m.addSource("leads", { type: "geojson", data: { type: "FeatureCollection", features: [] }, cluster: true, clusterRadius: 34, clusterMaxZoom: 15 });
      m.addLayer({ id: "groups", type: "circle", source: "leads", filter: ["has", "point_count"],
        paint: { "circle-color": "#0f1b3d", "circle-stroke-color": "#fff", "circle-stroke-width": 2, "circle-radius": ["step", ["get", "point_count"], 16, 10, 21, 30, 27] } });
      m.addLayer({ id: "counts", type: "symbol", source: "leads", filter: ["has", "point_count"], paint: { "text-color": "#fff" },
        layout: { "text-field": ["get", "point_count_abbreviated"], "text-font": ["Noto Sans Bold"], "text-size": 14, "text-allow-overlap": true } });
      m.addLayer({ id: "dots", type: "circle", source: "leads", filter: ["!", ["has", "point_count"]],
        paint: { "circle-color": ["get", "colour"], "circle-radius": ["case", ["get", "open"], 13, 9], "circle-stroke-color": "#fff", "circle-stroke-width": ["case", ["get", "open"], 4, 2] } });
      m.addLayer({ id: "names", type: "symbol", source: "leads", minzoom: 14, filter: ["!", ["has", "point_count"]],
        paint: { "text-color": "#0f1b3d", "text-halo-color": "#fff", "text-halo-width": 2 },
        layout: { "text-field": ["get", "name"], "text-font": ["Noto Sans Bold"], "text-size": 12, "text-offset": [0, 1.1], "text-anchor": "top", "text-max-width": 9 } });
      m.on("click", (e) => {
        if (placingRef.current) { void saveRef.current(placingRef.current, e.lngLat); return; }
        const hit = m.queryRenderedFeatures([[e.point.x - 6, e.point.y - 6], [e.point.x + 6, e.point.y + 6]], { layers: ["dots", "groups"] })[0];
        if (!hit) return setOpenId(null);
        if (hit.layer.id === "dots") return setOpenId(String(hit.properties.id));
        const at = (hit.geometry as GeoJSON.Point).coordinates as [number, number];
        void (m.getSource("leads") as GeoJSONSource).getClusterExpansionZoom(Number(hit.properties.cluster_id)).then((zoom) => m.easeTo({ center: at, zoom: zoom + .3 }));
      });
      for (const id of ["dots", "groups"]) {
        m.on("mouseenter", id, () => { if (!placingRef.current) m.getCanvas().style.cursor = "pointer"; });
        m.on("mouseleave", id, () => { if (!placingRef.current) m.getCanvas().style.cursor = ""; });
      }
      setReady(true);
    });
    return () => { m.remove(); map.current = null; };
  }, []);

  useEffect(() => {
    if (!ready || !map.current) return;
    (map.current.getSource("leads") as GeoJSONSource).setData({ type: "FeatureCollection", features: placed.map((l) => ({
      type: "Feature", geometry: { type: "Point", coordinates: [l.geo!.lng, l.geo!.lat] },
      properties: { id: l.id, name: l.company, colour: COLOUR[GROUP[l.stage]], open: l.id === openId } })) });
  }, [ready, placed, openId]);

  // Fit only when the set of leads changes (a filter), not when a pin moves or "Near me" sorts the list.
  const setKey = useMemo(() => placed.map((l) => l.id).sort().join(), [placed]);
  useEffect(() => {
    const m = map.current;
    if (!ready || !m || !placed.length || openId) return;
    // the city with the most leads; a far-off branch must not shrink it to a dot
    const near = placed.filter((l) => km(l.geo!, mid(placed)) < 60);
    const b = new maplibregl.LngLatBounds();
    (near.length ? near : placed).forEach((l) => b.extend([l.geo!.lng, l.geo!.lat]));
    m.fitBounds(b, { padding: 50, maxZoom: 14, duration: 0 });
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

  const toMap = () => { if (window.innerWidth < 1024) box.current?.scrollIntoView({ block: "center" }); };      // the list is under the map there
  const show = (l: S.Lead) => { setOpenId(l.id); toMap(); map.current?.easeTo({ center: [l.geo!.lng, l.geo!.lat], zoom: Math.max(map.current.getZoom(), 16.2),
    offset: window.innerWidth < 640 ? [0, -120] : [110, -60] }); };      // clear of the card
  const place = (id: string) => { setOpenId(null); setErr(null); setPlacing(id); toMap(); };
  const wa = lead ? waOf(lead.phone) : "";

  return (
    <div className="space-y-3">
      <ErrorText msg={err} />
      <Card className="overflow-hidden lg:grid lg:h-[calc(100vh-21.5rem)] lg:min-h-[28rem] lg:grid-cols-[21rem_minmax(0,1fr)]">
        <div className="relative h-[60vh] lg:order-2 lg:h-auto">
          <div ref={box} className="h-full w-full" role="application" aria-label="Map of leads" />
          <div className="absolute left-3 top-3 flex max-w-[75%] flex-wrap gap-x-3 gap-y-1 rounded-lg bg-white/95 px-3 py-2 text-xs font-medium text-ink shadow">
            {LEGEND.map(([g, label]) => <span key={g} className="inline-flex items-center gap-1.5"><span className="h-2.5 w-2.5 rounded-full" style={{ background: COLOUR[g] }} />{label}</span>)}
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
                <Link to={`/sales/lead/${lead.id}`} className="mr-auto font-semibold text-ink hover:text-brand-700 hover:underline">{lead.company}</Link>
                <button type="button" aria-label="Close" className="rounded-lg p-1 text-slate-500 hover:bg-slate-100" onClick={() => setOpenId(null)}><X className="h-4 w-4" /></button>
              </div>
              <p className="mt-0.5 text-sm text-slate-600">{lead.address || [lead.area, lead.city].filter(Boolean).join(", ")}</p>
              <div className="mt-2 flex flex-wrap items-center gap-2"><StagePill stage={lead.stage} />{lead.erp && <ErpPill erp={lead.erp} fit={lead.erp_fit} />}</div>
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
        </div>
        <div className="flex min-h-0 flex-col border-slate-100 lg:order-1 lg:border-r">
          <div className="flex items-center gap-2 border-b border-slate-100 px-4 py-3 text-sm text-slate-600">
            <span className="mr-auto"><b className="text-ink">{placed.length}</b> on the map</span>
            <Button size="sm" variant="secondary" isLoading={busy && !target} onClick={() => void locate((s) => { setOpenId(null); setMe(s); })}><Crosshair className="h-4 w-4" />Near me</Button>
          </div>
          <div className="max-h-[60vh] min-h-0 flex-1 overflow-y-auto lg:max-h-none">
            {placed.map((l) => (
              <button key={l.id} type="button" onClick={() => show(l)} className={`flex w-full items-start gap-3 px-4 py-2.5 text-left hover:bg-slate-50 ${l.id === openId ? "bg-brand-50" : ""}`}>
                <span className="mt-1.5 h-2.5 w-2.5 shrink-0 rounded-full" style={{ background: COLOUR[GROUP[l.stage]] }} />
                <span className="min-w-0 flex-1"><span className="block text-sm font-semibold text-ink">{l.company}</span>
                  <span className="block text-xs text-slate-500">{[l.area || l.city, l.erp].filter(Boolean).join(" · ")}</span></span>
                {me && <span className="shrink-0 text-xs font-medium text-slate-600">{l.geo!.how === "pin" || l.geo!.how === "plus_code" ? "" : "~"}{far(km(me, l.geo!))}</span>}
              </button>))}
            {missing.length > 0 && (
              <>
                <p className="border-t border-slate-100 bg-slate-50 px-4 py-2 text-sm font-semibold text-ink">{missing.length} without a place</p>
                {missing.map((l) => (
                  <div key={l.id} className="flex items-center gap-2 px-4 py-2">
                    <span className="min-w-0 flex-1"><Link to={`/sales/lead/${l.id}`} className="block text-sm font-medium text-ink hover:underline">{l.company}</Link>
                      <span className="block text-xs text-slate-500">{l.city || "No city"}, no address yet</span></span>
                    <Button size="sm" variant="ghost" onClick={() => place(l.id)}>Set place</Button>
                  </div>))}
              </>)}
            {!leads.length && <p className="px-4 py-6 text-sm text-slate-500">No leads match these filters.</p>}
          </div>
        </div>
      </Card>
    </div>
  );
}

/** The middle lead (by latitude and longitude), so one lead in another city does not pull it away. */
function mid(rows: S.Lead[]): Spot {
  const of = (k: "lat" | "lng") => rows.map((l) => l.geo![k]).sort((a, b) => a - b)[Math.floor(rows.length / 2)];
  return { lat: of("lat"), lng: of("lng") };
}
