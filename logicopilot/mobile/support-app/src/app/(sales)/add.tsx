// Sales > Add lead: scan a visiting card (Cargora reads it - POST /sales/leads/read-card, nothing saved,
// the photo not kept) or type. Company and mobile are needed; a lead we already have is warned about
// first, as on the website. A lead always has a next step: it is picked here (2026-12-22).
import * as ImagePicker from "expo-image-picker";
import { router } from "expo-router";
import { useState } from "react";
import { Alert, KeyboardAvoidingView, Platform, ScrollView, Text, View } from "react-native";

import { ApiError, api, upload } from "../../lib/api";
import type { CardFields, Lead } from "../../lib/sales";
import { ErpChips, Field, NextStepPicker, type NextPick } from "../../lib/salesUi";
import { Button, Card, ErrorLine, Icon, T, s, useColors } from "../../lib/ui";

const EMPTY: CardFields & { erp: string; notes: string } = {
  company: "", contact_name: "", contact_role: "", phone: "", alt_phone: "", email: "", website: "",
  city: "Chennai", area: "", address: "", erp: "", notes: "",
};

export default function AddLead() {
  const c = useColors();
  const [f, setF] = useState(EMPTY);
  const [reading, setReading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [read, setRead] = useState(false);
  const [next, setNext] = useState<NextPick>({ step: "", when: "" });
  const set = (k: keyof typeof EMPTY) => (v: string) => setF((x) => ({ ...x, [k]: v }));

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
    if (!next.step || !next.when) { setError("Pick the next step and when."); return; }
    setSaving(true);
    try {
      const lead = await api<Lead>("/sales/leads", { method: "POST", body: { ...f, source: "other", force, next_step_type: next.step, next_step_at: next.when } });
      setF(EMPTY);
      setNext({ step: "", when: "" });
      setRead(false);
      router.push(`/sales/lead/${lead.id}`);
    } catch (e) {
      if (e instanceof ApiError && e.status === 409) {
        Alert.alert("Looks like a lead we have", "A lead with this company or mobile is already there. Add a new one anyway?", [
          { text: "Cancel", style: "cancel" },
          { text: "Add anyway", onPress: () => save(true) },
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
        <ErpChips value={f.erp} onChange={set("erp")} />
        <NextStepPicker value={next} onChange={setNext} />
        <Field label="Contact person" value={f.contact_name} onChangeText={set("contact_name")} />
        <Field label="Designation" value={f.contact_role} onChangeText={set("contact_role")} />
        <Field label="Email" value={f.email} onChangeText={set("email")} keyboardType="email-address" autoCapitalize="none" />
        <Field label="Other phone" value={f.alt_phone} onChangeText={set("alt_phone")} keyboardType="phone-pad" />
        <Field label="City" value={f.city} onChangeText={set("city")} />
        <Field label="Area" value={f.area} onChangeText={set("area")} />
        <Field label="Address" value={f.address} onChangeText={set("address")} multiline />
        <Field label="Notes" value={f.notes} onChangeText={set("notes")} multiline placeholder="What they need, who decides…" />
        <ErrorLine text={error} />
        <View style={s.row}>
          <Button icon="person-add" label="Add lead" onPress={() => save()} busy={saving} disabled={reading} />
        </View>
      </ScrollView>
    </KeyboardAvoidingView>
  );
}
