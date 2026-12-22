// Sales > ＋ Add lead (2026-12-22, redesign spec section 6): scan a visiting card (Cargora reads it - POST
// /sales/leads/read-card, nothing saved, the photo not kept) or type. Company and mobile are checked for a
// lead we already have while typing ("Already in CRM: X. Open it?" - GET /sales/lead-check). Then the ERP,
// source (who referred), interest and the next step - a lead cannot be saved without one. The rest is
// under "More".
import * as ImagePicker from "expo-image-picker";
import { router } from "expo-router";
import { useEffect, useState } from "react";
import { Alert, KeyboardAvoidingView, Platform, Pressable, ScrollView, Text, View } from "react-native";

import { ApiError, api, upload } from "../../lib/api";
import { INTEREST_LABEL, INTEREST_TONE, SOURCE_LABEL, STAGE_LABEL, type CardFields, type Lead, type Stage } from "../../lib/sales";
import { ErpChips, Field, NextStepPicker, type NextPick } from "../../lib/salesUi";
import { Button, Card, Chip, ErrorLine, Icon, Label, T, s, useColors } from "../../lib/ui";

type Form = CardFields & { erp: string; notes: string; source: string; referred_by: string; interest: string; jobs_month: string; data_entry_staff: string };
const EMPTY: Form = {
  company: "", contact_name: "", contact_role: "", phone: "", alt_phone: "", email: "", website: "",
  city: "Chennai", area: "", address: "", erp: "", notes: "", source: "", referred_by: "", interest: "", jobs_month: "", data_entry_staff: "",
};
const SOURCES = ["reference", "whatsapp", "event", "import", "website", "cold_call", "other"];
const ADD_SOURCE_LABEL: Record<string, string> = { ...SOURCE_LABEL, import: "Logi-Sys list" };
type Dup = { id: string | null; company: string; owner_name: string; stage: Stage; phone_match: boolean };

