// Sales > Today (2026-12-22, redesign spec section 2): what to do now. Four counters (Due now / Meetings /
// New to call / Going cold - tap to jump), the one lead to call first and why, the rest due today best-to-call
// first, today's batch of never-called New leads (Call / WhatsApp / Skip - Ready ERP first, set per person by
// the Sales admin), hot / warm leads going cold, and today's meetings with a map. Demos whose time has passed
// with no result come first ("How did it go?" - saving moves the lead to Decision Pending). GET /sales/today.
import { router } from "expo-router";
import { useRef, useState } from "react";
import { Linking, Pressable, RefreshControl, ScrollView, Text, View } from "react-native";

import { api } from "../../lib/api";
import { useAuth } from "../../lib/auth";
import { usePortalColour } from "../../lib/portalColour";
import {
  callLead, isPast, openMap, whatsapp, type DemoNoResult, type DueLead, type Lead, type Meeting, type NewLead, type TodayData,
} from "../../lib/sales";
import { Band, DemoFeedbackSheet, ErpBadge, WhyTags, bookDemoFor, nextLine, openLead } from "../../lib/salesUi";
import { Button, Card, Empty, ErrorLine, Icon, type IconName, Section, T, s, useColors, when } from "../../lib/ui";
import { useLoad } from "../../lib/useLoad";

type Part = "due" | "meetings" | "cold" | "new";
const NEW_SHOWN = 5;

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
const doneFor = (l: Lead) => router.push(`/sales/log/${l.id}${l.next_followup ? `?fu=${l.next_followup.id}` : ""}`);

/** The single most important lead now: big, with the reason it is first. */
function CallFirst({ l }: { l: DueLead }) {
  const c = useColors();
  const portal = usePortalColour();
  return (
    <Pressable onPress={() => openLead(l.id)} style={({ pressed }) => ({ opacity: pressed ? 0.9 : 1 })}>
      <View style={{ backgroundColor: c.card, borderRadius: 24, padding: 24, marginTop: 16, borderWidth: 2, borderColor: portal,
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

/** One row of the due list / going cold: company, ERP, next step, why; Call, WhatsApp, Done. */
function LeadRow({ l, line, late }: { l: Lead; line: string; late?: boolean }) {
  const c = useColors();
  return (
    <Card onPress={() => openLead(l.id)} tone={late ? "amber" : undefined}>
      <View style={[s.row, { justifyContent: "space-between", alignItems: "flex-start" }]}>
        <Text style={{ color: c.text, fontSize: T.title, fontWeight: "700", flex: 1 }} numberOfLines={2}>{l.company}</Text>
        <ErpBadge erp={l.erp} fit={l.erp_fit} />
      </View>
      <Text style={{ color: late ? c.amber : c.sub, fontSize: T.caption, fontWeight: "700", marginTop: 4 }}>{line}</Text>
      <WhyTags why={l.why} />
      <View style={[s.row, { marginTop: 12 }]}>
        <Button kind="secondary" icon="call" label="Call" onPress={() => callLead(l.id, l.phone, l.next_followup?.id)} disabled={!l.phone} />
        <Button kind="secondary" icon="logo-whatsapp" label="WhatsApp" onPress={() => whatsapp(l.phone)} disabled={!l.phone} />
        <Button kind="secondary" icon="checkmark" label="Done" onPress={() => doneFor(l)} />
      </View>
    </Card>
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

/** A never-called New lead from today's batch: who, ERP, why it is here; Call, WhatsApp, Skip. */
function NewLeadCard({ l, onSkip, skipping }: { l: NewLead; onSkip: () => void; skipping: boolean }) {
  const c = useColors();
  const who = [l.contact_name, l.contact_role, l.area || l.city, l.jobs_month ? `${l.jobs_month} jobs/mo` : ""].filter(Boolean).join(" · ");
  return (
    <Card onPress={() => openLead(l.id)} tone="green">
      <View style={[s.row, { justifyContent: "space-between", alignItems: "flex-start" }]}>
        <Text style={{ color: c.text, fontSize: T.title, fontWeight: "700", flex: 1 }} numberOfLines={2}>{l.company}</Text>
        <ErpBadge erp={l.erp} fit={l.erp_fit} />
      </View>
      <Text style={{ color: c.sub, fontSize: T.caption, marginTop: 4 }} numberOfLines={1}>{who || l.phone || "—"}</Text>
      <WhyTags why={[...l.why, "Never called"]} />
      <View style={[s.row, { marginTop: 12 }]}>
        <Button icon="call" label="Call" onPress={() => callLead(l.id, l.phone)} disabled={!l.phone} />
        <Button kind="secondary" icon="logo-whatsapp" label="WhatsApp" onPress={() => whatsapp(l.phone)} disabled={!l.phone} />
        <Button kind="secondary" icon="play-skip-forward" label="Skip" onPress={onSkip} busy={skipping} />
      </View>
    </Card>
  );
}

/** A demo whose time has passed and nobody said how it went. */
function DemoNoResultCard({ d, onAsk }: { d: DemoNoResult; onAsk: () => void }) {
  const c = useColors();
  return (
    <Card onPress={() => openLead(d.lead_id)} tone="red">
      <View style={[s.row, { justifyContent: "space-between", alignItems: "flex-start" }]}>
        <Text style={{ color: c.text, fontSize: T.title, fontWeight: "700", flex: 1 }} numberOfLines={2}>{d.company}</Text>
        <ErpBadge erp={d.erp} fit={d.erp_fit} />
      </View>
      <Text style={{ color: c.red, fontSize: T.caption, fontWeight: "700", marginTop: 4 }}>
        Demo was {when(d.at)} · {d.demo_type === "online" ? "online" : "in person"} - no result yet
      </Text>
      <View style={[s.row, { marginTop: 12 }]}>
        <Button icon="chatbox-ellipses" label="How did it go?" onPress={onAsk} />
      </View>
    </Card>
  );
}

/** Small target strip under the counters: Discussions / Demos / Decisions this week (tap: Me). */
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
            <Text style={{ color: c.sub, fontSize: T.caption }}>{label}</Text>
          </View>
        );
      })}
    </Pressable>
  );
}

