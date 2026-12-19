// Jobs (Cargora AI app): To do / On the way / Sent today. Which jobs: mine and every job that fits
// My work (server: app/core/operator_todo.py). A job someone else owns shows their name.
// To do: the jobs Cargora put into the ERP whose checklist is not sent yet - like a mail inbox.
// Swipe a job to the right = "Checklist sent" (a green Undo bar stays 5 s). Needs you (red) on top:
// jobs that stopped before the ERP, fixed on the website. Sent today: the swiped ones, with Undo.
// A manager sees everyone's jobs and a row per person (to do · sent today · oldest); tap one to filter.
import { useLocalSearchParams } from "expo-router";
import { useEffect, useRef, useState } from "react";
import { Animated, FlatList, Linking, PanResponder, Pressable, RefreshControl, Text, View } from "react-native";

import { api, webUrl } from "../../lib/api";
import type { Todo, TodoJob } from "../../lib/types";
import { Chip, ErrorLine, IconBox, SearchBox, s, shortClient, useColors, waited } from "../../lib/ui";
import { useLoad } from "../../lib/useLoad";

const SWIPE_AT = 110;          // px to the right that counts as "sent"
const DAY_MS = 24 * 3600 * 1000;

// ------------------------------------------------------------------ the job card (19 Dec 2026)
// Like the sample the team drew: the BL / AWB number big, the client, the status pill, and a footer
// with the Shipment Type, when the mail came in and when the ERP job was made. Text glyphs only -
// the 1.1.0 APK has no icon font.
type Tone = "red" | "amber" | "green" | "blue";
const STATE: Record<string, { label: string; tone: Tone }> = {
  todo: { label: "To Do", tone: "blue" }, failed: { label: "Failed", tone: "red" },
  erp_refused: { label: "ERP refused", tone: "red" }, review: { label: "In Review", tone: "amber" },
  reading: { label: "Reading", tone: "blue" }, to_erp: { label: "Going to ERP", tone: "blue" },
  waiting: { label: "Waiting for ERP", tone: "blue" }, sent: { label: "Sent", tone: "green" },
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
    <View style={{ backgroundColor: c[tone], borderRadius: 999, paddingHorizontal: 12, paddingVertical: 5 }}>
      <Text style={{ color: "#FFFFFF", fontSize: 12, fontWeight: "800" }} numberOfLines={1}>{label}</Text>
    </View>
  );
}

function Stamp({ title, iso }: { title: string; iso: string | null | undefined }) {
  const c = useColors();
  return (
    <View style={{ flex: 1, paddingLeft: 10, borderLeftWidth: 1, borderLeftColor: c.line }}>
      <Text style={{ color: c.sub, fontSize: 11, fontWeight: "700" }} numberOfLines={1}>{title}</Text>
      <Text style={{ color: c.text, fontSize: 12, marginTop: 2 }} numberOfLines={1}>{stamp(iso)}</Text>
    </View>
  );
}

function JobCard({ j, sees_all, tint, trailing, note }: {
  j: TodoJob; sees_all: boolean; tint?: Tone; trailing?: React.ReactNode; note?: React.ReactNode;
}) {
  const c = useColors();
  const old = j.state === "todo" && !!j.in_erp_at && Date.now() - new Date(j.in_erp_at).getTime() > DAY_MS;
  const st = old ? { label: `To Do · ${waited(j.in_erp_at)}`, tone: "amber" as Tone } : STATE[j.state || ""] ?? STATE.todo;
  const air = isAir(j.stream);
  const big = j.bl_no || j.erp_job_no || j.reference;
  const bigLabel = j.bl_no ? (j.bl_label || (air ? "AWB" : "BL")) : j.erp_job_no ? "Job" : "Ref";
  const small = [j.bl_no && j.erp_job_no, j.invoice_no && `Inv ${j.invoice_no}`, (sees_all || j.mine === false) && j.owner]
    .filter(Boolean).join("  ·  ");
  return (
    <View style={[s.card, { marginBottom: 0, padding: 14, backgroundColor: tint ? c[`${tint}Soft` as const] : c.card,
      borderColor: tint ? c[tint] + "44" : c.line }]}>
      <View style={{ flexDirection: "row", gap: 12, alignItems: "flex-start" }}>
        <IconBox glyph={air ? "✈" : "🚢"} tone={st.tone} size={42} />
        <View style={{ flex: 1 }}>
          <View style={{ flexDirection: "row", alignItems: "center", gap: 8 }}>
            <Text selectable style={{ flex: 1, color: c.text, fontSize: 18, fontWeight: "900" }} numberOfLines={1}>
              <Text style={{ color: c.sub, fontSize: 14, fontWeight: "800" }}>{bigLabel}:  </Text>{big}
            </Text>
            <Pill label={st.label} tone={st.tone} />
            {trailing}
          </View>
          <Text style={{ color: c.text, fontSize: 15, fontWeight: "700", marginTop: 4 }} numberOfLines={1}>
            🏢  {shortClient(j.client) || "Client not read yet"}
          </Text>
          {!!small && <Text selectable style={{ color: c.sub, fontSize: 12, marginTop: 2 }} numberOfLines={1}>{small}</Text>}
        </View>
      </View>
      {note}
      <View style={{ height: 1, backgroundColor: c.line, marginVertical: 12 }} />
      <View style={{ flexDirection: "row", alignItems: "center" }}>
        <Text style={{ color: c.text, fontSize: 13, fontWeight: "700", width: 104 }} numberOfLines={2}>
          {air ? "✈" : "🚢"}  {j.stream || "—"}
        </Text>
        <Stamp title="Mail received" iso={j.created_at} />
        <Stamp title={j.state === "sent" ? "Checklist sent" : "Job created"}
          iso={j.state === "sent" ? j.checklist_sent_at : j.in_erp_at} />
      </View>
    </View>
  );
}

