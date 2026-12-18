// Tickets (requirements + defects) - same list as the website's Production Support > Tickets.
import { router } from "expo-router";
import { useState } from "react";
import { FlatList, Pressable, RefreshControl, Text, View } from "react-native";

import { PRIORITY_LABEL, PRIORITY_TONE, STATUS_LABEL, STATUS_TONE, type TicketList, type TicketStatus } from "../../lib/types";
import { Button, Card, Chip, Empty, ErrorLine, agoIso, s, useColors } from "../../lib/ui";
import { useLoad } from "../../lib/useLoad";

type Tab = TicketStatus | "mine";

export default function Tickets() {
  const c = useColors();
  const [tab, setTab] = useState<Tab>("open");
  const path = tab === "mine" ? "/support/items?assigned=me" : `/support/items?status=${tab}`;
  const { data, error, refreshing, reload } = useLoad<TicketList>(path);
  const items = tab === "mine" ? (data?.items ?? []).filter((i) => i.status !== "fixed") : data?.items ?? [];
  const count = (t: Tab) => (t === "mine" ? data?.mine_open : data?.counts?.[t]);
  // The "mine" call is filtered to me, so its status counts are mine only - hide them there.
  const showCount = (t: Tab) => (tab === "mine" ? t === "mine" : true);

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
          <View style={[s.row, { flexWrap: "wrap", marginBottom: 12 }]}>
            {(["open", "in_progress", "fixed", "mine"] as Tab[]).map((t) => {
              const n = count(t);
              const label = t === "mine" ? "Mine" : STATUS_LABEL[t];
              return (
                <Chip key={t} tone="brand" active={tab === t} onPress={() => setTab(t)}
                  label={n != null && showCount(t) ? `${label} · ${n}` : label} />
              );
            })}
          </View>
          <ErrorLine text={error} />
        </View>
      }
      ListEmptyComponent={data ? <Empty text={tab === "mine" ? "Nothing open on you." : "No tickets here."} /> : null}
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
