// Tickets (requirements + defects) - same list as the website's Production Support > Tickets.
// Opens on My tickets (assigned to me or raised by me); All tickets next to it; then the status.
import { router } from "expo-router";
import { useState } from "react";
import { FlatList, Pressable, RefreshControl, Text, View } from "react-native";

import { PRIORITY_LABEL, PRIORITY_TONE, STATUS_LABEL, STATUS_TONE, type TicketList, type TicketStatus } from "../../lib/types";
import { Button, Card, Chip, Empty, ErrorLine, agoIso, s, useColors } from "../../lib/ui";
import { useLoad } from "../../lib/useLoad";

type Scope = "mine" | "all";
type Tab = TicketStatus | "all";

export default function Tickets() {
  const c = useColors();
  const [scope, setScope] = useState<Scope>("mine");
  const [tab, setTab] = useState<Tab>("open");
  const qs = [scope === "mine" && "assigned=mine", tab !== "all" && `status=${tab}`].filter(Boolean).join("&");
  const { data, error, refreshing, reload } = useLoad<TicketList>(`/support/items${qs ? `?${qs}` : ""}`);
  const items = data?.items ?? [];
  const counts = data?.counts;
  const count = (t: Tab) => (!counts ? undefined : t === "all" ? counts.open + counts.in_progress + counts.fixed : counts[t]);

  return (
    <FlatList
      data={items}
      keyExtractor={(i) => i.id}
      contentContainerStyle={{ padding: 16, paddingBottom: 40 }}
      refreshControl={<RefreshControl refreshing={refreshing} onRefresh={reload} tintColor={c.brand} />}
      ListHeaderComponent={
        <View>
          <View style={[s.row, { marginBottom: 12 }]}>
            <Button label="＋ New ticket" onPress={() => router.push("/ticket/new")} />
          </View>
          <View style={{ flexDirection: "row", borderWidth: 1, borderColor: c.line, borderRadius: 12, overflow: "hidden", marginBottom: 10 }}>
            {(["mine", "all"] as Scope[]).map((sc) => (
              <Pressable key={sc} onPress={() => setScope(sc)}
                style={{ flex: 1, paddingVertical: 10, alignItems: "center", backgroundColor: scope === sc ? c.brand : c.card }}>
                <Text style={{ color: scope === sc ? "#FFFFFF" : c.text, fontWeight: "700" }}>
                  {sc === "mine" ? `My tickets${scope === "mine" && data ? ` · ${data.mine_open} open` : ""}` : "All tickets"}
                </Text>
              </Pressable>
            ))}
          </View>
          <View style={[s.row, { flexWrap: "wrap", marginBottom: 12 }]}>
            {(["open", "in_progress", "fixed", "all"] as Tab[]).map((t) => {
              const n = count(t);
              const label = t === "all" ? "All" : STATUS_LABEL[t];
              return (
                <Chip key={t} tone="brand" active={tab === t} onPress={() => setTab(t)}
                  label={n != null ? `${label} · ${n}` : label} />
              );
            })}
          </View>
          <ErrorLine text={error} />
        </View>
      }
      ListEmptyComponent={data ? <Empty text={scope === "mine" ? "None of your tickets here." : "No tickets here."} /> : null}
      renderItem={({ item: i }) => (
        <Pressable onPress={() => router.push(`/ticket/${i.id}`)}>
          <Card>
            <View style={[s.row, { flexWrap: "wrap", marginBottom: 6 }]}>
              <Text style={{ color: c.sub, fontWeight: "700" }}>{i.key}</Text>
              <Chip label={i.kind === "defect" ? "Defect" : "Requirement"} tone={i.kind === "defect" ? "red" : "blue"} />
              <Chip label={PRIORITY_LABEL[i.priority]} tone={PRIORITY_TONE[i.priority]} />
              <Chip label={STATUS_LABEL[i.status]} tone={STATUS_TONE[i.status]} />
            </View>
            <Text style={{ color: c.text, fontSize: 16, fontWeight: "600" }}>{i.title}</Text>
            <Text style={{ color: c.sub, fontSize: 12, marginTop: 6 }}>
              {[i.customer, i.job_ref, i.assigned_to ? `→ ${i.assigned_to}` : "Not assigned", agoIso(i.updated_at)]
                .filter(Boolean).join(" · ")}
            </Text>
          </Card>
        </Pressable>
      )}
    />
  );
}
