// Sales > Outreach (2026-12-23, "Final Menu & Goals" 4): generate more opportunities. A big + Add New Lead,
// today's batch of never-called New leads (Call / WhatsApp / Skip - Ready ERP first, how many a day set by the
// Sales admin), leads going cold, and every New lead (search). After a call the sheet asks the jobs a month
// (job volume) and the next step - Demo books it, and the lead moves to the Demo tab. GET /sales/today.
import { router } from "expo-router";
import { useState } from "react";
import { Pressable, RefreshControl, ScrollView, Text, View } from "react-native";

import { api } from "../../lib/api";
import { usePortalColour } from "../../lib/portalColour";
import type { TodayData } from "../../lib/sales";
import { LeadRow, NewLeadCard } from "../../lib/salesCards";
import { Button, Empty, ErrorLine, Icon, Section, T, s, useColors } from "../../lib/ui";
import { useLoad } from "../../lib/useLoad";

const NEW_SHOWN = 5;

export default function OutreachTab() {
  const c = useColors();
  const portal = usePortalColour();
  const { data, error, refreshing, reload } = useLoad<TodayData>("/sales/today");
  const [skipping, setSkipping] = useState<string | null>(null);
  const [skipErr, setSkipErr] = useState<string | null>(null);
  const [allNew, setAllNew] = useState(false);
  const fresh = data?.new_leads ?? [];
  const shownNew = allNew ? fresh : fresh.slice(0, NEW_SHOWN);
  const skip = async (pickId: string) => {
    setSkipping(pickId); setSkipErr(null);
    try { await api(`/sales/today/picks/${pickId}/skip`, { method: "POST" }); reload(); }
    catch (e) { setSkipErr((e as Error).message); }
    finally { setSkipping(null); }
  };

  return (
    <ScrollView style={{ backgroundColor: c.bg }} contentContainerStyle={{ padding: 16, paddingBottom: 32 }}
      refreshControl={<RefreshControl refreshing={refreshing} onRefresh={reload} tintColor={c.brand} />}>
      <Pressable onPress={() => router.push("/sales/add")} accessibilityRole="button" accessibilityLabel="Add New Lead"
        style={({ pressed }) => ({ backgroundColor: portal, borderRadius: 20, paddingVertical: 20, paddingHorizontal: 24,
          flexDirection: "row", alignItems: "center", gap: 16, opacity: pressed ? 0.9 : 1,
          shadowColor: c.shadow, shadowOpacity: 0.2, shadowRadius: 12, shadowOffset: { width: 0, height: 6 }, elevation: 4 })}>
        <View style={{ width: 48, height: 48, borderRadius: 24, backgroundColor: "rgba(255,255,255,0.22)", alignItems: "center", justifyContent: "center" }}>
          <Icon name="add" size={32} color="#FFFFFF" />
        </View>
        <View style={{ flex: 1 }}>
          <Text style={{ color: "#FFFFFF", fontSize: T.title, fontWeight: "700" }}>Add New Lead</Text>
          <Text style={{ color: "rgba(255,255,255,0.85)", fontSize: T.caption, marginTop: 2 }}>Type it in or scan a visiting card</Text>
        </View>
        <Icon name="chevron-forward" size={20} color="#FFFFFF" />
      </Pressable>
      <ErrorLine text={error} />

      {data ? <Section title={`New leads to call today · ${data.new_batch.done} of ${data.new_batch.target} done`} /> : null}
      <ErrorLine text={skipErr} />
      {shownNew.map((l) => <NewLeadCard key={l.pick_id} l={l} onSkip={() => void skip(l.pick_id)} skipping={skipping === l.pick_id} />)}
      {fresh.length > shownNew.length ? (
        <View style={[s.row, { justifyContent: "center", marginTop: 4 }]}>
          <Button kind="secondary" icon="chevron-down" label={`${fresh.length - shownNew.length} more today`} onPress={() => setAllNew(true)} />
        </View>
      ) : null}
      {fresh.length ? (
        <Text style={{ color: c.sub, fontSize: T.caption, textAlign: "center", marginTop: 8 }}>
          Introduce Cargora, ask their ERP and jobs a month. Interested? Book a demo. Skip puts a lead back for the team.
        </Text>
      ) : data && data.new_batch.done >= data.new_batch.target && data.new_batch.target ? (
        <Empty icon="trophy-outline" text={`All ${data.new_batch.target} new leads called today`} hint="A fresh batch comes tomorrow." />
      ) : data ? (
        <Empty icon="sparkles-outline" text="No new lead to call" hint="Add one above, or ask the Sales admin to import a list." />
      ) : null}

      {data?.cold.length ? <Section title={`Going cold${data.counts.cold > data.cold.length ? ` · best ${data.cold.length} of ${data.counts.cold}` : ""}`} /> : null}
      {data?.cold.map((l) => (
        <LeadRow key={l.id} l={l} line={l.cold_days != null ? `Last spoke ${l.cold_days} days ago` : "Never spoken to"} />
      ))}

      <View style={[s.row, { justifyContent: "center", marginTop: 24 }]}>
        <Button kind="secondary" icon="search" label="All New leads" onPress={() => router.push("/sales/search?stage=new")} />
      </View>
    </ScrollView>
  );
}
