// Shared look of the Support app (restyled 2026-12-18 with the mobile-app-ui-design guidance):
// - Cargora's own colours (the website's brand blue and ink), 60 / 30 / 10: light neutral
//   background, ink text, blue only for actions and the current choice; red / amber / green only
//   for what is actually wrong or done.
// - 4 text sizes (12 / 14 / 16 / 24) and 2 weights (400 / 700); numbers bigger than their labels.
// - 8-point spacing (4 / 8 / 12 / 16 / 24 / 32).
// - White cards with a soft blue-tinted shadow; a coloured bar on the left marks a problem
//   instead of colouring the whole card.
// Light and dark follow the phone.
import Ionicons from "@expo/vector-icons/Ionicons";
import { ComponentProps, ReactNode } from "react";
import { ActivityIndicator, Pressable, StyleSheet, Text, View, useColorScheme } from "react-native";

const light = {
  bg: "#F5F7FB", card: "#FFFFFF", text: "#09153A", sub: "#5E6A86", line: "#E6EAF2",
  brand: "#2C65EB", brandSoft: "#EEF3FD", shadow: "#2C65EB",
  red: "#DC2626", redSoft: "#FEF2F2", amber: "#B45309", amberSoft: "#FFF7E6",
  green: "#047857", greenSoft: "#ECFDF5", blue: "#1F95BD", blueSoft: "#EAF7FB",
};
const dark: typeof light = {
  bg: "#0A1024", card: "#141B33", text: "#F1F4FA", sub: "#97A2BC", line: "#25304D",
  brand: "#6F95F2", brandSoft: "#1A2650", shadow: "#000000",
  red: "#F87171", redSoft: "#3B1219", amber: "#FBBF24", amberSoft: "#3A2A08",
  green: "#34D399", greenSoft: "#0B2E24", blue: "#5BC5E4", blueSoft: "#0E2A36",
};
export type Palette = typeof light;
export type Tone = "red" | "amber" | "green" | "blue";
export type IconName = ComponentProps<typeof Ionicons>["name"];

export function useColors(): Palette {
  return useColorScheme() === "dark" ? dark : light;
}

/** The only four text sizes in the app. */
export const T = { caption: 12, body: 14, title: 16, display: 24 } as const;

const IST = "Asia/Kolkata";

export function when(iso: string | null | undefined): string {
  if (!iso) return "—";
  const d = new Date(iso);
  return d.toLocaleString("en-IN", {
    timeZone: IST, day: "2-digit", month: "short", hour: "numeric", minute: "2-digit", hour12: true,
  });
}

export function ago(minutes: number | null | undefined): string {
  if (minutes == null) return "";
  if (minutes < 1) return "just now";
  if (minutes < 60) return `${minutes} min ago`;
  const h = Math.floor(minutes / 60);
  if (h < 24) return `${h} h ${minutes % 60} min ago`;
  const d = Math.floor(h / 24);
  return `${d} day${d > 1 ? "s" : ""} ago`;
}

export function agoIso(iso: string | null | undefined): string {
  if (!iso) return "";
  return ago(Math.max(0, Math.round((Date.now() - new Date(iso).getTime()) / 60000)));
}

/** 3 h, 2 days - whole units, so "2 days" means two full days have passed. */
export function spanText(from: string, to?: string | null): string {
  const min = Math.max(0, Math.floor(((to ? new Date(to) : new Date()).getTime() - new Date(from).getTime()) / 60000));
  if (min < 60) return `${min} min`;
  if (min < 24 * 60) return `${Math.floor(min / 60)} h`;
  const d = Math.floor(min / 1440);
  return `${d} day${d === 1 ? "" : "s"}`;
}

/** How long a ticket has been waiting: orange after 1 day, red after 2 days. Fixed: how long it took. */
export function AgeChip({ item }: { item: { created_at: string; fixed_at: string | null; status: string } }) {
  if (item.status === "fixed") return item.fixed_at ? <Chip label={`Fixed in ${spanText(item.created_at, item.fixed_at)}`} tone="green" /> : null;
  const hours = (Date.now() - new Date(item.created_at).getTime()) / 3600000;
  return <Chip icon="time-outline" label={spanText(item.created_at)} tone={hours >= 48 ? "red" : hours >= 24 ? "amber" : undefined} />;
}

