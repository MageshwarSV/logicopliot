// Shared pieces of the Sales screens: the coloured band at the top (with the Super Admin's Support /
// Sales switch), a labelled text field, and the lead picker the Log tab opens.
import { router } from "expo-router";
import { ReactNode, useEffect, useState } from "react";
import { FlatList, Image, Pressable, RefreshControl, Text, TextInput, View, type TextInputProps } from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";

import { useAuth } from "./auth";
import { shade, usePortalColour } from "./portalColour";
import { STAGE_LABEL, STAGE_TONE, type Lead, type LeadList } from "./sales";
import { Card, Chip, Empty, ErrorLine, Icon, T, agoIso, s, useColors } from "./ui";
import { useLoad } from "./useLoad";

/** The other side of the app, for the Super Admin only. */
export function ModeSwitch() {
  const { role, mode, switchMode } = useAuth();
  if (role !== "super_admin") return null;
  const other = mode === "sales" ? "support" : "sales";
  return (
    <Pressable onPress={() => switchMode(other)} hitSlop={8} accessibilityRole="button"
      style={{ flexDirection: "row", alignItems: "center", gap: 4, borderRadius: 999, paddingHorizontal: 12, paddingVertical: 8,
        backgroundColor: "rgba(255,255,255,0.18)" }}>
      <Icon name="swap-horizontal" size={16} color="#FFFFFF" />
      <Text style={{ color: "#FFFFFF", fontSize: T.caption, fontWeight: "700" }}>{other === "sales" ? "Sales" : "Support"}</Text>
    </Pressable>
  );
}

/** Coloured band in the Sales portal colour, like the website's sidebar. */
export function Band({ hello, title, children }: { hello: string; title: string; children?: ReactNode }) {
  const portal = usePortalColour();
  const insets = useSafeAreaInsets();
  return (
    <View style={{ backgroundColor: portal, paddingTop: insets.top + 16, paddingHorizontal: 16, paddingBottom: 48,
      borderBottomLeftRadius: 24, borderBottomRightRadius: 24 }}>
      <View style={[s.row, { gap: 12 }]}>
        <Image source={require("../../assets/icon.png")} style={{ width: 40, height: 40, borderRadius: 12,
          borderWidth: 2, borderColor: shade(portal, 0.25) }} />
        <View style={{ flex: 1 }}>
          <Text style={{ color: "rgba(255,255,255,0.8)", fontSize: T.body }}>{hello}</Text>
          <Text style={{ color: "#FFFFFF", fontSize: T.display, fontWeight: "700" }}>{title}</Text>
        </View>
        <ModeSwitch />
      </View>
      {children}
    </View>
  );
}

export function Field({ label, required, ...rest }: { label: string; required?: boolean } & TextInputProps) {
  const c = useColors();
  return (
    <View style={{ marginBottom: 12 }}>
      <Text style={{ color: c.sub, fontSize: T.caption, fontWeight: "700", marginBottom: 4 }}>
        {label.toUpperCase()}{required ? <Text style={{ color: c.red }}> *</Text> : null}
      </Text>
      <TextInput placeholderTextColor={c.sub} {...rest}
        style={[{ borderWidth: 1, borderColor: c.line, backgroundColor: c.card, color: c.text, borderRadius: 12,
          paddingHorizontal: 14, paddingVertical: 12, fontSize: T.title }, rest.multiline && { minHeight: 88, textAlignVertical: "top" }]} />
    </View>
  );
}

export function SearchBox({ value, onChange, placeholder }: { value: string; onChange: (v: string) => void; placeholder: string }) {
  const c = useColors();
  return (
    <View style={[s.row, { backgroundColor: c.card, borderWidth: 1, borderColor: c.line, borderRadius: 12, paddingHorizontal: 12, marginBottom: 12 }]}>
      <Icon name="search" size={18} />
      <TextInput value={value} onChangeText={onChange} placeholder={placeholder} placeholderTextColor={c.sub}
        autoCorrect={false} style={{ flex: 1, color: c.text, fontSize: T.title, paddingVertical: 12 }} />
      {value ? <Pressable onPress={() => onChange("")} hitSlop={8}><Icon name="close-circle" size={18} /></Pressable> : null}
    </View>
  );
}

export function LeadCard({ lead, onPress }: { lead: Lead; onPress: () => void }) {
  const c = useColors();
  const nf = lead.next_followup;
  const late = nf && new Date(nf.due_at).getTime() < Date.now();
  return (
    <Card onPress={onPress} tone={late ? "amber" : undefined}>
      <Text style={{ color: c.text, fontSize: T.title, fontWeight: "700" }} numberOfLines={2}>{lead.company}</Text>
      <Text style={{ color: c.sub, fontSize: T.caption, marginTop: 4 }} numberOfLines={1}>
        {[lead.contact_name, lead.city, lead.erp].filter(Boolean).join(" · ") || "—"}
      </Text>
      <View style={[s.row, { flexWrap: "wrap", marginTop: 12 }]}>
        <Chip label={STAGE_LABEL[lead.stage]} tone={STAGE_TONE[lead.stage] ?? "brand"} />
        {nf ? <Chip icon="time" tone={late ? "amber" : undefined} label={`Next ${agoOrIn(nf.due_at)}`} /> : null}
      </View>
    </Card>
  );
}

/** "in 2 h", "3 days ago" - for a next follow-up. */
export function agoOrIn(iso: string): string {
  const m = Math.round((new Date(iso).getTime() - Date.now()) / 60000);
  if (m <= 0) return agoIso(iso);
  if (m < 60) return `in ${m} min`;
  if (m < 1440) return `in ${Math.round(m / 60)} h`;
  const d = Math.round(m / 1440);
  return `in ${d} day${d > 1 ? "s" : ""}`;
}

/** Search open leads; tapping one calls onPick. */
export function LeadPicker({ header, onPick }: { header?: ReactNode; onPick: (l: Lead) => void }) {
  const c = useColors();
  const [text, setText] = useState("");
  const [q, setQ] = useState("");
  useEffect(() => { const t = setTimeout(() => setQ(text.trim()), 300); return () => clearTimeout(t); }, [text]);
  const { data, error, refreshing, reload } = useLoad<LeadList>(`/sales/leads?stage=open${q ? `&q=${encodeURIComponent(q)}` : ""}`);
  return (
    <FlatList
      data={(data?.leads ?? []).slice(0, 100)}
      keyExtractor={(l) => l.id}
      keyboardShouldPersistTaps="handled"
      contentContainerStyle={{ padding: 16, paddingBottom: 32 }}
      refreshControl={<RefreshControl refreshing={refreshing} onRefresh={reload} tintColor={c.brand} />}
      ListHeaderComponent={<View>{header}<SearchBox value={text} onChange={setText} placeholder="Company, mobile, person, city" /><ErrorLine text={error} /></View>}
      ListEmptyComponent={data ? <Empty icon="search" text="No open lead found" hint="Try part of the company name or the mobile number." /> : null}
      renderItem={({ item }) => <LeadCard lead={item} onPress={() => onPick(item)} />}
    />
  );
}

export const openLead = (id: string) => router.push(`/sales/lead/${id}`);
