// Shared colours, time formatting and small building blocks. Always the light Cargora look (19 Dec 2026:
// the team chose light over following the phone's dark mode); `dark` is kept for later.
import { ReactNode } from "react";
import { ActivityIndicator, Image, Pressable, StyleSheet, Text, TextInput, View } from "react-native";

import type { HelpJob } from "./types";

// Cargora's own colours (the logo): blue #0A5BF5, cyan #57D0FC, orange #F86800 (sparingly), ink #0B1B3F.
const light = {
  bg: "#F4F7FC", card: "#FFFFFF", text: "#0B1B3F", sub: "#5B6B85", line: "#E3E9F3",
  brand: "#0A5BF5", brandSoft: "#EEF4FF", cyan: "#57D0FC", accent: "#F86800",
  red: "#DC2626", redSoft: "#FEF2F2", amber: "#C2620A", amberSoft: "#FFF7E8",
  green: "#16A34A", greenSoft: "#ECFDF3", blue: "#0A5BF5", blueSoft: "#EEF4FF",
};
const dark: typeof light = {
  bg: "#0B1020", card: "#141B30", text: "#F1F5F9", sub: "#94A3B8", line: "#26304A",
  brand: "#5A8DFF", brandSoft: "#13234A", cyan: "#57D0FC", accent: "#FB8126",
  red: "#F87171", redSoft: "#3B1219", amber: "#FBBF24", amberSoft: "#3A2A08",
  green: "#34D399", greenSoft: "#0B2E24", blue: "#93C5FD", blueSoft: "#10223F",
};
export type Palette = typeof light;

export function useColors(): Palette {
  return light;
}
export const darkPalette = dark;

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

export function Card({ children, tone }: { children: ReactNode; tone?: "red" | "amber" | "green" | "blue" }) {
  const c = useColors();
  const bg = tone ? c[`${tone}Soft` as const] : c.card;
  const border = tone ? c[tone] : c.line;
  return (
    <View style={[s.card, { backgroundColor: bg, borderColor: border + (tone ? "55" : "") }]}>{children}</View>
  );
}

export function Chip({ label, tone, onPress, active }: {
  label: string; tone?: "red" | "amber" | "green" | "blue" | "brand"; onPress?: () => void; active?: boolean;
}) {
  const c = useColors();
  const fg = tone ? c[tone] : c.sub;
  const bg = active ? fg : tone ? c[`${tone}Soft` as const] : c.bg;
  return (
    <Pressable onPress={onPress} disabled={!onPress} hitSlop={6}
      style={[s.chip, { backgroundColor: bg, borderColor: fg + "55" }]}>
      <Text style={{ color: active ? "#FFFFFF" : fg, fontSize: 13, fontWeight: "700" }}>{label}</Text>
    </Pressable>
  );
}

export function Button({ label, onPress, kind = "primary", busy, disabled }: {
  label: string; onPress: () => void; kind?: "primary" | "secondary" | "danger"; busy?: boolean; disabled?: boolean;
}) {
  const c = useColors();
  const bg = kind === "primary" ? c.brand : kind === "danger" ? c.red : c.card;
  const fg = kind === "secondary" ? c.text : "#FFFFFF";
  return (
    <Pressable onPress={onPress} disabled={busy || disabled}
      style={({ pressed }) => [s.btn, { backgroundColor: bg, borderColor: kind === "secondary" ? c.line : bg,
        opacity: disabled ? 0.5 : pressed ? 0.85 : 1 }]}>
      {busy ? <ActivityIndicator color={fg} /> : <Text style={{ color: fg, fontWeight: "700", fontSize: 15 }}>{label}</Text>}
    </Pressable>
  );
}

export function Empty({ text }: { text: string }) {
  const c = useColors();
  return <Text style={{ color: c.sub, textAlign: "center", padding: 32, fontSize: 15 }}>{text}</Text>;
}

