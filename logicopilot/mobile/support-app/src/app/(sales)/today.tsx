// Sales > Dashboard (2026-12-23, "Final Menu & Goals" 1 - was Today): how my day is going and what to do now.
// My day (calls made, follow-ups due, demos booked, won / handed over), this week's targets (tap: Me), the
// pipeline as one strip (tap a stage: its tab; Board: the full board), nudges for the other tabs (demos with no
// result, stuck in Discussion, new leads still to call), then Do now: the lead to call first and the rest due
// today, and today's meetings. Kept at the "today" route: notifications and the home screen open it.
// GET /sales/today + GET /sales/pipeline (counts only).
import { type Href, router } from "expo-router";
import { useState } from "react";
import { Linking, Pressable, RefreshControl, ScrollView, Text, View } from "react-native";

import { useAuth } from "../../lib/auth";
import { usePortalColour } from "../../lib/portalColour";
import { STAGE_LABEL, callLead, isPast, openMap, whatsapp, type DueLead, type Meeting, type Morning, type Pipeline, type Stage, type TodayData } from "../../lib/sales";
import { LeadRow, Tile, doneFor } from "../../lib/salesCards";
import { Band, DemoFeedbackSheet, ErpBadge, WhyTags, nextLine, openLead } from "../../lib/salesUi";
import { Button, Card, Empty, ErrorLine, Icon, type IconName, Section, T, s, useColors, when } from "../../lib/ui";
import { useLoad } from "../../lib/useLoad";

const DUE_SHOWN = 5;

function greeting(): string {
  const h = Number(new Date().toLocaleString("en-IN", { timeZone: "Asia/Kolkata", hour: "numeric", hour12: false }));
  return h < 12 ? "Good morning" : h < 17 ? "Good afternoon" : "Good evening";
}
function firstName(email: string): string {
  const n = (email.split("@")[0] || "").split(/[.+_-]/)[0];
  return n ? n[0].toUpperCase() + n.slice(1) : "";
}
const timeOf = (iso: string) =>
  new Date(iso).toLocaleTimeString("en-IN", { timeZone: "Asia/Kolkata", hour: "numeric", minute: "2-digit" });

/** Which tab works a stage. */
const STAGE_TAB: Partial<Record<Stage, Href>> = {
  new: "/(sales)/outreach", trying: "/(sales)/outreach", discussion: "/(sales)/followup", demo_scheduled: "/(sales)/demo",
  decision_pending: "/(sales)/followup", implementation_pending: "/(sales)/success", won: "/(sales)/success",
};
const STRIP: Stage[] = ["new", "trying", "discussion", "demo_scheduled", "decision_pending", "implementation_pending"];
const SHORT: Partial<Record<Stage, string>> = { demo_scheduled: "Demo", decision_pending: "Decision", implementation_pending: "Handed over" };

/** The single most important lead now: big, with the reason it is first. */
function CallFirst({ l }: { l: DueLead }) {
  const c = useColors();
  const portal = usePortalColour();
  return (
    <Pressable onPress={() => openLead(l.id)} style={({ pressed }) => ({ opacity: pressed ? 0.9 : 1 })}>
      <View style={{ backgroundColor: c.card, borderRadius: 24, padding: 24, marginTop: 8, borderWidth: 2, borderColor: portal,
        shadowColor: c.shadow, shadowOpacity: 0.12, shadowRadius: 16, shadowOffset: { width: 0, height: 8 }, elevation: 4 }}>
        <View style={[s.row, { justifyContent: "space-between" }]}>
          <View style={s.row}>
            <Icon name="flash" size={16} color={c.brand} />
            <Text style={{ color: c.brand, fontSize: T.caption, fontWeight: "700" }}>CALL FIRST</Text>
          </View>
          <ErpBadge erp={l.erp} fit={l.erp_fit} />
        </View>
        <Text style={{ color: c.text, fontSize: T.display, fontWeight: "700", marginTop: 12 }} numberOfLines={2}>{l.company}</Text>
        {l.contact_name ? <Text style={{ color: c.sub, fontSize: T.body, marginTop: 4 }}>{[l.contact_name, l.contact_role].filter(Boolean).join(", ")}</Text> : null}
        <Text style={{ color: c.text, fontSize: T.body, fontWeight: "700", marginTop: 12 }}>{nextLine(l.next_step_type, l.next_step_at)}</Text>
        {l.last_note ? <Text style={{ color: c.sub, fontSize: T.body, marginTop: 4 }} numberOfLines={3}>“{l.last_note}”</Text> : null}
        <WhyTags why={l.why} />
        <View style={[s.row, { marginTop: 16 }]}>
          <Button icon="call" label="Call" onPress={() => callLead(l.id, l.phone, l.next_followup?.id)} disabled={!l.phone} />
          <Button kind="secondary" icon="logo-whatsapp" label="WhatsApp" onPress={() => whatsapp(l.phone)} disabled={!l.phone} />
          <Button kind="secondary" icon="checkmark" label="Done" onPress={() => doneFor(l)} />
        </View>
      </View>
    </Pressable>
  );
}

