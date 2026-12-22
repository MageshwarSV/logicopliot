// Sales > Demo (2026-12-23, "Final Menu & Goals" 2): complete demos and push to a decision - demos only.
// Counts: booked (to come), need a result, completed this month. Lists: demos whose time has passed with no
// result ("How did it go?" - the result, what they need, who decides; saving moves the lead to Decision Pending),
// upcoming demos (Join / Map / Call / WhatsApp), and demos completed lately with their result and where the lead
// is now (Call / Log to push it to a decision - the Decision list is on Follow up).
// GET /sales/demos?view=upcoming and ?view=completed.
import { router } from "expo-router";
import { useState } from "react";
import { RefreshControl, ScrollView, Text, View } from "react-native";

import { DEMO_RESULTS, STAGE_LABEL, callLead, isPast, type DemoList, type DemoRow } from "../../lib/sales";
import { DemoCard, Tile, logFor } from "../../lib/salesCards";
import { DemoFeedbackSheet, openLead } from "../../lib/salesUi";
import { Button, Card, Empty, ErrorLine, Section, T, s, useColors, when } from "../../lib/ui";
import { useLoad } from "../../lib/useLoad";

const DONE_SHOWN = 10;
const resultLabel = (d: DemoRow) =>
  d.status === "no_show" ? "No show" : DEMO_RESULTS.find((r) => r.key === d.outcome)?.label ?? "Done";
/** Start of this month, India time. */
function monthStart(): number {
  const ist = new Date(Date.now() + 330 * 60000);
  return Date.UTC(ist.getUTCFullYear(), ist.getUTCMonth(), 1) - 330 * 60000;
}

/** A completed demo: result, where the lead is now, and the push to a decision. */
function DoneCard({ d }: { d: DemoRow }) {
  const c = useColors();
  const good = d.outcome === "very_interested" || d.outcome === "interested";
  return (
    <Card onPress={() => openLead(d.lead_id)} tone={good ? "green" : d.status === "no_show" ? "amber" : undefined}>
      <Text style={{ color: c.sub, fontSize: T.caption, fontWeight: "700" }}>{when(d.at)} · {resultLabel(d)}</Text>
      <Text style={{ color: c.text, fontSize: T.title, fontWeight: "700", marginTop: 4 }} numberOfLines={2}>{d.company}</Text>
      <Text style={{ color: c.sub, fontSize: T.caption, marginTop: 4 }} numberOfLines={2}>
        {[`Now: ${STAGE_LABEL[d.stage] ?? d.stage}`, d.outcome_note].filter(Boolean).join(" · ")}
      </Text>
      {d.stage === "decision_pending" || d.stage === "demo_scheduled" || d.stage === "discussion" ? (
        <View style={[s.row, { marginTop: 12 }]}>
          <Button kind="secondary" icon="call" label="Call" onPress={() => callLead(d.lead_id, d.phone)} disabled={!d.phone} />
          <Button kind="secondary" icon="create-outline" label="Log" onPress={() => logFor(d.lead_id)} />
        </View>
      ) : null}
    </Card>
  );
}

export default function DemoTab() {
  const c = useColors();
  const coming = useLoad<DemoList>("/sales/demos?view=upcoming");
  const done = useLoad<DemoList>("/sales/demos?view=completed");
  const [asking, setAsking] = useState<DemoRow | null>(null);
  const [allDone, setAllDone] = useState(false);
  const reload = () => { coming.reload(); done.reload(); };

  const planned = coming.data?.demos ?? [];
  const noResult = planned.filter((d) => isPast(d.at)).sort((a, b) => a.at.localeCompare(b.at));
  const upcoming = planned.filter((d) => !isPast(d.at));
  const completed = done.data?.demos ?? [];
  const from = monthStart();
  const thisMonth = completed.filter((d) => d.status === "done" && new Date(d.at).getTime() >= from).length;
  const shownDone = allDone ? completed : completed.slice(0, DONE_SHOWN);

  return (
    <View style={{ flex: 1, backgroundColor: c.bg }}>
      <ScrollView contentContainerStyle={{ padding: 16, paddingBottom: 32 }}
        refreshControl={<RefreshControl refreshing={coming.refreshing || done.refreshing} onRefresh={reload} tintColor={c.brand} />}>
        <View style={[s.row, { gap: 8, alignItems: "stretch" }]}>
          <Tile value={coming.data ? upcoming.length : undefined} label="Booked" icon="calendar-outline" tone="blue" />
          <Tile value={coming.data ? noResult.length : undefined} label="Need result" icon="chatbox-ellipses" tone="red" />
          <Tile value={done.data ? thisMonth : undefined} label="Done this month" icon="checkmark-done" tone="green" />
        </View>
        <ErrorLine text={coming.error || done.error} />

        {noResult.length ? <Section title={`Demo done? · No result yet · ${noResult.length}`} /> : null}
        {noResult.map((d) => <DemoCard key={d.id} d={d} past onAsk={() => setAsking(d)} />)}

        <Section title={`Upcoming demos${upcoming.length ? ` · ${upcoming.length}` : ""}`} />
        {upcoming.map((d) => <DemoCard key={d.id} d={d} past={false} onAsk={() => setAsking(d)} />)}
        {coming.data && !upcoming.length ? (
          <Empty icon="desktop-outline" text="No demo booked" hint="Book demos from Follow up - each demo is a step to a decision." />
        ) : null}
        {coming.data && !upcoming.length ? (
          <View style={[s.row, { justifyContent: "center" }]}>
            <Button kind="secondary" icon="chatbubbles" label="Open Follow up" onPress={() => router.navigate("/(sales)/followup")} />
          </View>
        ) : null}

        <Section title={`Completed${completed.length ? ` · ${done.data?.counts.completed ?? completed.length}` : ""}`} />
        {shownDone.map((d) => <DoneCard key={d.id} d={d} />)}
        {completed.length > shownDone.length ? (
          <View style={[s.row, { justifyContent: "center", marginTop: 4 }]}>
            <Button kind="secondary" icon="chevron-down" label={`${completed.length - shownDone.length} more`} onPress={() => setAllDone(true)} />
          </View>
        ) : null}
        {done.data && !completed.length ? <Empty icon="checkmark-done" text="No demo completed yet" /> : null}
      </ScrollView>

      {asking ? (
        <DemoFeedbackSheet demo={asking} company={asking.company}
          onClose={() => setAsking(null)} onDone={() => { setAsking(null); reload(); }} />
      ) : null}
    </View>
  );
}
