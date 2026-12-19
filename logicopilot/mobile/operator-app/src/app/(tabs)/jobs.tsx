// Jobs (Cargora AI app, 19 Dec 2026 - the team's spec): four tabs - All / Failed / Submitted / In Review -
// with counts, every list newest mail first (sorted by the server: app/core/operator_todo.py, "jobs").
// Which jobs: mine and every job that fits My work; a manager sees everyone's, with a row per person.
// The tab comes from the job's own Cargora status word: Failed / Job Already Exists = Failed;
// AI - ERP Submitted = Submitted; anything else (GK1 Review, Missing Documents, AI - Processing...) =
// In Review. The workflow is unchanged: swipe a Submitted job to the right = "Checklist sent" (Undo
// for 5 s); it then leaves the list and shows under "Sent today". A Failed / In Review job opens on
// the website.
import { useLocalSearchParams } from "expo-router";
import { useEffect, useMemo, useRef, useState } from "react";
import { Animated, FlatList, Linking, PanResponder, Pressable, RefreshControl, Text, View } from "react-native";

import { api, webUrl } from "../../lib/api";
import type { Todo, TodoJob } from "../../lib/types";
import { ErrorLine, IconBox, SearchBox, shortClient, useColors, waited } from "../../lib/ui";
import { useLoad } from "../../lib/useLoad";

const SWIPE_AT = 110;          // px to the right that counts as "sent"
const DAY_MS = 24 * 3600 * 1000;

type Tone = "red" | "amber" | "green" | "blue";
type TabKey = "all" | "failed" | "submitted" | "review";
const TABS: { key: TabKey; label: string; tone: Tone }[] = [
  { key: "all", label: "All", tone: "blue" }, { key: "failed", label: "Failed", tone: "red" },
  { key: "submitted", label: "Submitted", tone: "green" }, { key: "review", label: "In Review", tone: "amber" },
];
const BADGE: Record<string, { label: string; tone: Tone }> = {
  failed: { label: "Failed", tone: "red" }, submitted: { label: "Submitted", tone: "green" },
  review: { label: "In Review", tone: "amber" }, sent: { label: "Checklist sent", tone: "green" },
};

const isAir = (stream: string) => /air/i.test(stream || "");

/** 19-Dec-2026 | 12:32 PM, India time. */
function stamp(iso: string | null | undefined): string {
  if (!iso) return "—";
  const d = new Date(new Date(iso).getTime() + 330 * 60000);
  const mon = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"][d.getUTCMonth()];
  let h = d.getUTCHours();
  const ap = h >= 12 ? "PM" : "AM";
  h = h % 12 || 12;
  const two = (n: number) => String(n).padStart(2, "0");
  return `${two(d.getUTCDate())}-${mon}-${d.getUTCFullYear()} | ${two(h)}:${two(d.getUTCMinutes())} ${ap}`;
}

function Pill({ label, tone }: { label: string; tone: Tone }) {
  const c = useColors();
  return (
    <View style={{ backgroundColor: c[`${tone}Soft` as const], borderRadius: 999, paddingHorizontal: 12, paddingVertical: 5,
      borderWidth: 1, borderColor: c[tone] + "40" }}>
      <Text style={{ color: c[tone], fontSize: 12, fontWeight: "800" }} numberOfLines={1}>{label}</Text>
    </View>
  );
}

function Stamp({ title, iso }: { title: string; iso: string | null | undefined }) {
  const c = useColors();
  return (
    <View style={{ flex: 1, paddingLeft: 12, borderLeftWidth: 1, borderLeftColor: c.line }}>
      <Text style={{ color: c.sub, fontSize: 11, fontWeight: "700" }} numberOfLines={1}>📅 {title}</Text>
      <Text style={{ color: c.text, fontSize: 12, fontWeight: "600", marginTop: 2 }} numberOfLines={1}>{stamp(iso)}</Text>
    </View>
  );
}

