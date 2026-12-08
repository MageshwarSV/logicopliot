import { router, useLocalSearchParams } from "expo-router";
import { useState } from "react";
import { FlatList, Linking, Pressable, RefreshControl, Text, View } from "react-native";

import { webUrl } from "../../lib/api";
import type { ShipmentItem, Shipments } from "../../lib/types";
import { BE_LABEL, Card, Chip, Empty, ErrorLine, SearchBox, agoIso, day, s, shortClient, useColors } from "../../lib/ui";
import { useLoad } from "../../lib/useLoad";

const GROUPS: { key: string; label: string }[] = [
  { key: "", label: "All" },
  { key: "no_be", label: "No BE" },
  { key: "attention", label: "Needs a look" },
  { key: "igm", label: "IGM" },
  { key: "inward", label: "Inward" },
  { key: "port", label: "Port" },
  { key: "cfs", label: "CFS" },
];
const STAGE: Record<string, string> = {
  NEW: "Waiting for IGM", WAIT_IGM: "Waiting for IGM", WAIT_INWARD: "IGM filed, waiting for inward",
  WAIT_PORT_IN: "Waiting to enter the port", WAIT_PORT_OUT: "At the port", WAIT_CFS_IN: "Left the port",
  WAIT_CFS_OUT: "At the CFS", STOPPED: "Tracking stopped",
};

function Row({ r }: { r: ShipmentItem }) {
  const c = useColors();
  return (
    <Pressable onPress={() => Linking.openURL(webUrl(`/tracking?id=${r.id}`))}>
      <Card tone={r.needs_be ? "red" : r.group === "attention" ? "amber" : undefined}>
        <View style={[s.row, { justifyContent: "space-between" }]}>
          <Text style={{ color: c.text, fontSize: 16, fontWeight: "800", flexShrink: 1 }}>{r.erp_job_no || r.hbl_no || r.mbl_no}</Text>
          <View style={s.row}>
            {r.needs_be && <Chip label="No BE" tone="red" />}
            <Text style={{ color: c.sub, fontSize: 22 }}>›</Text>
          </View>
        </View>
        {!!r.party_name && <Text style={{ color: c.text, marginTop: 2, fontWeight: "600" }} numberOfLines={1}>{shortClient(r.party_name)}</Text>}
        <Text style={{ color: c.brand, marginTop: 4, fontWeight: "700" }}>{STAGE[r.stage] ?? r.stage}</Text>
        {!!r.igm_no && (
          <Text style={{ color: c.sub, marginTop: 2 }}>
            ▤  IGM {r.igm_no} · {day(r.igm_date)}{r.line_no ? ` · line ${r.line_no}` : ""}
          </Text>
        )}
        {!r.igm_no && r.eta && <Text style={{ color: c.sub, marginTop: 2 }}>ETA {day(r.eta)}</Text>}
        {!!r.be_no && (
          <Text style={{ color: c.sub, marginTop: 2 }}>
            ▤  BE {r.be_no}{r.be_status ? ` · ${BE_LABEL[r.be_status] ?? r.be_status}` : ""}
          </Text>
        )}
        {!!r.erp_status && <Text style={{ color: c.sub, marginTop: 2, fontSize: 12 }}>ERP: {r.erp_status}</Text>}
        {r.containers.length > 0 && (
          <Text style={{ color: c.sub, marginTop: 2, fontSize: 12 }} numberOfLines={1}>▦  {r.containers.join(", ")}</Text>
        )}
        {r.last_checked_at && <Text style={{ color: c.sub, marginTop: 4, fontSize: 11 }}>Checked {agoIso(r.last_checked_at)}</Text>}
      </Card>
    </Pressable>
  );
}

export default function ShipmentsScreen() {
  const c = useColors();
  const params = useLocalSearchParams<{ group?: string }>();
  const group = params.group ?? "";
  const [q, setQ] = useState("");
  const [search, setSearch] = useState("");
  const path = `/operator/app/shipments?group=${encodeURIComponent(group)}&q=${encodeURIComponent(search)}`;
  const { data, error, refreshing, reload } = useLoad<Shipments>(path);

  return (
    <View style={{ flex: 1 }}>
      <View style={{ padding: 12, paddingBottom: 4 }}>
        <SearchBox value={q} onChangeText={(v) => { setQ(v); if (!v) setSearch(""); }} onSubmit={() => setSearch(q.trim())} caps
          placeholder="Job no., BL, container, IGM, BE" />
        <View style={[s.row, { flexWrap: "wrap", marginTop: 10 }]}>
          {GROUPS.map((g) => (
            <Chip key={g.key || "all"} label={g.label} tone="brand" active={group === g.key}
              onPress={() => router.setParams({ group: g.key })} />
          ))}
        </View>
      </View>
      <ErrorLine text={error} />
      <FlatList
        data={data?.items ?? []}
        keyExtractor={(r) => r.id}
        renderItem={({ item }) => <Row r={item} />}
        contentContainerStyle={{ padding: 12 }}
        refreshControl={<RefreshControl refreshing={refreshing} onRefresh={reload} tintColor={c.brand} />}
        ListEmptyComponent={data ? (
          <Empty text={data.tracking_on ? "No shipments here." : "Container tracking is not switched on for your company yet."} />
        ) : null}
        ListHeaderComponent={data && data.total > data.items.length ? (
          <Text style={{ color: c.sub, marginBottom: 8 }}>Showing {data.items.length} of {data.total} - search to narrow down.</Text>
        ) : null}
      />
    </View>
  );
}