export function Icon({ name, size = 20, color }: { name: IconName; size?: number; color?: string }) {
  const c = useColors();
  return <Ionicons name={name} size={size} color={color ?? c.sub} />;
}

/** A white card with a soft shadow. tone puts a coloured bar on the left (a problem, or done). */
export function Card({ children, tone, onPress }: { children: ReactNode; tone?: Tone; onPress?: () => void }) {
  const c = useColors();
  const body = (
    <View style={[s.card, { backgroundColor: c.card, shadowColor: c.shadow, borderColor: c.line }]}>
      {tone && <View style={[s.bar, { backgroundColor: c[tone] }]} />}
      <View style={{ paddingLeft: tone ? 8 : 0 }}>{children}</View>
    </View>
  );
  if (!onPress) return body;
  return (
    <Pressable onPress={onPress} style={({ pressed }) => ({ opacity: pressed ? 0.85 : 1, transform: [{ scale: pressed ? 0.99 : 1 }] })}>
      {body}
    </Pressable>
  );
}

export function Chip({ label, tone, onPress, active, icon }: {
  label: string; tone?: Tone | "brand"; onPress?: () => void; active?: boolean; icon?: IconName;
}) {
  const c = useColors();
  const fg = tone ? c[tone] : c.sub;
  const bg = active ? c.brand : tone ? c[`${tone}Soft` as const] : c.bg;
  const color = active ? "#FFFFFF" : fg;
  return (
    <Pressable onPress={onPress} disabled={!onPress} hitSlop={8}
      style={[s.chip, { backgroundColor: bg, borderColor: active ? c.brand : onPress ? c.line : "transparent" }]}>
      {icon && <Ionicons name={icon} size={14} color={color} />}
      <Text style={{ color, fontSize: T.caption, fontWeight: "700" }}>{label}</Text>
    </Pressable>
  );
}

export function Button({ label, onPress, kind = "primary", busy, disabled, icon }: {
  label: string; onPress: () => void; kind?: "primary" | "secondary" | "danger"; busy?: boolean; disabled?: boolean;
  icon?: IconName;
}) {
  const c = useColors();
  const bg = kind === "primary" ? c.brand : kind === "danger" ? c.red : c.brandSoft;
  const fg = kind === "secondary" ? c.brand : "#FFFFFF";
  return (
    <Pressable onPress={onPress} disabled={busy || disabled}
      style={({ pressed }) => [s.btn, { backgroundColor: bg, opacity: disabled ? 0.45 : pressed ? 0.85 : 1,
        shadowColor: kind === "primary" ? c.brand : "transparent" }, kind === "primary" && s.btnLift]}>
      {busy ? <ActivityIndicator color={fg} /> : (
        <>
          {icon && <Ionicons name={icon} size={18} color={fg} />}
          <Text style={{ color: fg, fontWeight: "700", fontSize: T.body }}>{label}</Text>
        </>
      )}
    </Pressable>
  );
}

/** Round "+" button in the thumb zone (bottom right) - the screen's main action. */
export function Fab({ icon = "add", label, onPress }: { icon?: IconName; label: string; onPress: () => void }) {
  const c = useColors();
  return (
    <Pressable onPress={onPress} accessibilityRole="button" accessibilityLabel={label}
      style={({ pressed }) => [s.fab, { backgroundColor: c.brand, shadowColor: c.brand, opacity: pressed ? 0.9 : 1 }]}>
      <Ionicons name={icon} size={24} color="#FFFFFF" />
      <Text style={{ color: "#FFFFFF", fontWeight: "700", fontSize: T.body }}>{label}</Text>
    </Pressable>
  );
}

/** Section heading with an optional count / link on the right. */
export function Section({ title, right }: { title: string; right?: ReactNode }) {
  const c = useColors();
  return (
    <View style={[s.row, { justifyContent: "space-between", marginTop: 16, marginBottom: 8 }]}>
      <Text style={{ color: c.text, fontSize: T.title, fontWeight: "700" }}>{title}</Text>
      {right}
    </View>
  );
}

/** Small grey label above a value (DETAILS, ASSIGNED TO ...). */
export function Label({ text }: { text: string }) {
  const c = useColors();
  return <Text style={{ color: c.sub, fontSize: T.caption, fontWeight: "700", letterSpacing: 0.4, marginBottom: 4 }}>{text.toUpperCase()}</Text>;
}

