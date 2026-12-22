// Sales > Follow up (2026-12-23, "Final Menu & Goals" 3 - menu named "Follow up", was Discussion): follow up for
// demos and purchase decisions. Two lists, chosen at the top:
// - Decision: Decision Pending leads (after a demo), stuck ones first - Call, Log, "Agreed - hand over" to Support.
// - Book a demo: Discussion leads - Stuck (7+ days, no demo booked, red), Due today, Later - Book demo, Call, Log.
// On Hold is folded under Book a demo. GET /sales/pipeline.
import { useState } from "react";
import { Pressable, RefreshControl, ScrollView, Text, View } from "react-native";

import type { PipeLead, Pipeline } from "../../lib/sales";
import { StageCard, Tile, dueToday, endOfToday } from "../../lib/salesCards";
import { DemoFeedbackSheet, HandoverSheet, Segments } from "../../lib/salesUi";
import { Empty, ErrorLine, Icon, Section, T, s, useColors } from "../../lib/ui";
import { useLoad } from "../../lib/useLoad";

type Part = "decision" | "demo";

export default function FollowUpTab() {
  const c = useColors();
  const { data, error, refreshing, reload } = useLoad<Pipeline>("/sales/pipeline");
  const [part, setPart] = useState<Part>("decision");
  const [holdOpen, setHoldOpen] = useState(false);
  const [asking, setAsking] = useState<{ demo: { id: string; at: string; demo_type: string }; company: string } | null>(null);
  const [handing, setHanding] = useState<string | null>(null);
  const stage = (k: string) => data?.stages.find((x) => x.stage === k);
  const end = endOfToday();

  const deciding: PipeLead[] = stage("decision_pending")?.leads ?? [];
  const decidingCount = stage("decision_pending")?.count ?? 0;
  const talking: PipeLead[] = stage("discussion")?.leads ?? [];
  const talkingCount = stage("discussion")?.count ?? 0;
  const hold: PipeLead[] = stage("on_hold")?.leads ?? [];
  const stuck = talking.filter((l) => l.stuck);
  const due = talking.filter((l) => !l.stuck && dueToday(l, end));
  const later = talking.filter((l) => !l.stuck && !dueToday(l, end));
  const dueAll = [...deciding, ...talking].filter((l) => dueToday(l, end)).length;
  const more = (shown: number, total: number) => (total > shown ? (
    <Text style={{ color: c.sub, fontSize: T.caption }}>Best {shown} of {total} shown - search to find the rest.</Text>
  ) : null);

  return (
    <View style={{ flex: 1, backgroundColor: c.bg }}>
      <ScrollView contentContainerStyle={{ padding: 16, paddingBottom: 32 }}
        refreshControl={<RefreshControl refreshing={refreshing} onRefresh={reload} tintColor={c.brand} />}>
        <View style={[s.row, { gap: 8, alignItems: "stretch" }]}>
          <Tile value={data ? decidingCount : undefined} label="To decide" icon="hourglass-outline" tone="amber"
            onPress={() => setPart("decision")} />
          <Tile value={data ? talkingCount : undefined} label="To book a demo" icon="desktop-outline" tone="blue"
            onPress={() => setPart("demo")} />
          <Tile value={data ? dueAll : undefined} label="Due today" icon="alarm-outline" tone="red" />
        </View>
        <View>
          <Segments<Part> value={part} onChange={setPart} items={[
            { key: "decision", label: `Decision${data ? ` · ${decidingCount}` : ""}` },
            { key: "demo", label: `Book a demo${data ? ` · ${talkingCount}` : ""}` },
          ]} />
        </View>
        <ErrorLine text={error} />

        {part === "decision" ? (
          <>
            <Text style={{ color: c.sub, fontSize: T.caption, marginTop: 8 }}>
              They have seen the demo. Follow up until they decide - when they agree, hand over to Support.
            </Text>
            {deciding.map((l) => (
              <StageCard key={l.id} l={l} slowDays onHandover={() => setHanding(l.id)}
                onAsk={l.stuck?.demo ? () => setAsking({ demo: l.stuck!.demo!, company: l.company }) : undefined} />
            ))}
            {data && !deciding.length ? (
              <Empty icon="hourglass-outline" text="No lead waiting for a decision" hint="After a demo, its result moves the lead here." />
            ) : null}
            {more(deciding.length, decidingCount)}
          </>
        ) : (
          <>
            <Text style={{ color: c.sub, fontSize: T.caption, marginTop: 8 }}>
              They are talking to us. Follow up until a demo is booked - it then shows on the Demo tab.
            </Text>
            {stuck.length ? <Section title={`Stuck - book a demo · ${stuck.length}`} /> : null}
            {stuck.map((l) => <StageCard key={l.id} l={l} book />)}
            {due.length ? <Section title={`Due today · ${due.length}`} /> : null}
            {due.map((l) => <StageCard key={l.id} l={l} book />)}
            {later.length ? <Section title={`Later · ${later.length}`} /> : null}
            {later.map((l) => <StageCard key={l.id} l={l} book />)}
            {data && !talking.length ? (
              <Empty icon="chatbubbles-outline" text="No lead in Discussion" hint="A call that connects with a New lead brings it here (Outreach)." />
            ) : null}
            {more(talking.length, talkingCount)}
            {hold.length ? (
              <>
                <Pressable onPress={() => setHoldOpen(!holdOpen)} accessibilityRole="button" style={[s.row, { paddingVertical: 16 }]}>
                  <Icon name={holdOpen ? "chevron-down" : "chevron-forward"} size={16} />
                  <Text style={{ color: c.text, fontSize: T.title, fontWeight: "700" }}>On Hold · {stage("on_hold")?.count}</Text>
                </Pressable>
                {holdOpen ? hold.map((l) => <StageCard key={l.id} l={l} book slowDays />) : null}
              </>
            ) : null}
          </>
        )}
      </ScrollView>

      {asking ? (
        <DemoFeedbackSheet demo={asking.demo} company={asking.company}
          onClose={() => setAsking(null)} onDone={() => { setAsking(null); reload(); }} />
      ) : null}
      {handing ? <HandoverSheet leadId={handing} onClose={() => setHanding(null)} onDone={() => { setHanding(null); reload(); }} /> : null}
    </View>
  );
}