function MeetingRow({ m }: { m: Meeting }) {
  const c = useColors();
  return (
    <Card onPress={() => openLead(m.lead_id)}>
      <View style={[s.row, { justifyContent: "space-between" }]}>
        <Text style={{ color: c.brand, fontSize: T.title, fontWeight: "700" }}>{timeOf(m.at)} · {m.what}</Text>
        <ErpBadge erp={m.erp} fit={m.erp_fit} />
      </View>
      <Text style={{ color: c.text, fontSize: T.title, fontWeight: "700", marginTop: 8 }} numberOfLines={2}>{m.company}</Text>
      <Text style={{ color: c.sub, fontSize: T.body, marginTop: 4 }} numberOfLines={2}>
        {[m.contact_name, m.place].filter(Boolean).join(" · ") || "No place given"}
      </Text>
      <View style={[s.row, { marginTop: 12 }]}>
        <Button kind="secondary" icon="map" label="Map" onPress={() => openMap(m.place || m.company)} />
        <Button kind="secondary" icon="call" label="Call" onPress={() => callLead(m.lead_id, m.phone, m.followup_id ?? undefined)} disabled={!m.phone} />
      </View>
    </Card>
  );
}

/** Small target strip: Discussions / Demos / Decisions this week (tap: Me). */
function WeekStrip({ week }: { week: TodayData["week"] }) {
  const c = useColors();
  const items: [keyof TodayData["week"], string][] = [["discussions", "Discussions"], ["demos", "Demos"], ["decisions", "Decisions"]];
  return (
    <Pressable onPress={() => router.push("/sales/me")} accessibilityRole="button" accessibilityLabel="My targets this week"
      style={[s.row, { gap: 8, marginTop: 8 }]}>
      {items.map(([k, label]) => {
        const p = week[k];
        const hit = p.target > 0 && p.done >= p.target;
        return (
          <View key={k} style={{ flex: 1, backgroundColor: c.card, borderRadius: 12, paddingVertical: 8, paddingHorizontal: 12,
            borderWidth: 1, borderColor: hit ? c.green : c.line }}>
            <Text style={{ color: hit ? c.green : c.text, fontSize: T.title, fontWeight: "700", fontVariant: ["tabular-nums"] }}>{p.done}/{p.target}</Text>
            <Text style={{ color: c.sub, fontSize: T.caption }}>{label} this week</Text>
          </View>
        );
      })}
    </Pressable>
  );
}

