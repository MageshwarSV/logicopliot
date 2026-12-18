import { router } from "expo-router";
import { Pressable, RefreshControl, ScrollView, Text, View } from "react-native";

import { BUILD_LABEL } from "../../lib/api";
import { useAuth } from "../../lib/auth";
import type { Home, MailIntake } from "../../lib/types";
import { Card, Chip, ErrorLine, KIND_LABEL, agoIso, s, useColors, when } from "../../lib/ui";
import { useLoad } from "../../lib/useLoad";

function Tile({ label, value, tone, onPress }: {
  label: string; value: number | string; tone?: "red" | "amber" | "green" | "blue"; onPress?: () => void;
}) {
  const c = useColors();
  return (
    <Pressable onPress={onPress} disabled={!onPress}
      style={{ flexBasis: "47%", flexGrow: 1, backgroundColor: tone ? c[`${tone}Soft` as const] : c.card,
        borderColor: tone ? c[tone] + "55" : c.line, borderWidth: 1, borderRadius: 14, padding: 14 }}>
      <Text style={{ color: c.sub, fontSize: 12, fontWeight: "600", textTransform: "uppercase" }}>{label}</Text>
      <Text style={{ color: tone ? c[tone] : c.text, fontSize: 30, fontWeight: "800", marginTop: 4 }}>{value}</Text>
    </Pressable>
  );
}

/** Mail intake, the same card as the website's Dashboard: are the mailboxes being read, what came
 *  in today, and mails that did not become a job. */
function MailCard({ m }: { m: MailIntake }) {
  const c = useColors();
  const tone = m.status === "down" ? "red" : m.status === "warn" ? "amber" : "green";
  return (
    <Card tone={tone}>
      <Text style={[s.h2, { color: c[tone] }]}>
        {m.status === "ok" ? "✓ Mail intake OK" : m.status === "down" ? "✕ Mail intake stopped" : "! Mail intake needs a look"}
      </Text>
      <Text style={{ color: c.sub, fontSize: 12, marginTop: 4 }}>
        Last read {m.last_cycle_at ? `${when(m.last_cycle_at)} · ${agoIso(m.last_cycle_at)}` : "—"}
        {m.last_cycle_stale ? " (late)" : ""} · Mailboxes {m.mailboxes_ok}/{m.mailboxes_total} OK
      </Text>
      {m.mailbox_errors.map((e, i) => <Text key={i} style={{ color: c.red, marginTop: 4 }}>{e}</Text>)}
      <Text style={{ color: c.text, marginTop: 8 }}>
        Today: {m.today_received} mail{m.today_received === 1 ? "" : "s"} · {m.today_jobs} job{m.today_jobs === 1 ? "" : "s"}
      </Text>
      {m.today_not_jobs.length > 0 && (
        <View style={[s.row, { flexWrap: "wrap", marginTop: 6 }]}>
          {m.today_not_jobs.map((n) => <Chip key={n.key} label={`${n.label}: ${n.count}`} tone="amber" />)}
        </View>
      )}
      {m.waiting_route > 0 && (
        <Text style={{ color: c.amber, marginTop: 6 }}>
          {m.waiting_route} waiting for a Shipment Type{m.waiting_route_since ? ` since ${when(m.waiting_route_since)}` : ""}
        </Text>
      )}
      {m.held_duplicates > 0 && (
        <Text style={{ color: c.amber, marginTop: 4 }}>{m.held_duplicates} duplicate mail{m.held_duplicates === 1 ? "" : "s"} held</Text>
      )}
      {m.recent_problems.slice(0, 3).map((p, i) => (
        <View key={i} style={{ marginTop: 8 }}>
          <Text style={{ color: c.text, fontWeight: "600" }} numberOfLines={1}>{p.subject || "(no subject)"}</Text>
          <Text style={{ color: c.sub, fontSize: 12 }} numberOfLines={2}>{p.reason}{p.note ? ` - ${p.note}` : ""} · {agoIso(p.at)}</Text>
        </View>
      ))}
    </Card>
  );
}

