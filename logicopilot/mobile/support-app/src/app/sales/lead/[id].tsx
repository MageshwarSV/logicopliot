// One lead (2026-12-22, redesign spec section 4). A fixed header (company, ERP, stage, interest; Call /
// WhatsApp / Demo (book one) / Email / Map), "Ask which ERP" when it is not known, the next step box (Done / Change), the stage
// bar (tap a stage to move; On hold and Lost under "…"; Won is closed on the website - it needs the deal),
// and three tabs: Activity (+ note), Details (people with the decision maker, the facts, Edit) and Pitch
// (what to say for this lead's ERP, from the admin's ERP list, with WhatsApp share).
import { Stack, router, useLocalSearchParams } from "expo-router";
import { useState } from "react";
import { Alert, Linking, Pressable, RefreshControl, ScrollView, Text, TextInput, View } from "react-native";

import { ApiError, api } from "../../../lib/api";
import {
  FIT_LABEL, INTEREST_LABEL, INTEREST_TONE, KIND_LABEL, LOST_REASONS, OPEN_STAGES, SOURCE_LABEL, STAGE_LABEL, STAGE_TONE, TRIES,
  STEP_LABEL, callLead, isPast, openMap, whatsapp, type Contact, type LeadFull, type Stage,
} from "../../../lib/sales";
import {
  DemoFeedbackSheet, DemoFields, ErpBadge, HandoverSheet, ErpChips, Field, NEW_DEMO, NextStepPicker, Segments, Sheet, agoOrIn, demoBody, demoMessage, demoReady,
  type DemoPick, type NextPick,
} from "../../../lib/salesUi";
import { Button, Card, Chip, ErrorLine, Icon, type IconName, Label, Section, T, Timeline, s, useColors, when } from "../../../lib/ui";
import { useLoad } from "../../../lib/useLoad";

type Tab = "activity" | "details" | "pitch";
const BAR: { stage: Stage; label: string }[] = [
  { stage: "new", label: "New" }, { stage: "trying", label: "Trying" }, { stage: "discussion", label: "Discussion" }, { stage: "demo_scheduled", label: "Demo" },
  { stage: "decision_pending", label: "Decision" }, { stage: "implementation_pending", label: "Implementation" }, { stage: "won", label: "Won" },
];
const EDIT_SOURCES = ["reference", "whatsapp", "event", "website", "cold_call", "linkedin", "other"];
const rupees = (n: number) => `₹${n.toLocaleString("en-IN")}`;