/** The pipeline in one line: a number per stage, tap to open the tab that works it. */
function PipeStrip({ p }: { p: Pipeline }) {
  const c = useColors();
  const count = (st: Stage) => p.stages.find((x) => x.stage === st)?.count ?? 0;
  return (
    <Card>
      <View style={[s.row, { justifyContent: "space-between", marginBottom: 8 }]}>
        <Text style={{ color: c.text, fontSize: T.body, fontWeight: "700" }}>Pipeline</Text>
        <Pressable onPress={() => router.push("/sales/board")} hitSlop={8} accessibilityRole="button">
          <Text style={{ color: c.brand, fontSize: T.caption, fontWeight: "700" }}>Board ›</Text>
        </Pressable>
      </View>
      <View style={[s.row, { gap: 4, alignItems: "stretch" }]}>
        {STRIP.map((st) => (
          <Pressable key={st} onPress={() => { const to = STAGE_TAB[st]; if (to) router.navigate(to); }} accessibilityRole="button"
            style={({ pressed }) => ({ flex: 1, alignItems: "center", paddingVertical: 8, borderRadius: 12,
              backgroundColor: c.brandSoft, opacity: pressed ? 0.8 : 1 })}>
            <Text style={{ color: c.text, fontSize: T.title, fontWeight: "700", fontVariant: ["tabular-nums"] }}>{count(st)}</Text>
            <Text style={{ color: c.sub, fontSize: 11, textAlign: "center" }} numberOfLines={2}>{SHORT[st] ?? STAGE_LABEL[st]}</Text>
          </Pressable>
        ))}
      </View>
    </Card>
  );
}

/** What each morning starts with: who we are talking to (late first), and the demos to get a result from. */
function MorningLists({ m, onResult }: { m: Morning; onResult: (d: Morning["demo_pending"]["demos"][number]) => void }) {
  const c = useColors();
  const line = (key: string, id: string, company: string, sub: string, red: boolean, button?: React.ReactNode) => (
    <Card key={key} onPress={() => openLead(id)}>
      <View style={[s.row, { justifyContent: "space-between" }]}>
        <View style={{ flex: 1 }}>
          <Text style={{ color: c.text, fontSize: T.body, fontWeight: "700" }} numberOfLines={1}>{company}</Text>
          <Text style={{ color: red ? c.red : c.sub, fontSize: T.caption, marginTop: 4 }} numberOfLines={1}>{sub}</Text>
        </View>
        {button}
      </View>
    </Card>
  );
  const talk = m.discussion_pending;
  const demo = m.demo_pending;
  return (
    <>
      <Section title={`Discussion pending · ${talk.count}`} />
      {talk.leads.map((l) => line(l.id, l.id, l.company, nextLine(l.next_step_type, l.next_step_at), !l.next_step_at || isPast(l.next_step_at)))}
      {!talk.count ? <Text style={{ color: c.sub, fontSize: T.body }}>No lead in Discussion.</Text> : null}
      <Section title={`Demo pending · ${demo.count}`} />
      {demo.demos.map((d) => line(d.id || d.lead_id, d.lead_id, d.company, d.at ? when(d.at) : "No demo date", d.over || !d.at,
        d.over ? <Button kind="secondary" label="Did it happen?" onPress={() => onResult(d)} /> : undefined))}
      {!demo.count ? <Text style={{ color: c.sub, fontSize: T.body }}>No demo booked.</Text> : null}
    </>
  );
}

/** A nudge to another tab: "2 demos need a result" → Demo. */
function Nudge({ icon, text, to, tone }: { icon: IconName; text: string; to: Href; tone: "red" | "amber" | "green" }) {
  const c = useColors();
  return (
    <Card tone={tone} onPress={() => router.navigate(to)}>
      <View style={[s.row, { justifyContent: "space-between" }]}>
        <View style={[s.row, { flex: 1 }]}>
          <Icon name={icon} size={20} color={c[tone]} />
          <Text style={{ color: c.text, fontSize: T.body, fontWeight: "700", flex: 1 }}>{text}</Text>
        </View>
        <Icon name="chevron-forward" size={16} />
      </View>
    </Card>
  );
}