export default function HomeScreen() {
  const c = useColors();
  const { email, server, pushProblem, signOut } = useAuth();
  const { data, error, refreshing, reload } = useLoad<Home>("/support/app/home");
  const mail = useLoad<MailIntake>("/support/mail-intake");
  const h = data?.health;
  const allOk = h && h.problems.length === 0;
  const tone = !h ? undefined : h.status === "down" ? "red" : allOk ? "green" : "amber";

  return (
    <ScrollView contentContainerStyle={{ padding: 16 }}
      refreshControl={<RefreshControl refreshing={refreshing} onRefresh={() => { reload(); mail.reload(); }} tintColor={c.brand} />}>
      <ErrorLine text={error} />
      {h && (
        <Card tone={tone}>
          <Text style={[s.h2, { color: c[tone ?? "green"] }]}>
            {allOk ? "✓ All systems OK" : h.status === "down" ? `✕ ${h.down} system${h.down > 1 ? "s" : ""} DOWN` : "! Needs a look"}
          </Text>
          {h.problems.map((p) => (
            <View key={p.key} style={{ marginTop: 8 }}>
              <Text style={{ color: c.text, fontWeight: "700" }}>{p.label} · {p.status === "down" ? "Down" : "Warning"}</Text>
              <Text style={{ color: c.sub, marginTop: 2 }}>{p.detail}</Text>
            </View>
          ))}
          <Text style={{ color: c.sub, fontSize: 12, marginTop: 8 }}>Checked {when(h.checked_at)}</Text>
        </Card>
      )}

      {data && (
        <>
          <Text style={[s.h2, { color: c.text, marginVertical: 8 }]}>Today</Text>
          <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 10, marginBottom: 14 }}>
            <Tile label="Failed" value={data.today.failed} tone={data.today.failed ? "red" : undefined}
              onPress={() => router.push("/issues")} />
            <Tile label="Delayed" value={data.today.delayed} tone={data.today.delayed ? "amber" : undefined} />
            <Tile label="Stuck in AI" value={data.stuck_in_ai} tone={data.stuck_in_ai ? "amber" : undefined}
              onPress={() => router.push("/issues")} />
            <Tile label="Sent to ERP" value={data.today.submitted} tone="green" />
            <Tile label="Total jobs" value={data.today.total_jobs} />
            <Tile label="Pages" value={data.today.pages} />
          </View>

          <Pressable onPress={() => router.push("/issues")}>
            <Card tone={data.open_problems ? "red" : "green"}>
              <Text style={[s.h2, { color: c.text }]}>
                {data.open_problems ? `${data.open_problems} open problem${data.open_problems > 1 ? "s" : ""} →` : "No open problems"}
              </Text>
              <View style={[s.row, { flexWrap: "wrap", marginTop: 8 }]}>
                {Object.entries(data.open_by_kind).map(([k, n]) => (
                  <Chip key={k} label={`${KIND_LABEL[k] ?? k}: ${n}`} tone={k === "erp_failed" ? "red" : "amber"} />
                ))}
              </View>
            </Card>
          </Pressable>

          {mail.data && <MailCard m={mail.data} />}

          <Text style={[s.h2, { color: c.text, marginVertical: 8 }]}>Latest alerts</Text>
          {data.alerts.length === 0 && <Text style={{ color: c.sub, marginBottom: 12 }}>No alerts.</Text>}
          {data.alerts.map((a) => (
            <Card key={a.id}>
              <Text style={{ color: c.text }}>{a.text}</Text>
              <Text style={{ color: c.sub, fontSize: 12, marginTop: 4 }}>{when(a.at)} · {agoIso(a.at)}</Text>
            </Card>
          ))}
        </>
      )}

      {pushProblem && (
        <Card tone="amber"><Text style={{ color: c.amber }}>Alerts: {pushProblem}</Text></Card>
      )}
      <View style={{ marginTop: 16, alignItems: "center", gap: 6 }}>
        <Text style={{ color: c.sub, fontSize: 12 }}>{email} · {server.replace(/^https?:\/\//, "")}</Text>
        <Text style={{ color: c.sub, fontSize: 11 }}>Build {BUILD_LABEL}</Text>
        <Pressable onPress={signOut} hitSlop={10}>
          <Text style={{ color: c.red, fontWeight: "700" }}>Log out</Text>
        </Pressable>
      </View>
    </ScrollView>
  );
}
