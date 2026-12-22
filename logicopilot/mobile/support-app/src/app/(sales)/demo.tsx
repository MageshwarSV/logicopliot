// Sales > Demo (2026-12-23, "Final Menu & Goals" 2): complete demos and push to a decision.
// Demo done? - booked demos whose time has passed with no result: "How did it go?" (the result, what they need
// to decide, who decides; saving moves the lead to Decision Pending). Upcoming demos - when, online (Join) or at
// their office (Map), Call / WhatsApp. Waiting for decision - Decision Pending leads, stuck ones first: Call, Log,
// and "Agreed - hand over" to Support. GET /sales/demos?view=upcoming + GET /sales/pipeline.
import { useState } from "react";
import { RefreshControl, ScrollView, Text, View } from "react-native";

import { isPast, type DemoList, type DemoRow, type PipeLead, type Pipeline } from "../../lib/sales";
import { DemoCard, StageCard, Tile } from "../../lib/salesCards";
import { DemoFeedbackSheet, HandoverSheet } from "../../lib/salesUi";
import { Empty, ErrorLine, Section, T, s, useColors } from "../../lib/ui";
import { useLoad } from "../../lib/useLoad";

export default function DemoTab() {
  const c = useColors();
  const demos = useLoad<DemoList>("/sales/demos?view=upcoming");
  const pipe = useLoad<Pipeline>("/sales/pipeline");
  const [asking, setAsking] = useState<{ demo: { id: string; at: string; demo_type: string }; company: string } | null>(null);
  const [handing, setHanding] = useState<string | null>(null);
  const reload = () => { demos.reload(); pipe.reload(); };

  const all = demos.data?.demos ?? [];
  const noResult = all.filter((d) => isPast(d.at)).sort((a, b) => a.at.localeCompare(b.at));
  const coming = all.filter((d) => !isPast(d.at));
  const deciding: PipeLead[] = pipe.data?.stages.find((x) => x.stage === "decision_pending")?.leads ?? [];
  const decidingCount = pipe.data?.stages.find((x) => x.stage === "decision_pending")?.count ?? 0;
  const ask = (d: DemoRow) => setAsking({ demo: d, company: d.company });

  return (
    <View style={{ flex: 1, backgroundColor: c.bg }}>
      <ScrollView contentContainerStyle={{ padding: 16, paddingBottom: 32 }}
        refreshControl={<RefreshControl refreshing={demos.refreshing || pipe.refreshing} onRefresh={reload} tintColor={c.brand} />}>
        <View style={[s.row, { gap: 8, alignItems: "stretch" }]}>
          <Tile value={demos.data ? noResult.length : undefined} label="Need a result" icon="chatbox-ellipses" tone="red" />
          <Tile value={demos.data ? coming.length : undefined} label="Upcoming" icon="desktop-outline" tone="blue" />
          <Tile value={pipe.data ? decidingCount : undefined} label="Deciding" icon="hourglass-outline" tone="amber" />
        </View>
        <ErrorLine text={demos.error || pipe.error} />

        {noResult.length ? <Section title={`Demo done? · No result yet · ${noResult.length}`} /> : null}
        {noResult.map((d) => <DemoCard key={d.id} d={d} past onAsk={() => ask(d)} />)}

        <Section title={`Upcoming demos${coming.length ? ` · ${coming.length}` : ""}`} />
        {coming.map((d) => <DemoCard key={d.id} d={d} past={false} onAsk={() => ask(d)} />)}
        {demos.data && !coming.length ? (
          <Empty icon="desktop-outline" text="No demo booked" hint="Book one from a lead in Discussion - each demo is a step to a decision." />
        ) : null}

        <Section title={`Waiting for decision${decidingCount ? ` · ${decidingCount}` : ""}`} />
        {deciding.map((l) => (
          <StageCard key={l.id} l={l} slowDays onHandover={() => setHanding(l.id)}
            onAsk={l.stuck?.demo ? () => setAsking({ demo: l.stuck!.demo!, company: l.company }) : undefined} />
        ))}
        {pipe.data && !deciding.length ? (
          <Empty icon="hourglass-outline" text="No lead deciding" hint="After a demo, the result moves the lead here." />
        ) : null}
        {decidingCount > deciding.length ? (
          <Text style={{ color: c.sub, fontSize: T.caption }}>Best {deciding.length} of {decidingCount} shown - search to find the rest.</Text>
        ) : null}
      </ScrollView>

      {asking ? (
        <DemoFeedbackSheet demo={asking.demo} company={asking.company}
          onClose={() => setAsking(null)} onDone={() => { setAsking(null); reload(); }} />
      ) : null}
      {handing ? <HandoverSheet leadId={handing} onClose={() => setHanding(null)} onDone={() => { setHanding(null); reload(); }} /> : null}
    </View>
  );
}
