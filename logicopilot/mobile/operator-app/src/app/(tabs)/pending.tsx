// Pending - what waits too long, stage by stage; a stage opens its jobs, the longest waiting first.
import { useState } from "react";
import { Pressable, Text, View } from "react-native";

import { openStage } from "../../lib/ClearanceScreen";
import { clearancePath, useManager, type Clearance } from "../../lib/manager";
import { Groups, Icon, LATE, Nothing, Page, Panel, Pickers, Pill, Segments, place, title } from "../../lib/managerUi";
import { shortClient, useColors } from "../../lib/ui";
import { useLoad } from "../../lib/useLoad";

export default function PendingScreen() {
  const c = useColors();
  const { pick, setPick } = useManager();
  const [show, setShow] = useState<"late" | "all">("late");
  const { data, error, refreshing, reload } = useLoad<Clearance>(clearancePath(pick));
  const late = show === "late";
  const rows = (data?.stages ?? []).filter((x) => (late ? x.late : x.open));

  return (
    <Page title="Pending" sub={data?.stream ? `${title(data, "")} · ${place(data)} · ${data.late} of ${data.open} open jobs are late` : " "}
      error={error} refreshing={refreshing} onRefresh={reload}
      head={<><Pickers data={data} />{!!data?.stages.length && <Segments items={[{ key: "late", label: "Late only" }, { key: "all", label: "All open" }]} value={show} onChange={setShow} />}</>}>
      {data && !data.streams.length && <Nothing data={data} />}
      {data && <Groups title="Pick a shipment type" rows={data.by_stream} onPick={(x) => setPick({ stream: x, branch: data.branch })} />}
      {data && data.streams.length > 0 && !data.by_stream.length && !rows.length && (
        <Panel><Text style={{ color: c.sub, fontSize: 15 }}>{late ? "Nothing is late." : "No open jobs."}</Text></Panel>
      )}
      {data && rows.map((x) => {
        const edge = !x.late ? "#10B981" : x.oldest > x.limit * 3 ? "#E11D48" : "#F09035";
        return (
          <Pressable key={x.key} onPress={() => openStage(data, x, late)} accessibilityRole="button"
            style={{ backgroundColor: c.card, borderRadius: 16, borderLeftWidth: 5, borderLeftColor: edge, padding: 14, marginBottom: 10,
              flexDirection: "row", alignItems: "center", gap: 10, elevation: 2 }}>
            <View style={{ flex: 1 }}>
              <Text style={{ color: c.text, fontSize: 16, fontWeight: "700" }}>{x.label}</Text>
              <Text style={{ color: c.sub, fontSize: 13, marginTop: 2 }}>{x.open} open · late after {x.limit} days</Text>
              <View style={{ flexDirection: "row", alignItems: "center", gap: 5, marginTop: 5 }}>
                <Icon name={x.late ? "clock" : "check"} size={14} color={x.late ? "#8A4510" : "#047857"} />
                <Text style={{ color: x.late ? "#8A4510" : "#047857", fontSize: 13, fontWeight: "600" }}>{x.late ? `Oldest ${x.oldest} days` : "Nothing late"}</Text>
              </View>
            </View>
            <View style={{ alignItems: "center" }}>
              <Text style={{ color: late ? LATE.ink : c.text, fontSize: 28, fontWeight: "800" }}>{late ? x.late : x.open}</Text>
              <Text style={{ color: c.sub, fontSize: 12, fontWeight: "600" }}>{late ? "late" : "open"}</Text>
            </View>
            <Icon name="next" size={20} color={c.sub} />
          </Pressable>
        );
      })}
      {data && data.clients.length > 0 && (
        <Panel>
          <Text style={{ color: c.text, fontSize: 17, fontWeight: "800", marginBottom: 4 }}>Clients with the most late</Text>
          {data.clients.map((x) => (
            <View key={x.name} style={{ flexDirection: "row", alignItems: "center", gap: 8, paddingVertical: 9, borderTopWidth: 1, borderTopColor: c.line }}>
              <Text numberOfLines={1} style={{ flex: 1, color: c.text, fontSize: 15, fontWeight: "600" }}>{shortClient(x.name)}</Text>
              <Pill text={`${x.late} late`} {...LATE} />
            </View>
          ))}
        </Panel>
      )}
    </Page>
  );
}