export default function AddLead() {
  const c = useColors();
  const [f, setF] = useState(EMPTY);
  const [reading, setReading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [read, setRead] = useState(false);
  const [next, setNext] = useState<NextPick>({ step: "", when: "" });
  const [round, setRound] = useState(0);                  // a new form after each lead (clears the pickers)
  const [more, setMore] = useState(false);
  const [dup, setDup] = useState<Dup | null>(null);
  const set = (k: keyof Form) => (v: string) => setF((x) => ({ ...x, [k]: v }));

  // "Already in CRM?" while typing the company or the mobile
  useEffect(() => {
    const company = f.company.trim(), phone = f.phone.trim();
    const t = setTimeout(() => {
      if (company.length < 3 && phone.replace(/\D/g, "").length < 10) { setDup(null); return; }
      api<{ lead: Dup | null }>(`/sales/lead-check?company=${encodeURIComponent(company)}&phone=${encodeURIComponent(phone)}`)
        .then((r) => setDup(r.lead)).catch(() => undefined);
    }, 500);
    return () => clearTimeout(t);
  }, [f.company, f.phone]);

  const scan = async (camera: boolean) => {
    setError(null);
    const perm = camera ? await ImagePicker.requestCameraPermissionsAsync() : await ImagePicker.requestMediaLibraryPermissionsAsync();
    if (!perm.granted) { setError(camera ? "Camera is not allowed for this app in phone settings." : "Photos are not allowed for this app."); return; }
    const pick = { mediaTypes: ["images"] as ImagePicker.MediaType[], quality: 0.7 };
    const res = camera ? await ImagePicker.launchCameraAsync(pick) : await ImagePicker.launchImageLibraryAsync(pick);
    if (res.canceled || !res.assets?.[0]) return;
    setReading(true);
    try {
      const a = res.assets[0];
      const out = await upload<{ fields: CardFields }>("/sales/leads/read-card",
        { uri: a.uri, name: a.fileName ?? "card.jpg", type: a.mimeType ?? "image/jpeg" });
      const got = Object.fromEntries(Object.entries(out.fields).filter(([, v]) => v)) as Partial<CardFields>;
      setF((x) => ({ ...x, ...got }));
      setRead(true);
      setMore(true);                                       // show what the card filled in
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setReading(false);
    }
  };

  const save = async (force = false) => {
    setError(null);
    if (!f.company.trim()) { setError("Give the company name."); return; }
    if (f.phone.replace(/\D/g, "").length < 10) { setError("Give a 10-digit mobile number."); return; }
    if (!next.step || !next.when) { setError("Pick the next step and when - a lead always has one."); return; }
    const num = (v: string) => (v.trim() ? Number(v.replace(/\D/g, "")) || 0 : null);
    setSaving(true);
    try {
      const lead = await api<Lead>("/sales/leads", { method: "POST", body: {
        ...f, source: f.source || "other", referred_by: f.source === "reference" ? f.referred_by.trim() : "",
        jobs_month: num(f.jobs_month), data_entry_staff: num(f.data_entry_staff),
        force, next_step_type: next.step, next_step_at: next.when,
      } });
      setF(EMPTY);
      setNext({ step: "", when: "" });
      setRound((r) => r + 1);
      setRead(false); setMore(false); setDup(null);
      router.replace(`/sales/lead/${lead.id}`);      // back from the lead goes to Outreach, not an empty form
    } catch (e) {
      if (e instanceof ApiError && e.status === 409) {
        Alert.alert("Looks like a lead we have", "A lead with this company or mobile is already there. Add a new one anyway?", [
          { text: "Cancel", style: "cancel" },
          { text: "Add anyway", onPress: () => void save(true) },
        ]);
      } else {
        setError((e as Error).message);
      }
    } finally {
      setSaving(false);
    }
  };

  return (
    <KeyboardAvoidingView style={{ flex: 1, backgroundColor: c.bg }} behavior={Platform.OS === "ios" ? "padding" : undefined}>
      <ScrollView contentContainerStyle={{ padding: 16, paddingBottom: 48 }} keyboardShouldPersistTaps="handled">
        <Card>
          <View style={s.row}>
            <Icon name="card-outline" size={20} color={c.brand} />
            <Text style={{ color: c.text, fontSize: T.title, fontWeight: "700", flex: 1 }}>Visiting card</Text>
          </View>
          <Text style={{ color: c.sub, fontSize: T.body, marginTop: 4 }}>
            {read ? "Read - check the details below before adding." : "Take a photo of the card - Cargora fills the details in. The photo is not kept."}
          </Text>
          <View style={[s.row, { marginTop: 12 }]}>
            <Button icon="camera" label={reading ? "Reading…" : "Scan card"} onPress={() => scan(true)} busy={reading} />
            <Button kind="secondary" icon="images-outline" label="From photos" onPress={() => scan(false)} disabled={reading} />
          </View>
        </Card>

        <Field label="Company" required value={f.company} onChangeText={set("company")} placeholder="Company name" />
        <Field label="Mobile" required value={f.phone} onChangeText={set("phone")} keyboardType="phone-pad" placeholder="10-digit mobile" />
        {dup ? (
          <Card tone="amber">
            <Text style={{ color: c.text, fontSize: T.body, fontWeight: "700" }}>Already in CRM: {dup.company}</Text>
            <Text style={{ color: c.sub, fontSize: T.caption, marginTop: 4 }}>
              {[dup.phone_match ? "Same mobile" : "Same company name", STAGE_LABEL[dup.stage], dup.owner_name ? `with ${dup.owner_name}` : "not assigned"].join(" · ")}
            </Text>
            {dup.id ? (
              <View style={[s.row, { marginTop: 12 }]}>
                <Button kind="secondary" icon="open-outline" label="Open it" onPress={() => router.push(`/sales/lead/${dup.id}`)} />
              </View>
            ) : null}
          </Card>
        ) : null}

        <ErpChips value={f.erp} onChange={set("erp")} />

        <Label text="Source" />
        <View style={[s.row, { flexWrap: "wrap", marginBottom: 12 }]}>
          {SOURCES.map((k) => (
            <Chip key={k} tone="brand" active={f.source === k} label={ADD_SOURCE_LABEL[k]} onPress={() => set("source")(f.source === k ? "" : k)} />
          ))}
        </View>
        {f.source === "reference" ? <Field label="Referred by" value={f.referred_by} onChangeText={set("referred_by")} placeholder="Who gave this lead" /> : null}

        <Label text="Interest" />
        <View style={[s.row, { flexWrap: "wrap", marginBottom: 16 }]}>
          {(["hot", "warm", "cold"] as const).map((k) => (
            <Chip key={k} tone={INTEREST_TONE[k]} active={f.interest === k} label={INTEREST_LABEL[k]} onPress={() => set("interest")(f.interest === k ? "" : k)} />
          ))}
        </View>

        <NextStepPicker key={round} value={next} onChange={setNext} />

        <Pressable onPress={() => setMore(!more)} accessibilityRole="button" style={[s.row, { paddingVertical: 12 }]}>
          <Icon name={more ? "chevron-down" : "chevron-forward"} size={16} color={c.brand} />
          <Text style={{ color: c.brand, fontSize: T.body, fontWeight: "700" }}>More - person, email, area, jobs a month</Text>
        </Pressable>
        {more ? (
          <>
            <Field label="Contact person" value={f.contact_name} onChangeText={set("contact_name")} />
            <Field label="Designation" value={f.contact_role} onChangeText={set("contact_role")} />
            <Field label="Email" value={f.email} onChangeText={set("email")} keyboardType="email-address" autoCapitalize="none" />
            <Field label="Other phone" value={f.alt_phone} onChangeText={set("alt_phone")} keyboardType="phone-pad" />
            <Field label="Area" value={f.area} onChangeText={set("area")} placeholder="Parrys, Mannady, Guindy…" />
            <Field label="City" value={f.city} onChangeText={set("city")} />
            <Field label="Address" value={f.address} onChangeText={set("address")} multiline />
            <Field label="Jobs a month" value={f.jobs_month} onChangeText={set("jobs_month")} keyboardType="number-pad" />
            <Field label="Data entry staff" value={f.data_entry_staff} onChangeText={set("data_entry_staff")} keyboardType="number-pad" />
            <Field label="Notes" value={f.notes} onChangeText={set("notes")} multiline placeholder="What they need, who decides…" />
          </>
        ) : null}

        <ErrorLine text={error} />
        <View style={s.row}>
          <Button icon="person-add" label="Add lead" onPress={() => save()} busy={saving} disabled={reading} />
        </View>
      </ScrollView>
    </KeyboardAvoidingView>
  );
}
