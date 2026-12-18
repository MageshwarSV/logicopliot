// Home: is everything OK (the one thing to see first), today's numbers, open problems, mail
// intake and the latest alerts. Tiles and cards open the list behind them.
import { router, useFocusEffect } from "expo-router";
import { setStatusBarStyle } from "expo-status-bar";
import { useCallback } from "react";
import { Image } from "react-native";
import { Pressable, RefreshControl, ScrollView, Text, View } from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";

import { BUILD_LABEL } from "../../lib/api";
import { shade, usePortalColour } from "../../lib/portalColour";
import { useAuth } from "../../lib/auth";
import type { Home, MailIntake } from "../../lib/types";
import {
  Button, Card, Chip, ErrorLine, Icon, type IconName, KIND_LABEL, Section, T, type Tone, agoIso, s, useColors, when,
} from "../../lib/ui";
import { useLoad } from "../../lib/useLoad";

function greeting(): string {
  const h = Number(new Date().toLocaleString("en-IN", { timeZone: "Asia/Kolkata", hour: "numeric", hour12: false }));
  return h < 12 ? "Good morning" : h < 17 ? "Good afternoon" : "Good evening";
}

function firstName(email: string): string {
  const n = (email.split("@")[0] || "").split(/[.+_-]/)[0];
  return n ? n[0].toUpperCase() + n.slice(1) : "";
}

function Tile({ label, value, icon, tone, onPress }: {
  label: string; value: number | string; icon: IconName; tone?: Tone; onPress?: () => void;
}) {
  const c = useColors();
  return (
    <Pressable onPress={onPress} disabled={!onPress}
      style={({ pressed }) => [{ flexBasis: "47%", flexGrow: 1, backgroundColor: c.card, borderRadius: 16, padding: 16,
        borderWidth: 1, borderColor: c.line, shadowColor: c.shadow, shadowOpacity: 0.06, shadowRadius: 8,
        shadowOffset: { width: 0, height: 2 }, elevation: 1, opacity: pressed ? 0.85 : 1 }]}>
      <View style={[s.row, { justifyContent: "space-between" }]}>
        <View style={{ width: 32, height: 32, borderRadius: 8, alignItems: "center", justifyContent: "center",
          backgroundColor: tone ? c[`${tone}Soft` as const] : c.brandSoft }}>
          <Icon name={icon} size={18} color={tone ? c[tone] : c.brand} />
        </View>
        {onPress && <Icon name="chevron-forward" size={16} />}
      </View>
      <Text style={{ color: tone ? c[tone] : c.text, fontSize: T.display, fontWeight: "700", marginTop: 12 }}>{value}</Text>
      <Text style={{ color: c.sub, fontSize: T.caption }}>{label}</Text>
    </Pressable>
  );
}

/** Mail intake - the numbers only, like the website's Dashboard card. */
function MailCard({ m }: { m: MailIntake }) {
  const c = useColors();
  const tone: Tone = m.status === "down" ? "red" : m.status === "warn" ? "amber" : "green";
  const notJobs = m.today_not_jobs.reduce((n, x) => n + x.count, 0);
  const Stat = ({ v, l, t }: { v: number | string; l: string; t?: Tone }) => (
    <View style={{ flex: 1 }}>
      <Text style={{ color: t ? c[t] : c.text, fontSize: T.display, fontWeight: "700" }}>{v}</Text>
      <Text style={{ color: c.sub, fontSize: T.caption }}>{l}</Text>
    </View>
  );
  return (
    <Card tone={tone === "green" ? undefined : tone}>
      <View style={s.row}>
        <Icon name="mail-unread" size={20} color={c[tone]} />
        <Text style={{ color: c.text, fontSize: T.title, fontWeight: "700", flex: 1 }}>
          {m.status === "ok" ? "Mail is coming in" : m.status === "down" ? "Mail is not being read" : "Mail intake needs a look"}
        </Text>
      </View>
      <Text style={{ color: c.sub, fontSize: T.caption, marginTop: 4 }}>
        Last read {m.last_cycle_at ? agoIso(m.last_cycle_at) : "—"}{m.last_cycle_stale ? " (late)" : ""} · Mailboxes {m.mailboxes_ok}/{m.mailboxes_total}
      </Text>
      {m.mailbox_errors.map((e, i) => <Text key={i} style={{ color: c.red, fontSize: T.caption, marginTop: 4 }}>{e}</Text>)}
      <View style={[s.row, { marginTop: 16, alignItems: "flex-start" }]}>
        <Stat v={m.today_received} l="mails today" />
        <Stat v={m.today_jobs} l="became jobs" />
        <Stat v={notJobs} l="not a job" t={notJobs ? "amber" : undefined} />
      </View>
      {(m.waiting_route > 0 || m.held_duplicates > 0) && (
        <View style={[s.row, { flexWrap: "wrap", marginTop: 12 }]}>
          {m.waiting_route > 0 && <Chip icon="time" tone="amber" label={`${m.waiting_route} waiting for a Shipment Type`} />}
          {m.held_duplicates > 0 && <Chip icon="copy" label={`${m.held_duplicates} duplicates held`} />}
        </View>
      )}
    </Card>
  );
}