export default function LeadScreen() {
  const c = useColors();
  const { id, do: doNow } = useLocalSearchParams<{ id: string; do?: string }>();
  const { data: l, error, refreshing, reload } = useLoad<LeadFull>(`/sales/leads/${id}`);
  const [tab, setTab] = useState<Tab>("activity");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [sheet, setSheet] = useState<null | "next" | "more" | "edit" | "erp" | "demo" | "result" | "handover" | { person: Contact | null }>(doNow === "demo" ? "demo" : null);

  const run = async (fn: () => Promise<unknown>, close = true) => {
    setBusy(true); setErr(null);
    try { await fn(); if (close) setSheet(null); reload(); return true; }
    catch (e) { setErr((e as Error).message); return false; }
    finally { setBusy(false); }
  };

  if (!l) {
    return (
      <View style={{ flex: 1, backgroundColor: c.bg, padding: 16 }}>
        <Stack.Screen options={{ title: "Lead" }} />
        <ErrorLine text={error} />
      </View>
    );
  }

  const open = OPEN_STAGES.includes(l.stage);
  const nf = l.next_followup;
  const late = !!nf && isPast(nf.due_at);
  const demoNext = l.next_demo && (!nf || new Date(l.next_demo.at).getTime() <= new Date(nf.due_at).getTime()) ? l.next_demo : null;
  const place = l.address || [l.company, l.area, l.city].filter(Boolean).join(", ");

  const move = (stage: Stage) => {
    if (stage === l.stage || !open) return;
    if (stage === "won") {
      Alert.alert("Close as Won on the website", "Won needs the deal (plan and price), so it is closed in the website's Sales portal.");
      return;
    }
    if (stage === "implementation_pending" && !l.customer) {      // sales ends here: hand over to Support
      setSheet("handover");
      return;
    }
    Alert.alert("Move the lead", `${STAGE_LABEL[l.stage]} → ${STAGE_LABEL[stage]}?`, [
      { text: "Cancel", style: "cancel" },
      { text: "Move", onPress: () => void run(() => api(`/sales/leads/${l.id}/stage`, { method: "POST", body: { stage } })) },
    ]);
  };

  return (
    <View style={{ flex: 1, backgroundColor: c.bg }}>
      <Stack.Screen options={{ title: l.company }} />
      {/* fixed header */}
      <View style={{ backgroundColor: c.card, padding: 16, borderBottomWidth: 1, borderColor: c.line }}>
        <Text style={{ color: c.text, fontSize: T.display, fontWeight: "700" }} numberOfLines={2}>{l.company}</Text>
        <View style={[s.row, { flexWrap: "wrap", marginTop: 8 }]}>
          <ErpBadge erp={l.erp} fit={l.erp_fit} />
          <Chip label={STAGE_LABEL[l.stage]} tone={STAGE_TONE[l.stage] ?? "brand"} />
          {l.interest ? <Chip label={INTEREST_LABEL[l.interest]} tone={INTEREST_TONE[l.interest]} /> : null}
        </View>
        <View style={[s.row, { marginTop: 12, gap: 8 }]}>
          <HeadButton icon="call" label="Call" onPress={() => callLead(l.id, l.phone, late ? nf?.id : undefined)} disabled={!l.phone} />
          <HeadButton icon="logo-whatsapp" label="WhatsApp" onPress={() => whatsapp(l.phone)} disabled={!l.phone} />
          <HeadButton icon="desktop-outline" label="Demo" onPress={() => setSheet("demo")} disabled={!open} />
          <HeadButton icon="mail" label="Email" onPress={() => Linking.openURL(`mailto:${l.email}`).catch(() => undefined)} disabled={!l.email} />
          <HeadButton icon="map" label="Map" onPress={() => openMap(place)} />
        </View>
      </View>

      <ScrollView contentContainerStyle={{ padding: 16, paddingBottom: 48 }} keyboardShouldPersistTaps="handled"
        refreshControl={<RefreshControl refreshing={refreshing} onRefresh={reload} tintColor={c.brand} />}>
        <ErrorLine text={error || err} />

        {!l.erp.trim() && open ? (
          <Card tone="amber">
            <View style={s.row}>
              <Icon name="help-circle" size={20} color={c.amber} />
              <Text style={{ color: c.text, fontSize: T.body, fontWeight: "700", flex: 1 }}>Ask which ERP they use</Text>
            </View>
            <Text style={{ color: c.sub, fontSize: T.body, marginTop: 4 }}>The first question on the first call - it decides how fast they go live.</Text>
            <View style={[s.row, { marginTop: 12 }]}><Button kind="secondary" icon="create" label="Set the ERP" onPress={() => setSheet("erp")} /></View>
          </Card>
        ) : null}

        {open && demoNext ? (
          <Card tone={isPast(demoNext.at) ? "red" : "blue"}>
            <Label text="Next step" />
            <Text style={{ color: c.text, fontSize: T.title, fontWeight: "700" }}>
              Demo · {when(demoNext.at)}
            </Text>
            <Text style={{ color: isPast(demoNext.at) ? c.red : c.sub, fontSize: T.caption, marginTop: 4 }}>
              {[demoNext.demo_type === "online" ? "Online" : "At their office", demoNext.attendees, isPast(demoNext.at) ? "No result yet" : agoOrIn(demoNext.at)]
                .filter(Boolean).join(" · ")}
            </Text>
            <View style={[s.row, { marginTop: 12 }]}>
              {isPast(demoNext.at) ? <Button icon="chatbox-ellipses" label="How did it go?" onPress={() => setSheet("result")} /> : null}
              {demoNext.demo_type === "online" && l.phone && !isPast(demoNext.at) ? (
                <Button kind="secondary" icon="logo-whatsapp" label="Send time & link"
                  onPress={() => whatsapp(l.phone, `Cargora demo for ${l.company}: ${when(demoNext.at)}${demoNext.place ? `\nJoin here: ${demoNext.place}` : ""}`)} />
              ) : null}
            </View>
          </Card>
        ) : open ? (
          <Card tone={late ? "amber" : nf ? undefined : "red"}>
            <Label text="Next step" />
            {nf ? (
              <>
                <Text style={{ color: c.text, fontSize: T.title, fontWeight: "700" }}>
                  {STEP_LABEL[nf.step] ?? KIND_LABEL[nf.kind] ?? nf.kind} · {when(nf.due_at)}
                </Text>
                <Text style={{ color: late ? c.amber : c.sub, fontSize: T.caption, marginTop: 4 }}>{late ? `Late, ${agoOrIn(nf.due_at)}` : agoOrIn(nf.due_at)}</Text>
              </>
            ) : (
              <Text style={{ color: c.text, fontSize: T.body }}>None planned{l.no_followup_reason ? `: ${l.no_followup_reason}` : " - plan one."}</Text>
            )}
            <View style={[s.row, { marginTop: 12 }]}>
              {nf ? <Button icon="checkmark" label="Done" onPress={() => router.push(`/sales/log/${l.id}?fu=${nf.id}`)} /> : null}
              <Button kind="secondary" icon="calendar" label={nf ? "Change" : "Plan next step"} onPress={() => setSheet("next")} />
            </View>
          </Card>
        ) : null}

        <Section title="Stage" right={open ? (
          <Pressable onPress={() => setSheet("more")} hitSlop={12} accessibilityLabel="On hold or Lost"><Icon name="ellipsis-horizontal" size={20} color={c.brand} /></Pressable>
        ) : undefined} />
        <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={{ gap: 4 }}>
          {BAR.map((b, i) => {
            const at = BAR.findIndex((x) => x.stage === l.stage);
            const done = at >= 0 && i <= at;
            return (
              <Pressable key={b.stage} onPress={busy ? undefined : () => move(b.stage)} accessibilityRole="button"
                style={{ alignItems: "center", paddingVertical: 8, paddingHorizontal: 12, borderRadius: 12,
                  backgroundColor: l.stage === b.stage ? c.brand : done ? c.brandSoft : c.card, borderWidth: 1, borderColor: done ? c.brand : c.line }}>
                <Text style={{ color: l.stage === b.stage ? "#FFFFFF" : done ? c.brand : c.sub, fontSize: T.caption, fontWeight: "700" }}>{b.label}</Text>
              </Pressable>
            );
          })}
        </ScrollView>
        {l.stage === "trying" ? (
          <Text style={{ color: c.sub, fontSize: T.caption, marginTop: 8 }}>{l.no_answer_count ? `Not reached yet - ${l.no_answer_count} of ${TRIES} attempts made.` : "Not reached yet."}</Text>
        ) : null}
        {l.stage === "on_hold" || l.stage === "lost" ? (
          <Text style={{ color: c.sub, fontSize: T.caption, marginTop: 8 }}>{STAGE_LABEL[l.stage]}{l.stage === "on_hold" ? " - tap a stage to move it again." : " - a manager reopens it on the website."}</Text>
        ) : null}

        <Segments<Tab> value={tab} onChange={setTab}
          items={[{ key: "activity", label: "Activity" }, { key: "details", label: "Details" }, { key: "pitch", label: "Pitch" }]} />
        {tab === "activity" ? <ActivityTab l={l} run={run} busy={busy} /> : null}
        {tab === "details" ? <DetailsTab l={l} onEdit={() => setSheet("edit")} onPerson={(p) => setSheet({ person: p })} /> : null}
        {tab === "pitch" ? <PitchTab l={l} /> : null}
      </ScrollView>

      {sheet === "next" ? <NextSheet l={l} busy={busy} onClose={() => setSheet(null)} run={run} /> : null}
      {sheet === "more" ? <MoreSheet l={l} busy={busy} onClose={() => setSheet(null)} run={run} /> : null}
      {sheet === "edit" ? <EditSheet l={l} busy={busy} onClose={() => setSheet(null)} run={run} /> : null}
      {sheet === "erp" ? <ErpSheet l={l} busy={busy} onClose={() => setSheet(null)} run={run} /> : null}
      {sheet === "demo" ? <DemoSheet l={l} busy={busy} onClose={() => setSheet(null)} run={run} /> : null}
      {sheet === "handover" ? (
        <HandoverSheet leadId={l.id} onClose={() => setSheet(null)} onDone={() => { setSheet(null); reload(); }} />
      ) : null}
      {sheet === "result" && l.next_demo ? (
        <DemoFeedbackSheet demo={l.next_demo} company={l.company} decider={l.decision_maker}
          onClose={() => setSheet(null)} onDone={() => { setSheet(null); reload(); }} />
      ) : null}
      {sheet && typeof sheet === "object" ? <PersonSheet person={sheet.person} l={l} busy={busy} onClose={() => setSheet(null)} run={run} /> : null}
    </View>
  );
}

