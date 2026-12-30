// Building blocks of the managers' screens: navy top with the cards over its edge, as in the Sales app.
// The icons are small pictures (assets/ui) coloured here: the 1.1.0 APK has no icon font or svg module.
import { ReactNode } from "react";
import { Image, Pressable, RefreshControl, ScrollView, Text, View, type ColorValue } from "react-native";

import { useManager, type Clearance } from "./manager";
import { usePortalColour } from "./portalColour";
import { ErrorLine, s, useColors } from "./ui";

const ICONS = {
  clearance: require("../../assets/ui/clearance.png"), pending: require("../../assets/ui/pending.png"),
  track: require("../../assets/ui/track.png"), help: require("../../assets/ui/help.png"),
  next: require("../../assets/ui/next.png"), clock: require("../../assets/ui/clock.png"),
  check: require("../../assets/ui/check.png"), be: require("../../assets/ui/filed.png"),
  sb: require("../../assets/ui/filed.png"), duty: require("../../assets/ui/duty.png"),
  ooc: require("../../assets/ui/ooc.png"), bond: require("../../assets/ui/bond.png"),
  delivery: require("../../assets/ui/delivery.png"), docket: require("../../assets/ui/docket.png"),
  goods: require("../../assets/ui/goods.png"), stuffing: require("../../assets/ui/stuffing.png"),
  carrier: require("../../assets/ui/carrier.png"), share: require("../../assets/ui/share.png"),
  other: require("../../assets/ui/other.png"),
};
export type IconName = keyof typeof ICONS;

export function Icon({ name, size = 20, color }: { name: string; size?: number; color: ColorValue }) {
  return <Image source={ICONS[name as IconName] ?? ICONS.other} style={{ width: size, height: size, tintColor: color }} resizeMode="contain" />;
}

// Soft background, strong colour - one pair per stage, in the order of the work.
export const STEP_COLOURS = [
  { soft: "#E6EDFD", ink: "#2555C8", bar: "#2C65EB" }, { soft: "#E0F5FB", ink: "#0E7490", bar: "#38B2D6" },
  { soft: "#FEF3C7", ink: "#92400E", bar: "#F6C549" }, { soft: "#EDE9FE", ink: "#5B21B6", bar: "#8B5CF6" },
  { soft: "#FDE9D6", ink: "#9A4A0C", bar: "#F09035" }, { soft: "#D1FAE5", ink: "#047857", bar: "#10B981" },
];
export const LATE = { soft: "#FFE4E9", ink: "#BE123C" };

export function Panel({ children, top }: { children: ReactNode; top?: string }) {
  const c = useColors();
  return <View style={[s.card, { backgroundColor: c.card, borderWidth: 0, elevation: 2, shadowOpacity: 0.08 }, top ? { borderTopWidth: 4, borderTopColor: top } : null]}>{children}</View>;
}

/** The screen: title on navy, then the cards. */
export function Page({ title, sub, head, children, error, refreshing = false, onRefresh }: {
  title: string; sub?: string; head?: ReactNode; children: ReactNode; error?: string | null; refreshing?: boolean; onRefresh?: () => void;
}) {
  const portal = usePortalColour();
  const c = useColors();
  return (
    <ScrollView contentContainerStyle={{ paddingBottom: 32 }} keyboardShouldPersistTaps="handled"
      refreshControl={onRefresh ? <RefreshControl refreshing={refreshing} onRefresh={onRefresh} tintColor={c.brand} /> : undefined}>
      <View style={{ backgroundColor: portal, paddingTop: 6, paddingBottom: 44 }}>
        <View style={{ paddingHorizontal: 16 }}>
          <Text style={{ color: "#FFFFFF", fontSize: 24, fontWeight: "800" }}>{title}</Text>
          {!!sub && <Text style={{ color: "#C8D7FA", fontSize: 14, marginTop: 4 }}>{sub}</Text>}
        </View>
        {head}
      </View>
      <View style={{ paddingHorizontal: 14, marginTop: -32 }}>
        {!!error && <Panel><ErrorLine text={error} /></Panel>}
        {children}
      </View>
    </ScrollView>
  );
}

