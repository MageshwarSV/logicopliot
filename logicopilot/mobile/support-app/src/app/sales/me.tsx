// Me (2026-12-22, redesign spec section 9) - from the avatar: this week's targets as progress bars (set by the
// Sales admin on the website) with a hint when one is behind, my numbers this week (GET /sales/me/week),
// reminders (on, or the button that fixes them), the Sales / Support switch for the Super Admin, log out
// and the app version.
import { router } from "expo-router";
import { useState } from "react";
import { Linking, RefreshControl, ScrollView, Text, View } from "react-native";

import { BUILD_LABEL } from "../../lib/api";
import { useAuth } from "../../lib/auth";
import { TARGET_LABEL, type Progress, type TargetKey, type Week } from "../../lib/sales";
import { ModeSwitch, openLead } from "../../lib/salesUi";
import { Button, Card, ErrorLine, Icon, type IconName, Label, Section, T, s, useColors } from "../../lib/ui";
import { useLoad } from "../../lib/useLoad";

function Stat({ icon, value, label }: { icon: IconName; value?: number; label: string }) {
  const c = useColors();
  return (
    <View style={{ width: "50%", padding: 4 }}>
      <View style={{ backgroundColor: c.card, borderRadius: 16, padding: 16, borderWidth: 1, borderColor: c.line }}>
        <Icon name={icon} size={16} color={c.brand} />
        <Text style={{ color: c.text, fontSize: T.display, fontWeight: "700", marginTop: 4, fontVariant: ["tabular-nums"] }}>{value ?? "–"}</Text>
        <Text style={{ color: c.sub, fontSize: T.caption }}>{label}</Text>
      </View>
    </View>
  );
}

/** One target: label, done / target, and a bar (green when reached). */
export function TargetBar({ label, p }: { label: string; p: Progress }) {
  const c = useColors();
  const share = p.target ? Math.min(1, p.done / p.target) : 0;
  const hit = p.target > 0 && p.done >= p.target;
  return (
    <View style={{ marginBottom: 12 }}>
      <View style={[s.row, { justifyContent: "space-between" }]}>
        <Text style={{ color: c.text, fontSize: T.body, fontWeight: "700" }}>{label}</Text>
        <Text style={{ color: hit ? c.green : c.sub, fontSize: T.body, fontWeight: "700", fontVariant: ["tabular-nums"] }}>{p.done} / {p.target}</Text>
      </View>
      <View style={{ height: 8, borderRadius: 4, backgroundColor: c.line, marginTop: 4, overflow: "hidden" }}>
        <View style={{ height: 8, borderRadius: 4, width: `${Math.round(share * 100)}%`, backgroundColor: hit ? c.green : c.brand }} />
      </View>
    </View>
  );
}

const KEYS: TargetKey[] = ["calls", "discussions", "demos", "decisions", "handovers"];

export default function Me() {
  const c = useColors();
  const { email, role, pushProblem, pushDenied, retryPush, signOut } = useAuth();
  const { data: w, error, refreshing, reload } = useLoad<Week>("/sales/me/week");
  const [showHint, setShowHint] = useState(false);

  return (
    <ScrollView style={{ backgroundColor: c.bg }} contentContainerStyle={{ padding: 16, paddingBottom: 48 }}
      refreshControl={<RefreshControl refreshing={refreshing} onRefresh={reload} tintColor={c.brand} />}>
      <Card>
        <Label text="Signed in as" />
        <Text style={{ color: c.text, fontSize: T.title, fontWeight: "700" }}>{email}</Text>
      </Card>
      <ErrorLine text={error} />

      <Section title="Targets this week" />
      {w ? (
        <Card>
          {KEYS.map((k) => <TargetBar key={k} label={TARGET_LABEL[k]} p={w.targets[k]} />)}
        </Card>
      ) : null}
      {w?.hint ? (
        <Card tone="amber">
          <Text style={{ color: c.text, fontSize: T.body }}>
            <Text style={{ fontWeight: "700" }}>To hit {TARGET_LABEL[w.hint.target]}: </Text>{w.hint.text}
          </Text>
          <View style={[s.row, { marginTop: 12 }]}>
            {w.hint.leads.length ? (
              <Button icon="list" label={showHint ? "Hide" : `Show the ${w.hint.leads.length}`} onPress={() => setShowHint(!showHint)} />
            ) : (
              <Button icon="megaphone" label="Open Outreach" onPress={() => router.navigate("/(sales)/outreach")} />
            )}
          </View>
          {showHint ? w.hint.leads.map((l) => (
            <Card key={l.id} onPress={() => openLead(l.id)}>
              <View style={[s.row, { justifyContent: "space-between" }]}>
                <Text style={{ color: c.text, fontSize: T.body, fontWeight: "700", flex: 1 }} numberOfLines={1}>{l.company}</Text>
                <Icon name="chevron-forward" size={16} />
              </View>
            </Card>
          )) : null}
        </Card>
      ) : null}
      <Text style={{ color: c.sub, fontSize: T.caption, textAlign: "center", marginBottom: 8 }}>Targets are set by the Sales admin on the website.</Text>

      <Section title="This week" />
      <View style={{ flexDirection: "row", flexWrap: "wrap", marginHorizontal: -4 }}>
        <Stat icon="call" value={w?.calls} label="Calls made" />
        <Stat icon="chatbubbles" value={w?.connected} label="Connected" />
        <Stat icon="desktop-outline" value={w?.demos} label="Demos booked" />
        <Stat icon="trending-up" value={w?.moved_forward} label="Moved forward" />
        <Stat icon="trophy" value={w?.won} label="Won" />
      </View>

      <Section title="Reminders" />
      <Card tone={pushProblem ? "amber" : "green"}>
        <Text style={{ color: c.text, fontSize: T.body }}>
          {pushProblem ?? "On - follow-ups due and leads given to you come to this phone."}
        </Text>
        {pushProblem ? (
          <View style={[s.row, { marginTop: 12 }]}>
            {pushDenied
              ? <Button icon="notifications" label="Turn on reminders" onPress={() => Linking.openSettings().catch(() => undefined)} />
              : <Button kind="secondary" icon="refresh" label="Try again" onPress={retryPush} />}
          </View>
        ) : null}
      </Card>

      {role === "super_admin" ? (
        <>
          <Section title="Switch" />
          <View style={s.row}><ModeSwitchOnLight /></View>
        </>
      ) : null}

      <View style={[s.row, { marginTop: 24 }]}>
        <Button kind="secondary" icon="log-out-outline" label="Log out" onPress={signOut} />
      </View>
      <Text style={{ color: c.sub, fontSize: T.caption, textAlign: "center", marginTop: 12 }}>{BUILD_LABEL}</Text>
    </ScrollView>
  );
}

/** The Sales / Support switch is white-on-colour; on this light page it sits on the portal colour. */
function ModeSwitchOnLight() {
  const c = useColors();
  return <View style={{ backgroundColor: c.brand, borderRadius: 999 }}><ModeSwitch /></View>;
}