/** An empty list says why it is empty and what to do, with an icon. */
export function Empty({ text, icon = "checkmark-circle", hint }: { text: string; icon?: IconName; hint?: string }) {
  const c = useColors();
  return (
    <View style={{ alignItems: "center", paddingVertical: 48, paddingHorizontal: 24, gap: 8 }}>
      <View style={{ width: 64, height: 64, borderRadius: 32, backgroundColor: c.brandSoft, alignItems: "center", justifyContent: "center" }}>
        <Ionicons name={icon} size={32} color={c.brand} />
      </View>
      <Text style={{ color: c.text, fontSize: T.title, fontWeight: "700", textAlign: "center" }}>{text}</Text>
      {hint && <Text style={{ color: c.sub, fontSize: T.body, textAlign: "center" }}>{hint}</Text>}
    </View>
  );
}

export function ErrorLine({ text }: { text: string | null }) {
  const c = useColors();
  if (!text) return null;
  return (
    <View style={[s.row, { backgroundColor: c.redSoft, borderRadius: 12, padding: 12, marginBottom: 12, alignItems: "flex-start" }]}>
      <Ionicons name="alert-circle" size={18} color={c.red} />
      <Text style={{ color: c.red, fontSize: T.body, flex: 1 }}>{text}</Text>
    </View>
  );
}

/** A vertical timeline: a dot per step joined by a line (ticket history, job timeline). */
export function Timeline({ items }: { items: { key: string; title: ReactNode; sub?: string; body?: ReactNode; tone?: Tone }[] }) {
  const c = useColors();
  return (
    <View>
      {items.map((it, i) => (
        <View key={it.key} style={{ flexDirection: "row", gap: 12 }}>
          <View style={{ alignItems: "center", width: 12 }}>
            <View style={{ width: 12, height: 12, borderRadius: 6, marginTop: 4,
              backgroundColor: it.tone ? c[it.tone] : i === 0 ? c.brand : c.line }} />
            {i < items.length - 1 && <View style={{ width: 2, flex: 1, backgroundColor: c.line, marginVertical: 4 }} />}
          </View>
          <View style={{ flex: 1, paddingBottom: 16 }}>
            <Text style={{ color: c.text, fontSize: T.body, fontWeight: "700" }}>{it.title}</Text>
            {it.body ? <View style={{ marginTop: 4 }}>{typeof it.body === "string"
              ? <Text style={{ color: c.text, fontSize: T.body }}>{it.body}</Text> : it.body}</View> : null}
            {it.sub ? <Text style={{ color: c.sub, fontSize: T.caption, marginTop: 4 }}>{it.sub}</Text> : null}
          </View>
        </View>
      ))}
    </View>
  );
}

export const s = StyleSheet.create({
  card: {
    borderRadius: 16, borderWidth: StyleSheet.hairlineWidth, padding: 16, marginBottom: 12, overflow: "hidden",
    shadowOpacity: 0.08, shadowRadius: 12, shadowOffset: { width: 0, height: 4 }, elevation: 2,
  },
  bar: { position: "absolute", left: 0, top: 0, bottom: 0, width: 4 },
  chip: {
    borderRadius: 999, borderWidth: 1, paddingHorizontal: 12, paddingVertical: 4, alignSelf: "flex-start",
    flexDirection: "row", alignItems: "center", gap: 4,
  },
  btn: {
    borderRadius: 12, minHeight: 48, paddingHorizontal: 16, alignItems: "center", justifyContent: "center",
    flex: 1, flexDirection: "row", gap: 8,
  },
  btnLift: { shadowOpacity: 0.25, shadowRadius: 8, shadowOffset: { width: 0, height: 4 }, elevation: 3 },
  fab: {
    position: "absolute", right: 16, bottom: 24, height: 56, paddingHorizontal: 24, borderRadius: 28,
    flexDirection: "row", alignItems: "center", gap: 8,
    shadowOpacity: 0.35, shadowRadius: 12, shadowOffset: { width: 0, height: 6 }, elevation: 6,
  },
  h1: { fontSize: T.display, fontWeight: "700" },
  h2: { fontSize: T.title, fontWeight: "700" },
  row: { flexDirection: "row", alignItems: "center", gap: 8 },
});

export const KIND_LABEL: Record<string, string> = {
  erp_failed: "ERP failed",
  erp_slow: "ERP slow",
  extraction_slow: "AI slow",
  extraction_failed: "AI did not finish",
  missing_documents: "Waiting for documents",
};