function HeadButton({ icon, label, onPress, disabled }: { icon: IconName; label: string; onPress: () => void; disabled?: boolean }) {
  const c = useColors();
  return (
    <Pressable onPress={onPress} disabled={disabled} accessibilityRole="button" accessibilityLabel={label}
      style={({ pressed }) => ({ flex: 1, alignItems: "center", gap: 4, paddingVertical: 8, borderRadius: 12,
        backgroundColor: c.brandSoft, opacity: disabled ? 0.4 : pressed ? 0.8 : 1 })}>
      <Icon name={icon} size={20} color={c.brand} />
      <Text style={{ color: c.brand, fontSize: T.caption, fontWeight: "700" }}>{label}</Text>
    </Pressable>
  );
}

function Line({ label, value }: { label: string; value?: string | number | null }) {
  const c = useColors();
  if (!value && value !== 0) return null;
  return <View style={{ marginTop: 12 }}><Label text={label} /><Text style={{ color: c.text, fontSize: T.body }}>{value}</Text></View>;
}

type Run = (fn: () => Promise<unknown>, close?: boolean) => Promise<boolean>;
type SheetProps = { l: LeadFull; busy: boolean; onClose: () => void; run: Run };

function ActivityTab({ l, run, busy }: { l: LeadFull; run: Run; busy: boolean }) {
  const c = useColors();
  const [note, setNote] = useState("");
  const add = async () => {
    if (!note.trim()) return;
    if (await run(() => api(`/sales/leads/${l.id}/activity`, { method: "POST", body: { kind: "note", note: note.trim() } }), false)) setNote("");
  };
  return (
    <View style={{ marginTop: 16 }}>
      <View style={[s.row, { gap: 8, marginBottom: 12 }]}>
        <TextInput value={note} onChangeText={setNote} placeholder="+ Add a note" placeholderTextColor={c.sub} multiline
          style={{ flex: 1, borderWidth: 1, borderColor: c.line, backgroundColor: c.card, color: c.text, borderRadius: 12,
            paddingHorizontal: 14, paddingVertical: 12, fontSize: T.body }} />
        {note.trim() ? <Button icon="checkmark" label="Add" onPress={add} busy={busy} /> : null}
      </View>
      <Card>
        {l.activities.length ? (
          <Timeline items={l.activities.slice(0, 50).map((a) => ({
            key: a.id,
            title: `${KIND_LABEL[a.kind] ?? a.kind.replace(/_/g, " ")}${a.outcome && a.outcome !== "done" ? ` · ${a.outcome}` : ""}`,
            body: a.note || undefined,
            sub: `${a.by} · ${when(a.at)}`,
          }))} />
        ) : <Text style={{ color: c.sub, fontSize: T.body }}>Nothing yet.</Text>}
      </Card>
    </View>
  );
}

