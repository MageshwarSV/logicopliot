// Clearance - a manager's first screen: open jobs of every month, new ones, where the open ones stand,
// and this month's milestones. Numbers from the ERP's job list (backend app/core/manager_desk.py).
import { router } from "expo-router";
import { Pressable, Text, View } from "react-native";

import { BUILD_LABEL } from "./api";
import { useAuth } from "./auth";
import { clearancePath, useManager, type Clearance } from "./manager";
import { Groups, Icon, LATE, Nothing, Page, Panel, Pickers, STEP_COLOURS, place, title } from "./managerUi";
import { day, s, useColors, when } from "./ui";
import { useLoad } from "./useLoad";

export function openStage(d: { stream: string; branch: string }, stage: { key: string; label: string }, late: boolean) {
  router.push({ pathname: "/stage", params: { stage: stage.key, label: stage.label, stream: d.stream, branch: d.branch, late: late ? "1" : "" } });
}

function Small({ value, label, top }: { value: number; label: string; top: string }) {
  const c = useColors();
  return (
    <View style={{ flex: 1 }}>
      <Panel top={top}>
        <Text style={{ color: c.text, fontSize: 28, fontWeight: "800", textAlign: "center" }}>{value}</Text>
        <Text style={{ color: c.sub, fontSize: 13, fontWeight: "600", textAlign: "center" }}>{label}</Text>
      </Panel>
    </View>
  );
}

export function ClearanceScreen() {
  const c = useColors();
  const { email, server, pushProblem, signOut } = useAuth();
  const { pick, setPick } = useManager();
  const { data, error, refreshing, reload } = useLoad<Clearance>(clearancePath(pick));
  const most = Math.max(1, ...(data?.stages.map((x) => x.open) ?? []));

  return (
    <Page title={title(data, "Clearance")} sub={data?.stream ? `${place(data)} · ${day(new Date().toISOString())}` : " "}
      head={<Pickers data={data} />} error={error} refreshing={refreshing} onRefresh={reload}>
      {data && !data.streams.length && <Nothing data={data} />}
      {data && data.streams.length > 0 && (
        <>
          <Panel top={c.brand}>
            <View style={[s.row, { justifyContent: "space-between" }]}>
              <View style={{ flex: 1 }}>
                <Text style={{ color: c.text, fontSize: 16, fontWeight: "700" }}>Open jobs</Text>
                <Text style={{ color: c.text, fontSize: 46, lineHeight: 54, fontWeight: "800", letterSpacing: -1.5 }}>{data.open}</Text>
                <Text style={{ color: c.sub, fontSize: 13 }}>{data.earlier} from earlier months</Text>
              </View>
              <Pressable onPress={() => router.push("/pending")} accessibilityRole="button" accessibilityLabel={`${data.late} late jobs`}
                style={{ backgroundColor: data.late ? LATE.soft : c.greenSoft, borderRadius: 14, paddingHorizontal: 18, paddingVertical: 10, alignItems: "center" }}>
                <Text style={{ color: data.late ? LATE.ink : "#047857", fontSize: 28, fontWeight: "800" }}>{data.late}</Text>
                <Text style={{ color: data.late ? LATE.ink : "#047857", fontSize: 13, fontWeight: "700" }}>late</Text>
              </Pressable>
            </View>
          </Panel>
          <View style={{ flexDirection: "row", gap: 10 }}>
            <Small value={data.month} label="New this month" top={c.cyan} />
            <Small value={data.today} label="New today" top={c.cyan} />
          </View>

          <Groups title="Open jobs by shipment type" rows={data.by_stream} onPick={(x) => setPick({ stream: x, branch: data.branch })} />
          {data.by_branch.length > 1 && (
            <Groups title="Open jobs by branch" rows={data.by_branch} name={data.branch_names} onPick={(x) => setPick({ stream: data.stream, branch: x })} />
          )}
          {data.stages.length > 0 && <Panel>
            <Text style={{ color: c.text, fontSize: 17, fontWeight: "800", marginBottom: 6 }}>Where the open jobs are</Text>
            {data.stages.map((x, i) => {
              const k = STEP_COLOURS[i % STEP_COLOURS.length];
              return (
                <Pressable key={x.key} disabled={!x.open} onPress={() => openStage(data, x, false)} accessibilityRole="button"
                  style={{ flexDirection: "row", alignItems: "center", gap: 12, paddingVertical: 8 }}>
                  <View style={{ width: 40, height: 40, borderRadius: 11, backgroundColor: k.soft, alignItems: "center", justifyContent: "center" }}>
                    <Icon name={x.key} size={20} color={k.ink} />
                  </View>
                  <View style={{ flex: 1 }}>
                    <View style={{ flexDirection: "row", justifyContent: "space-between", alignItems: "center" }}>
                      <Text style={{ color: c.text, fontSize: 15, fontWeight: "600" }}>{x.label}</Text>
                      <Text style={{ color: c.text, fontSize: 19, fontWeight: "800" }}>{x.open}</Text>
                    </View>
                    <View style={{ height: 7, borderRadius: 9, backgroundColor: "#E6EBF4", marginVertical: 5, overflow: "hidden" }}>
                      <View style={{ height: 7, borderRadius: 9, backgroundColor: k.bar, width: `${Math.round((x.open / most) * 100)}%` }} />
                    </View>
                    <Text style={{ fontSize: 13, color: x.late ? LATE.ink : c.sub, fontWeight: x.late ? "700" : "400" }}>
                      {x.late ? `${x.late} late` : "Nothing late"}
                    </Text>
                  </View>
                </Pressable>
              );
            })}
          </Panel>}

          <Panel>
            <Text style={{ color: c.text, fontSize: 17, fontWeight: "800", marginBottom: 10 }}>{`This month's ${data.month} jobs`}</Text>
            <View style={{ flexDirection: "row" }}>
              {data.month_done.map((x) => (
                <View key={x.label} style={{ flex: 1, alignItems: "center" }}>
                  <Text style={{ color: c.text, fontSize: 21, fontWeight: "800" }}>{x.count}</Text>
                  <Text style={{ color: c.sub, fontSize: 13 }}>{x.label}</Text>
                </View>
              ))}
            </View>
          </Panel>
          <Text style={{ color: c.sub, fontSize: 13, textAlign: "center" }}>ERP last read {when(data.read_at)}</Text>
        </>
      )}

      {pushProblem && <Text style={{ color: c.amber, marginTop: 12, textAlign: "center" }}>Alerts: {pushProblem}</Text>}
      <View style={{ marginTop: 20, alignItems: "center", gap: 6 }}>
        <Text style={{ color: c.sub, fontSize: 12 }}>{email} · {server.replace(/^https?:\/\//, "")}</Text>
        <Text style={{ color: c.sub, fontSize: 11 }}>Build {BUILD_LABEL}</Text>
        <Pressable onPress={signOut} hitSlop={12} accessibilityRole="button">
          <Text style={{ color: c.red, fontWeight: "700", padding: 6 }}>Log out</Text>
        </Pressable>
      </View>
    </Page>
  );
}