export function Segments<T extends string>({ items, value, onChange }: { items: { key: T; label: string }[]; value: T; onChange: (k: T) => void }) {
  return (
    <View style={{ flexDirection: "row", backgroundColor: "rgba(255,255,255,0.12)", borderRadius: 12, padding: 4, marginTop: 12, marginHorizontal: 16 }}>
      {items.map((i) => (
        <Pressable key={i.key} onPress={() => onChange(i.key)} accessibilityRole="button" accessibilityState={{ selected: i.key === value }}
          style={{ flexGrow: i.label.length + 2, flexShrink: 1, flexBasis: 0, minHeight: 42, borderRadius: 9, alignItems: "center", justifyContent: "center",
            backgroundColor: i.key === value ? "#FFFFFF" : "transparent" }}>
          <Text numberOfLines={1} style={{ fontSize: items.length > 3 ? 12 : 13, fontWeight: "700", color: i.key === value ? "#09153A" : "#C8D7FA" }}>{i.label}</Text>
        </Pressable>
      ))}
    </View>
  );
}

/** Shipment type and branch - only what this company's ERP has jobs of. */
export function Pickers({ data }: { data: Clearance | null }) {
  const { setPick } = useManager();
  if (!data || !data.streams.length) return null;
  const { stream, branch } = data;
  return (
    <View>
      {data.streams.length > 1 && (
        <Segments items={["All", ...data.streams].map((x) => ({ key: x, label: x }))} value={stream} onChange={(x) => setPick({ stream: x, branch })} />
      )}
      {data.branches.length > 1 && (
        <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={{ paddingHorizontal: 16, gap: 8, paddingTop: 10 }}>
          {["", ...data.branches].map((b) => (
            <Pressable key={b || "all"} onPress={() => setPick({ stream, branch: b })} hitSlop={6}
              accessibilityRole="button" accessibilityState={{ selected: b === branch }}
              style={{ borderRadius: 99, paddingHorizontal: 14, paddingVertical: 8, borderWidth: 1,
                borderColor: b === branch ? "#57D0FC" : "rgba(255,255,255,0.25)", backgroundColor: b === branch ? "rgba(87,208,252,0.2)" : "transparent" }}>
              <Text style={{ color: b === branch ? "#FFFFFF" : "#C8D7FA", fontSize: 13, fontWeight: "700" }}>{b ? data.branch_names[b] ?? b : "All branches"}</Text>
            </Pressable>
          ))}
        </ScrollView>
      )}
    </View>
  );
}

/** Shipment types or branches with their open and late jobs; a tap picks that one. */
export function Groups({ title, rows, name, onPick }: {
  title: string; rows: { key: string; open: number; late: number }[]; name?: Record<string, string>; onPick: (key: string) => void;
}) {
  const c = useColors();
  if (!rows.length) return null;
  return (
    <Panel>
      <Text style={{ color: c.text, fontSize: 17, fontWeight: "800", marginBottom: 4 }}>{title}</Text>
      {rows.map((r, i) => (
        <Pressable key={r.key} onPress={() => onPick(r.key)} accessibilityRole="button"
          style={{ flexDirection: "row", alignItems: "center", gap: 10, minHeight: 50, borderTopWidth: i ? 1 : 0, borderTopColor: c.line }}>
          <Text style={{ flex: 1, color: c.text, fontSize: 15, fontWeight: "600" }}>{name?.[r.key] ?? r.key}</Text>
          {r.late > 0 && <Pill text={`${r.late} late`} {...LATE} />}
          <Text style={{ color: c.text, fontSize: 19, fontWeight: "800", minWidth: 44, textAlign: "right" }}>{r.open}</Text>
          <Icon name="next" size={18} color={c.sub} />
        </Pressable>
      ))}
    </Panel>
  );
}

/** No numbers yet: the reason. */
export function Nothing({ data }: { data: Clearance }) {
  const c = useColors();
  return (
    <Panel><Text style={{ color: c.sub, fontSize: 15, lineHeight: 22 }}>
      {data.not_set ? "What you look after is not set yet. Ask your Tenant Admin to set it in Cargora: Users & Access > Manager > Looks after."
        : "No jobs have been read from your ERP yet."}
    </Text></Panel>
  );
}

export const title = (d: Clearance | null, other: string) => (!d?.stream ? other : d.stream === "All" ? "All shipments" : d.stream);
export const place = (d: Clearance | null) => (!d ? "" : d.branch ? d.branch_names[d.branch] ?? d.branch : "All branches");

export function Pill({ text, soft, ink }: { text: string; soft: string; ink: string }) {
  return (
    <View style={{ backgroundColor: soft, borderRadius: 99, paddingHorizontal: 11, paddingVertical: 5 }}>
      <Text style={{ color: ink, fontSize: 13, fontWeight: "700" }}>{text}</Text>
    </View>
  );
}
