// Home (Cargora AI app): today at a glance for the jobs I follow (mine + My work), each number opens
// its list in Jobs; what I follow (opens My work); Help. A manager sees the whole company and the jobs
// with no owner - or, where the managers' screens are on, opens on Clearance.
import { router } from "expo-router";
import { Pressable, RefreshControl, ScrollView, Text, View } from "react-native";

import { BUILD_LABEL } from "../../lib/api";
import { useAuth } from "../../lib/auth";
import { ClearanceScreen } from "../../lib/ClearanceScreen";
import { useManager } from "../../lib/manager";
import { shade, usePortalColour } from "../../lib/portalColour";
import type { Todo } from "../../lib/types";
import { Card, ErrorLine, IconBox, s, useColors } from "../../lib/ui";
import { useLoad } from "../../lib/useLoad";

type Tone = "red" | "amber" | "green" | "blue";

function Tile({ label, glyph, value, tone, onPress }: {
  label: string; glyph: string; value: number; tone: Tone; onPress?: () => void;
}) {
  const c = useColors();
  const on = value > 0 && (tone === "red" || tone === "amber");
  return (
    <Pressable onPress={onPress} disabled={!onPress}
      style={{ flexBasis: "47%", flexGrow: 1, backgroundColor: on ? c[`${tone}Soft` as const] : c.card,
        borderColor: on ? c[tone] + "44" : c.line, borderWidth: 1, borderRadius: 16, padding: 16, gap: 8 }}>
      <View style={[s.row, { justifyContent: "space-between" }]}>
        <IconBox glyph={glyph} tone={tone} size={36} />
        <Text style={{ color: on ? c[tone] : c.text, fontSize: 28, fontWeight: "800" }}>{value}</Text>
      </View>
      <Text style={{ color: c.sub, fontSize: 13, fontWeight: "700" }}>{label}</Text>
    </Pressable>
  );
}

function picks(w: Todo["my_work"]): string {
  if (!w) return "";
  const part = (xs: string[], all: string) => (xs.length ? xs.join(", ") : all);
  return [part(w.streams, "All Shipment Types"), part(w.branches, "all branches"), part(w.clients, "all clients")].join(" · ");
}

export default function FirstScreen() {
  return useManager().on ? <ClearanceScreen /> : <HomeScreen />;
}

function HomeScreen() {
  const c = useColors();
  const portal = usePortalColour();
  const { email, server, pushProblem, signOut } = useAuth();
  const { data, error, refreshing, reload } = useLoad<Todo>("/operator/app/todo");
  const t = data?.today;
  const jobs = (tab: string) => () => router.push({ pathname: "/jobs", params: { tab } });

  return (
    <ScrollView contentContainerStyle={{ paddingBottom: 32 }}
      refreshControl={<RefreshControl refreshing={refreshing} onRefresh={reload} tintColor={c.brand} />}>
      {/* The navy band continues the header: greeting and the one number that matters most. */}
      <View style={{ backgroundColor: portal, paddingHorizontal: 16, paddingTop: 8, paddingBottom: 24,
        borderBottomLeftRadius: 24, borderBottomRightRadius: 24 }}>
        <Text style={{ color: "#FFFFFF", fontSize: 22, fontWeight: "800" }}>
          Hello{data?.name ? `, ${data.name.split(" ")[0]}` : ""} 👋
        </Text>
        <Text style={{ color: "rgba(255,255,255,0.8)", marginTop: 4 }}>
          {t ? (t.todo ? `${t.todo} checklist${t.todo > 1 ? "s" : ""} to send` : "All checklists sent") : " "}
          {t && t.needs_you ? ` · ${t.needs_you} need${t.needs_you > 1 ? "" : "s"} you` : ""}
        </Text>
      </View>

      <View style={{ padding: 16 }}>
        <ErrorLine text={error} />
        <Text style={[s.h2, { color: c.text, marginBottom: 10 }]}>Today</Text>
        <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 10, marginBottom: 16 }}>
          <Tile label="Need you" glyph="!" tone="red" value={t?.needs_you ?? 0} onPress={jobs("failed")} />
          <Tile label="Checklists to send" glyph="✓" tone="amber" value={t?.todo ?? 0} onPress={jobs("submitted")} />
          <Tile label="On the way" glyph="➜" tone="blue" value={t?.on_the_way ?? 0} onPress={jobs("review")} />
          <Tile label="Checklists sent" glyph="✓" tone="green" value={t?.sent_today ?? 0} onPress={jobs("sent")} />
          <Tile label="Came in today" glyph="✉" tone="blue" value={t?.received ?? 0} />
          <Tile label="Into the ERP today" glyph="▤" tone="green" value={t?.in_erp ?? 0} />
          {data?.sees_all && <Tile label="No owner (24 h)" glyph="?" tone="amber" value={t?.no_owner ?? 0} />}
        </View>

        {data?.sees_all && (data.gaps?.length ?? 0) > 0 && (
          <Pressable onPress={() => router.push("/mywork")}>
            <Card tone="amber">
              <Text style={{ color: c.amber, fontWeight: "800", fontSize: 16 }}>Nobody follows</Text>
              {data.gaps!.slice(0, 4).map((g) => (
                <Text key={`${g.stream}-${g.branch}`} style={{ color: c.text, marginTop: 4 }}>
                  {g.stream}{g.branch ? ` · ${g.branch}` : ""}{g.partly ? " (only some clients)" : ""}
                </Text>
              ))}
              {data.gaps!.length > 4 && <Text style={{ color: c.sub, marginTop: 4 }}>+{data.gaps!.length - 4} more</Text>}
              <Text style={{ color: c.brand, fontWeight: "700", marginTop: 8 }}>See the team ›</Text>
            </Card>
          </Pressable>
        )}

        <Pressable onPress={() => router.push("/mywork")}>
          <Card>
            <View style={[s.row, { alignItems: "flex-start" }]}>
              <IconBox glyph="◎" tone="blue" size={40} />
              <View style={{ flex: 1 }}>
                <Text style={{ color: c.text, fontWeight: "800", fontSize: 16 }}>My work</Text>
                <Text style={{ color: c.sub, marginTop: 4 }}>
                  {data?.sees_all ? "You see the whole company's jobs. See what each operator follows." : data?.my_work ? picks(data.my_work) : " "}
                </Text>
                <Text style={{ color: c.brand, fontWeight: "700", marginTop: 8 }}>
                  {data?.sees_all ? "Team ›" : data?.my_work?.chosen ? "Change ›" : "Pick what you work on ›"}
                </Text>
              </View>
            </View>
          </Card>
        </Pressable>

        <Pressable onPress={() => router.push("/help")}>
          <View style={[s.card, { flexDirection: "row", gap: 12, alignItems: "center", backgroundColor: shade(portal, 0.9),
            borderColor: shade(portal, 0.75) }]}>
            <IconBox glyph="?" tone="blue" size={40} />
            <View style={{ flex: 1 }}>
              <Text style={{ color: c.text, fontWeight: "800", fontSize: 16 }}>Need help from Cargora?</Text>
              <Text style={{ color: c.sub, marginTop: 4 }}>Something wrong or stuck? Speak or type - English or Tamil.</Text>
            </View>
            <Text style={{ color: c.sub, fontSize: 22 }}>›</Text>
          </View>
        </Pressable>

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
      </View>
    </ScrollView>
  );
}