function JobRow({ j, sees_all, onSent }: { j: TodoJob; sees_all: boolean; onSent: (j: TodoJob) => void }) {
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
      <View style={{ position: "absolute", top: 0, bottom: 0, left: 0, right: 0, borderRadius: 16, backgroundColor: c.green,
        flexDirection: "row", alignItems: "center", paddingLeft: 18, gap: 10 }}>
        <View style={{ width: 30, height: 30, borderRadius: 15, backgroundColor: "#FFFFFF", alignItems: "center", justifyContent: "center" }}>
          <Text style={{ color: c.green, fontWeight: "900", fontSize: 17 }}>✓</Text>
        </View>
        <Text style={{ color: "#FFFFFF", fontWeight: "800", fontSize: 15 }}>Checklist{"\n"}sent</Text>
      </View>
      <Animated.View style={{ transform: [{ translateX: x }] }} {...pan.panHandlers}>
        <JobCard j={j} sees_all={sees_all} />
      </Animated.View>
    </View>
  );
}

function Stopped({ j, sees_all }: { j: TodoJob; sees_all: boolean }) {
  const c = useColors();
  return (
    <Pressable onPress={() => Linking.openURL(webUrl(`/jobs/${j.id}`))} style={{ marginBottom: 12 }}>
      <JobCard j={j} sees_all={sees_all} tint="red" trailing={<Text style={{ color: c.sub, fontSize: 22 }}>›</Text>}
        note={<Text style={{ color: c.red, marginTop: 8, fontWeight: "700", fontSize: 13 }} numberOfLines={2}>{j.reason}</Text>} />
    </Pressable>
  );
}

function OnTheWay({ j, sees_all }: { j: TodoJob; sees_all: boolean }) {
  const c = useColors();
  return (
    <Pressable onPress={() => Linking.openURL(webUrl(`/jobs/${j.id}`))} style={{ marginBottom: 12 }}>
      <JobCard j={j} sees_all={sees_all} trailing={<Text style={{ color: c.sub, fontSize: 22 }}>›</Text>}
        note={<Text style={{ color: c.brand, marginTop: 8, fontWeight: "700", fontSize: 13 }} numberOfLines={1}>
          {j.reason} · {waited(j.created_at)}</Text>} />
    </Pressable>
  );
}

function SentCard({ j, sees_all, onUndo }: { j: TodoJob; sees_all: boolean; onUndo: () => void }) {
  const c = useColors();
  return (
    <View style={{ marginBottom: 12 }}>
      <JobCard j={j} sees_all={sees_all}
        note={<Pressable onPress={onUndo} hitSlop={10} style={{ alignSelf: "flex-end", marginTop: 6 }}>
          <Text style={{ color: c.brand, fontWeight: "800" }}>Undo</Text></Pressable>} />
    </View>
  );
}

function AllDone({ text }: { text: string }) {
  const c = useColors();
  return (
    <View style={{ alignItems: "center", paddingTop: 48, paddingHorizontal: 24 }}>
      <View style={{ width: 96, height: 96, borderRadius: 48, backgroundColor: c.greenSoft, alignItems: "center", justifyContent: "center" }}>
        <View style={{ width: 64, height: 64, borderRadius: 32, backgroundColor: c.green, alignItems: "center", justifyContent: "center" }}>
          <Text style={{ color: "#FFFFFF", fontSize: 34, fontWeight: "900" }}>✓</Text>
        </View>
      </View>
      <Text style={{ color: c.text, fontSize: 20, fontWeight: "800", marginTop: 18, textAlign: "center" }}>{text}</Text>
      <Text style={{ color: c.sub, marginTop: 6, textAlign: "center" }}>Swipe a job to the right when its checklist is sent.</Text>
    </View>
  );
}

type Tab = "todo" | "way" | "sent";

