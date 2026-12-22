// Shared pieces of the Sales screens: the coloured band with the avatar (Me), a labelled text field, the
// lead card (swipe to Call / Log), the ERP picker, the next step picker, sheets and tabs, and the hook that
// opens the after-call sheet when the person comes back from a call.
import { router } from "expo-router";
import { ReactNode, useEffect, useRef, useState } from "react";
import { Animated, AppState, Image, KeyboardAvoidingView, Modal, PanResponder, Platform, Pressable, ScrollView, Text, TextInput, View, type TextInputProps } from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";

import { api } from "./api";
import { useAuth } from "./auth";
import { shade, usePortalColour } from "./portalColour";
import {
  DEMO_NEEDS, DEMO_RESULTS, FIT_LABEL, FIT_TONE, SHIPMENT_TYPES, INTEREST_LABEL, INTEREST_TONE, NEXT_STEPS, OPEN_STAGES, STAGE_LABEL, STEP_ICON, STEP_LABEL,
  callLead, dayAt, isPast, takeEndedCall, whatsapp, type ErpFit, type Lead, type LeadFull, type NextStep, type SalesErp } from "./sales";
import { Button, Card, Chip, ErrorLine, Icon, T, agoIso, s, useColors, when as whenText } from "./ui";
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

/** The person's initial, top right - opens Me (this week, reminders, log out). */
export function Avatar() {
  const { email } = useAuth();
  const letter = (email.trim()[0] || "?").toUpperCase();
  return (
    <Pressable onPress={() => router.push("/sales/me")} hitSlop={8} accessibilityRole="button" accessibilityLabel="Me"
      style={({ pressed }) => ({ width: 40, height: 40, borderRadius: 20, alignItems: "center", justifyContent: "center",
        backgroundColor: "rgba(255,255,255,0.22)", borderWidth: 2, borderColor: "rgba(255,255,255,0.6)", opacity: pressed ? 0.8 : 1 })}>
      <Text style={{ color: "#FFFFFF", fontSize: T.title, fontWeight: "700" }}>{letter}</Text>
    </Pressable>
  );
}

