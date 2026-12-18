// Help: your company's tickets to Axiora's support team - Open / In Progress / Fixed - and
// "New ticket" (speak or type; photos). Everyone in the company sees the company's tickets.
import { router } from "expo-router";
import { useState } from "react";
import { Pressable, RefreshControl, ScrollView, Text, View } from "react-native";

import { TICKET_STATUS_LABEL, TICKET_STATUS_TONE, type HelpList, type TicketStatus } from "../../lib/types";
import { Button, Card, Chip, Empty, ErrorLine, IconBox, agoIso, s, useColors } from "../../lib/ui";
import { useLoad } from "../../lib/useLoad";

const TABS: TicketStatus[] = ["open", "in_progress", "fixed"];

export default function HelpScreen() {
  const c = useColors();
  const [tab, setTab] = useState<TicketStatus>("open");
  const [mine, setMine] = useState(false);
  const { data, error, refreshing, reload } = useLoad<HelpList>(`/customer/tickets?status=${tab}${mine ? "&mine=true" : ""}`);

  return (
    <View style={{ flex: 1 }}>
      <ScrollView contentContainerStyle={{ padding: 16, paddingBottom: 100 }}
        refreshControl={<RefreshControl refreshing={refreshing} onRefresh={reload} tintColor={c.brand} />}>
        <Text style={[s.h1, { color: c.text }]}>Help</Text>
        <Text style={{ color: c.sub, marginBottom: 12 }}>
          Something wrong or stuck? Tell the Cargora support team - speak or type. You see every reply here.
        </Text>

        <View style={[s.row, { flexWrap: "wrap", marginBottom: 8 }]}>
          {TABS.map((t) => (
            <Chip key={t} tone="brand" active={tab === t} onPress={() => setTab(t)}
              label={`${TICKET_STATUS_LABEL[t]}${data ? ` ${data.counts[t] ?? 0}` : ""}`} />
          ))}
        </View>
        <View style={[s.row, { marginBottom: 12 }]}>
          <Chip label="Company" active={!mine} onPress={() => setMine(false)} />
          <Chip label="Raised by me" active={mine} onPress={() => setMine(true)} />
        </View>

        <ErrorLine text={error} />
        {data && data.items.length === 0 && (
          <Empty text={tab === "fixed" ? "Nothing fixed yet." : "No tickets here. Press New ticket to tell us about a problem."} />
        )}
        {data?.items.map((t) => (
          <Pressable key={t.id} onPress={() => router.push(`/help/${t.id}`)}>
            <Card>
              <View style={[s.row, { alignItems: "flex-start" }]}>
                <IconBox glyph={t.kind === "defect" ? "!" : "+"} tone={t.kind === "defect" ? "red" : "blue"} size={38} />
                <View style={{ flex: 1 }}>
                  <Text style={{ color: c.text, fontWeight: "800", fontSize: 15 }}>{t.title}</Text>
                  <Text style={{ color: c.sub, fontSize: 12, marginTop: 4 }}>
                    {[t.key, t.job_ref, t.mine ? "you" : t.raised_by, agoIso(t.updated_at)].filter(Boolean).join(" · ")}
                  </Text>
                </View>
                <Chip label={TICKET_STATUS_LABEL[t.status]} tone={TICKET_STATUS_TONE[t.status]} />
              </View>
            </Card>
          </Pressable>
        ))}
      </ScrollView>
      <View style={{ position: "absolute", left: 16, right: 16, bottom: 16, flexDirection: "row" }}>
        <Button label="＋  New ticket" onPress={() => router.push("/help/new")} />
      </View>
    </View>
  );
}