function DetailsTab({ l, onEdit, onPerson }: { l: LeadFull; onEdit: () => void; onPerson: (p: Contact | null) => void }) {
  const c = useColors();
  return (
    <View style={{ marginTop: 8 }}>
      <Section title={`People · ${l.contacts.length}`} right={
        <Pressable onPress={() => onPerson(null)} hitSlop={8}><Text style={{ color: c.brand, fontSize: T.body, fontWeight: "700" }}>+ Add</Text></Pressable>
      } />
      {l.contacts.map((p) => (
        <Card key={p.id} onPress={() => onPerson(p)}>
          <View style={[s.row, { justifyContent: "space-between" }]}>
            <View style={{ flex: 1 }}>
              <Text style={{ color: c.text, fontSize: T.title, fontWeight: "700" }}>{p.name}</Text>
              <Text style={{ color: c.sub, fontSize: T.caption, marginTop: 4 }}>{[p.role, p.phone].filter(Boolean).join(" · ") || "—"}</Text>
            </View>
            {p.is_decision_maker ? <Chip icon="star" label="Decision maker" tone="green" /> : null}
            {p.phone ? (
              <Pressable onPress={() => callLead(l.id, p.phone)} hitSlop={8} accessibilityLabel={`Call ${p.name}`} style={{ marginLeft: 8 }}>
                <Icon name="call" size={20} color={c.brand} />
              </Pressable>
            ) : null}
          </View>
        </Card>
      ))}
      {!l.contacts.length ? <Text style={{ color: c.sub, fontSize: T.body }}>No people yet - add who you speak to and who decides.</Text> : null}

      <Section title="Company" right={
        <Pressable onPress={onEdit} hitSlop={8}><Text style={{ color: c.brand, fontSize: T.body, fontWeight: "700" }}>Edit</Text></Pressable>
      } />
      <Card>
        <Line label="Mobile" value={l.phone} />
        <Line label="Other phone" value={l.alt_phone} />
        <Line label="Email" value={l.email} />
        <Line label="Website" value={l.website} />
        <Line label="Area" value={[l.area, l.city].filter(Boolean).join(", ")} />
        <Line label="Address" value={l.address} />
        <Line label="ERP" value={l.erp ? `${l.erp} · ${FIT_LABEL[l.erp_fit]}` : "Not known"} />
        <Line label="Jobs a month" value={l.jobs_month} />
        <Line label="Data entry staff" value={l.data_entry_staff} />
        <Line label="Branches" value={l.branches} />
        <Line label="Shipment Types" value={l.streams.join(", ")} />
        <Line label="Source" value={[SOURCE_LABEL[l.source] ?? l.source, l.referred_by].filter(Boolean).join(" · ")} />
        <Line label="Salesperson" value={l.owner_name} />
        <Line label="Notes" value={l.notes} />
      </Card>
    </View>
  );
}