export function ErrorLine({ text }: { text: string | null }) {
  const c = useColors();
  if (!text) return null;
  return <Text style={{ color: c.red, padding: 12, fontSize: 14 }}>{text}</Text>;
}

export const s = StyleSheet.create({
  card: { borderRadius: 16, borderWidth: 1, padding: 14, marginBottom: 10, elevation: 1, shadowColor: "#0B1B3F",
          shadowOpacity: 0.05, shadowRadius: 6, shadowOffset: { width: 0, height: 2 } },
  chip: { borderRadius: 999, borderWidth: 1, paddingHorizontal: 14, paddingVertical: 7, alignSelf: "flex-start" },
  btn: { borderRadius: 12, borderWidth: 1, paddingVertical: 13, paddingHorizontal: 16, alignItems: "center", justifyContent: "center", flex: 1 },
  h1: { fontSize: 22, fontWeight: "800" },
  h2: { fontSize: 16, fontWeight: "700" },
  row: { flexDirection: "row", alignItems: "center", gap: 8 },
});

export const KIND_LABEL: Record<string, string> = {
  igm: "IGM filed",
  no_be: "Arrived, no BE",
  late_igm: "IGM late",
  attention: "Needs a look",
  mismatch: "ERP value differs",
  be_query: "Customs query",
  be_rejected: "BE rejected",
  be_exam: "Examination",
  be_ooc: "Out of charge",
  summary: "Daily summary",
};

export const BE_LABEL: Record<string, string> = {
  filed: "BE filed", ack: "BE no. received", assessed: "Assessed", exam: "Examination ordered",
  ooc: "Out of charge", gate_pass: "Gate pass",
};

export const KIND_TONE: Record<string, "red" | "amber" | "green" | "blue"> = {
  igm: "blue", no_be: "red", late_igm: "amber", attention: "amber", mismatch: "amber", summary: "green",
  be_query: "red", be_rejected: "red", be_exam: "amber", be_ooc: "green",
};

export function day(iso: string | null | undefined): string {
  if (!iso) return "—";
  return new Date(iso).toLocaleDateString("en-IN", { timeZone: IST, day: "2-digit", month: "short", year: "numeric" });
}

// A client's name, short and readable for a phone line: legal words (Private Limited, Pvt Ltd, LLP...)
// left out, AND as &, and an ALL-CAPS name in normal capitals.
// "NOKIA SOLUTIONS AND NETWORKS INDIA PRIVATE LIMITED" -> "Nokia Solutions & Networks India".
const LEGAL = /\b(private|pvt|limited|ltd|llp|inc|incorporated|co|company|corporation|corp|plc|gmbh)\b\.?/gi;
const KEEP_UPPER = new Set(["INDIA", "USA", "UK", "UAE"].map((w) => w.toLowerCase()));
export function shortClient(name: string | null | undefined): string {
  const caps = !!name && name === name.toUpperCase();
  let n = (name ?? "").replace(/\(\s*i\s*\)/gi, "India").replace(/privatelimited/gi, "Private Limited");
  n = n.replace(LEGAL, " ").replace(/\s+and\s+/gi, " & ").replace(/[.,\s]+$/g, "").replace(/\s{2,}/g, " ").trim();
  if (n && caps) {
    n = n.toLowerCase().replace(/\b([a-z])([a-z]*)/g, (_m, a: string, b: string) =>
      (a + b).length <= 3 && !KEEP_UPPER.has(a + b) ? (a + b).toUpperCase() : a.toUpperCase() + b);
  }
  return n || (name ?? "");
}


// ------------------------------------------------------------------ brand and small building blocks
const MARK = require("../../assets/cargora-mark.png");

export function BrandMark({ size = 28 }: { size?: number }) {
  return <Image source={MARK} style={{ width: size * 0.91, height: size }} resizeMode="contain" />;
}

