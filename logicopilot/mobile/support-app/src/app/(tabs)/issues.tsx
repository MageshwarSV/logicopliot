import { router } from "expo-router";
import { useMemo, useState } from "react";
import { FlatList, RefreshControl, Text, View } from "react-native";

import type { Issue } from "../../lib/types";
import { Card, Chip, Empty, ErrorLine, Icon, type IconName, KIND_LABEL, T, ago, s, useColors } from "../../lib/ui";
import { useLoad } from "../../lib/useLoad";

type Filter = "open" | "erp" | "ai" | "handled";

function status(i: Issue): { label: string; tone: "red" | "amber" | "green" | "blue"; icon: IconName } {
  if (i.handled) return { label: "Handled", tone: "green", icon: "checkmark-circle" };
  if (i.last_note) return { label: `${i.last_note.outcome_label ?? "Note"} · ${i.last_note.by ?? ""}`.replace(/ · $/, ""), tone: "blue", icon: "eye" };
  return { label: "New", tone: "red", icon: "flag-outline" };
}

export default function Issues() {
  const c = useColors();
  const { data, error, refreshing, reload } = useLoad<{ open: number; items: Issue[] }>("/support/app/issues");
  const [filter, setFilter] = useState<Filter>("open");

  const items = useMemo(() => (data?.items ?? []).filter((i) =>
    filter === "handled" ? i.handled
      : i.handled ? false
      : filter === "erp" ? i.kind.startsWith("erp")
      : filter === "ai" ? i.kind.startsWith("extraction")
      : true), [data, filter]);

  return (
    <FlatList
      data={items}
      keyExtractor={(i) => i.job_id}
      contentContainerStyle={{ padding: 16 }}
      refreshControl={<RefreshControl refreshing={refreshing} onRefresh={reload} tintColor={c.brand} />}
      ListHeaderComponent={
        <>
          <ErrorLine text={error} />
          <View style={[s.row, { flexWrap: "wrap", marginBottom: 12 }]}>
            {([["open", `Open ${data?.open ?? ""}`], ["erp", "ERP"], ["ai", "AI"], ["handled", "Handled"]] as const).map(([k, l]) => (
              <Chip key={k} label={l} tone="brand" active={filter === k} onPress={() => setFilter(k)} />
            ))}
          </View>
        </>
      }
      ListEmptyComponent={data ? (filter === "handled"
        ? <Empty icon="time" text="Nothing handled yet" hint="Jobs you mark handled show here." />
        : <Empty text="Nothing needs action" hint="Every job is moving. Pull down to check again." />) : null}
      renderItem={({ item: i, index }) => {
        const st = status(i);
        return (
          <Card tone={i.handled ? "green" : i.kind === "erp_failed" ? "red" : "amber"} onPress={() => router.push(`/job/${i.job_id}`)}>
              <View style={[s.row, { justifyContent: "space-between" }]}>
                <Text style={{ color: c.text, fontWeight: "700", fontSize: T.title }}>{index + 1}. {i.reference}</Text>
                <Text style={{ color: c.sub, fontSize: T.caption }}>{ago(i.age_minutes)}</Text>
              </View>
              <Text style={{ color: c.sub, fontSize: T.caption, marginTop: 4 }}>{i.client}{i.type ? ` · ${i.type}` : ""}</Text>
              <Text style={{ color: c.text, marginTop: 8, fontSize: T.body }}>{i.reason}</Text>
              {i.known_fix && (
                <View style={[s.row, { alignItems: "flex-start", marginTop: 8, backgroundColor: c.greenSoft, borderRadius: 8, padding: 8 }]}>
                  <Icon name="bulb" size={16} color={c.green} />
                  <Text style={{ color: c.green, fontSize: T.caption, flex: 1 }} numberOfLines={2}>{i.known_fix}</Text>
                </View>
              )}
              <View style={[s.row, { flexWrap: "wrap", marginTop: 12 }]}>
                <Chip label={KIND_LABEL[i.kind] ?? i.kind} tone={i.kind === "erp_failed" ? "red" : "amber"} />
                <Chip label={st.label} tone={st.tone} icon={st.icon} />
              </View>
          </Card>
        );
      }}
    />
  );
}