function PitchTab({ l }: { l: LeadFull }) {
  const c = useColors();
  const e = l.erp_info;
  const p = l.pricing;
  const fee = p.plans.length ? Math.min(...p.plans.map((x) => x.platform_fee)) : 0;
  const share = (what: string, url: string) => whatsapp(l.phone, `${what} - Cargora${e ? ` for ${e.name}` : ""}: ${url}`);
  if (!e) {
    return (
      <Card>
        <Text style={{ color: c.text, fontSize: T.title, fontWeight: "700" }}>{l.erp ? `${l.erp} is not on our ERP list` : "ERP not known yet"}</Text>
        <Text style={{ color: c.sub, fontSize: T.body, marginTop: 4 }}>
          {l.erp ? "Use the general pitch: Cargora reads the documents and fills the ERP; we set up their ERP in a few weeks."
            : "Ask which ERP they use first - the pitch depends on it."}
        </Text>
      </Card>
    );
  }
  return (
    <View style={{ marginTop: 16 }}>
      <Card tone={e.fit === "ready" ? "green" : e.fit === "coming" ? "amber" : undefined}>
        <Label text={`${e.name} · ${FIT_LABEL[e.fit]}`} />
        {e.reference_customer ? <Text style={{ color: c.text, fontSize: T.title, fontWeight: "700" }}>Reference: {e.reference_customer}</Text> : null}
        {e.golive_days != null ? <Text style={{ color: c.sub, fontSize: T.body, marginTop: 4 }}>Go-live in about {e.golive_days} days</Text> : null}
      </Card>
      {e.pitch.trim() ? (
        <Card>
          <Label text="What to say" />
          {e.pitch.split("\n").map((x) => x.trim()).filter(Boolean).map((x, i) => (
            <View key={i} style={[s.row, { alignItems: "flex-start", marginTop: 4 }]}>
              <Icon name="checkmark-circle" size={16} color={c.green} />
              <Text style={{ color: c.text, fontSize: T.body, flex: 1 }}>{x}</Text>
            </View>
          ))}
        </Card>
      ) : null}
      <Card>
        <Label text="Price" />
        <Text style={{ color: c.text, fontSize: T.body }}>
          Platform fee from {rupees(fee)} · {rupees(p.price_page)} a page ({rupees(p.price_page_above)} above {p.tier_pages.toLocaleString("en-IN")} pages)
        </Text>
      </Card>
      <View style={[s.row, { flexWrap: "wrap", marginTop: 8 }]}>
        <Button kind="secondary" icon="logo-whatsapp" label="Share demo video" onPress={() => share("Demo video", e.demo_url)} disabled={!e.demo_url || !l.phone} />
        <Button kind="secondary" icon="logo-whatsapp" label="Share brochure" onPress={() => share("Brochure", e.brochure_url)} disabled={!e.brochure_url || !l.phone} />
      </View>
      {!e.demo_url || !e.brochure_url ? (
        <Text style={{ color: c.sub, fontSize: T.caption, marginTop: 8 }}>The Sales admin adds the links on the website (Sales &gt; ERP list).</Text>
      ) : null}
    </View>
  );
}

