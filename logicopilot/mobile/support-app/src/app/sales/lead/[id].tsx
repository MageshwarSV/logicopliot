// One lead: who, one-tap Call / WhatsApp / Email, Log what happened, the next follow-up, the stage
// (tap to move; Won / Lost stay on the website - they need the deal or the reason), and the history.
import { Stack, router, useLocalSearchParams } from "expo-router";
import { useState } from "react";
import { Alert, Linking, RefreshControl, ScrollView, Text, View } from "react-native";

import { api } from "../../../lib/api";
import { KIND_LABEL, OPEN_STAGES, STAGE_LABEL, STAGE_TONE, STEP_LABEL, callLead, whatsapp, type LeadFull, type Stage } from "../../../lib/sales";
import { agoOrIn } from "../../../lib/salesUi";
import { Button, Card, Chip, ErrorLine, Label, Section, T, Timeline, s, useColors, when } from "../../../lib/ui";
import { useLoad } from "../../../lib/useLoad";

export default function LeadScreen() {
  const c = useColors();
  const { id } = useLocalSearchParams<{ id: string }>();
  const { data: l, error, refreshing, reload } = useLoad<LeadFull>(`/sales/leads/${id}`);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  const move = (stage: Stage) => {
    if (!l || stage === l.stage) return;
    Alert.alert("Move the lead", `${l.company}: ${STAGE_LABEL[l.stage]} → ${STAGE_LABEL[stage]}?`, [
      { text: "Cancel", style: "cancel" },
      { text: "Move", onPress: async () => {
        setBusy(true); setErr(null);
        try { await api(`/sales/leads/${l.id}/stage`, { method: "POST", body: { stage } }); reload(); }
        catch (e) { setErr((e as Error).message); }
        finally { setBusy(false); }
      } },
    ]);
  };

  const Line = ({ label, value }: { label: string; value?: string | null }) => value ? (
    <View style={{ marginTop: 12 }}><Label text={label} /><Text style={{ color: c.text, fontSize: T.body }}>{value}</Text></View>
  ) : null;
  const nf = l?.next_followup;
  const open = l ? OPEN_STAGES.includes(l.stage) : false;

  return (
    <ScrollView style={{ backgroundColor: c.bg }} contentContainerStyle={{ padding: 16, paddingBottom: 48 }}
      refreshControl={<RefreshControl refreshing={refreshing} onRefresh={reload} tintColor={c.brand} />}>
      <Stack.Screen options={{ title: l?.company ?? "Lead" }} />
      <ErrorLine text={error || err} />
      {l && (
        <>
          <Card>
            <Text style={{ color: c.text, fontSize: T.display, fontWeight: "700" }}>{l.company}</Text>
            <Text style={{ color: c.sub, fontSize: T.body, marginTop: 4 }}>
              {[l.contact_name, l.contact_role].filter(Boolean).join(", ") || "No contact person yet"}
            </Text>
            <View style={[s.row, { flexWrap: "wrap", marginTop: 12 }]}>
              <Chip label={STAGE_LABEL[l.stage]} tone={STAGE_TONE[l.stage] ?? "brand"} />
              {l.owner_name ? <Chip icon="person" label={l.owner_name} /> : null}
            </View>
            <View style={[s.row, { marginTop: 16 }]}>
              <Button kind="secondary" icon="call" label="Call" onPress={() => callLead(l.id, l.phone, nf && new Date(nf.due_at).getTime() <= Date.now() ? nf.id : undefined)} disabled={!l.phone} />
              <Button kind="secondary" icon="logo-whatsapp" label="WhatsApp" onPress={() => whatsapp(l.phone)} disabled={!l.phone} />
            </View>
            <View style={[s.row, { marginTop: 8 }]}>
              <Button icon="create" label="Log" onPress={() => router.push(`/sales/log/${l.id}`)} disabled={!open} />
            </View>
          </Card>

          {nf ? (
            <Card tone={new Date(nf.due_at).getTime() < Date.now() ? "amber" : undefined}>
              <Label text="Next step" />
              <Text style={{ color: c.text, fontSize: T.title, fontWeight: "700" }}>
                {STEP_LABEL[nf.step] ?? KIND_LABEL[nf.kind] ?? nf.kind} · {when(nf.due_at)} ({agoOrIn(nf.due_at)})
              </Text>
              {nf.note ? <Text style={{ color: c.sub, fontSize: T.body, marginTop: 4 }}>{nf.note}</Text> : null}
              <View style={[s.row, { marginTop: 12 }]}>
                <Button icon="checkmark" label="Done" onPress={() => router.push(`/sales/log/${l.id}?fu=${nf.id}`)} />
              </View>
            </Card>
          ) : open ? (
            <Card tone="amber">
              <Text style={{ color: c.text, fontSize: T.body }}>No next step{l.no_followup_reason ? `: ${l.no_followup_reason}` : "."}</Text>
            </Card>
          ) : null}

          {open && (
            <>
              <Section title="Stage" />
              <View style={[s.row, { flexWrap: "wrap" }]}>
                {OPEN_STAGES.map((st) => (
                  <Chip key={st} tone="brand" active={l.stage === st} label={STAGE_LABEL[st]} onPress={busy ? undefined : () => move(st)} />
                ))}
              </View>
              <Text style={{ color: c.sub, fontSize: T.caption, marginTop: 8 }}>Won and Lost are closed on the website (the deal or the reason).</Text>
            </>
          )}

          <Section title="Details" />
          <Card>
            <Line label="Mobile" value={l.phone} />
            <Line label="Other phone" value={l.alt_phone} />
            <Line label="Email" value={l.email} />
            <Line label="City" value={[l.area, l.city].filter(Boolean).join(", ")} />
            <Line label="Address" value={l.address} />
            <Line label="ERP" value={l.erp} />
            <Line label="Shipment Types" value={l.streams.join(", ")} />
            <Line label="Notes" value={l.notes} />
            {l.email ? (
              <View style={[s.row, { marginTop: 12 }]}>
                <Button kind="secondary" icon="mail" label="Email" onPress={() => Linking.openURL(`mailto:${l.email}`).catch(() => undefined)} />
              </View>
            ) : null}
          </Card>

          <Section title="History" />
          <Card>
            {l.activities.length ? (
              <Timeline items={l.activities.slice(0, 30).map((a) => ({
                key: a.id,
                title: `${KIND_LABEL[a.kind] ?? a.kind.replace(/_/g, " ")}${a.outcome && a.outcome !== "done" ? ` · ${a.outcome}` : ""}`,
                body: a.note || undefined,
                sub: `${a.by} · ${when(a.at)}`,
              }))} />
            ) : <Text style={{ color: c.sub, fontSize: T.body }}>Nothing yet.</Text>}
          </Card>
        </>
      )}
    </ScrollView>
  );
}
