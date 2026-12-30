// Pipeline board (opens from the Dashboard since 2026-12-23; was the Pipeline tab). Sales > Pipeline (2026-12-22, redesign spec section 8): each stage with its count and jobs a month, the
// leads in it (best to call first), days in stage for Decision / Implementation (over 14 = red), the ERP fit
// filter, and Customers = Won + Implementation Pending. Stuck leads (2026-12-22) come first in each stage, in red,
// with what moves them: Discussion 7+ days with no demo (Book demo), a demo passed with no result (How did it go?),
// Decision / Implementation 14+ days. Tap a lead to open it; hold it (or "Move") to move
// it to another stage. From GET /sales/pipeline.
import { useState } from "react";
import { Alert, Pressable, RefreshControl, ScrollView, Text, View } from "react-native";

import { api } from "../../lib/api";
import { FIT_LABEL, STAGE_LABEL, callLead, type ErpFit, type PipeLead, type Pipeline, type Stage } from "../../lib/sales";
import { DemoFeedbackSheet, ErpBadge, HandoverSheet, Sheet, bookDemoFor, nextLine, openLead } from "../../lib/salesUi";
import { Button, Card, Chip, Empty, ErrorLine, Icon, T, s, useColors } from "../../lib/ui";
import { useLoad } from "../../lib/useLoad";

const FITS: (ErpFit | "")[] = ["", "ready", "coming", "other", "unknown"];
const MOVE_TO: Stage[] = ["new", "trying", "discussion", "demo_scheduled", "decision_pending", "implementation_pending", "on_hold"];