function NextSheet({ l, busy, onClose, run }: SheetProps) {
  const nf = l.next_followup;
  const [v, setV] = useState<NextPick>({ step: nf?.step ?? "", when: "" });
  const [err, setErr] = useState<string | null>(null);
  const save = () => {
    if (!v.step || !v.when) { setErr("Pick the next step and when."); return; }
    setErr(null);
    void run(() => nf
      ? api(`/sales/followups/${nf.id}`, { method: "PATCH", body: { step: v.step, due_at: v.when } })
      : api(`/sales/leads/${l.id}/followups`, { method: "POST", body: { step: v.step, due_at: v.when, note: "" } }));
  };
  return (
    <Sheet open title={nf ? "Change the next step" : "Plan the next step"} onClose={onClose}>
      <NextStepPicker value={v} onChange={setV} />
      <ErrorLine text={err} />
      <View style={s.row}><Button icon="checkmark" label="Save" onPress={save} busy={busy} /></View>
    </Sheet>
  );
}

function MoreSheet({ l, busy, onClose, run }: SheetProps) {
  const c = useColors();
  const [reason, setReason] = useState("");
  const [remarks, setRemarks] = useState("");
  return (
    <Sheet open title="On hold or Lost" onClose={onClose}>
      <View style={s.row}>
        <Button kind="secondary" icon="pause" label="Put On Hold" disabled={l.stage === "on_hold"}
          onPress={() => void run(() => api(`/sales/leads/${l.id}/stage`, { method: "POST", body: { stage: "on_hold" } }))} />
      </View>
      <Text style={{ color: c.text, fontSize: T.title, fontWeight: "700", marginTop: 24, marginBottom: 8 }}>Lost - why?</Text>
      <View style={[s.row, { flexWrap: "wrap", marginBottom: 12 }]}>
        {LOST_REASONS.map((r) => <Chip key={r.key} tone="brand" active={reason === r.key} label={r.label} onPress={() => setReason(r.key)} />)}
      </View>
      <Field label="Remarks" value={remarks} onChangeText={setRemarks} placeholder="What they said" />
      <View style={s.row}>
        <Button kind="danger" icon="close-circle" label="Mark Lost" disabled={!reason} busy={busy}
          onPress={() => void run(() => api(`/sales/leads/${l.id}/lost`, { method: "POST", body: { reason, remarks: remarks.trim() } }))} />
      </View>
    </Sheet>
  );
}