/** The header: the Cargora mark and "Cargora AI" - white on the navy menu (onDark), else ink. */
export function BrandTitle({ big = false, onDark = false }: { big?: boolean; onDark?: boolean }) {
  const c = useColors();
  return (
    <View style={{ flexDirection: "row", alignItems: "center", gap: 8 }}>
      <BrandMark size={big ? 44 : 26} />
      <Text style={{ color: onDark ? "#FFFFFF" : c.text, fontSize: big ? 34 : 20, fontWeight: "800", letterSpacing: -0.5 }}>Cargora</Text>
      <Text style={{ color: onDark ? c.cyan : c.brand, fontSize: big ? 34 : 20, fontWeight: "800", letterSpacing: -0.5 }}>AI</Text>
    </View>
  );
}

/** A soft rounded square with a symbol - the list's icon. */
export function IconBox({ glyph, tone = "blue", size = 40 }: { glyph: string; tone?: "red" | "amber" | "green" | "blue"; size?: number }) {
  const c = useColors();
  return (
    <View style={{ width: size, height: size, borderRadius: size * 0.3, backgroundColor: c[`${tone}Soft` as const],
      alignItems: "center", justifyContent: "center" }}>
      <Text style={{ color: c[tone], fontSize: size * 0.48, fontWeight: "800" }}>{glyph}</Text>
    </View>
  );
}

/** A ticket's job: the job number (ERP job no. once in the ERP, plus Cargora's own) and the BL / AWB
 *  number in bold, like the Jobs cards - so the person can find the job in Jobs and see if it is fixed. */
export function TicketJob({ job }: { job: HelpJob | null | undefined }) {
  const c = useColors();
  if (!job) return null;
  const main = job.erp_job_no || job.reference;
  const label = { color: c.sub, fontSize: 12, fontWeight: "700" as const };
  return (
    <View style={{ marginTop: 4 }}>
      <Text selectable style={{ color: c.text, fontSize: 14, fontWeight: "800" }} numberOfLines={1}>
        <Text style={label}>Job  </Text>{main}
        {job.erp_job_no && job.reference !== job.erp_job_no ? <Text style={[label, { fontWeight: "500" }]}>  ·  {job.reference}</Text> : null}
      </Text>
      {job.bl_no ? (
        <Text selectable style={{ color: c.text, fontSize: 14, fontWeight: "800", marginTop: 2 }} numberOfLines={1}>
          <Text style={label}>{job.bl_label || "BL"}  </Text>{job.bl_no}
        </Text>
      ) : null}
    </View>
  );
}

export function SearchBox({ value, onChangeText, placeholder, onSubmit, caps }: {
  value: string; onChangeText: (v: string) => void; placeholder: string; onSubmit?: () => void; caps?: boolean;
}) {
  const c = useColors();
  return (
    <View style={{ flexDirection: "row", alignItems: "center", backgroundColor: c.card, borderColor: c.line, borderWidth: 1,
      borderRadius: 14, paddingHorizontal: 12 }}>
      <Text style={{ color: c.sub, fontSize: 18, marginRight: 8 }}>⌕</Text>
      <TextInput value={value} onChangeText={onChangeText} placeholder={placeholder} placeholderTextColor={c.sub}
        onSubmitEditing={onSubmit} returnKeyType="search" autoCapitalize={caps ? "characters" : "none"}
        style={{ flex: 1, paddingVertical: 11, color: c.text, fontSize: 15 }} />
      {!!value && <Text onPress={() => onChangeText("")} style={{ color: c.sub, fontSize: 16, paddingLeft: 8 }}>✕</Text>}
    </View>
  );
}

/** "1d 3h", "2h 10m", "15m" - how long a job has waited, short. */
export function waited(iso: string | null | undefined): string {
  if (!iso) return "";
  const m = Math.max(0, Math.round((Date.now() - new Date(iso).getTime()) / 60000));
  if (m < 60) return `${m}m`;
  const h = Math.floor(m / 60);
  if (h < 24) return `${h}h ${m % 60}m`;
  return `${Math.floor(h / 24)}d ${h % 24}h`;
}
