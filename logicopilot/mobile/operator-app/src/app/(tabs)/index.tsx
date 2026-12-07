import { router } from "expo-router";
import { Linking, Pressable, RefreshControl, ScrollView, Text, View } from "react-native";

import { BUILD_LABEL, webUrl } from "../../lib/api";
import { useAuth } from "../../lib/auth";
import type { Counts, Home } from "../../lib/types";
import { Card, Chip, ErrorLine, KIND_LABEL, KIND_TONE, agoIso, s, useColors, when } from "../../lib/ui";
import { useLoad } from "../../lib/useLoad";

type Tone = "red" | "amber" | "green" | "blue";
const TILES: { key: keyof Counts; label: string; tone?: Tone }[] = [
  { key: "no_be", label: "Arrived, no BE", tone: "red" },
  { key: "attention", label: "Needs a look", tone: "amber" },
  { key: "igm", label: "Waiting for IGM" },
  { key: "inward", label: "Waiting for inward" },
  { key: "port", label: "At the port" },
  { key: "cfs", label: "At the CFS" },
];

function Tile({ label, value, tone, onPress }: { label: string; value: number; tone?: Tone; onPress: () => void }) {
  const c = useColors();
  const on = tone && value > 0;
  return (
    <Pressable onPress={onPress}
      style={{ flexBasis: "47%", flexGrow: 1, backgroundColor: on ? c[`${tone}Soft` as const] : c.card,
        borderColor: on ? c[tone] + "55" : c.line, borderWidth: 1, borderRadius: 14, padding: 14 }}>
      <Text style={{ color: c.sub, fontSize: 12, fontWeight: "600", textTransform: "uppercase" }}>{label}</Text>
      <Text style={{ color: on ? c[tone] : c.text, fontSize: 30, fontWeight: "800", marginTop: 4 }}>{value}</Text>
    </Pressable>
  );
}

export default function HomeScreen() {
  const c = useColors();
  const { email, server, pushProblem, signOut } = useAuth();
  const { data, error, refreshing, reload } = useLoad<Home>("/operator/app/home");

  return (
    <ScrollView contentContainerStyle={{ padding: 16 }}
      refreshControl={<RefreshControl refreshing={refreshing} onRefresh={reload} tintColor={c.brand} />}>
      <ErrorLine text={error} />
      {data && !data.tracking_on && (
        <Card tone="amber"><Text style={{ color: c.amber }}>Container tracking is not switched on for your company yet.</Text></Card>
      )}
      {data && data.tracking_on && (
        <>
          <Text style={[s.h1, { color: c.text }]}>Hello, {data.name.split(" ")[0]}</Text>
          <Text style={{ color: c.sub, marginBottom: 12 }}>
            {data.sees_all ? `All ${data.total} shipments being tracked` : `${data.total} of your shipments being tracked`}
          </Text>
          <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 10, marginBottom: 14 }}>
            {TILES.map((t) => (
              <Tile key={t.key} label={t.label} value={data.counts[t.key]} tone={t.tone}
                onPress={() => router.push({ pathname: "/shipments", params: { group: t.key } })} />
            ))}
          </View>

          <Text style={[s.h2, { color: c.text, marginVertical: 8 }]}>Latest alerts</Text>
          {data.alerts.length === 0 && <Text style={{ color: c.sub, marginBottom: 12 }}>No alerts yet.</Text>}
          {data.alerts.map((a) => (
            <Pressable key={a.id} disabled={!a.shipment_id}
              onPress={() => a.shipment_id && Linking.openURL(webUrl(`/tracking?id=${a.shipment_id}`))}>
              <Card>
                <View style={[s.row, { marginBottom: 6 }]}>
                  <Chip label={KIND_LABEL[a.kind] ?? a.kind} tone={KIND_TONE[a.kind]} />
                </View>
                <Text style={{ color: c.text, fontWeight: "700" }}>{a.title}</Text>
                <Text style={{ color: c.text, marginTop: 2 }}>{a.body}</Text>
                <Text style={{ color: c.sub, fontSize: 12, marginTop: 4 }}>{when(a.at)} · {agoIso(a.at)}</Text>
              </Card>
            </Pressable>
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