export default function JobsScreen() {
  const c = useColors();
  const { data, error, refreshing, reload } = useLoad<Todo>("/operator/app/todo");
  const params = useLocalSearchParams<{ tab?: string }>();
  const [tab, setTab] = useState<Tab>("todo");
  // Home's numbers open the matching list.
  useEffect(() => {
    if (params.tab === "todo" || params.tab === "way" || params.tab === "sent") setTab(params.tab);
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
  const todo = (data?.todo ?? []).filter((j) => !hidden.has(j.id) && hit(j) && own(j));
  const done = (data?.sent_today ?? []).filter((j) => hit(j) && own(j));
  const needs = (data?.needs_you ?? []).filter(own);
  const way = (data?.on_the_way ?? []).filter((j) => hit(j) && own(j));
  const team = data?.sees_all ? (data?.team ?? []) : [];
  const todoCount = (data?.todo ?? []).filter((j) => !hidden.has(j.id)).length;

  const header = (
    <View>
      {team.length > 0 && (
        <View style={[s.card, { paddingVertical: 6, paddingHorizontal: 0 }]}>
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
      {needs.length > 0 && (
        <>
          <Text style={{ color: c.red, fontWeight: "800", fontSize: 16, marginBottom: 8, marginTop: 4 }}>Needs You · {needs.length}</Text>
          {needs.map((j) => <Stopped key={j.id} j={j} sees_all={!!data?.sees_all} />)}
        </>
      )}
      {todo.length > 0 && <Text style={{ color: c.text, fontWeight: "800", fontSize: 16, marginBottom: 8, marginTop: 4 }}>To do · {todo.length}</Text>}
    </View>
  );

  return (
    <View style={{ flex: 1, backgroundColor: c.bg }}>
      <View style={{ paddingHorizontal: 14, paddingTop: 10, paddingBottom: 6, gap: 10, backgroundColor: c.card }}>
        <SearchBox value={q} onChangeText={setQ} placeholder="Search job no., BL / AWB, client, invoice" />
        <View style={[s.row, { flexWrap: "wrap" }]}>
          <Chip label={`To do · ${todoCount}`} tone="brand" active={tab === "todo"} onPress={() => setTab("todo")} />
          <Chip label={`On the way · ${data?.on_the_way?.length ?? 0}`} tone="brand" active={tab === "way"} onPress={() => setTab("way")} />
          <Chip label={`Sent · ${data?.sent_today.length ?? 0}`} tone="green" active={tab === "sent"} onPress={() => setTab("sent")} />
        </View>
      </View>
      <ErrorLine text={error || fail} />
      {tab === "todo" ? (
        <FlatList
          data={todo}
          keyExtractor={(j) => j.id}
          contentContainerStyle={{ padding: 14, paddingBottom: 90 }}
          refreshControl={<RefreshControl refreshing={refreshing} onRefresh={reload} tintColor={c.brand} />}
          ListHeaderComponent={header}
          renderItem={({ item }) => <JobRow j={item} sees_all={!!data?.sees_all} onSent={sent} />}
          ListEmptyComponent={data ? (words || who ? <Text style={{ color: c.sub, textAlign: "center", padding: 32 }}>Nothing matches.</Text>
            : <AllDone text={"All checklists sent.\nNice work!"} />) : null}
        />
      ) : tab === "way" ? (
        <FlatList
          data={way}
          keyExtractor={(j) => j.id}
          contentContainerStyle={{ padding: 14, paddingBottom: 90 }}
          refreshControl={<RefreshControl refreshing={refreshing} onRefresh={reload} tintColor={c.brand} />}
          ListHeaderComponent={way.length ? <Text style={{ color: c.sub, marginBottom: 8 }}>Today's jobs Cargora is still reading or putting into the ERP. Tap one to open it on the website.</Text> : null}
          renderItem={({ item }) => <OnTheWay j={item} sees_all={!!data?.sees_all} />}
          ListEmptyComponent={data ? <Text style={{ color: c.sub, textAlign: "center", padding: 32 }}>Nothing on the way right now.</Text> : null}
        />
      ) : (
        <FlatList
          data={done}
          keyExtractor={(j) => j.id}
          contentContainerStyle={{ padding: 14, paddingBottom: 90 }}
          refreshControl={<RefreshControl refreshing={refreshing} onRefresh={reload} tintColor={c.brand} />}
          ListHeaderComponent={done.length ? <Text style={{ color: c.text, fontWeight: "800", fontSize: 16, marginBottom: 8 }}>Sent today · {done.length}</Text> : null}
          renderItem={({ item: j }) => <SentCard j={j} sees_all={!!data?.sees_all} onUndo={() => void mark(j, false)} />}
          ListEmptyComponent={data ? <Text style={{ color: c.sub, textAlign: "center", padding: 32 }}>No checklists sent yet today.</Text> : null}
        />
      )}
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