function EditSheet({ l, busy, onClose, run }: SheetProps) {
  const num = (n: number | null) => (n == null ? "" : String(n));
  const [f, setF] = useState({
    company: l.company, phone: l.phone, contact_name: l.contact_name, contact_role: l.contact_role, website: l.website, area: l.area, city: l.city, address: l.address, alt_phone: l.alt_phone, email: l.email,
    jobs_month: num(l.jobs_month), data_entry_staff: num(l.data_entry_staff), branches: num(l.branches),
    interest: l.interest as string, source: l.source, referred_by: l.referred_by, notes: l.notes,
  });
  const set = (k: keyof typeof f) => (v: string) => setF((x) => ({ ...x, [k]: v }));
  const toNum = (v: string) => (v.trim() ? Number(v.replace(/\D/g, "")) || 0 : null);
  const [err, setErr] = useState<string | null>(null);
  // company / mobile only when changed: the server checks them against the other leads (409 = looks like one we have)
  const save = async (force = false) => {
    setErr(null);
    if (!f.company.trim()) { setErr("Give the company name."); return; }
    if (f.phone.replace(/\D/g, "").length < 10) { setErr("Give a 10-digit mobile number."); return; }
    const { company, phone, ...rest } = f;
    const body = {
      ...rest, jobs_month: toNum(f.jobs_month), data_entry_staff: toNum(f.data_entry_staff), branches: toNum(f.branches),
      ...(company.trim() !== l.company ? { company: company.trim() } : {}), ...(phone.trim() !== l.phone ? { phone: phone.trim() } : {}),
      force,
    };
    let dup = false;
    const ok = await run(async () => {
      try { await api(`/sales/leads/${l.id}`, { method: "PATCH", body }); }
      catch (e) {
        if (e instanceof ApiError && e.status === 409) { dup = true; return; }
        setErr((e as Error).message);
        throw e;
      }
    }, false);                                            // the sheet stays open until it is saved
    if (ok && !dup) onClose();
    if (dup) {
      Alert.alert("Looks like a lead we have", "Another lead has this company name or mobile. Save anyway?", [
        { text: "Cancel", style: "cancel" }, { text: "Save anyway", onPress: () => void save(true) },
      ]);
    }
  };
  return (
    <Sheet open title="Edit lead" onClose={onClose}>
      <Field label="Company" required value={f.company} onChangeText={set("company")} />
      <Field label="Mobile" required value={f.phone} onChangeText={set("phone")} keyboardType="phone-pad" />
      <Field label="Contact person" value={f.contact_name} onChangeText={set("contact_name")} />
      <Field label="Designation" value={f.contact_role} onChangeText={set("contact_role")} />
      <Label text="Interest" />
      <View style={[s.row, { flexWrap: "wrap", marginBottom: 12 }]}>
        {(["hot", "warm", "cold"] as const).map((k) => (
          <Chip key={k} tone={INTEREST_TONE[k]} active={f.interest === k} label={INTEREST_LABEL[k]} onPress={() => set("interest")(f.interest === k ? "" : k)} />
        ))}
      </View>
      <Label text="Source" />
      <View style={[s.row, { flexWrap: "wrap", marginBottom: 12 }]}>
        {[...new Set([...EDIT_SOURCES, l.source])].filter((k) => SOURCE_LABEL[k]).map((k) => (
          <Chip key={k} tone="brand" active={f.source === k} label={SOURCE_LABEL[k]} onPress={() => set("source")(k)} />
        ))}
      </View>
      {f.source === "reference" ? <Field label="Referred by" value={f.referred_by} onChangeText={set("referred_by")} /> : null}
      <Field label="Jobs a month" value={f.jobs_month} onChangeText={set("jobs_month")} keyboardType="number-pad" />
      <Field label="Data entry staff" value={f.data_entry_staff} onChangeText={set("data_entry_staff")} keyboardType="number-pad" />
      <Field label="Branches" value={f.branches} onChangeText={set("branches")} keyboardType="number-pad" />
      <Field label="Area" value={f.area} onChangeText={set("area")} />
      <Field label="City" value={f.city} onChangeText={set("city")} />
      <Field label="Address" value={f.address} onChangeText={set("address")} multiline />
      <Field label="Email" value={f.email} onChangeText={set("email")} keyboardType="email-address" autoCapitalize="none" />
      <Field label="Other phone" value={f.alt_phone} onChangeText={set("alt_phone")} keyboardType="phone-pad" />
      <Field label="Website" value={f.website} onChangeText={set("website")} autoCapitalize="none" />
      <Field label="Notes" value={f.notes} onChangeText={set("notes")} multiline />
      <ErrorLine text={err} />
      <View style={s.row}><Button icon="checkmark" label="Save" onPress={() => void save()} busy={busy} /></View>
    </Sheet>
  );
}

