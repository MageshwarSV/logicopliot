// Tickets (requirements + defects) - same list as the website's Production Support > Tickets.
// Opens on My tickets (assigned to me or raised by me); All tickets next to it; then the status.
// Archived = Fixed tickets that were archived, or fixed more than 7 days ago (left out of the rest).
import { router } from "expo-router";
import { useState } from "react";
import { FlatList, Pressable, RefreshControl, Text, View } from "react-native";

import { PRIORITY_LABEL, PRIORITY_TONE, STATUS_LABEL, STATUS_TONE, type TicketList, type TicketStatus } from "../../lib/types";
import { AgeChip, Card, Chip, Empty, ErrorLine, Fab, T, s, useColors, when } from "../../lib/ui";
import { useLoad } from "../../lib/useLoad";

type Scope = "mine" | "all";
type Tab = TicketStatus | "all" | "archived";

export default function Tickets() {
  const c = useColors();
  const [scope, setScope] = useState<Scope>("mine");
  const [tab, setTab] = useState<Tab>("open");
  const qs = [scope === "mine" && "assigned=mine", tab === "archived" ? "archived=true" : tab !== "all" && `status=${tab}`].filter(Boolean).join("&");
  const { data, error, refreshing, reload } = useLoad<TicketList>(`/support/items${qs ? `?${qs}` : ""}`);
  const items = data?.items ?? [];
  const counts = data?.counts;
  const count = (t: Tab) => (!counts ? undefined : t === "archived" ? (tab === "archived" ? items.length : data?.archived_count)
    : tab === "archived" ? undefined : t === "all" ? counts.open + counts.in_progress + counts.fixed : counts[t]);

  return (
    <View style={{ flex: 1 }}>
      <FlatList
        data={items}
        keyExtractor={(i) => i.id}
        contentContainerStyle={{ padding: 16, paddingBottom: 104 }}
        refreshControl={<RefreshControl refreshing={refreshing} onRefresh={reload} tintColor={c.brand} />}
        ListHeaderComponent={
          <View>
            <View style={{ flexDirection: "row", backgroundColor: c.line, borderRadius: 12, padding: 4, marginBottom: 12 }}>
              {(["mine", "all"] as Scope[]).map((sc) => (
                <Pressable key={sc} onPress={() => setScope(sc)}
                  style={{ flex: 1, minHeight: 40, borderRadius: 8, alignItems: "center", justifyContent: "center",
                    backgroundColor: scope === sc ? c.card : "transparent" }}>
                  <Text style={{ color: scope === sc ? c.text : c.sub, fontSize: T.body, fontWeight: "700" }}>
                    {sc === "mine" ? `My tickets${scope === "mine" && data ? ` · ${data.mine_open} open` : ""}` : "All tickets"}
                  </Text>
                </Pressable>
              ))}
            </View>
            <View style={[s.row, { flexWrap: "wrap", marginBottom: 16 }]}>
              {(["open", "in_progress", "fixed", "all", "archived"] as Tab[]).map((t) => {
                const n = count(t);
                const label = t === "all" ? "All" : t === "archived" ? "Archived" : STATUS_LABEL[t];
                return (
                  <Chip key={t} tone="brand" active={tab === t} onPress={() => setTab(t)}
                    label={n != null ? `${label} · ${n}` : label} />
                );
              })}
            </View>
            <ErrorLine text={error} />
          </View>
        }
        ListEmptyComponent={data ? (
          <Empty icon="ticket-outline" text={tab === "archived" ? "No archived tickets" : scope === "mine" ? "Nothing of yours here" : "No tickets here"}
            hint="Tap New ticket and say what is wrong or what you need - in English or Tamil." />
        ) : null}
        renderItem={({ item: i, index }) => (
          <Card tone={i.status === "fixed" ? undefined : i.priority === "blocker" || i.priority === "critical" ? "red" : undefined}
            onPress={() => router.push(`/ticket/${i.id}`)}>
            <View style={[s.row, { justifyContent: "space-between", marginBottom: 4 }]}>
              <Text style={{ color: c.sub, fontSize: T.caption, fontWeight: "700" }}>
                {index + 1}. {i.key} · {i.kind === "defect" ? "Defect" : "Requirement"}
              </Text>
              <Text style={{ color: c.sub, fontSize: T.caption }}>{when(i.created_at)}</Text>
            </View>
            <Text style={{ color: c.text, fontSize: T.title, fontWeight: "700" }} numberOfLines={2}>{i.title}</Text>
            <View style={[s.row, { flexWrap: "wrap", marginTop: 12 }]}>
              <AgeChip item={i} />
              <Chip label={STATUS_LABEL[i.status]} tone={STATUS_TONE[i.status]} />
              <Chip label={PRIORITY_LABEL[i.priority]} tone={PRIORITY_TONE[i.priority]} />
              <Chip icon="person" label={i.assigned_to || "Not assigned"} />
            </View>
            <Text style={{ color: c.sub, fontSize: T.caption, marginTop: 8 }}>
              {[i.customer, i.job_ref, `Raised by ${i.raised_by}`, i.source === "whatsapp" && "WhatsApp", i.fixed_at && `Fixed ${when(i.fixed_at)}`].filter(Boolean).join(" · ")}
            </Text>
          </Card>
        )}
      />
      <Fab label="New ticket" onPress={() => router.push("/ticket/new")} />
    </View>
  );
}