export default function Dashboard() {
  const c = useColors();
  const { email, pushProblem, pushDenied, retryPush } = useAuth();
  const { data, error, refreshing, reload } = useLoad<TodayData>("/sales/today");
  const { data: pipe } = useLoad<Pipeline>("/sales/pipeline");
  const { data: morning, reload: reloadMorning } = useLoad<Morning>("/sales/home");
  const [asking, setAsking] = useState<{ demo: { id: string; at: string; demo_type: string }; company: string } | null>(null);
  const [allDue, setAllDue] = useState(false);
  const n = data?.counts;
  const d = data?.done_today;
  const rest = (data?.due ?? []).slice(1);
  const shown = allDue ? rest : rest.slice(0, DUE_SHOWN);
  const plural = (k: number, one: string, many: string) => `${k} ${k === 1 ? one : many}`;

  return (
    <View style={{ flex: 1, backgroundColor: c.bg }}>
    <ScrollView contentContainerStyle={{ paddingBottom: 32 }}
      refreshControl={<RefreshControl refreshing={refreshing} onRefresh={() => { reload(); reloadMorning(); }} tintColor="#FFFFFF" />}>
      <Band hello={`${greeting()}${firstName(email) ? `, ${firstName(email)}` : ""}`} title="Dashboard" />
      <View style={{ paddingHorizontal: 16, marginTop: -32 }}>
        <View style={[s.row, { gap: 8, alignItems: "stretch" }]}>
          <Tile value={d?.calls} label={d ? `Calls, ${d.connected} spoke` : "Calls"} icon="call" />
          <Tile value={n?.due} label="Follow-ups due" icon="alarm-outline" tone="amber" />
          <Tile value={d?.demos} label="Demos booked" icon="desktop-outline" tone="blue" />
          <Tile value={d?.conversions} label="Won / handed over" icon="trophy-outline" tone="green" />
        </View>
        <Text style={{ color: c.sub, fontSize: T.caption, marginTop: 4, textAlign: "right" }}>Today, by you</Text>
        {data?.week ? <WeekStrip week={data.week} /> : null}
        <ErrorLine text={error} />
        {pushProblem ? (
          <Card tone="amber">
            <Text style={{ color: c.text, fontSize: T.body }}>{pushProblem}</Text>
            <View style={[s.row, { marginTop: 12 }]}>
              {pushDenied
                ? <Button icon="notifications" label="Turn on reminders" onPress={() => Linking.openSettings().catch(() => undefined)} />
                : <Button kind="secondary" icon="refresh" label="Try again" onPress={retryPush} />}
            </View>
          </Card>
        ) : null}

        {pipe ? <PipeStrip p={pipe} /> : null}

        {n?.demo_results ? <Nudge tone="red" icon="chatbox-ellipses" to="/(sales)/demo"
          text={`${plural(n.demo_results, "demo needs", "demos need")} a result`} /> : null}
        {n?.stuck ? <Nudge tone="red" icon="hourglass-outline" to="/(sales)/followup"
          text={`${plural(n.stuck, "lead", "leads")} stuck in Discussion - book a demo`} /> : null}
        {data && data.new_batch.done < data.new_batch.target && n?.new ? <Nudge tone="green" icon="sparkles" to="/(sales)/outreach"
          text={`${data.new_batch.done} of ${data.new_batch.target} new leads called today`} /> : null}

        {morning ? <MorningLists m={morning} onResult={(d) => setAsking({ company: d.company, demo: { id: d.id, at: d.at ?? "", demo_type: d.demo_type ?? "online" } })} /> : null}

        <Section title="Do now" />
        {data?.call_first ? <CallFirst l={data.call_first} /> : null}
        {shown.map((l) => <LeadRow key={l.id} l={l} line={nextLine(l.next_step_type, l.next_step_at)} late={isPast(l.next_step_at)} />)}
        {rest.length > shown.length ? (
          <View style={[s.row, { justifyContent: "center", marginTop: 4 }]}>
            <Button kind="secondary" icon="chevron-down" label={`${rest.length - shown.length} more due`} onPress={() => setAllDue(true)} />
          </View>
        ) : null}
        {data && !data.due.length && (
          <Empty text="Nothing due now" hint="Each lead's next step shows here on its day." />
        )}

        <Section title="Meetings today" />
        {data?.meetings.map((m) => <MeetingRow key={`${m.lead_id}-${m.at}`} m={m} />)}
        {data && !data.meetings.length && <Empty icon="calendar-outline" text="No meetings today" />}
      </View>
    </ScrollView>
    {asking ? (
      <DemoFeedbackSheet demo={asking.demo} company={asking.company}
        onClose={() => setAsking(null)} onDone={() => { setAsking(null); reload(); reloadMorning(); }} />
    ) : null}
    </View>
  );
}
