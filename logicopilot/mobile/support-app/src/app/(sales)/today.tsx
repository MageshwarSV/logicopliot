// Sales > Today: my follow-ups that are late and due today (then upcoming), each with one-tap Call /
// WhatsApp and Done (what was discussed + the next step). The same lists as the website's Follow-ups.
import { router } from "expo-router";
import { useState } from "react";
import { Linking, Pressable, RefreshControl, ScrollView, Text, View } from "react-native";

import { BUILD_LABEL } from "../../lib/api";
import { useAuth } from "../../lib/auth";
import { STEP_ICON, STEP_LABEL, callLead, whatsapp, type FollowUp, type FollowUpList } from "../../lib/sales";
import { Band, agoOrIn, openLead } from "../../lib/salesUi";
import { Button, Card, Empty, ErrorLine, Icon, Section, T, s, useColors, when } from "../../lib/ui";
import { useLoad } from "../../lib/useLoad";

type View_ = "due" | "upcoming";

function greeting(): string {
  const h = Number(new Date().toLocaleString("en-IN", { timeZone: "Asia/Kolkata", hour: "numeric", hour12: false }));
  return h < 12 ? "Good morning" : h < 17 ? "Good afternoon" : "Good evening";
}
function firstName(email: string): string {
  const n = (email.split("@")[0] || "").split(/[.+_-]/)[0];
  return n ? n[0].toUpperCase() + n.slice(1) : "";
}

function FollowUpCard({ f }: { f: FollowUp }) {
  const c = useColors();
  const late = new Date(f.due_at).getTime() < Date.now();
  return (
    <Card tone={late ? "amber" : undefined} onPress={() => openLead(f.lead_id)}>
      <View style={[s.row, { justifyContent: "space-between" }]}>
        <View style={s.row}>
          <Icon name={STEP_ICON[f.step] ?? "call"} size={16} color={late ? c.amber : c.brand} />
          <Text style={{ color: late ? c.amber : c.brand, fontSize: T.caption, fontWeight: "700" }}>
            {STEP_LABEL[f.step] ?? f.kind} · {late ? `late, ${agoOrIn(f.due_at)}` : when(f.due_at)}
          </Text>
        </View>
      </View>
      <Text style={{ color: c.text, fontSize: T.title, fontWeight: "700", marginTop: 8 }} numberOfLines={2}>{f.company}</Text>
      {(f.contact_name || f.note) ? (
        <Text style={{ color: c.sub, fontSize: T.body, marginTop: 4 }} numberOfLines={2}>
          {[f.contact_name, f.note].filter(Boolean).join(" · ")}
        </Text>
      ) : null}
      <View style={[s.row, { marginTop: 12 }]}>
        <Button kind="secondary" icon="call" label="Call" onPress={() => callLead(f.lead_id, f.phone ?? "", f.id)} disabled={!f.phone} />
        <Button kind="secondary" icon="logo-whatsapp" label="WhatsApp" onPress={() => whatsapp(f.phone ?? "")} disabled={!f.phone} />
        <Button icon="checkmark" label="Done" onPress={() => router.push(`/sales/log/${f.lead_id}?fu=${f.id}`)} />
      </View>
    </Card>
  );
}

export default function Today() {
  const c = useColors();
  const { email, pushProblem, pushDenied, retryPush, signOut } = useAuth();
  const [tab, setTab] = useState<View_>("due");
  const late = useLoad<FollowUpList>("/sales/followups?view=overdue&owner=me");
  const today = useLoad<FollowUpList>("/sales/followups?view=today&owner=me");
  const later = useLoad<FollowUpList>("/sales/followups?view=upcoming&owner=me");
  const counts = today.data?.counts ?? late.data?.counts;
  const lateN = counts?.overdue ?? 0, todayN = counts?.today ?? 0, laterN = counts?.upcoming ?? 0;
  const reload = () => { late.reload(); today.reload(); later.reload(); };
  const error = late.error || today.error || later.error;

  const Tile = ({ k, n, label, tone }: { k: View_; n: number; label: string; tone?: "amber" }) => (
    <Pressable onPress={() => setTab(k)} style={({ pressed }) => ({ flex: 1, backgroundColor: c.card, borderRadius: 16, padding: 16,
      borderWidth: 2, borderColor: tab === k ? c.brand : c.line, opacity: pressed ? 0.85 : 1,
      shadowColor: c.shadow, shadowOpacity: 0.08, shadowRadius: 12, shadowOffset: { width: 0, height: 4 }, elevation: 2 })}>
      <Text style={{ color: tone ? c[tone] : c.text, fontSize: T.display, fontWeight: "700" }}>{n}</Text>
      <Text style={{ color: c.sub, fontSize: T.caption }}>{label}</Text>
    </Pressable>
  );

  return (
    <ScrollView style={{ backgroundColor: c.bg }} contentContainerStyle={{ paddingBottom: 32 }}
      refreshControl={<RefreshControl refreshing={late.refreshing || today.refreshing} onRefresh={reload} tintColor="#FFFFFF" />}>
      <Band hello={`${greeting()}${firstName(email) ? `, ${firstName(email)}` : ""}`} title="Sales" />
      <View style={{ paddingHorizontal: 16, marginTop: -32 }}>
        <View style={[s.row, { gap: 12, alignItems: "stretch" }]}>
          <Tile k="due" n={lateN + todayN} label={lateN ? `due now · ${lateN} late` : "due today"} tone={lateN ? "amber" : undefined} />
          <Tile k="upcoming" n={laterN} label="coming up" />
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

        {tab === "due" ? (
          <>
            {(late.data?.followups.length ?? 0) > 0 && <Section title="Late" />}
            {late.data?.followups.map((f) => <FollowUpCard key={f.id} f={f} />)}
            <Section title="Today" />
            {today.data?.followups.map((f) => <FollowUpCard key={f.id} f={f} />)}
            {today.data && late.data && !today.data.followups.length && !late.data.followups.length && (
              <Empty text="Nothing due today" hint="Add a lead, or log a call - the next follow-up shows here on its day." />
            )}
          </>
        ) : (
          <>
            <Section title="Coming up" />
            {later.data?.followups.slice(0, 50).map((f) => <FollowUpCard key={f.id} f={f} />)}
            {later.data && !later.data.followups.length && <Empty icon="calendar-outline" text="Nothing planned yet" />}
          </>
        )}

        <View style={[s.row, { marginTop: 24 }]}>
          <Button kind="secondary" icon="log-out-outline" label="Log out" onPress={signOut} />
        </View>
        <Text style={{ color: c.sub, fontSize: T.caption, textAlign: "center", marginTop: 12 }}>{BUILD_LABEL}</Text>
      </View>
    </ScrollView>
  );
}