// The job card: HBL / HAWB big, the client, the badge, invoice + who, the ERP error (Failed only), and
// the Shipment Type, Mail received and Job created. Text glyphs only - the 1.1.0 APK has no icon font.
function JobCard({ j, sees_all, kind, chevron }: { j: TodoJob; sees_all: boolean; kind: string; chevron?: boolean }) {
  const c = useColors();
  const badge = BADGE[kind] ?? BADGE.review;
  const air = isAir(j.stream);
  const big = j.bl_no || j.erp_job_no || j.reference;
  const bigLabel = j.bl_no ? (j.bl_label || (air ? "AWB" : "BL")) : j.erp_job_no ? "Job" : "Ref";
  // The Cargora word behind "In Review" / "Failed" when it says more (GK1 Review, Job Already Exists...).
  const word = j.status && !["AI - ERP Submitted", "Submitted", "Failed"].includes(j.status) ? j.status : "";
  const small = [j.bl_no && j.erp_job_no, j.invoice_no && `Inv ${j.invoice_no}`, (sees_all || j.mine === false) && j.owner, word]
    .filter(Boolean).join("  ·  ");
  const sent = kind === "sent";
  return (
    <View style={{ backgroundColor: c.card, borderRadius: 18, padding: 16, borderWidth: 1,
      borderColor: kind === "failed" ? c.red + "40" : c.line, borderLeftWidth: 4, borderLeftColor: c[badge.tone],
      shadowColor: c.brand, shadowOpacity: 0.06, shadowRadius: 12, shadowOffset: { width: 0, height: 4 }, elevation: 2 }}>
      <View style={{ flexDirection: "row", gap: 12, alignItems: "flex-start" }}>
        <IconBox glyph={air ? "✈" : "🚢"} tone={badge.tone} size={44} />
        <View style={{ flex: 1 }}>
          <View style={{ flexDirection: "row", alignItems: "center", gap: 8 }}>
            <Text selectable style={{ flex: 1, color: c.text, fontSize: 18, fontWeight: "900" }} numberOfLines={1}>
              <Text style={{ color: c.sub, fontSize: 13, fontWeight: "800" }}>{bigLabel}:  </Text>{big}
            </Text>
            <Pill label={badge.label} tone={badge.tone} />
            {chevron && <Text style={{ color: c.sub, fontSize: 22 }}>›</Text>}
          </View>
          <Text style={{ color: c.text, fontSize: 15, fontWeight: "700", marginTop: 4 }} numberOfLines={1}>
            🏢  {shortClient(j.client) || "Client not read yet"}
          </Text>
          {!!small && <Text selectable style={{ color: c.sub, fontSize: 12, marginTop: 2 }} numberOfLines={1}>{small}</Text>}
        </View>
      </View>
      {kind === "failed" && !!j.reason && (
        <View style={{ backgroundColor: c.redSoft, borderRadius: 10, padding: 10, marginTop: 10 }}>
          <Text style={{ color: c.red, fontWeight: "600", fontSize: 13 }} numberOfLines={2}>{j.reason}</Text>
        </View>
      )}
      <View style={{ height: 1, backgroundColor: c.line, marginVertical: 12 }} />
      <View style={{ flexDirection: "row", alignItems: "center" }}>
        <Text style={{ color: c.text, fontSize: 13, fontWeight: "700", width: 100 }} numberOfLines={2}>
          {air ? "✈" : "🚢"}  {j.stream || "—"}
        </Text>
        <Stamp title="Mail received" iso={j.created_at} />
        <Stamp title={sent ? "Checklist sent" : "Job created"} iso={sent ? j.checklist_sent_at : j.in_erp_at} />
      </View>
    </View>
  );
}

