// Find a lead (was the Leads tab; 2026-12-23 it opens from the search button on every tab, or with ?stage=new
// from Outreach's "All New leads"). Sales > Leads (2026-12-22, redesign spec section 3): search, saved views (one tap), a scrollable row of
// filter chips - ERP fit (Ready by default), Stage, Interest, Area, Last contact, Source - and the sort
// (Best to call, Recently added, A-Z). Each chip opens a sheet with the choices and counts. Swipe a lead
// right to call it, left to log. A manager / admin sees every lead, as on the website.
import * as SecureStore from "expo-secure-store";
import { useLocalSearchParams } from "expo-router";
import { useEffect, useState } from "react";
import { Alert, FlatList, Pressable, RefreshControl, ScrollView, Text, View } from "react-native";

import { FIT_LABEL, INTEREST_LABEL, SOURCE_LABEL, STAGE_LABEL, type ErpFit, type LeadList, type Stage } from "../../lib/sales";
import { Field, LeadCard, SearchBox, Sheet, openLead } from "../../lib/salesUi";
import { Button, Chip, Empty, ErrorLine, Icon, T, s, useColors } from "../../lib/ui";
import { useLoad } from "../../lib/useLoad";

type Filters = { fit: ErpFit | ""; stage: string; interest: string; area: string; contact: string; source: string; sort: string };
type SavedView = { name: string; f: Filters; mine?: boolean };
type Pick = keyof Filters;

const DEFAULT: Filters = { fit: "ready", stage: "open", interest: "", area: "", contact: "", source: "", sort: "best" };
const BUILT_IN: SavedView[] = [
  { name: "Ready + Hot", f: { ...DEFAULT, interest: "hot" } },
  { name: "Never called", f: { ...DEFAULT, fit: "", contact: "never" } },
  { name: "Not spoken 30+ days", f: { ...DEFAULT, fit: "", contact: "30" } },
];
const K_VIEWS = "sales_views_v1";
const STAGE_PICK: { key: string; label: string }[] = [
  { key: "open", label: "Open" }, { key: "active", label: "Active opportunities" },
  ...(["new", "trying", "discussion", "demo_scheduled", "decision_pending", "on_hold", "implementation_pending", "won", "lost"] as Stage[])
    .map((k) => ({ key: k, label: STAGE_LABEL[k] })),
];
const CONTACT_PICK = [{ key: "never", label: "Never" }, { key: "7", label: "7+ days" }, { key: "30", label: "30+ days" }];
const SORT_PICK = [{ key: "best", label: "Best to call" }, { key: "recent", label: "Recently added" }, { key: "az", label: "A-Z" }];
const PICKS: Pick[] = ["fit", "stage", "interest", "area", "contact", "source", "sort"];
const TITLE: Record<Pick, string> = {
  fit: "ERP fit", stage: "Stage", interest: "Interest", area: "Area", contact: "Last contact", source: "Source", sort: "Sort",
};

function query(f: Filters, q: string): string {
  const p = new URLSearchParams();
  PICKS.forEach((k) => { if (f[k]) p.set(k, f[k]); });
  if (q) p.set("q", q);
  return `/sales/leads?${p.toString()}`;
}

function label(f: Filters, k: Pick): string {
  const v = f[k];
  if (k === "fit") return v ? `ERP ${FIT_LABEL[v as ErpFit]}` : "ERP: all";
  if (k === "stage") return STAGE_PICK.find((x) => x.key === v)?.label ?? "Stage";
  if (k === "interest") return v ? INTEREST_LABEL[v as "hot"] : "Interest";
  if (k === "area") return v || "Area";
  if (k === "contact") return v ? `Last contact: ${CONTACT_PICK.find((x) => x.key === v)?.label}` : "Last contact";
  if (k === "source") return v ? SOURCE_LABEL[v] ?? v : "Source";
  return SORT_PICK.find((x) => x.key === v)?.label ?? "Sort";
}

