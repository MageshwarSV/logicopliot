// Sales > Today (2026-12-22, redesign spec section 2): what to do now. Three counters (Due now / Meetings /
// Going cold - tap to jump), the one lead to call first and why, the rest due today best-to-call first,
// hot / warm leads going cold, and today's meetings with a map. All from GET /sales/today.
import { router } from "expo-router";
import { useRef } from "react";
import { Linking, Pressable, RefreshControl, ScrollView, Text, View } from "react-native";

import { BUILD_LABEL } from "../../lib/api";
import { useAuth } from "../../lib/auth";
import { usePortalColour } from "../../lib/portalColour";
import { callLead, openMap, whatsapp, type DueLead, type Lead, type Meeting, type TodayData } from "../../lib/sales";
import { Band, ErpBadge, WhyTags, nextLine, openLead } from "../../lib/salesUi";
import { Button, Card, Empty, ErrorLine, Icon, type IconName, Section, T, s, useColors } from "../../lib/ui";
import { useLoad } from "../../lib/useLoad";

type Part = "due" | "meetings" | "cold";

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
        {l.last_note ? <Text style={{ color: c.sub, fontSize: T.body, marginTop: 4 }} numberOfLines={3}>"{l.last_note}"</Text> : null}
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

export default function Today() {
  const c = useColors();
  const { email, pushProblem, pushDenied, retryPush, signOut } = useAuth();
  const { data, error, refreshing, reload } = useLoad<TodayData>("/sales/today");
  const scroll = useRef<ScrollView>(null);
  const at = useRef<Record<Part, number>>({ due: 0, meetings: 0, cold: 0 });
  const mark = (p: Part) => (e: { nativeEvent: { layout: { y: number } } }) => { at.current[p] = e.nativeEvent.layout.y; };
  // the sections sit in the padded column that starts under the band (~170 px)
  const jump = (p: Part) => scroll.current?.scrollTo({ y: Math.max(at.current[p] + 120, 0), animated: true });
  const n = data?.counts;
  const rest = (data?.due ?? []).slice(1);

  const Tile = ({ p, value, label, icon, tone }: { p: Part; value?: number; label: string; icon: IconName; tone?: "amber" | "blue" }) => (
    <Pressable onPress={() => jump(p)} style={({ pressed }) => ({ flex: 1, backgroundColor: c.card, borderRadius: 16, padding: 16,
      borderWidth: 1, borderColor: c.line, opacity: pressed ? 0.85 : 1,
      shadowColor: c.shadow, shadowOpacity: 0.08, shadowRadius: 12, shadowOffset: { width: 0, height: 4 }, elevation: 2 })}>
      <Icon name={icon} size={16} color={tone && value ? c[tone] : c.brand} />
      <Text style={{ color: tone && value ? c[tone] : c.text, fontSize: T.display, fontWeight: "700", marginTop: 4 }}>{value ?? "–"}</Text>
      <Text style={{ color: c.sub, fontSize: T.caption }} numberOfLines={1}>{label}</Text>
    </Pressable>
  );

  return (
    <ScrollView ref={scroll} style={{ backgroundColor: c.bg }} contentContainerStyle={{ paddingBottom: 32 }}
      refreshControl={<RefreshControl refreshing={refreshing} onRefresh={reload} tintColor="#FFFFFF" />}>
      <Band hello={`${greeting()}${firstName(email) ? `, ${firstName(email)}` : ""}`} title="Today" />
      <View style={{ paddingHorizontal: 16, marginTop: -32 }}>
        <View style={[s.row, { gap: 8, alignItems: "stretch" }]}>
          <Tile p="due" value={n?.due} label="Due now" icon="call" />
          <Tile p="meetings" value={n?.meetings} label="Meetings" icon="people" />
          <Tile p="cold" value={n?.cold} label="Going cold" icon="snow" tone="blue" />
        </View>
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

        {data?.call_first ? <CallFirst l={data.call_first} /> : null}

        <View onLayout={mark("due")}>
          {rest.length ? <Section title={`Due now · ${rest.length} more`} /> : null}
          {rest.map((l) => (
            <LeadRow key={l.id} l={l} line={nextLine(l.next_step_type, l.next_step_at)}
              late={!!l.next_step_at && new Date(l.next_step_at).getTime() < Date.now()} />
          ))}
          {data && !data.due.length && (
            <Empty text="Nothing due now" hint="Every lead's next step shows here on its day. Add a lead with ＋." />
          )}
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

        <View style={[s.row, { marginTop: 24 }]}>
          <Button kind="secondary" icon="log-out-outline" label="Log out" onPress={signOut} />
        </View>
        <Text style={{ color: c.sub, fontSize: T.caption, textAlign: "center", marginTop: 12 }}>{BUILD_LABEL}</Text>
      </View>
    </ScrollView>
  );
}