// A Submitted job with its checklist still to send: swipe right = Checklist sent.
function SwipeRow({ j, sees_all, onSent }: { j: TodoJob; sees_all: boolean; onSent: (j: TodoJob) => void }) {
  const c = useColors();
  const x = useRef(new Animated.Value(0)).current;
  const pan = useRef(PanResponder.create({
    onMoveShouldSetPanResponder: (_e, g) => Math.abs(g.dx) > 12 && Math.abs(g.dx) > Math.abs(g.dy) * 1.5,
    onPanResponderMove: (_e, g) => x.setValue(Math.max(0, g.dx)),
    onPanResponderRelease: (_e, g) => {
      if (g.dx > SWIPE_AT) {
        Animated.timing(x, { toValue: 500, duration: 160, useNativeDriver: true }).start(() => onSent(j));
      } else {
        Animated.spring(x, { toValue: 0, useNativeDriver: true }).start();
      }
    },
    onPanResponderTerminate: () => Animated.spring(x, { toValue: 0, useNativeDriver: true }).start(),
  })).current;
  return (
    <View style={{ marginBottom: 12 }}>
      <View style={{ position: "absolute", top: 0, bottom: 0, left: 0, right: 0, borderRadius: 18, backgroundColor: c.green,
        flexDirection: "row", alignItems: "center", paddingLeft: 18, gap: 10 }}>
        <View style={{ width: 30, height: 30, borderRadius: 15, backgroundColor: "#FFFFFF", alignItems: "center", justifyContent: "center" }}>
          <Text style={{ color: c.green, fontWeight: "900", fontSize: 17 }}>✓</Text>
        </View>
        <Text style={{ color: "#FFFFFF", fontWeight: "800", fontSize: 15 }}>Checklist{"\n"}sent</Text>
      </View>
      <Animated.View style={{ transform: [{ translateX: x }] }} {...pan.panHandlers}>
        <JobCard j={j} sees_all={sees_all} kind="submitted" />
      </Animated.View>
    </View>
  );
}

function OpenRow({ j, sees_all, kind }: { j: TodoJob; sees_all: boolean; kind: string }) {
  return (
    <Pressable onPress={() => Linking.openURL(webUrl(`/jobs/${j.id}`))} style={{ marginBottom: 12 }}>
      <JobCard j={j} sees_all={sees_all} kind={kind} chevron />
    </Pressable>
  );
}

function SentRow({ j, sees_all, onUndo }: { j: TodoJob; sees_all: boolean; onUndo: () => void }) {
  const c = useColors();
  return (
    <View style={{ marginBottom: 12 }}>
      <JobCard j={j} sees_all={sees_all} kind="sent" />
      <Pressable onPress={onUndo} hitSlop={10} style={{ position: "absolute", right: 16, bottom: -2 }}>
        <Text style={{ color: c.brand, fontWeight: "800", fontSize: 12 }}>Undo</Text>
      </Pressable>
    </View>
  );
}

function TabButton({ label, count, tone, active, onPress }: {
  label: string; count?: number; tone: Tone; active: boolean; onPress: () => void;
}) {
  const c = useColors();
  return (
    <Pressable onPress={onPress} style={{ flex: 1, minHeight: 40, borderRadius: 12, alignItems: "center", justifyContent: "center",
      paddingHorizontal: 4, backgroundColor: active ? c[tone] : c[`${tone}Soft` as const], borderWidth: 1,
      borderColor: active ? c[tone] : c[tone] + "33" }}>
      <Text style={{ color: active ? "#FFFFFF" : c[tone], fontWeight: "800", fontSize: 13 }} numberOfLines={1}>
        {label}{count != null ? ` · ${count}` : ""}
      </Text>
    </Pressable>
  );
}