/** Find any lead (2026-12-23): the search button beside the avatar on every Sales tab. */
export function SearchButton() {
  return (
    <Pressable onPress={() => router.push("/sales/search")} hitSlop={8} accessibilityRole="button" accessibilityLabel="Find a lead"
      style={({ pressed }) => ({ width: 40, height: 40, borderRadius: 20, alignItems: "center", justifyContent: "center",
        backgroundColor: "rgba(255,255,255,0.22)", opacity: pressed ? 0.8 : 1 })}>
      <Icon name="search" size={20} color="#FFFFFF" />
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
        <SearchButton />
        <Avatar />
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

/** The lead's ERP, coloured by ERP fit: green Ready, amber Coming, grey Other; "ERP ?" when not known. */
export function ErpBadge({ erp, fit }: { erp: string; fit: ErpFit }) {
  return <Chip label={erp || "ERP ?"} tone={erp ? FIT_TONE[fit] : "amber"} icon={fit === "ready" ? "checkmark-circle" : undefined} />;
}

/** A lead in a list (spec section 3): company + ERP, person · role · area, interest · stage · next step,
 *  last contact with Call / WhatsApp. Swipe right = Call, swipe left = Log (the after-call sheet). */
export function LeadCard({ lead, onPress }: { lead: Lead; onPress: () => void }) {
  const c = useColors();
  const late = isPast(lead.next_step_at);
  const last = lead.last_contact_at ? `Last contact ${agoIso(lead.last_contact_at)}` : "Never contacted";
  const open = OPEN_STAGES.includes(lead.stage);
  return (
    <SwipeRow onRight={lead.phone ? () => callLead(lead.id, lead.phone, late ? lead.next_followup?.id : undefined) : undefined}
      onLeft={open ? () => router.push(`/sales/log/${lead.id}`) : undefined}>
      <Card onPress={onPress} tone={late ? "amber" : undefined}>
        <View style={[s.row, { justifyContent: "space-between", alignItems: "flex-start" }]}>
          <Text style={{ color: c.text, fontSize: T.title, fontWeight: "700", flex: 1 }} numberOfLines={2}>{lead.company}</Text>
          <ErpBadge erp={lead.erp} fit={lead.erp_fit} />
        </View>
        <Text style={{ color: c.sub, fontSize: T.caption, marginTop: 4 }} numberOfLines={1}>
          {[lead.contact_name, lead.contact_role, lead.area || lead.city].filter(Boolean).join(" · ") || "—"}
        </Text>
        <View style={[s.row, { marginTop: 8, gap: 4 }]}>
          {lead.interest ? <View style={{ width: 8, height: 8, borderRadius: 4, backgroundColor: c[INTEREST_TONE[lead.interest]] }} /> : null}
          <Text style={{ color: late ? c.amber : c.text, fontSize: T.caption, fontWeight: "700", flex: 1 }} numberOfLines={1}>
            {[lead.interest ? INTEREST_LABEL[lead.interest] : "", STAGE_LABEL[lead.stage],
              open ? `Next: ${nextLine(lead.next_step_type, lead.next_step_at)}` : ""].filter(Boolean).join(" · ")}
          </Text>
        </View>
        <View style={[s.row, { justifyContent: "space-between", marginTop: 8 }]}>
          <Text style={{ color: c.sub, fontSize: T.caption }}>{last}</Text>
          {lead.phone ? (
            <View style={[s.row, { gap: 16 }]}>
              <Pressable onPress={() => callLead(lead.id, lead.phone)} hitSlop={10} accessibilityLabel="Call"><Icon name="call" size={20} color={c.brand} /></Pressable>
              <Pressable onPress={() => whatsapp(lead.phone)} hitSlop={10} accessibilityLabel="WhatsApp"><Icon name="logo-whatsapp" size={20} color={c.green} /></Pressable>
            </View>
          ) : null}
        </View>
      </Card>
    </SwipeRow>
  );
}

const SWIPE = 88;
/** Swipe a row sideways (React Native's own PanResponder - no extra library, so it ships by OTA). */
export function SwipeRow({ children, onRight, onLeft }: { children: ReactNode; onRight?: () => void; onLeft?: () => void }) {
  const c = useColors();
  const [x] = useState(() => new Animated.Value(0));
  const [dir, setDir] = useState<"right" | "left" | null>(null);
  const rightRef = useRef(onRight);
  const leftRef = useRef(onLeft);
  useEffect(() => { rightRef.current = onRight; leftRef.current = onLeft; }, [onRight, onLeft]);
  // The refs are read only inside the touch handlers (never while drawing) - the rule cannot see that.
  // eslint-disable-next-line react-hooks/refs
  const [pan] = useState(() => PanResponder.create({
    onMoveShouldSetPanResponder: (_e, g) => Math.abs(g.dx) > 16 && Math.abs(g.dx) > Math.abs(g.dy) * 2,
    onPanResponderMove: (_e, g) => {
      const dx = (g.dx > 0 && !rightRef.current) || (g.dx < 0 && !leftRef.current) ? g.dx / 6 : g.dx;
      x.setValue(Math.max(-140, Math.min(140, dx)));
      setDir(g.dx > 0 ? "right" : g.dx < 0 ? "left" : null);
    },
    onPanResponderRelease: (_e, g) => {
      if (g.dx > SWIPE) rightRef.current?.();
      else if (g.dx < -SWIPE) leftRef.current?.();
      Animated.spring(x, { toValue: 0, useNativeDriver: true, bounciness: 6 }).start(() => setDir(null));
    },
    onPanResponderTerminate: () => { Animated.spring(x, { toValue: 0, useNativeDriver: true }).start(() => setDir(null)); },
  }));
  return (
    <View>
      {dir ? (
        <View style={{ position: "absolute", top: 0, bottom: 12, left: 0, right: 0, borderRadius: 16, flexDirection: "row",
          alignItems: "center", justifyContent: dir === "right" ? "flex-start" : "flex-end", paddingHorizontal: 24,
          backgroundColor: dir === "right" ? c.greenSoft : c.brandSoft }}>
          <Icon name={dir === "right" ? "call" : "create"} size={22} color={dir === "right" ? c.green : c.brand} />
          <Text style={{ color: dir === "right" ? c.green : c.brand, fontSize: T.body, fontWeight: "700", marginHorizontal: 8 }}>
            {dir === "right" ? (onRight ? "Call" : "") : (onLeft ? "Log" : "")}
          </Text>
        </View>
      ) : null}
      <Animated.View style={{ transform: [{ translateX: x }] }} {...pan.panHandlers}>{children}</Animated.View>
    </View>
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

/** Which ERP: the admin's ERP list (Ready first), "Other" with a typed name, or "Don't know". The value is
 *  text; the server files it under the list by name or alias. */
export function ErpChips({ value, onChange }: { value: string; onChange: (v: string) => void }) {
  const c = useColors();
  const { data } = useLoad<{ erps: SalesErp[] }>("/sales/erps");
  const erps = [...(data?.erps ?? [])].sort((a, b) => ["ready", "coming", "other"].indexOf(a.fit) - ["ready", "coming", "other"].indexOf(b.fit));
  const listed = erps.find((e) => e.name.toLowerCase() === value.trim().toLowerCase());
  const [typing, setTyping] = useState(false);
  const other = typing || (!!value.trim() && !!data && !listed);
  return (
    <View style={{ marginBottom: 12 }}>
      <Text style={{ color: c.sub, fontSize: T.caption, fontWeight: "700", marginBottom: 4 }}>ERP THEY USE</Text>
      <View style={[s.row, { flexWrap: "wrap" }]}>
        {erps.map((e) => (
          <Chip key={e.id} tone="brand" active={!other && listed?.id === e.id} icon={e.fit === "ready" ? "checkmark-circle" : undefined}
            label={`${e.name} · ${FIT_LABEL[e.fit]}`} onPress={() => { setTyping(false); onChange(e.name); }} />
        ))}
        <Chip tone="brand" active={other} label="Other" onPress={() => { setTyping(true); if (listed) onChange(""); }} />
        <Chip tone="brand" active={!other && !value.trim()} label="Don't know" onPress={() => { setTyping(false); onChange(""); }} />
      </View>
      {other ? (
        <TextInput value={value} onChangeText={onChange} placeholder="The ERP's name" placeholderTextColor={c.sub}
          style={{ marginTop: 8, borderWidth: 1, borderColor: c.line, backgroundColor: c.card, color: c.text, borderRadius: 12,
            paddingHorizontal: 14, paddingVertical: 12, fontSize: T.title }} />
      ) : null}
    </View>
  );
}

export const openLead = (id: string) => router.push(`/sales/lead/${id}`);
/** Open the lead with "Book a demo" already open. */
export const bookDemoFor = (id: string) => router.push(`/sales/lead/${id}?do=demo`);

/** The next step and when - a lead always has one. To clear it after a save, give it a new `key`. Quick days (Today evening, Tomorrow, In 3 days, Next week)
 *  or "Pick a day" (the next two weeks) with a time. `when` is ISO, "" until picked. */
export type NextPick = { step: NextStep | ""; when: string };
const QUICK: { key: string; label: string; days: number; hour: number }[] = [
  { key: "today", label: "Today 6 PM", days: 0, hour: 18 }, { key: "tomorrow", label: "Tomorrow", days: 1, hour: 11 },
  { key: "3days", label: "In 3 days", days: 3, hour: 11 }, { key: "week", label: "Next week", days: 7, hour: 11 },
];
const HOURS = [10, 12, 15, 18];
const hourLabel = (h: number) => `${h > 12 ? h - 12 : h} ${h >= 12 ? "PM" : "AM"}`;
function dayLabel(days: number): string {
  const d = new Date(Date.now() + days * 86400000);
  return d.toLocaleDateString("en-IN", { timeZone: "Asia/Kolkata", weekday: "short", day: "numeric" });
}

export function NextStepPicker({ value, onChange, title = "Next step", steps = NEXT_STEPS, noWhen = [] }: {
  value: NextPick; onChange: (v: NextPick) => void; title?: string; steps?: NextStep[];
  /** steps whose time is picked elsewhere (Demo: the demo booking below the picker) */
  noWhen?: NextStep[];
}) {
  const c = useColors();
  const [quick, setQuick] = useState<string>("");
  const [day, setDay] = useState<number | null>(null);
  const [hour, setHour] = useState(11);
  const pickQuick = (q: (typeof QUICK)[number]) => { setQuick(q.key); setDay(null); onChange({ ...value, when: dayAt(q.days, q.hour) }); };
  const pickDay = (d: number, h = hour) => { setQuick("pick"); setDay(d); setHour(h); onChange({ ...value, when: dayAt(d, h) }); };
  const head = (t: string) => <Text style={{ color: c.sub, fontSize: T.caption, fontWeight: "700", marginBottom: 4 }}>{t}</Text>;
  return (
    <View style={{ marginBottom: 12 }}>
      {head(`${title.toUpperCase()} *`)}
      <View style={[s.row, { flexWrap: "wrap", marginBottom: 12 }]}>
        {steps.map((k) => (
          <Chip key={k} tone="brand" icon={STEP_ICON[k]} active={value.step === k} label={STEP_LABEL[k]} onPress={() => onChange({ ...value, step: k })} />
        ))}
      </View>
      {value.step && noWhen.includes(value.step) ? null : <>
      {head("WHEN *")}
      <View style={[s.row, { flexWrap: "wrap" }]}>
        {QUICK.map((q) => <Chip key={q.key} tone="brand" active={quick === q.key} label={q.label} onPress={() => pickQuick(q)} />)}
        <Chip tone="brand" icon="calendar-outline" active={quick === "pick"} label="Pick a day" onPress={() => pickDay(day ?? 1)} />
      </View>
      {quick === "pick" ? (
        <>
          <View style={[s.row, { flexWrap: "wrap", marginTop: 8 }]}>
            {Array.from({ length: 14 }, (_, i) => i + 1).map((d) => (
              <Chip key={d} tone="brand" active={day === d} label={dayLabel(d)} onPress={() => pickDay(d)} />
            ))}
          </View>
          <View style={[s.row, { flexWrap: "wrap", marginTop: 8 }]}>
            {HOURS.map((h) => <Chip key={h} tone="brand" icon="time-outline" active={hour === h} label={hourLabel(h)} onPress={() => pickDay(day ?? 1, h)} />)}
          </View>
        </>
      ) : null}
      {value.when ? <Text style={{ color: c.sub, fontSize: T.caption, marginTop: 8 }}>{whenText(value.when)}</Text> : null}
      </>}
    </View>
  );
}

/** Booking a demo (2026-12-22) - the after-call sheet when the next step is Demo, and "Book demo" on the lead:
 *  online / at their office, the day and time (India time), who joins (the lead's people), and for an online
 *  demo the meeting link. Saving books a real demo, which moves the lead to Demo Scheduled. */
export type DemoPick = { type: "online" | "in_person"; day: number | null; hour: number; who: string[]; others: string; link: string };
export const NEW_DEMO: DemoPick = { type: "online", day: null, hour: 15, who: [], others: "", link: "" };
const DEMO_HOURS = [10, 11, 12, 14, 15, 16, 17];
const istHour = () => Number(new Date().toLocaleString("en-IN", { timeZone: "Asia/Kolkata", hour: "numeric", hour12: false }));
export const demoReady = (p: DemoPick) => p.day != null;
export function demoBody(p: DemoPick) {
  const who = [...p.who, ...p.others.split(",").map((x) => x.trim()).filter(Boolean)];
  return { at: dayAt(p.day ?? 1, p.hour), demo_type: p.type, attendees: who.join(", "), place: p.type === "online" ? p.link.trim() : "" };
}
/** The WhatsApp text for an online demo: when, and the link if there is one. */
export function demoMessage(company: string, p: DemoPick): string {
  const b = demoBody(p);
  return `Cargora demo for ${company}: ${whenText(b.at)}${b.place ? `\nJoin here: ${b.place}` : ""}`;
}

export function DemoFields({ value, onChange, people }: {
  value: DemoPick; onChange: (v: DemoPick) => void; people: { name: string; phone: string }[];
}) {
  const c = useColors();
  const set = (x: Partial<DemoPick>) => onChange({ ...value, ...x });
  const head = (t: string) => <Text style={{ color: c.sub, fontSize: T.caption, fontWeight: "700", marginBottom: 4, marginTop: 8 }}>{t}</Text>;
  const nowH = istHour();
  const hours = value.day === 0 ? DEMO_HOURS.filter((h) => h > nowH) : DEMO_HOURS;
  const names = [...new Set(people.map((p) => p.name.trim()).filter(Boolean))];
  return (
    <View style={{ marginBottom: 12 }}>
      <Text style={{ color: c.text, fontSize: T.title, fontWeight: "700", marginBottom: 4 }}>Book the demo</Text>
      <View style={[s.row, { flexWrap: "wrap" }]}>
        <Chip tone="brand" icon="desktop-outline" active={value.type === "online"} label="Online" onPress={() => set({ type: "online" })} />
        <Chip tone="brand" icon="business-outline" active={value.type === "in_person"} label="At their office" onPress={() => set({ type: "in_person" })} />
      </View>
      {head("DATE *")}
      <View style={[s.row, { flexWrap: "wrap" }]}>
        {Array.from({ length: 14 }, (_, i) => i).filter((d) => d > 0 || DEMO_HOURS.some((h) => h > nowH)).map((d) => (
          <Chip key={d} tone="brand" active={value.day === d} label={d === 0 ? "Today" : d === 1 ? "Tomorrow" : dayLabel(d)}
            onPress={() => set({ day: d, hour: d === 0 && value.hour <= nowH ? (DEMO_HOURS.find((h) => h > nowH) ?? value.hour) : value.hour })} />
        ))}
      </View>
      {head("TIME *")}
      <View style={[s.row, { flexWrap: "wrap" }]}>
        {hours.map((h) => <Chip key={h} tone="brand" icon="time-outline" active={value.hour === h} label={hourLabel(h)} onPress={() => set({ hour: h })} />)}
      </View>
      {head("WHO JOINS")}
      {names.length ? (
        <View style={[s.row, { flexWrap: "wrap", marginBottom: 8 }]}>
          {names.map((n) => (
            <Chip key={n} tone="brand" icon={value.who.includes(n) ? "checkbox" : "square-outline"} active={value.who.includes(n)} label={n}
              onPress={() => set({ who: value.who.includes(n) ? value.who.filter((x) => x !== n) : [...value.who, n] })} />
          ))}
        </View>
      ) : null}
      <Field label={names.length ? "Others" : "Names"} value={value.others} onChangeText={(v) => set({ others: v })} placeholder="e.g. Saravanan (ops)" />
      {value.type === "online" ? (
        <Field label="Meeting link" value={value.link} onChangeText={(v) => set({ link: v })} placeholder="Google Meet / Zoom link (optional)"
          autoCapitalize="none" keyboardType="url" />
      ) : null}
      {value.day != null ? (
        <Card tone="green">
          <Text style={{ color: c.text, fontSize: T.body }}>
            {`→ ${whenText(demoBody(value).at)}. Moves the lead to `}<Text style={{ fontWeight: "700" }}>Demo Scheduled</Text>
            {value.type === "online" ? " - then send the time and link on WhatsApp." : "."}
          </Text>
        </Card>
      ) : null}
    </View>
  );
}

/** After a call made from the app (callLead): when the person comes back, open the after-call sheet. Mount once. */
export function useAfterCall() {
  useEffect(() => {
    const sub = AppState.addEventListener("change", (st) => {
      if (st !== "active") return;
      const ended = takeEndedCall();
      if (ended) router.push(`/sales/log/${ended.leadId}?call=1&secs=${ended.secs}${ended.fu ? `&fu=${ended.fu}` : ""}`);
    });
    return () => sub.remove();
  }, []);
}

/** Why a lead is high on "Best to call" - small tags (from the server's score). */
export function WhyTags({ why }: { why: string[] }) {
  const c = useColors();
  if (!why.length) return null;
  return (
    <View style={[s.row, { flexWrap: "wrap", gap: 4, marginTop: 8 }]}>
      {why.map((w) => (
        <View key={w} style={{ backgroundColor: c.brandSoft, borderRadius: 8, paddingHorizontal: 8, paddingVertical: 2 }}>
          <Text style={{ color: c.brand, fontSize: T.caption, fontWeight: "700" }}>{w}</Text>
        </View>
      ))}
    </View>
  );
}

/** "Call · late since 18 Dec" / "Demo · today 3:00 pm" - a lead's next step in one line. */
export function nextLine(step: string, at: string | null | undefined): string {
  const label = STEP_LABEL[step as NextStep] ?? "Next step";
  if (!at) return `${label} · not planned`;
  return new Date(at).getTime() < Date.now() ? `${label} · late, ${agoOrIn(at)}` : `${label} · ${whenText(at)}`;
}

/** A sheet from the bottom (the phone's own Modal) - a small form or a choice without leaving the screen. */
export function Sheet({ open, title, onClose, children }: { open: boolean; title: string; onClose: () => void; children: ReactNode }) {
  const c = useColors();
  const insets = useSafeAreaInsets();
  return (
    <Modal visible={open} transparent animationType="slide" onRequestClose={onClose}>
      <KeyboardAvoidingView style={{ flex: 1 }} behavior={Platform.OS === "ios" ? "padding" : undefined}>
        <Pressable style={{ flex: 1, backgroundColor: "rgba(0,0,0,0.35)" }} onPress={onClose} />
        <View style={{ backgroundColor: c.bg, borderTopLeftRadius: 24, borderTopRightRadius: 24, maxHeight: "85%",
          paddingBottom: insets.bottom + 16 }}>
          <View style={[s.row, { justifyContent: "space-between", padding: 16, paddingBottom: 8 }]}>
            <Text style={{ color: c.text, fontSize: T.title, fontWeight: "700", flex: 1 }}>{title}</Text>
            <Pressable onPress={onClose} hitSlop={12} accessibilityLabel="Close"><Icon name="close" size={24} /></Pressable>
          </View>
          <ScrollView contentContainerStyle={{ padding: 16, paddingTop: 8 }} keyboardShouldPersistTaps="handled">{children}</ScrollView>
        </View>
      </KeyboardAvoidingView>
    </Modal>
  );
}

/** Segmented tabs inside a screen (Activity / Details / Pitch). */
export function Segments<K extends string>({ items, value, onChange }: { items: { key: K; label: string }[]; value: K; onChange: (k: K) => void }) {
  const c = useColors();
  return (
    <View style={[s.row, { backgroundColor: c.card, borderRadius: 12, padding: 4, borderWidth: 1, borderColor: c.line, marginTop: 16 }]}>
      {items.map((i) => (
        <Pressable key={i.key} onPress={() => onChange(i.key)} accessibilityRole="tab" accessibilityState={{ selected: value === i.key }}
          style={{ flex: 1, alignItems: "center", paddingVertical: 8, borderRadius: 8, backgroundColor: value === i.key ? c.brand : "transparent" }}>
          <Text style={{ color: value === i.key ? "#FFFFFF" : c.sub, fontSize: T.body, fontWeight: "700" }}>{i.label}</Text>
        </Pressable>
      ))}
    </View>
  );
}

/** "How did the demo go?" (2026-12-22) - from Today, the lead and Pipeline once a demo's time has passed: the
 *  result, what they need to decide, who decides, a note and the next step. Saving uses the demo feedback the
 *  website uses (PATCH /sales/demos/{id}): a demo held moves the lead to Decision Pending. */
export function DemoFeedbackSheet({ demo, company, decider: was = "", onClose, onDone }: {
  demo: { id: string; at: string; demo_type: string }; company: string; decider?: string; onClose: () => void; onDone: () => void;
}) {
  const c = useColors();
  const [result, setResult] = useState("");
  const [needs, setNeeds] = useState<string[]>([]);
  const [decider, setDecider] = useState(was);
  const [note, setNote] = useState("");
  const [next, setNext] = useState<NextPick>({ step: "proposal", when: "" });
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const held = !!result && result !== "no_show";
  const nextOptional = result === "not_interested";
  const save = async () => {
    if (!result) { setErr("Pick how it went."); return; }
    const plan = !!(next.step && next.when);
    if (!plan && !nextOptional) { setErr("Pick the next step and when - a lead always has one."); return; }
    setBusy(true); setErr(null);
    try {
      await api(`/sales/demos/${demo.id}`, { method: "PATCH", body: {
        action: "feedback", outcome: result, feedback: note.trim(), needs: held ? needs : [], decider: decider.trim(),
        next: plan ? { step: next.step, due_at: next.when, note: "" } : null,
      } });
      onDone();
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  const head = (t: string) => <Text style={{ color: c.text, fontSize: T.title, fontWeight: "700", marginBottom: 8, marginTop: 8 }}>{t}</Text>;
  return (
    <Sheet open title="How did the demo go?" onClose={onClose}>
      <Text style={{ color: c.sub, fontSize: T.body, marginBottom: 8 }}>
        {company} · {demo.demo_type === "online" ? "online" : "in person"} · {whenText(demo.at)}
      </Text>
      {head("Result")}
      <View style={[s.row, { flexWrap: "wrap" }]}>
        {DEMO_RESULTS.map((r) => <Chip key={r.key} tone="brand" active={result === r.key} label={r.label} onPress={() => setResult(r.key)} />)}
      </View>
      {held ? (
        <>
          {head("What do they need to decide?")}
          <View style={[s.row, { flexWrap: "wrap", marginBottom: 8 }]}>
            {DEMO_NEEDS.map((n) => (
              <Chip key={n.key} tone="brand" active={needs.includes(n.key)} label={n.label}
                onPress={() => setNeeds((x) => (x.includes(n.key) ? x.filter((k) => k !== n.key) : [...x, n.key]))} />
            ))}
          </View>
          <Field label="Who decides" value={decider} onChangeText={setDecider} placeholder="e.g. P.V. Nagaraj (MD)" />
        </>
      ) : null}
      <Field label="Note" value={note} onChangeText={setNote} multiline placeholder="What they liked, jobs a month, worries…" />
      <NextStepPicker value={next} onChange={setNext} title={nextOptional ? "Next step (optional)" : "Next step"}
        steps={["proposal", "call", "meeting", "send_details", "wait"]} />
      {result ? (
        <Card tone={held ? "green" : "amber"}>
          <Text style={{ color: c.text, fontSize: T.body }}>
            {held ? <>→ Moves the lead to <Text style={{ fontWeight: "700" }}>Decision Pending</Text></>
              : "The lead stays at Demo Scheduled - book the demo again from the lead."}
            {result === "not_interested" ? " If they are out, mark the lead Lost under … on the lead." : ""}
          </Text>
        </Card>
      ) : null}
      <ErrorLine text={err} />
      <View style={s.row}><Button icon="checkmark" label="Save" onPress={() => void save()} busy={busy} /></View>
    </Sheet>
  );
}

/** A date `days` from today in India, as YYYY-MM-DD. */
function istDay(days: number): string {
  const ist = new Date(Date.now() + 330 * 60000 + days * 86400000);
  return ist.toISOString().slice(0, 10);
}
const dayName = (iso: string) => new Date(`${iso}T12:00:00Z`).toLocaleDateString("en-IN", { weekday: "short", day: "numeric", month: "short", year: "numeric" });
function firstOfNextMonth(): string {
  const ist = new Date(Date.now() + 330 * 60000);
  return new Date(Date.UTC(ist.getUTCFullYear(), ist.getUTCMonth() + 1, 1)).toISOString().slice(0, 10);
}
const shiftDay = (iso: string, by: number) => new Date(Date.parse(`${iso}T12:00:00Z`) + by * 86400000).toISOString().slice(0, 10);

/** Hand over to Support (2026-12-22) - moving a lead to Implementation Pending, where sales ends: the price
 *  agreed, start date, shipment types, ERP, jobs a month, who at the client helps with the setup, and notes.
 *  Saving makes the customer record and alerts the Support team (POST /sales/leads/{id}/handover). */
export function HandoverSheet({ leadId, onClose, onDone }: { leadId: string; onClose: () => void; onDone: () => void }) {
  const { data: l, error } = useLoad<LeadFull>(`/sales/leads/${leadId}`);
  return (
    <Sheet open title={l ? `Hand over · ${l.company}` : "Hand over to Support"} onClose={onClose}>
      <ErrorLine text={error} />
      {l ? <HandoverForm l={l} onDone={onDone} /> : null}
    </Sheet>
  );
}

function HandoverForm({ l, onDone }: { l: LeadFull; onDone: () => void }) {
  const c = useColors();
  const people = [...l.contacts.map((p) => ({ name: p.name, phone: p.phone })), { name: l.contact_name, phone: l.phone }]
    .filter((p, i, all) => p.name.trim() && all.findIndex((x) => x.name === p.name) === i);
  const [price, setPrice] = useState(String(l.pricing.price_page || ""));
  const [fee, setFee] = useState("");
  const [start, setStart] = useState(istDay(14));
  const [streams, setStreams] = useState<string[]>(l.streams);
  const [erp, setErp] = useState(l.erp);
  const [jobs, setJobs] = useState(l.jobs_month ? String(l.jobs_month) : "");
  const [who, setWho] = useState(people[0]?.name ?? "");
  const [phone, setPhone] = useState(people[0]?.phone ?? "");
  const [notes, setNotes] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const save = async () => {
    const p = Number(price.replace(/[^0-9.]/g, ""));
    if (!(p > 0)) { setErr("Give the price agreed a page."); return; }
    if (!streams.length) { setErr("Pick the shipment types they start with."); return; }
    if (!who.trim()) { setErr("Who at the client helps Support with the setup?"); return; }
    setBusy(true); setErr(null);
    try {
      await api(`/sales/leads/${l.id}/handover`, { method: "POST", body: {
        price_page: p, platform_fee: Number(fee.replace(/[^0-9.]/g, "")) || 0, start_date: start, streams, erp: erp.trim(),
        jobs_month: Number(jobs.replace(/\D/g, "")) || null, setup_contact: who.trim(), setup_phone: phone.trim(), notes: notes.trim(),
      } });
      onDone();
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  const head = (t: string) => <Text style={{ color: c.sub, fontSize: T.caption, fontWeight: "700", marginBottom: 4, marginTop: 4 }}>{t}</Text>;
  return (
    <View>
      <Text style={{ color: c.sub, fontSize: T.body, marginBottom: 12 }}>{"Sales' job ends here. Support gets this to start the setup."}</Text>
      <Field label="Price agreed (₹ a page)" required value={price} onChangeText={setPrice} keyboardType="decimal-pad" />
      <Field label="Platform fee (₹ a month, if agreed)" value={fee} onChangeText={setFee} keyboardType="number-pad" />
      {head("START DATE *")}
      <View style={[s.row, { flexWrap: "wrap" }]}>
        <Chip tone="brand" active={start === istDay(7)} label="In 1 week" onPress={() => setStart(istDay(7))} />
        <Chip tone="brand" active={start === istDay(14)} label="In 2 weeks" onPress={() => setStart(istDay(14))} />
        <Chip tone="brand" active={start === firstOfNextMonth()} label="1st of next month" onPress={() => setStart(firstOfNextMonth())} />
      </View>
      <View style={[s.row, { marginTop: 8, marginBottom: 12 }]}>
        <Chip tone="brand" icon="remove" label="Day" onPress={() => setStart((d) => (d > istDay(0) ? shiftDay(d, -1) : d))} />
        <Text style={{ color: c.text, fontSize: T.title, fontWeight: "700", flex: 1, textAlign: "center" }}>{dayName(start)}</Text>
        <Chip tone="brand" icon="add" label="Day" onPress={() => setStart((d) => shiftDay(d, 1))} />
      </View>
      {head("SHIPMENT TYPES *")}
      <View style={[s.row, { flexWrap: "wrap", marginBottom: 12 }]}>
        {SHIPMENT_TYPES.map((t) => (
          <Chip key={t} tone="brand" active={streams.includes(t)} label={t}
            onPress={() => setStreams((x) => (x.includes(t) ? x.filter((y) => y !== t) : [...x, t]))} />
        ))}
      </View>
      <ErpChips value={erp} onChange={setErp} />
      <Field label="Jobs a month" value={jobs} onChangeText={setJobs} keyboardType="number-pad" />
      {head("CLIENT CONTACT FOR SETUP *")}
      {people.length ? (
        <View style={[s.row, { flexWrap: "wrap", marginBottom: 8 }]}>
          {people.map((p) => <Chip key={p.name} tone="brand" active={who === p.name} label={p.name} onPress={() => { setWho(p.name); setPhone(p.phone); }} />)}
        </View>
      ) : null}
      <Field label="Name" required value={who} onChangeText={setWho} />
      <Field label="Phone" value={phone} onChangeText={setPhone} keyboardType="phone-pad" />
      <Field label="Notes for Support" value={notes} onChangeText={setNotes} multiline placeholder="What goes live first, sample documents, who sends them…" />
      <Card tone="green">
        <Text style={{ color: c.text, fontSize: T.body }}>→ Moves the lead to <Text style={{ fontWeight: "700" }}>Implementation Pending</Text>, makes the customer record and alerts the Support team.</Text>
      </Card>
      <ErrorLine text={err} />
      <View style={s.row}><Button icon="people-circle-outline" label="Hand over to Support" onPress={() => void save()} busy={busy} /></View>
    </View>
  );
}