function Tile({ onPress, value, label, icon, tone }: { onPress: () => void; value?: number; label: string; icon: IconName; tone?: "blue" | "green" }) {
  const c = useColors();
  const hue = tone && value ? c[tone] : undefined;
  return (
    <Pressable onPress={onPress} style={({ pressed }) => ({ flex: 1, backgroundColor: c.card, borderRadius: 16, padding: 12,
      borderWidth: 1, borderColor: c.line, opacity: pressed ? 0.85 : 1,
      shadowColor: c.shadow, shadowOpacity: 0.08, shadowRadius: 12, shadowOffset: { width: 0, height: 4 }, elevation: 2 })}>
      <Icon name={icon} size={16} color={hue ?? c.brand} />
      <Text style={{ color: hue ?? c.text, fontSize: T.display, fontWeight: "700", marginTop: 4, fontVariant: ["tabular-nums"] }}>{value ?? "–"}</Text>
      <Text style={{ color: c.sub, fontSize: T.caption }} numberOfLines={1}>{label}</Text>
    </Pressable>
  );
}

export default function Today() {
  const c = useColors();
  const { email, pushProblem, pushDenied, retryPush } = useAuth();
  const { data, error, refreshing, reload } = useLoad<TodayData>("/sales/today");
  const scroll = useRef<ScrollView>(null);
  const [at, setAt] = useState<Record<Part, number>>({ due: 0, meetings: 0, cold: 0, new: 0 });
  const [skipping, setSkipping] = useState<string | null>(null);
  const [skipErr, setSkipErr] = useState<string | null>(null);
  const [allNew, setAllNew] = useState(false);
  const [asking, setAsking] = useState<DemoNoResult | null>(null);
  const skip = async (pickId: string) => {
    setSkipping(pickId); setSkipErr(null);
    try { await api(`/sales/today/picks/${pickId}/skip`, { method: "POST" }); reload(); }
    catch (e) { setSkipErr((e as Error).message); }
    finally { setSkipping(null); }
  };
  const mark = (p: Part) => (e: { nativeEvent: { layout: { y: number } } }) => {
    const y = e.nativeEvent.layout.y;
    setAt((a) => (a[p] === y ? a : { ...a, [p]: y }));
  };
  // the sections sit in the padded column that starts under the band (~120 px down)
  const jump = (p: Part) => scroll.current?.scrollTo({ y: Math.max(at[p] + 120, 0), animated: true });
  const n = data?.counts;
  const rest = (data?.due ?? []).slice(1);
  const fresh = data?.new_leads ?? [];
  const shownNew = allNew ? fresh : fresh.slice(0, NEW_SHOWN);

  return (
    <ScrollView ref={scroll} style={{ backgroundColor: c.bg }} contentContainerStyle={{ paddingBottom: 32 }}
      refreshControl={<RefreshControl refreshing={refreshing} onRefresh={reload} tintColor="#FFFFFF" />}>
      <Band hello={`${greeting()}${firstName(email) ? `, ${firstName(email)}` : ""}`} title="Today" />
      <View style={{ paddingHorizontal: 16, marginTop: -32 }}>
        <View style={[s.row, { gap: 8, alignItems: "stretch" }]}>
          <Tile onPress={() => jump("due")} value={n?.due} label="Due now" icon="call" />
          <Tile onPress={() => jump("meetings")} value={n?.meetings} label="Meetings" icon="people" />
          <Tile onPress={() => jump("new")} value={n?.new} label="New to call" icon="sparkles" tone="green" />
          <Tile onPress={() => jump("cold")} value={n?.cold} label="Going cold" icon="snow" tone="blue" />
        </View>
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

        {data?.demo_results.length ? <Section title="Demo done? · No result yet" /> : null}
        {data?.demo_results.map((d) => <DemoNoResultCard key={d.id} d={d} onAsk={() => setAsking(d)} />)}

        {data?.stuck.length ? <Section title={`Stuck in Discussion · ${data.counts.stuck}`} /> : null}
        {data?.stuck.map((l) => (
          <Card key={l.id} onPress={() => openLead(l.id)} tone="red">
            <View style={[s.row, { justifyContent: "space-between", alignItems: "flex-start" }]}>
              <Text style={{ color: c.text, fontSize: T.title, fontWeight: "700", flex: 1 }} numberOfLines={2}>{l.company}</Text>
              <ErpBadge erp={l.erp} fit={l.erp_fit} />
            </View>
            <Text style={{ color: c.red, fontSize: T.caption, fontWeight: "700", marginTop: 4 }}>{l.stuck.text}</Text>
            <View style={[s.row, { marginTop: 12 }]}>
              <Button icon="desktop-outline" label="Book demo" onPress={() => bookDemoFor(l.id)} />
              <Button kind="secondary" icon="call" label="Call" onPress={() => callLead(l.id, l.phone, l.next_followup?.id)} disabled={!l.phone} />
            </View>
          </Card>
        ))}

        {data?.call_first ? <CallFirst l={data.call_first} /> : null}

        <View onLayout={mark("due")}>
          {rest.length ? <Section title={`Due now · ${rest.length} more`} /> : null}
          {rest.map((l) => (
            <LeadRow key={l.id} l={l} line={nextLine(l.next_step_type, l.next_step_at)}
              late={isPast(l.next_step_at)} />
          ))}
          {data && !data.due.length && (
            <Empty text="Nothing due now" hint="Every lead's next step shows here on its day. Add a lead with ＋." />
          )}
        </View>

        <View onLayout={mark("new")}>
          {data && (fresh.length || data.new_batch.done) ? (
            <Section title={`New leads to call today · ${data.new_batch.done} of ${data.new_batch.target} done`} />
          ) : null}
          <ErrorLine text={skipErr} />
          {shownNew.map((l) => (
            <NewLeadCard key={l.pick_id} l={l} onSkip={() => void skip(l.pick_id)} skipping={skipping === l.pick_id} />
          ))}
          {fresh.length > shownNew.length ? (
            <View style={[s.row, { justifyContent: "center", marginTop: 4 }]}>
              <Button kind="secondary" icon="chevron-down" label={`${fresh.length - shownNew.length} more today`} onPress={() => setAllNew(true)} />
            </View>
          ) : null}
          {fresh.length ? (
            <Text style={{ color: c.sub, fontSize: T.caption, textAlign: "center", marginTop: 8 }}>Ready-ERP leads come first. Skip puts a lead back for the team.</Text>
          ) : data && data.new_batch.done && data.new_batch.done >= data.new_batch.target ? (
            <Empty icon="trophy-outline" text={`All ${data.new_batch.target} new leads called today`} hint="A fresh batch comes tomorrow." />
          ) : null}
        </View>

        <View onLayout={mark("cold")}>
          {data?.cold.length ? <Section title={`Going cold${n && n.cold > data.cold.length ? ` · best ${data.cold.length} of ${n.cold}` : ""}`} /> : null}
          {data?.cold.map((l) => (
            <LeadRow key={l.id} l={l} line={l.cold_days != null ? `Last spoke ${l.cold_days} days ago` : "Never spoken to"} />
          ))}
        </View>

        <View onLayout={mark("meetings")}>
          <Section title="Meetings today" />
          {data?.meetings.map((m) => <MeetingRow key={`${m.lead_id}-${m.at}`} m={m} />)}
          {data && !data.meetings.length && <Empty icon="calendar-outline" text="No meetings today" />}
        </View>
      </View>
      {asking ? (
        <DemoFeedbackSheet demo={asking} company={asking.company} decider={asking.decision_maker}
          onClose={() => setAsking(null)} onDone={() => { setAsking(null); reload(); }} />
      ) : null}
    </ScrollView>
  );
}