function choices(k: Pick, data: LeadList | null): { key: string; label: string }[] {
  if (k === "fit") {
    const total = data ? data.fits.ready + data.fits.coming + data.fits.other + data.fits.unknown : undefined;
    return [...(["ready", "coming", "other", "unknown"] as ErpFit[]).map((x) => ({ key: x, label: `${FIT_LABEL[x]}${data ? ` · ${data.fits[x]}` : ""}` })),
      { key: "", label: `All${total != null ? ` · ${total}` : ""}` }];
  }
  if (k === "stage") return STAGE_PICK;
  if (k === "interest") return [{ key: "hot", label: "Hot" }, { key: "warm", label: "Warm" }, { key: "cold", label: "Cold" }, { key: "", label: "Any" }];
  if (k === "area") return [...(data?.areas ?? []).map((a) => ({ key: a.name, label: `${a.name} · ${a.count}` })), { key: "", label: "Any area" }];
  if (k === "contact") return [...CONTACT_PICK, { key: "", label: "Any" }];
  if (k === "source") return [...(data?.sources ?? []).map((x) => ({ key: x.key, label: `${SOURCE_LABEL[x.key] ?? x.key} · ${x.count}` })), { key: "", label: "Any" }];
  return SORT_PICK;
}

export default function Leads() {
  const c = useColors();
  const { stage } = useLocalSearchParams<{ stage?: string }>();
  // from Outreach: every New lead (all ERPs); from the search button: the usual view
  const [f, setF] = useState<Filters>(stage ? { ...DEFAULT, fit: "", stage } : DEFAULT);
  const [text, setText] = useState("");
  const [q, setQ] = useState("");
  const [pick, setPick] = useState<Pick | null>(null);
  const [mine, setMine] = useState<SavedView[]>([]);
  const [saving, setSaving] = useState(false);
  const [viewName, setViewName] = useState("");
  useEffect(() => { const t = setTimeout(() => setQ(text.trim()), 300); return () => clearTimeout(t); }, [text]);
  useEffect(() => {
    SecureStore.getItemAsync(K_VIEWS).then((v) => { if (v) setMine(JSON.parse(v) as SavedView[]); }).catch(() => undefined);
  }, []);
  const { data, error, refreshing, reload } = useLoad<LeadList>(query(f, q));

  const keep = (views: SavedView[]) => { setMine(views); SecureStore.setItemAsync(K_VIEWS, JSON.stringify(views)).catch(() => undefined); };
  const saveView = () => {
    if (!viewName.trim()) return;
    keep([...mine.filter((v) => v.name !== viewName.trim()), { name: viewName.trim(), f, mine: true }]);
    setSaving(false); setViewName("");
  };
  const dropView = (v: SavedView) => Alert.alert("Remove this view?", v.name, [
    { text: "Cancel", style: "cancel" },
    { text: "Remove", style: "destructive", onPress: () => keep(mine.filter((x) => x.name !== v.name)) },
  ]);
  const same = (a: Filters) => PICKS.every((k) => a[k] === f[k]);
  const changed = (k: Pick) => f[k] !== DEFAULT[k] || (k === "fit" && !!f.fit);

  return (
    <View style={{ flex: 1, backgroundColor: c.bg }}>
      <FlatList
        data={(data?.leads ?? []).slice(0, 200)}
        keyExtractor={(l) => l.id}
        keyboardShouldPersistTaps="handled"
        contentContainerStyle={{ padding: 16, paddingBottom: 32 }}
        refreshControl={<RefreshControl refreshing={refreshing} onRefresh={reload} tintColor={c.brand} />}
        ListHeaderComponent={
          <View>
            <SearchBox value={text} onChange={setText} placeholder="Company, mobile, person, city, ERP" />
            <ScrollView horizontal showsHorizontalScrollIndicator={false} style={{ marginBottom: 8 }} contentContainerStyle={{ gap: 8 }}>
              {[...BUILT_IN, ...mine].map((v) => (
                <Pressable key={v.name} onPress={() => setF(v.f)} onLongPress={v.mine ? () => dropView(v) : undefined}
                  style={{ borderRadius: 999, paddingHorizontal: 12, paddingVertical: 8, borderWidth: 1,
                    borderColor: same(v.f) ? c.brand : c.line, backgroundColor: same(v.f) ? c.brandSoft : c.card }}>
                  <Text style={{ color: same(v.f) ? c.brand : c.text, fontSize: T.caption, fontWeight: "700" }}>{v.name}</Text>
                </Pressable>
              ))}
              <Pressable onPress={() => setSaving(true)} style={[s.row, { borderRadius: 999, paddingHorizontal: 12, paddingVertical: 8 }]}>
                <Icon name="bookmark-outline" size={14} color={c.brand} />
                <Text style={{ color: c.brand, fontSize: T.caption, fontWeight: "700" }}>Save view</Text>
              </Pressable>
            </ScrollView>
            <ScrollView horizontal showsHorizontalScrollIndicator={false} style={{ marginBottom: 12 }} contentContainerStyle={{ gap: 8 }}>
              {PICKS.map((k) => (
                <Chip key={k} tone="brand" active={changed(k)} label={`${label(f, k)} ▾`}
                  icon={k === "sort" ? "swap-vertical" : k === "fit" && f.fit === "ready" ? "checkmark-circle" : undefined}
                  onPress={() => setPick(k)} />
              ))}
            </ScrollView>
            <View style={[s.row, { justifyContent: "space-between", marginBottom: 8 }]}>
              <Text style={{ color: c.sub, fontSize: T.caption }}>{data ? `${data.total} lead${data.total === 1 ? "" : "s"}` : ""}</Text>
              <Text style={{ color: c.sub, fontSize: T.caption }}>Swipe → call · ← log</Text>
            </View>
            <ErrorLine text={error} />
          </View>
        }
        ListEmptyComponent={data ? <Empty icon="briefcase-outline" text={q ? "No lead found" : "No leads here"}
          hint={f.fit ? `This list shows ERP ${FIT_LABEL[f.fit]} only - try ERP: all.` : "Add one with Add New Lead on Outreach."} /> : null}
        renderItem={({ item }) => <LeadCard lead={item} onPress={() => openLead(item.id)} />}
      />

      {pick ? (
        <Sheet open title={TITLE[pick]} onClose={() => setPick(null)}>
          {choices(pick, data).map((o) => (
            <Pressable key={o.key || "any"} onPress={() => { setF((x) => ({ ...x, [pick]: o.key })); setPick(null); }}
              style={({ pressed }) => [s.row, { justifyContent: "space-between", paddingVertical: 16, borderBottomWidth: 1,
                borderColor: c.line, opacity: pressed ? 0.7 : 1 }]}>
              <Text style={{ color: c.text, fontSize: T.title }}>{o.label}</Text>
              {f[pick] === o.key ? <Icon name="checkmark" size={20} color={c.brand} /> : null}
            </Pressable>
          ))}
          {pick === "area" && !data?.areas.length ? <Text style={{ color: c.sub, fontSize: T.body, paddingVertical: 16 }}>No areas on the leads yet.</Text> : null}
        </Sheet>
      ) : null}

      {saving ? (
        <Sheet open title="Save this view" onClose={() => setSaving(false)}>
          <Text style={{ color: c.sub, fontSize: T.body, marginBottom: 12 }}>{PICKS.map((k) => label(f, k)).join(" · ")}</Text>
          <Field label="Name" value={viewName} onChangeText={setViewName} placeholder="e.g. Parrys visit list" autoFocus />
          <Text style={{ color: c.sub, fontSize: T.caption, marginBottom: 12 }}>Kept on this phone. Hold a saved view to remove it.</Text>
          <View style={s.row}><Button icon="bookmark" label="Save" onPress={saveView} disabled={!viewName.trim()} /></View>
        </Sheet>
      ) : null}
    </View>
  );
}
