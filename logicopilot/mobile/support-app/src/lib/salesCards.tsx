// Cards shared by the Demo and Discussion tabs (2026-12-23): a lead in a stage (from GET /sales/pipeline), and a
// booked demo (from GET /sales/demos). Each shows what to do next as buttons, so the lead moves forward.
import { router } from "expo-router";
import { Linking, Pressable, Text, View } from "react-native";

import { callLead, openMap, whatsapp, type DemoRow, type Lead, type NewLead, type PipeLead } from "./sales";
import { ErpBadge, WhyTags, bookDemoFor, nextLine, openLead } from "./salesUi";
import { Button, Card, Icon, type IconName, T, s, useColors, when } from "./ui";

export const logFor = (leadId: string) => router.push(`/sales/log/${leadId}`);

/** End of today, India time, as a time value - "due today" = next step at or before it. */
export function endOfToday(): number {
  const now = new Date();
  const ist = new Date(now.getTime() + 330 * 60000);
  return Date.UTC(ist.getUTCFullYear(), ist.getUTCMonth(), ist.getUTCDate() + 1) - 330 * 60000;
}
export const dueToday = (l: PipeLead, end: number) => !!l.next_step_at && new Date(l.next_step_at).getTime() < end;

/** A lead in Discussion / Decision Pending / On Hold: company, ERP, volume, next step, stuck reason; the
 *  buttons that move it on. book: Book demo (Discussion). handover: Agreed - hand over (Decision Pending). */
export function StageCard({ l, book, onHandover, onAsk, slowDays }: {
  l: PipeLead; book?: boolean; onHandover?: () => void; onAsk?: () => void; slowDays?: boolean;
}) {
  const c = useColors();
  const red = !!l.stuck;
  const line = [l.jobs_month ? `${l.jobs_month} jobs/month` : "", nextLine(l.next_step_type, l.next_step_at), l.owner_name]
    .filter(Boolean).join(" · ");
  return (
    <Card onPress={() => openLead(l.id)} tone={red ? "red" : undefined}>
      <View style={[s.row, { justifyContent: "space-between", alignItems: "flex-start" }]}>
        <Text style={{ color: c.text, fontSize: T.title, fontWeight: "700", flex: 1 }} numberOfLines={2}>{l.company}</Text>
        <ErpBadge erp={l.erp} fit={l.erp_fit} />
      </View>
      <Text style={{ color: c.sub, fontSize: T.caption, marginTop: 4 }} numberOfLines={1}>{line}</Text>
      {l.stuck ? (
        <Text style={{ color: c.red, fontSize: T.caption, fontWeight: "700", marginTop: 4 }}>{l.stuck.text}</Text>
      ) : slowDays && l.days_in_stage ? (
        <Text style={{ color: c.sub, fontSize: T.caption, fontWeight: "700", marginTop: 4 }}>{l.days_in_stage} days in this stage</Text>
      ) : null}
      <View style={[s.row, { marginTop: 12, flexWrap: "wrap" }]}>
        {l.stuck?.action === "demo_result" && onAsk ? <Button icon="chatbox-ellipses" label="How did it go?" onPress={onAsk} /> : null}
        {book ? <Button icon="desktop-outline" label="Book demo" onPress={() => bookDemoFor(l.id)} /> : null}
        {onHandover ? <Button icon="rocket-outline" label="Agreed - hand over" onPress={onHandover} /> : null}
        <Button kind="secondary" icon="call" label="Call" onPress={() => callLead(l.id, l.phone)} disabled={!l.phone} />
        <Button kind="secondary" icon="create-outline" label="Log" onPress={() => logFor(l.id)} />
      </View>
    </Card>
  );
}

const isLink = (place: string) => /^https?:\/\//i.test(place.trim());

/** A booked demo. Past with no result: red, "How did it go?". Coming: when, where; Join (online link) or Map. */
export function DemoCard({ d, past, onAsk }: { d: DemoRow; past: boolean; onAsk: () => void }) {
  const c = useColors();
  const online = d.demo_type === "online";
  return (
    <Card onPress={() => openLead(d.lead_id)} tone={past ? "red" : "blue"}>
      <Text style={{ color: past ? c.red : c.brand, fontSize: T.caption, fontWeight: "700" }}>
        {when(d.at)} · {online ? "Online" : "At their office"}{past ? " - no result yet" : ""}
      </Text>
      <Text style={{ color: c.text, fontSize: T.title, fontWeight: "700", marginTop: 4 }} numberOfLines={2}>{d.company}</Text>
      <Text style={{ color: c.sub, fontSize: T.caption, marginTop: 4 }} numberOfLines={2}>
        {[d.contact_name, d.attendees, d.with_name ? `with ${d.with_name}` : ""].filter(Boolean).join(" · ") || "—"}
      </Text>
      <View style={[s.row, { marginTop: 12, flexWrap: "wrap" }]}>
        {past ? <Button icon="chatbox-ellipses" label="How did it go?" onPress={onAsk} /> : null}
        {!past && online && isLink(d.place) ? (
          <Button icon="videocam" label="Join" onPress={() => Linking.openURL(d.place.trim()).catch(() => undefined)} />
        ) : null}
        {!past && !online ? <Button kind="secondary" icon="map" label="Map" onPress={() => openMap(d.place || d.company)} /> : null}
        <Button kind="secondary" icon="call" label="Call" onPress={() => callLead(d.lead_id, d.phone)} disabled={!d.phone} />
        {!past ? <Button kind="secondary" icon="logo-whatsapp" label="WhatsApp" onPress={() => whatsapp(d.phone)} disabled={!d.phone} /> : null}
      </View>
    </Card>
  );
}

export const doneFor = (l: Lead) => router.push(`/sales/log/${l.id}${l.next_followup ? `?fu=${l.next_followup.id}` : ""}`);

/** One row of the due list / going cold: company, ERP, next step, why; Call, WhatsApp, Done. */
export function LeadRow({ l, line, late }: { l: Lead; line: string; late?: boolean }) {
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

/** A never-called New lead from today's batch: who, ERP, why it is here; Call, WhatsApp, Skip. */
export function NewLeadCard({ l, onSkip, skipping }: { l: NewLead; onSkip: () => void; skipping: boolean }) {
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

/** A number box at the top of a tab (tap: jump or open). */
export function Tile({ onPress, value, label, icon, tone }: {
  onPress?: () => void; value?: number | string; label: string; icon: IconName; tone?: "blue" | "green" | "red" | "amber";
}) {
  const c = useColors();
  const hue = tone && value ? c[tone] : undefined;
  return (
    <Pressable onPress={onPress} disabled={!onPress} style={({ pressed }) => ({ flex: 1, backgroundColor: c.card, borderRadius: 16, padding: 12,
      borderWidth: 1, borderColor: c.line, opacity: pressed ? 0.85 : 1,
      shadowColor: c.shadow, shadowOpacity: 0.08, shadowRadius: 12, shadowOffset: { width: 0, height: 4 }, elevation: 2 })}>
      <Icon name={icon} size={16} color={hue ?? c.brand} />
      <Text style={{ color: hue ?? c.text, fontSize: T.display, fontWeight: "700", marginTop: 4, fontVariant: ["tabular-nums"] }}>{value ?? "–"}</Text>
      <Text style={{ color: c.sub, fontSize: T.caption }} numberOfLines={1}>{label}</Text>
    </Pressable>
  );
}
