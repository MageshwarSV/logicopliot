// Sales > Leads: ERP fit first (Ready by default - the customs brokers on an ERP we already file into, the
// quickest to go live), then the stage, and search. A manager / admin sees every lead, as on the website.
import { useEffect, useState } from "react";
import { FlatList, RefreshControl, ScrollView, View } from "react-native";

import { FIT_LABEL, STAGE_LABEL, type ErpFit, type LeadList, type Stage } from "../../lib/sales";
import { LeadCard, SearchBox, openLead } from "../../lib/salesUi";
import { Chip, Empty, ErrorLine, Label, s, useColors } from "../../lib/ui";
import { useLoad } from "../../lib/useLoad";

type Filter = "open" | "active" | "won" | "lost";
const FILTERS: { key: Filter; label: string }[] = [
  { key: "open", label: "Open" }, { key: "active", label: "Active opportunities" },
  { key: "won", label: STAGE_LABEL.won }, { key: "lost", label: STAGE_LABEL.lost },
];
const FITS: (ErpFit | "")[] = ["ready", "coming", "other", "unknown", ""];

export default function Leads() {
  const c = useColors();
  const [fit, setFit] = useState<ErpFit | "">("ready");
  const [filter, setFilter] = useState<Filter>("open");
  const [text, setText] = useState("");
  const [q, setQ] = useState("");
  useEffect(() => { const t = setTimeout(() => setQ(text.trim()), 300); return () => clearTimeout(t); }, [text]);
  const { data, error, refreshing, reload } = useLoad<LeadList>(
    `/sales/leads?stage=${filter}${fit ? `&fit=${fit}` : ""}${q ? `&q=${encodeURIComponent(q)}` : ""}`);
  const n = (k: Filter) => {
    const st = data?.stages;
    if (!st) return undefined;
    const open: Stage[] = ["new", "discussion", "demo_scheduled", "decision_pending", "on_hold", "implementation_pending"];
    const active: Stage[] = ["demo_scheduled", "decision_pending", "implementation_pending"];
    const sum = (xs: Stage[]) => xs.reduce((a, x) => a + (st[x] ?? 0), 0);
    return k === "open" ? sum(open) : k === "active" ? sum(active) : st[k];
  };
  const fitN = (k: ErpFit | "") => {
    const f = data?.fits;
    if (!f) return undefined;
    return k ? f[k] : f.ready + f.coming + f.other + f.unknown;
  };
  return (
    <FlatList
      style={{ backgroundColor: c.bg }}
      data={(data?.leads ?? []).slice(0, 200)}
      keyExtractor={(l) => l.id}
      keyboardShouldPersistTaps="handled"
      contentContainerStyle={{ padding: 16, paddingBottom: 32 }}
      refreshControl={<RefreshControl refreshing={refreshing} onRefresh={reload} tintColor={c.brand} />}
      ListHeaderComponent={
        <View>
          <SearchBox value={text} onChange={setText} placeholder="Company, mobile, person, city, ERP" />
          <Label text="ERP fit" />
          <ScrollView horizontal showsHorizontalScrollIndicator={false} style={{ marginBottom: 12 }} contentContainerStyle={s.row}>
            {FITS.map((k) => {
              const label = k ? FIT_LABEL[k] : "All";
              const count = fitN(k);
              return <Chip key={k || "all"} tone="brand" active={fit === k} onPress={() => setFit(k)}
                icon={k === "ready" ? "checkmark-circle" : undefined} label={count != null ? `${label} · ${count}` : label} />;
            })}
          </ScrollView>
          <ScrollView horizontal showsHorizontalScrollIndicator={false} style={{ marginBottom: 16 }} contentContainerStyle={s.row}>
            {FILTERS.map((f) => (
              <Chip key={f.key} tone="brand" active={filter === f.key} onPress={() => setFilter(f.key)}
                label={n(f.key) != null ? `${f.label} · ${n(f.key)}` : f.label} />
            ))}
          </ScrollView>
          <ErrorLine text={error} />
        </View>
      }
      ListEmptyComponent={data ? <Empty icon="briefcase-outline" text={q ? "No lead found" : "No leads here"}
        hint={fit ? `Try another ERP fit - this list shows ${FIT_LABEL[fit as ErpFit]} only.` : "Tap Add lead to scan a visiting card."} /> : null}
      renderItem={({ item }) => <LeadCard lead={item} onPress={() => openLead(item.id)} />}
    />
  );
}
