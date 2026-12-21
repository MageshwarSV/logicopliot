// Sales > Leads: search my leads (a manager / admin sees every lead, as on the website), by stage.
import { useEffect, useState } from "react";
import { FlatList, RefreshControl, View } from "react-native";

import { STAGE_LABEL, type LeadList, type Stage } from "../../lib/sales";
import { LeadCard, SearchBox, openLead } from "../../lib/salesUi";
import { Chip, Empty, ErrorLine, s, useColors } from "../../lib/ui";
import { useLoad } from "../../lib/useLoad";

type Filter = "open" | "active" | "won" | "lost";
const FILTERS: { key: Filter; label: string }[] = [
  { key: "open", label: "Open" }, { key: "active", label: "Active opportunities" },
  { key: "won", label: STAGE_LABEL.won }, { key: "lost", label: STAGE_LABEL.lost },
];

export default function Leads() {
  const c = useColors();
  const [filter, setFilter] = useState<Filter>("open");
  const [text, setText] = useState("");
  const [q, setQ] = useState("");
  useEffect(() => { const t = setTimeout(() => setQ(text.trim()), 300); return () => clearTimeout(t); }, [text]);
  const { data, error, refreshing, reload } = useLoad<LeadList>(`/sales/leads?stage=${filter}${q ? `&q=${encodeURIComponent(q)}` : ""}`);
  const n = (k: Filter) => {
    const st = data?.stages;
    if (!st) return undefined;
    const open: Stage[] = ["new", "discussion", "demo_scheduled", "decision_pending", "on_hold", "implementation_pending"];
    const active: Stage[] = ["demo_scheduled", "decision_pending", "implementation_pending"];
    const sum = (xs: Stage[]) => xs.reduce((a, x) => a + (st[x] ?? 0), 0);
    return k === "open" ? sum(open) : k === "active" ? sum(active) : st[k];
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
          <View style={[s.row, { flexWrap: "wrap", marginBottom: 16 }]}>
            {FILTERS.map((f) => (
              <Chip key={f.key} tone="brand" active={filter === f.key} onPress={() => setFilter(f.key)}
                label={n(f.key) != null ? `${f.label} · ${n(f.key)}` : f.label} />
            ))}
          </View>
          <ErrorLine text={error} />
        </View>
      }
      ListEmptyComponent={data ? <Empty icon="briefcase-outline" text={q ? "No lead found" : "No leads here"}
        hint={q ? "Try part of the name or the mobile number." : "Tap Add lead to scan a visiting card."} /> : null}
      renderItem={({ item }) => <LeadCard lead={item} onPress={() => openLead(item.id)} />}
    />
  );
}
