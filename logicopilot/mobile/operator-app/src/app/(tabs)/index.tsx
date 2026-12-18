import { router } from "expo-router";
import { Linking, Pressable, RefreshControl, ScrollView, Text, View } from "react-native";

import { BUILD_LABEL, webUrl } from "../../lib/api";
import { useAuth } from "../../lib/auth";
import type { Counts, Home } from "../../lib/types";
import { Card, Chip, ErrorLine, IconBox, KIND_LABEL, KIND_TONE, agoIso, s, useColors, when } from "../../lib/ui";
import { useLoad } from "../../lib/useLoad";

type Tone = "red" | "amber" | "green" | "blue";
const TILES: { key: keyof Counts; label: string; glyph: string; tone?: Tone }[] = [
  { key: "no_be", label: "Arrived,\nno BE", glyph: "!", tone: "red" },
  { key: "attention", label: "Needs\na look", glyph: "⚠", tone: "amber" },
  { key: "igm", label: "Waiting\nfor IGM", glyph: "▤" },
  { key: "inward", label: "Waiting\nfor inward", glyph: "⇥" },
  { key: "port", label: "At the\nport", glyph: "⚓" },
  { key: "cfs", label: "At the\nCFS", glyph: "▦" },
];

function Tile({ label, glyph, value, tone, onPress }: { label: string; glyph: string; value: number; tone?: Tone; onPress: () => void }) {
  const c = useColors();
  const on = tone && value > 0;
  return (
    <Pressable onPress={onPress}
      style={{ flexBasis: "47%", flexGrow: 1, backgroundColor: on ? c[`${tone}Soft` as const] : c.card,
        borderColor: on ? c[tone] + "44" : c.line, borderWidth: 1, borderRadius: 16, padding: 14,
        flexDirection: "row", alignItems: "center", gap: 10 }}>
      <IconBox glyph={glyph} tone={on ? tone : "blue"} size={38} />
      <Text style={{ color: c.text, fontSize: 13, fontWeight: "700", flex: 1 }}>{label}</Text>
      <Text style={{ color: on ? c[tone] : c.brand, fontSize: 28, fontWeight: "800" }}>{value}</Text>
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
        // Container tracking is stopped (Dec 2026): Home points to Help until the new Home (step 2).
        <Pressable onPress={() => router.push("/help")}>
          <Card>
            <View style={[s.row, { alignItems: "flex-start" }]}>
              <IconBox glyph="?" tone="blue" size={40} />
              <View style={{ flex: 1 }}>
                <Text style={{ color: c.text, fontWeight: "800", fontSize: 16 }}>Need help from Cargora?</Text>
                <Text style={{ color: c.sub, marginTop: 4 }}>
                  Something wrong or stuck? Tell our support team - speak or type, in English or Tamil.
                </Text>
                <Text style={{ color: c.brand, fontWeight: "700", marginTop: 8 }}>Open Help ›</Text>
              </View>
            </View>
          </Card>
        </Pressable>
      )}
      {data && data.tracking_on && (
        <>
          <Text style={[s.h1, { color: c.text }]}>Hello, {data.name.split(" ")[0]} 👋</Text>
          <Text style={{ color: c.sub, marginBottom: 12 }}>
            {data.sees_all ? `All ${data.total} shipments being tracked` : `${data.total} of your shipments being tracked`}
          </Text>
          <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 10, marginBottom: 14 }}>
            {TILES.map((t) => (
              <Tile key={t.key} label={t.label} glyph={t.glyph} value={data.counts[t.key]} tone={t.tone}
                onPress={() => router.push({ pathname: "/shipments", params: { group: t.key } })} />
            ))}
          </View>

          <View style={[s.row, { justifyContent: "space-between", marginVertical: 8 }]}>
            <Text style={[s.h2, { color: c.text }]}>Latest alerts</Text>
            <Text onPress={() => router.push("/shipments")} style={{ color: c.brand, fontWeight: "700" }}>See all</Text>
          </View>
          {data.alerts.length === 0 && <Text style={{ color: c.sub, marginBottom: 12 }}>No alerts yet.</Text>}
          {data.alerts.map((a) => (
            <Pressable key={a.id} disabled={!a.shipment_id}
              onPress={() => a.shipment_id && Linking.openURL(webUrl(`/tracking?id=${a.shipment_id}`))}>
              <Card>
                <View style={[s.row, { marginBottom: 6 }]}>
                  <Chip label={KIND_LABEL[a.kind] ?? a.kind} tone={KIND_TONE[a.kind]} />
                </View>
                <View style={[s.row, { alignItems: "flex-start" }]}>
                  <View style={{ flex: 1 }}>
                    <Text style={{ color: c.text, fontWeight: "800", fontSize: 15 }}>{a.title}</Text>
                    <Text style={{ color: c.text, marginTop: 2 }}>{a.body}</Text>
                    <Text style={{ color: c.sub, fontSize: 12, marginTop: 4 }}>{when(a.at)} · {agoIso(a.at)}</Text>
                  </View>
                  {!!a.shipment_id && <Text style={{ color: c.sub, fontSize: 22 }}>›</Text>}
                </View>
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