export default function PipelineScreen() {
  const c = useColors();
  const [fit, setFit] = useState<ErpFit | "">("");
  const { data, error, refreshing, reload } = useLoad<Pipeline>(`/sales/pipeline${fit ? `?fit=${fit}` : ""}`);
  const [shut, setShut] = useState<Record<string, boolean>>({ won: true, on_hold: true });
  const [moving, setMoving] = useState<(PipeLead & { stage: Stage }) | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [handing, setHanding] = useState<string | null>(null);
  const [asking, setAsking] = useState<PipeLead | null>(null);
  const total = data ? Object.values(data.fits).reduce((a, b) => a + b, 0) : 0;

  const move = async (to: Stage) => {
    if (!moving || to === moving.stage) return;
    setErr(null);
    if (to === "implementation_pending" && !moving.customer) {     // sales ends here: hand over to Support
      setHanding(moving.id);
      setMoving(null);
      return;
    }
    try {
      await api(`/sales/leads/${moving.id}/stage`, { method: "POST", body: { stage: to } });
      setMoving(null);
      reload();
    } catch (e) {
      setErr((e as Error).message);
    }
  };

  return (
    <View style={{ flex: 1, backgroundColor: c.bg }}>
      <ScrollView contentContainerStyle={{ padding: 16, paddingBottom: 32 }}
        refreshControl={<RefreshControl refreshing={refreshing} onRefresh={reload} tintColor={c.brand} />}>
        <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={{ gap: 8, paddingBottom: 12 }}>
          {FITS.map((f) => (
            <Chip key={f || "all"} tone="brand" active={fit === f} icon={f === "ready" ? "checkmark-circle" : undefined}
              label={`${f ? `ERP ${FIT_LABEL[f]}` : "All"}${data ? ` · ${f ? data.fits[f] : total}` : ""}`} onPress={() => setFit(f)} />
          ))}
        </ScrollView>
        <ErrorLine text={error || err} />

        {data ? (
          <Card tone="green">
            <View style={[s.row, { justifyContent: "space-between" }]}>
              <View>
                <Text style={{ color: c.sub, fontSize: T.caption, fontWeight: "700" }}>CUSTOMERS</Text>
                <Text style={{ color: c.text, fontSize: T.display, fontWeight: "700", fontVariant: ["tabular-nums"] }}>{data.customers}</Text>
              </View>
              <Text style={{ color: c.sub, fontSize: T.caption, flex: 1, textAlign: "right", marginLeft: 16 }}>Won + Implementation Pending</Text>
            </View>
          </Card>
        ) : null}

        {data?.stages.map((st) => {
          const isShut = shut[st.stage] ?? false;
          return (
            <View key={st.stage} style={{ marginTop: 16 }}>
              <Pressable onPress={() => setShut((x) => ({ ...x, [st.stage]: !isShut }))} accessibilityRole="button"
                style={[s.row, { justifyContent: "space-between", paddingVertical: 8 }]}>
                <View style={s.row}>
                  <Icon name={isShut ? "chevron-forward" : "chevron-down"} size={16} />
                  <Text style={{ color: c.text, fontSize: T.title, fontWeight: "700" }}>{STAGE_LABEL[st.stage]} ({st.count})</Text>
                  {st.stuck ? <Chip label={`${st.stuck} stuck`} tone="red" /> : null}
                </View>
                {st.jobs_month ? <Text style={{ color: c.sub, fontSize: T.caption }}>~{st.jobs_month.toLocaleString("en-IN")} jobs/month</Text> : null}
              </Pressable>
              {!isShut && st.leads.map((l) => {
                const red = !!l.stuck;
                return (
                  <Pressable key={l.id} onPress={() => openLead(l.id)} onLongPress={() => setMoving({ ...l, stage: st.stage })}
                    delayLongPress={350} style={({ pressed }) => ({ opacity: pressed ? 0.85 : 1 })}>
                    <Card tone={red ? "red" : undefined}>
                      <View style={[s.row, { justifyContent: "space-between", alignItems: "flex-start" }]}>
                        <Text style={{ color: c.text, fontSize: T.body, fontWeight: "700", flex: 1 }} numberOfLines={2}>{l.company}</Text>
                        <ErpBadge erp={l.erp} fit={l.erp_fit} />
                      </View>
                      <Text style={{ color: c.sub, fontSize: T.caption, marginTop: 4 }} numberOfLines={1}>
                        {[l.jobs_month ? `${l.jobs_month} jobs/month` : "", st.stage !== "won" ? nextLine(l.next_step_type, l.next_step_at) : "", l.owner_name].filter(Boolean).join(" · ")}
                      </Text>
                      {l.stuck?.action === "book_demo" || l.stuck?.action === "demo_result" ? (
                        <View style={[s.row, { marginTop: 8 }]}>
                          {l.stuck.action === "book_demo" ? (
                            <>
                              <Button icon="desktop-outline" label="Book demo" onPress={() => bookDemoFor(l.id)} />
                              <Button kind="secondary" icon="call" label="Call" onPress={() => callLead(l.id, l.phone)} disabled={!l.phone} />
                            </>
                          ) : <Button icon="chatbox-ellipses" label="How did it go?" onPress={() => setAsking(l)} />}
                        </View>
                      ) : null}
                      <View style={[s.row, { justifyContent: "space-between", marginTop: 8 }]}>
                        {l.stuck ? (
                          <Text style={{ color: c.red, fontSize: T.caption, fontWeight: "700", flex: 1 }}>{l.stuck.text}</Text>
                        ) : st.slow ? (
                          <Text style={{ color: c.sub, fontSize: T.caption, fontWeight: "700" }}>{l.days_in_stage} days in this stage</Text>
                        ) : <View />}
                        {st.stage !== "won" ? (
                          <Pressable onPress={() => setMoving({ ...l, stage: st.stage })} hitSlop={8} accessibilityRole="button">
                            <Text style={{ color: c.brand, fontSize: T.caption, fontWeight: "700" }}>Move…</Text>
                          </Pressable>
                        ) : null}
                      </View>
                    </Card>
                  </Pressable>
                );
              })}
              {!isShut && st.count > st.leads.length ? (
                <Text style={{ color: c.sub, fontSize: T.caption }}>Best {st.leads.length} of {st.count} shown - use Leads to find the rest.</Text>
              ) : null}
            </View>
          );
        })}
        {data && !total ? <Empty icon="git-commit-outline" text="No leads yet" hint="Add one with Add New Lead on Outreach." /> : null}
      </ScrollView>

      {moving ? (
        <Sheet open title={`Move ${moving.company}`} onClose={() => setMoving(null)}>
          {MOVE_TO.map((to) => (
            <Pressable key={to} onPress={() => void move(to)} disabled={to === moving.stage}
              style={({ pressed }) => [s.row, { justifyContent: "space-between", paddingVertical: 16, borderBottomWidth: 1,
                borderColor: c.line, opacity: to === moving.stage ? 0.4 : pressed ? 0.7 : 1 }]}>
              <Text style={{ color: c.text, fontSize: T.title }}>{STAGE_LABEL[to]}</Text>
              {to === moving.stage ? <Text style={{ color: c.sub, fontSize: T.caption }}>now</Text> : <Icon name="arrow-forward" size={16} />}
            </Pressable>
          ))}
          <Pressable onPress={() => Alert.alert("Won and Lost", "Won needs the deal - close it on the website. Lost is under … on the lead.")}
            style={{ paddingVertical: 16 }}>
            <Text style={{ color: c.sub, fontSize: T.body }}>Won or Lost?</Text>
          </Pressable>
          <ErrorLine text={err} />
        </Sheet>
      ) : null}
      {asking?.stuck?.demo ? (
        <DemoFeedbackSheet demo={asking.stuck.demo} company={asking.company}
          onClose={() => setAsking(null)} onDone={() => { setAsking(null); reload(); }} />
      ) : null}
      {handing ? <HandoverSheet leadId={handing} onClose={() => setHanding(null)} onDone={() => { setHanding(null); reload(); }} /> : null}
    </View>
  );
}