function ErpSheet({ l, busy, onClose, run }: SheetProps) {
  const [erp, setErp] = useState(l.erp);
  return (
    <Sheet open title="Which ERP do they use?" onClose={onClose}>
      <ErpChips value={erp} onChange={setErp} />
      <View style={s.row}>
        <Button icon="checkmark" label="Save" busy={busy} disabled={!erp.trim()}
          onPress={() => void run(() => api(`/sales/leads/${l.id}`, { method: "PATCH", body: { erp: erp.trim() } }))} />
      </View>
    </Sheet>
  );
}

function PersonSheet({ person, l, busy, onClose, run }: SheetProps & { person: Contact | null }) {
  const [f, setF] = useState({ name: person?.name ?? "", role: person?.role ?? "", phone: person?.phone ?? "", email: person?.email ?? "",
    is_decision_maker: person?.is_decision_maker ?? false });
  const set = (k: "name" | "role" | "phone" | "email") => (v: string) => setF((x) => ({ ...x, [k]: v }));
  const save = () => void run(() => person
    ? api(`/sales/contacts/${person.id}`, { method: "PUT", body: f })
    : api(`/sales/leads/${l.id}/contacts`, { method: "POST", body: f }));
  const remove = () => person && Alert.alert("Remove this person?", person.name, [
    { text: "Cancel", style: "cancel" },
    { text: "Remove", style: "destructive", onPress: () => void run(() => api(`/sales/contacts/${person.id}`, { method: "DELETE" })) },
  ]);
  return (
    <Sheet open title={person ? person.name : "Add a person"} onClose={onClose}>
      <Field label="Name" required value={f.name} onChangeText={set("name")} />
      <Field label="Role" value={f.role} onChangeText={set("role")} placeholder="MD, Ops head, Accounts…" />
      <Field label="Phone" value={f.phone} onChangeText={set("phone")} keyboardType="phone-pad" />
      <Field label="Email" value={f.email} onChangeText={set("email")} keyboardType="email-address" autoCapitalize="none" />
      <View style={[s.row, { marginBottom: 16 }]}>
        <Chip tone="brand" icon={f.is_decision_maker ? "star" : "star-outline"} active={f.is_decision_maker} label="Decision maker"
          onPress={() => setF((x) => ({ ...x, is_decision_maker: !x.is_decision_maker }))} />
      </View>
      <View style={s.row}>
        <Button icon="checkmark" label="Save" onPress={save} busy={busy} disabled={!f.name.trim()} />
        {person ? <Button kind="secondary" icon="trash-outline" label="Remove" onPress={remove} /> : null}
      </View>
    </Sheet>
  );
}

/** Book a demo from the lead (2026-12-22): the same form as the after-call sheet; the lead moves to Demo Scheduled. */
function DemoSheet({ l, busy, onClose, run }: SheetProps) {
  const [demo, setDemo] = useState<DemoPick>(NEW_DEMO);
  const [err, setErr] = useState<string | null>(null);
  const people = [...l.contacts.map((p) => ({ name: p.name, phone: p.phone })), { name: l.contact_name, phone: l.phone }];
  const save = async () => {
    if (!demoReady(demo)) { setErr("Pick the demo's date and time."); return; }
    setErr(null);
    const ok = await run(() => api(`/sales/leads/${l.id}/demos`, { method: "POST", body: demoBody(demo) }));
    const sendTo = people.find((p) => demo.who.includes(p.name) && p.phone)?.phone || l.phone;
    if (ok && demo.type === "online" && sendTo) {
      Alert.alert("Demo booked", "Send the time and link on WhatsApp?", [
        { text: "Not now", style: "cancel" },
        { text: "Send on WhatsApp", onPress: () => whatsapp(sendTo, demoMessage(l.company, demo)) },
      ]);
    }
  };
  return (
    <Sheet open title={`Book a demo · ${l.company}`} onClose={onClose}>
      <DemoFields value={demo} onChange={setDemo} people={people} />
      <ErrorLine text={err} />
      <View style={s.row}><Button icon="checkmark" label="Book demo" onPress={() => void save()} busy={busy} /></View>
    </Sheet>
  );
}
