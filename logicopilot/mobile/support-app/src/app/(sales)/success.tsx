// Sales > Success (2026-12-23, "Final Menu & Goals" 5): customers and conversions. Implementation Pending -
// handed over to Support and being set up (the Support ticket, the setup contact, the start date); Won - live
// customers. Totals on top: customers, being set up, jobs a month. Tap one to open its lead. GET /sales/customers.
import { RefreshControl, ScrollView, Text, View } from "react-native";

import { callLead, type Customer } from "../../lib/sales";
import { Tile } from "../../lib/salesCards";
import { openLead } from "../../lib/salesUi";
import { Button, Card, Chip, Empty, ErrorLine, Section, T, s, useColors } from "../../lib/ui";
import { useLoad } from "../../lib/useLoad";

const day = (iso: string | null) =>
  iso ? new Date(iso).toLocaleDateString("en-IN", { timeZone: "Asia/Kolkata", day: "numeric", month: "short", year: "numeric" }) : "";
/** Being set up: the lead is at Implementation Pending (or handed over and not marked Won). */
const settingUp = (x: Customer) => (x.stage ? x.stage === "implementation_pending" : !!x.handed_over_at);
const ONBOARDING: Record<string, string> = { not_started: "Setup not started", in_progress: "Setup in progress", live: "Live" };

function CustomerCard({ x, setup }: { x: Customer; setup: boolean }) {
  const c = useColors();
  const facts = [x.erp, x.jobs_month ? `${x.jobs_month} jobs/month` : "", x.streams.join(", ")].filter(Boolean).join(" · ");
  return (
    <Card onPress={() => openLead(x.lead_id)} tone={setup ? "blue" : "green"}>
      <View style={[s.row, { justifyContent: "space-between", alignItems: "flex-start" }]}>
        <Text style={{ color: c.text, fontSize: T.title, fontWeight: "700", flex: 1 }} numberOfLines={2}>{x.company}</Text>
        <Chip tone={x.onboarding === "live" ? "green" : setup ? "blue" : undefined} label={ONBOARDING[x.onboarding] ?? x.onboarding} />
      </View>
      <Text style={{ color: c.sub, fontSize: T.caption, marginTop: 4 }} numberOfLines={1}>
        {setup ? `Handed over ${day(x.handed_over_at)}` : `Won ${day(x.won_at)}`}
        {x.start_date ? ` · starts ${day(x.start_date)}` : ""}{x.salesperson_name ? ` · ${x.salesperson_name}` : ""}
      </Text>
      {facts ? <Text style={{ color: c.text, fontSize: T.body, marginTop: 4 }} numberOfLines={1}>{facts}</Text> : null}
      {setup && (x.setup_contact || x.support_item_id) ? (
        <Text style={{ color: c.sub, fontSize: T.caption, marginTop: 4 }} numberOfLines={2}>
          {[x.setup_contact ? `Setup contact: ${x.setup_contact}` : "", x.support_item_id ? "Support ticket open" : ""].filter(Boolean).join(" · ")}
        </Text>
      ) : null}
      {setup && (x.setup_phone || x.phone) ? (
        <View style={[s.row, { marginTop: 12 }]}>
          <Button kind="secondary" icon="call" label={x.setup_phone ? "Call setup contact" : "Call"}
            onPress={() => callLead(x.lead_id, x.setup_phone || x.phone || "")} />
        </View>
      ) : null}
    </Card>
  );
}

export default function SuccessTab() {
  const c = useColors();
  const { data, error, refreshing, reload } = useLoad<{ customers: Customer[] }>("/sales/customers");
  const all = data?.customers ?? [];
  const setup = all.filter(settingUp);
  const won = all.filter((x) => !settingUp(x));
  const jobs = all.reduce((a, x) => a + (x.jobs_month ?? 0), 0);

  return (
    <ScrollView style={{ backgroundColor: c.bg }} contentContainerStyle={{ padding: 16, paddingBottom: 32 }}
      refreshControl={<RefreshControl refreshing={refreshing} onRefresh={reload} tintColor={c.brand} />}>
      <View style={[s.row, { gap: 8, alignItems: "stretch" }]}>
        <Tile value={data ? won.length : undefined} label="Won" icon="trophy" tone="green" />
        <Tile value={data ? setup.length : undefined} label="Being set up" icon="rocket-outline" tone="blue" />
        <Tile value={data ? jobs.toLocaleString("en-IN") : undefined} label="Jobs a month" icon="stats-chart" />
      </View>
      <ErrorLine text={error} />

      <Section title={`Implementation Pending${setup.length ? ` · ${setup.length}` : ""}`} />
      {setup.map((x) => <CustomerCard key={x.id} x={x} setup />)}
      {data && !setup.length ? <Empty icon="rocket-outline" text="Nobody being set up" hint="When they agree, hand the lead over to Support from Follow up › Decision." /> : null}

      <Section title={`Won${won.length ? ` · ${won.length}` : ""}`} />
      {won.map((x) => <CustomerCard key={x.id} x={x} setup={false} />)}
      {data && !won.length ? <Empty icon="trophy-outline" text="No customer won yet" /> : null}
    </ScrollView>
  );
}