export default function HomeScreen() {
  const c = useColors();
  const { email, server, pushProblem, signOut } = useAuth();
  const { data, error, refreshing, reload } = useLoad<Home>("/support/app/home");
  const mail = useLoad<MailIntake>("/support/mail-intake");
  const insets = useSafeAreaInsets();          // Home has no header bar - start below the status bar
  const portal = usePortalColour();
  // White phone status bar over the coloured band, back to normal on the other tabs.
  useFocusEffect(useCallback(() => {
    setStatusBarStyle("light");
    return () => setStatusBarStyle("auto");
  }, []));
  const h = data?.health;
  const allOk = h && h.problems.length === 0;
  const tone: Tone | undefined = !h ? undefined : h.status === "down" ? "red" : allOk ? "green" : "amber";

  return (
    <ScrollView contentContainerStyle={{ paddingBottom: 32 }} style={{ backgroundColor: c.bg }}
      refreshControl={<RefreshControl refreshing={refreshing} onRefresh={() => { reload(); mail.reload(); }}
        tintColor="#FFFFFF" colors={[portal]} progressViewOffset={insets.top} />}>
      {/* Coloured band in the Support portal colour, like the website's sidebar. */}
      <View style={{ backgroundColor: portal, paddingTop: insets.top + 16, paddingHorizontal: 16, paddingBottom: 48,
        borderBottomLeftRadius: 24, borderBottomRightRadius: 24 }}>
        <View style={[s.row, { gap: 12 }]}>
          <Image source={require("../../../assets/icon.png")} style={{ width: 40, height: 40, borderRadius: 12,
            borderWidth: 2, borderColor: shade(portal, 0.25) }} />
          <View style={{ flex: 1 }}>
            <Text style={{ color: "rgba(255,255,255,0.8)", fontSize: T.body }}>
              {greeting()}{firstName(email) ? `, ${firstName(email)}` : ""}
            </Text>
            <Text style={{ color: "#FFFFFF", fontSize: T.display, fontWeight: "700" }}>Cargora Support</Text>
          </View>
        </View>
      </View>

      <View style={{ paddingHorizontal: 16, marginTop: -32 }}>
      <ErrorLine text={error} />

      {h && tone && (
        <View style={{ backgroundColor: c.card, borderRadius: 16, padding: 16, marginBottom: 12, shadowColor: "#000000",
          shadowOpacity: 0.12, shadowRadius: 16, shadowOffset: { width: 0, height: 6 }, elevation: 6 }}>
          <View style={s.row}>
            <View style={{ width: 40, height: 40, borderRadius: 20, backgroundColor: c[tone], alignItems: "center", justifyContent: "center" }}>
              <Icon name={allOk ? "checkmark" : h.status === "down" ? "close" : "alert"} size={24} color="#FFFFFF" />
            </View>
            <View style={{ flex: 1 }}>
              <Text style={{ color: c[tone], fontSize: T.title, fontWeight: "700" }}>
                {allOk ? "All systems OK" : h.status === "down" ? `${h.down} system${h.down > 1 ? "s" : ""} down` : "Something needs a look"}
              </Text>
              <Text style={{ color: c.sub, fontSize: T.caption }}>Checked {when(h.checked_at)}</Text>
            </View>
          </View>
          {h.problems.map((p) => (
            <View key={p.key} style={{ marginTop: 12 }}>
              <Text style={{ color: c.text, fontSize: T.body, fontWeight: "700" }}>{p.label} · {p.status === "down" ? "Down" : "Warning"}</Text>
              <Text style={{ color: c.sub, fontSize: T.body }}>{p.detail}</Text>
            </View>
          ))}
        </View>
      )}

      {data && (
        <>
          <Section title="Today" />
          <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 12 }}>
            <Tile label="Failed" value={data.today.failed} icon="close-circle" tone={data.today.failed ? "red" : undefined}
              onPress={() => router.push("/issues")} />
            <Tile label="Delayed" value={data.today.delayed} icon="time" tone={data.today.delayed ? "amber" : undefined} />
            <Tile label="Stuck in AI" value={data.stuck_in_ai} icon="hourglass" tone={data.stuck_in_ai ? "amber" : undefined}
              onPress={() => router.push("/issues")} />
            <Tile label="Sent to ERP" value={data.today.submitted} icon="checkmark-circle" tone="green" />
            <Tile label="Total jobs" value={data.today.total_jobs} icon="briefcase" />
            <Tile label="Pages" value={data.today.pages} icon="document-text" />
          </View>

          <Section title="Needs action" />
          <Card tone={data.open_problems ? "red" : "green"} onPress={() => router.push("/issues")}>
            <View style={[s.row, { justifyContent: "space-between" }]}>
              <Text style={{ color: c.text, fontSize: T.title, fontWeight: "700" }}>
                {data.open_problems ? `${data.open_problems} open problem${data.open_problems > 1 ? "s" : ""}` : "No open problems"}
              </Text>
              <Icon name="chevron-forward" size={18} />
            </View>
            {Object.keys(data.open_by_kind).length > 0 && (
              <View style={[s.row, { flexWrap: "wrap", marginTop: 12 }]}>
                {Object.entries(data.open_by_kind).map(([k, n]) => (
                  <Chip key={k} label={`${KIND_LABEL[k] ?? k}: ${n}`} tone={k === "erp_failed" ? "red" : "amber"} />
                ))}
              </View>
            )}
          </Card>

          {mail.data && (
            <>
              <Section title="Mail intake" />
              <MailCard m={mail.data} />
            </>
          )}

          <Section title="Latest alerts" />
          {data.alerts.length === 0 ? (
            <Text style={{ color: c.sub, fontSize: T.body, marginBottom: 12 }}>No alerts.</Text>
          ) : (
            <Card>
              {data.alerts.map((a, i) => (
                <View key={a.id} style={{ paddingVertical: 8, borderTopWidth: i ? 1 : 0, borderTopColor: c.line }}>
                  <Text style={{ color: c.text, fontSize: T.body }}>{a.text}</Text>
                  <Text style={{ color: c.sub, fontSize: T.caption, marginTop: 4 }}>{when(a.at)} · {agoIso(a.at)}</Text>
                </View>
              ))}
            </Card>
          )}
        </>
      )}

      {pushProblem && (
        <Card tone="amber"><Text style={{ color: c.amber, fontSize: T.body }}>Alerts: {pushProblem}</Text></Card>
      )}

      <Section title="Account" />
      <Card>
        <View style={s.row}>
          <View style={{ width: 40, height: 40, borderRadius: 20, backgroundColor: c.brandSoft, alignItems: "center", justifyContent: "center" }}>
            <Text style={{ color: c.brand, fontSize: T.title, fontWeight: "700" }}>{(firstName(email)[0] || "?").toUpperCase()}</Text>
          </View>
          <View style={{ flex: 1 }}>
            <Text style={{ color: c.text, fontSize: T.body, fontWeight: "700" }}>{email}</Text>
            <Text style={{ color: c.sub, fontSize: T.caption }}>{server.replace(/^https?:\/\//, "")} · Build {BUILD_LABEL}</Text>
          </View>
        </View>
        <View style={[s.row, { marginTop: 16 }]}>
          <Button label="Log out" kind="secondary" icon="log-out-outline" onPress={signOut} />
        </View>
      </Card>
      </View>
    </ScrollView>
  );
}
