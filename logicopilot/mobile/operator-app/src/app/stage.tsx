// One stage of Pending / Clearance opened: its jobs, the longest waiting first. A job opens in Track.
import { Stack, router, useLocalSearchParams } from "expo-router";
import { useState } from "react";
import { Pressable, Text, View } from "react-native";

import type { PendingList } from "../lib/manager";
import { LATE, Page, Panel, Segments } from "../lib/managerUi";
import { day, shortClient, useColors } from "../lib/ui";
import { useLoad } from "../lib/useLoad";

export default function StageScreen() {
  const c = useColors();
  const p = useLocalSearchParams<{ stage: string; label: string; stream: string; branch: string; late: string }>();
  const [show, setShow] = useState<"late" | "all">(p.late ? "late" : "all");
  const { data, error, refreshing, reload } = useLoad<PendingList>(
    `/operator/app/manager/pending?stage=${encodeURIComponent(p.stage ?? "")}&stream=${encodeURIComponent(p.stream ?? "")}`
    + `&branch=${encodeURIComponent(p.branch ?? "")}&late=${show === "late"}`);
  const n = data?.total ?? 0;

  return (
    <>
      <Stack.Screen options={{ title: p.stream || "Pending" }} />
      <Page title={p.label || data?.label || ""} sub={data ? `${n} ${show === "late" ? "late" : "open"} · longest waiting first` : " "}
        error={error} refreshing={refreshing} onRefresh={reload}
        head={<Segments items={[{ key: "late", label: "Late only" }, { key: "all", label: "All open" }]} value={show} onChange={setShow} />}>
        {data && (
          <Panel>
            {!data.items.length && <Text style={{ color: c.sub, fontSize: 15 }}>{show === "late" ? "Nothing is late here." : "No open jobs here."}</Text>}
            {data.items.map((j, i) => (
              <Pressable key={j.erp_job_no} accessibilityRole="button"
                onPress={() => router.navigate({ pathname: "/track", params: { q: j.erp_job_no } })}
                style={{ flexDirection: "row", alignItems: "center", gap: 10, paddingVertical: 10, borderTopWidth: i ? 1 : 0, borderTopColor: c.line }}>
                <View style={{ flex: 1 }}>
                  <Text numberOfLines={1} style={{ color: c.text, fontSize: 15, fontWeight: "600" }}>{shortClient(j.client) || "No client name"}</Text>
                  <Text style={{ color: c.sub, fontSize: 13, marginTop: 2 }}>{j.erp_job_no}</Text>
                  <Text style={{ color: c.sub, fontSize: 13 }}>Job date {day(j.job_date)}{j.eta ? ` · ETA ${day(j.eta)}` : ""}</Text>
                </View>
                <Text style={{ color: j.late ? LATE.ink : c.text, fontSize: 20, fontWeight: "800" }}>
                  {j.days}<Text style={{ fontSize: 12, fontWeight: "600" }}>{j.days === 1 ? " day" : " days"}</Text>
                </Text>
              </Pressable>
            ))}
            {n > data.items.length && <Text style={{ color: c.sub, fontSize: 13, paddingTop: 10 }}>The first {data.items.length} of {n} are shown.</Text>}
          </Panel>
        )}
      </Page>
    </>
  );
}