export default function JobsScreen() {
  const c = useColors();
  const { data, error, refreshing, reload } = useLoad<Todo>("/operator/app/todo");
  const params = useLocalSearchParams<{ tab?: string }>();
  const [tab, setTab] = useState<TabKey | "sent">("all");
  // Home's numbers open the matching tab.
  useEffect(() => {
    const p = params.tab;
    if (p === "all" || p === "failed" || p === "submitted" || p === "review" || p === "sent") setTab(p);
  }, [params.tab]);
  const [q, setQ] = useState("");
  const [who, setWho] = useState<string | null>(null);
  const [hidden, setHidden] = useState<Set<string>>(new Set());
  const [undo, setUndo] = useState<TodoJob | null>(null);
  const [fail, setFail] = useState<string | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  useEffect(() => () => { if (timer.current) clearTimeout(timer.current); }, []);

  const mark = async (j: TodoJob, sent: boolean) => {
    try {
      await api(`/operator/app/jobs/${j.id}/checklist-sent`, { method: "POST", body: { sent } });
      setFail(null);
    } catch (e) {
      setFail((e as Error).message);
      setHidden((h) => { const n = new Set(h); n.delete(j.id); return n; });
    }
    reload();
  };
  const sent = (j: TodoJob) => {
    setHidden((h) => new Set(h).add(j.id));
    setUndo(j);
    if (timer.current) clearTimeout(timer.current);
    timer.current = setTimeout(() => setUndo(null), 5000);
    void mark(j, true);
  };
  const doUndo = () => {
    if (!undo) return;
    const j = undo;
    setUndo(null);
    setHidden((h) => { const n = new Set(h); n.delete(j.id); return n; });
    void mark(j, false);
  };

  const words = q.trim().toLowerCase();
  const hit = (j: TodoJob) => !words || [j.erp_job_no, j.client, j.invoice_no, j.reference, j.bl_no].join(" ").toLowerCase().includes(words);
  const own = (j: TodoJob) => !who || (j.owner || "No owner") === who;
  // Older server (before 19 Dec): no "jobs" list yet - build it from the old lists.
  const all = useMemo<TodoJob[]>(() => {
    if (data?.jobs) return data.jobs;
    const t = (data?.todo ?? []).map((j) => ({ ...j, tab: "submitted" }));
    const n = (data?.needs_you ?? []).map((j) => ({ ...j, tab: "failed" }));
    const w = (data?.on_the_way ?? []).map((j) => ({ ...j, tab: "review" }));
    return [...t, ...n, ...w].sort((a, b) => (b.created_at || "").localeCompare(a.created_at || ""));
  }, [data]);
  const live = all.filter((j) => !hidden.has(j.id) && own(j));
  const count = (k: TabKey) => (k === "all" ? live.length : live.filter((j) => j.tab === k).length);
  const shown = tab === "sent"
    ? (data?.sent_today ?? []).filter((j) => hit(j) && own(j))
    : live.filter((j) => (tab === "all" || j.tab === tab) && hit(j));
  const team = data?.sees_all ? (data?.team ?? []) : [];
  const sentCount = data?.sent_today?.length ?? 0;
  const title = tab === "sent" ? "Sent today" : `${TABS.find((t) => t.key === tab)?.label ?? "All"} Jobs`;

  const header = (
    <View>
      {team.length > 0 && (
        <View style={{ backgroundColor: c.card, borderRadius: 16, borderWidth: 1, borderColor: c.line, paddingVertical: 6, marginBottom: 12 }}>
          <Text style={{ color: c.sub, fontSize: 12, fontWeight: "800", paddingHorizontal: 14, paddingVertical: 4 }}>👥 TEAM</Text>
          {team.map((r) => {
            const late = r.oldest_in_erp_at ? Date.now() - new Date(r.oldest_in_erp_at).getTime() > DAY_MS : false;
            const on = who === r.owner;
            return (
              <Pressable key={r.owner} onPress={() => setWho(on ? null : r.owner)}
                style={{ flexDirection: "row", alignItems: "center", paddingHorizontal: 14, paddingVertical: 8,
                  backgroundColor: on ? c.brandSoft : "transparent" }}>
                <Text style={{ color: c.text, fontWeight: "700", flex: 1 }} numberOfLines={1}>{r.owner}</Text>
                <Text style={{ color: r.todo ? c.text : c.sub, width: 60, textAlign: "right", fontWeight: "700" }}>{r.todo} to do</Text>
                <Text style={{ color: c.green, width: 60, textAlign: "right", fontWeight: "600" }}>{r.sent_today} sent</Text>
                <Text style={{ color: late ? c.amber : c.sub, width: 64, textAlign: "right", fontSize: 12, fontWeight: late ? "800" : "500" }}>
                  {r.oldest_in_erp_at ? waited(r.oldest_in_erp_at) : "—"}
                </Text>
              </Pressable>
            );
          })}
          {who && <Text onPress={() => setWho(null)} style={{ color: c.brand, fontSize: 12, fontWeight: "700", paddingHorizontal: 14, paddingVertical: 4 }}>Showing {who} only  ·  show everyone</Text>}
        </View>
      )}
      <View style={{ flexDirection: "row", alignItems: "flex-end", justifyContent: "space-between", marginBottom: 12 }}>
        <View>
          <Text style={{ color: c.text, fontSize: 20, fontWeight: "900" }}>{title} ({shown.length})</Text>
          <Text style={{ color: c.sub, fontSize: 12, marginTop: 2 }}>⇅ Sorted by Mail received · latest first</Text>
        </View>
        <Pressable onPress={() => setTab(tab === "sent" ? "all" : "sent")} hitSlop={8}
          style={{ backgroundColor: c.greenSoft, borderRadius: 999, paddingHorizontal: 12, paddingVertical: 6 }}>
          <Text style={{ color: c.green, fontWeight: "800", fontSize: 12 }}>{tab === "sent" ? "‹ Back to jobs" : `✓ Sent today · ${sentCount}`}</Text>
        </Pressable>
      </View>
    </View>
  );

  return (
    <View style={{ flex: 1, backgroundColor: c.bg }}>
      <View style={{ paddingHorizontal: 14, paddingTop: 12, paddingBottom: 12, gap: 12, backgroundColor: c.card,
        borderBottomWidth: 1, borderBottomColor: c.line }}>
        <SearchBox value={q} onChangeText={setQ} placeholder="Search job no., HAWB / HBL, client, invoice" />
        <View style={{ flexDirection: "row", gap: 8 }}>
          {TABS.map((t) => (
            <TabButton key={t.key} label={t.label} count={data ? count(t.key) : undefined} tone={t.tone}
              active={tab === t.key} onPress={() => setTab(t.key)} />
          ))}
        </View>
      </View>
      <ErrorLine text={error || fail} />
      <FlatList
        data={shown}
        keyExtractor={(j) => j.id}
        contentContainerStyle={{ padding: 14, paddingBottom: 90 }}
        refreshControl={<RefreshControl refreshing={refreshing} onRefresh={reload} tintColor={c.brand} />}
        ListHeaderComponent={header}
        renderItem={({ item: j }) => tab === "sent"
          ? <SentRow j={j} sees_all={!!data?.sees_all} onUndo={() => void mark(j, false)} />
          : j.tab === "submitted" && j.erp_job_no
            ? <SwipeRow j={j} sees_all={!!data?.sees_all} onSent={sent} />
            : <OpenRow j={j} sees_all={!!data?.sees_all} kind={j.tab || "review"} />}
        ListEmptyComponent={data ? (
          <Text style={{ color: c.sub, textAlign: "center", padding: 32 }}>
            {words || who ? "Nothing matches." : tab === "sent" ? "No checklists sent yet today." : "No jobs here."}
          </Text>
        ) : null}
      />
      {undo && (
        <View style={{ position: "absolute", left: 14, right: 14, bottom: 16, backgroundColor: c.green, borderRadius: 14,
          paddingVertical: 13, paddingHorizontal: 16, flexDirection: "row", alignItems: "center", gap: 10, elevation: 4 }}>
          <Text style={{ color: "#FFFFFF", fontWeight: "900" }}>✓</Text>
          <Text style={{ color: "#FFFFFF", flex: 1, fontWeight: "700" }} numberOfLines={1}>Checklist sent · {undo.erp_job_no}</Text>
          <Pressable onPress={doUndo} hitSlop={10}><Text style={{ color: "#FFFFFF", fontWeight: "900" }}>UNDO</Text></Pressable>
        </View>
      )}
    </View>
  );
}
