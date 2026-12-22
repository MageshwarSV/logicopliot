// Sales > Discussion (2026-12-23, "Final Menu & Goals" 3): follow up to book a demo. The leads in Discussion,
// in three groups: Stuck (7+ days with no demo booked - red), Due today (next step today or late), Later; and On
// Hold, folded. Each card: Book demo (moves it to the Demo tab), Call, Log. GET /sales/pipeline.
import { useState } from "react";
import { Pressable, RefreshControl, ScrollView, Text, View } from "react-native";

import type { PipeLead, Pipeline } from "../../lib/sales";
import { StageCard, Tile, dueToday, endOfToday } from "../../lib/salesCards";
import { Empty, ErrorLine, Icon, Section, T, s, useColors } from "../../lib/ui";
import { useLoad } from "../../lib/useLoad";

export default function DiscussionTab() {
  const c = useColors();
  const { data, error, refreshing, reload } = useLoad<Pipeline>("/sales/pipeline");
  const [holdOpen, setHoldOpen] = useState(false);
  const stage = (k: string) => data?.stages.find((x) => x.stage === k);
  const talking: PipeLead[] = stage("discussion")?.leads ?? [];
  const total = stage("discussion")?.count ?? 0;
  const hold: PipeLead[] = stage("on_hold")?.leads ?? [];
  const end = endOfToday();
  const stuck = talking.filter((l) => l.stuck);
  const due = talking.filter((l) => !l.stuck && dueToday(l, end));
  const later = talking.filter((l) => !l.stuck && !dueToday(l, end));

  return (
    <ScrollView style={{ backgroundColor: c.bg }} contentContainerStyle={{ padding: 16, paddingBottom: 32 }}
      refreshControl={<RefreshControl refreshing={refreshing} onRefresh={reload} tintColor={c.brand} />}>
      <View style={[s.row, { gap: 8, alignItems: "stretch" }]}>
        <Tile value={data ? total : undefined} label="In Discussion" icon="chatbubbles" />
        <Tile value={data ? due.length : undefined} label="Due today" icon="alarm-outline" tone="amber" />
        <Tile value={data ? stuck.length : undefined} label="Stuck" icon="hourglass-outline" tone="red" />
      </View>
      <ErrorLine text={error} />

      {stuck.length ? <Section title={`Stuck - book a demo · ${stuck.length}`} /> : null}
      {stuck.map((l) => <StageCard key={l.id} l={l} book />)}

      {due.length ? <Section title={`Due today · ${due.length}`} /> : null}
      {due.map((l) => <StageCard key={l.id} l={l} book />)}

      {later.length ? <Section title={`Later · ${later.length}`} /> : null}
      {later.map((l) => <StageCard key={l.id} l={l} book />)}

      {data && !talking.length ? (
        <Empty icon="chatbubbles-outline" text="No lead in Discussion" hint="A call that connects with a New lead brings it here (Outreach)." />
      ) : null}
      {total > talking.length ? (
        <Text style={{ color: c.sub, fontSize: T.caption }}>Best {talking.length} of {total} shown - search to find the rest.</Text>
      ) : null}

      {hold.length ? (
        <>
          <Pressable onPress={() => setHoldOpen(!holdOpen)} accessibilityRole="button" style={[s.row, { paddingVertical: 16 }]}>
            <Icon name={holdOpen ? "chevron-down" : "chevron-forward"} size={16} />
            <Text style={{ color: c.text, fontSize: T.title, fontWeight: "700" }}>On Hold · {stage("on_hold")?.count}</Text>
          </Pressable>
          {holdOpen ? hold.map((l) => <StageCard key={l.id} l={l} book slowDays />) : null}
        </>
      ) : null}
    </ScrollView>
  );
}
