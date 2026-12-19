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
import { Chip, ErrorLine, IconBox, SearchBox, s, shortClient, useColors, waited, when } from "../../lib/ui";
import { useLoad } from "../../lib/useLoad";

const SWIPE_AT = 110;          // px to the right that counts as "sent"
const DAY_MS = 24 * 3600 * 1000;

function JobRow({ j, sees_all, onSent }: { j: TodoJob; sees_all: boolean; onSent: (j: TodoJob) => void }) {
  const c = useColors();
  const x = useRef(new Animated.Value(0)).current;
  const old = j.in_erp_at ? Date.now() - new Date(j.in_erp_at).getTime() > DAY_MS : false;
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
    <View style={{ marginBottom: 10 }}>
      <View style={{ position: "absolute", top: 0, bottom: 0, left: 0, right: 0, borderRadius: 16, backgroundColor: c.green,
        flexDirection: "row", alignItems: "center", paddingLeft: 18, gap: 10 }}>
        <View style={{ width: 30, height: 30, borderRadius: 15, backgroundColor: "#FFFFFF", alignItems: "center", justifyContent: "center" }}>
          <Text style={{ color: c.green, fontWeight: "900", fontSize: 17 }}>✓</Text>
        </View>
        <Text style={{ color: "#FFFFFF", fontWeight: "800", fontSize: 15 }}>Checklist{"\n"}sent</Text>
      </View>
      <Animated.View style={{ transform: [{ translateX: x }] }} {...pan.panHandlers}>
        <View style={[s.card, { marginBottom: 0, flexDirection: "row", gap: 12, alignItems: "center",
          backgroundColor: old ? c.amberSoft : c.card, borderColor: old ? c.amber + "44" : c.line }]}>
          <IconBox glyph={old ? "◷" : "▤"} tone={old ? "amber" : "blue"} />
          <View style={{ flex: 1 }}>
            <View style={[s.row, { justifyContent: "space-between" }]}>
              <Text selectable style={{ color: c.text, fontSize: 16, fontWeight: "800", flexShrink: 1 }} numberOfLines={1}>{j.erp_job_no}</Text>
              <Text style={{ color: old ? c.amber : c.sub, fontSize: 12, fontWeight: old ? "800" : "500" }}>{waited(j.in_erp_at)}</Text>
            </View>
            <Text style={{ color: c.text, marginTop: 2, fontSize: 14 }} numberOfLines={1}>{shortClient(j.client) || "Client not read"}</Text>
            <BlLine j={j} />
            <View style={[s.row, { justifyContent: "space-between", marginTop: 2 }]}>
              <Text style={{ color: c.sub, fontSize: 12, flexShrink: 1 }} numberOfLines={1}>
                {[j.stream, j.invoice_no && `Inv ${j.invoice_no}`].filter(Boolean).join("  ·  ")}
              </Text>
              {(sees_all || j.mine === false) && !!j.owner && <Text style={{ color: c.brand, fontSize: 12, fontWeight: "700" }}>{j.owner}</Text>}
            </View>
          </View>
        </View>
      </Animated.View>
    </View>
  );
}

// The BL / AWB number in bold - what operators look a job up by (19 Dec 2026).
function BlLine({ j, size = 14 }: { j: TodoJob; size?: number }) {
  const c = useColors();
  if (!j.bl_no) return null;
  return (
    <Text selectable style={{ color: c.text, fontSize: size, fontWeight: "800", marginTop: 2 }} numberOfLines={1}>
      <Text style={{ color: c.sub, fontSize: 12, fontWeight: "700" }}>{j.bl_label || "BL"}  </Text>{j.bl_no}
    </Text>
  );
}

function Stopped({ j }: { j: TodoJob }) {
  const c = useColors();
  return (
    <Pressable onPress={() => Linking.openURL(webUrl(`/jobs/${j.id}`))}>
      <View style={[s.card, { flexDirection: "row", gap: 12, alignItems: "center", backgroundColor: c.redSoft, borderColor: c.red + "33" }]}>
        <IconBox glyph="⚠" tone="red" />
        <View style={{ flex: 1 }}>
          <Text style={{ color: c.text, fontSize: 15, fontWeight: "800" }} numberOfLines={1}>{shortClient(j.client) || j.reference}</Text>
          <BlLine j={j} />
          <Text style={{ color: c.sub, fontSize: 12, marginTop: 1 }} numberOfLines={1}>{[j.stream, j.reference].filter(Boolean).join("  ·  ")}</Text>
          <Text style={{ color: c.red, marginTop: 3, fontWeight: "700", fontSize: 13 }} numberOfLines={2}>{j.reason}</Text>
        </View>
        <Text style={{ color: c.sub, fontSize: 22 }}>›</Text>
      </View>
    </Pressable>
  );
}

function OnTheWay({ j }: { j: TodoJob }) {
  const c = useColors();
  return (
    <Pressable onPress={() => Linking.openURL(webUrl(`/jobs/${j.id}`))}>
      <View style={[s.card, { flexDirection: "row", gap: 12, alignItems: "center" }]}>
        <IconBox glyph="➜" tone="blue" />
        <View style={{ flex: 1 }}>
          <Text style={{ color: c.text, fontSize: 15, fontWeight: "800" }} numberOfLines={1}>{shortClient(j.client) || j.reference}</Text>
          <BlLine j={j} />
          <Text style={{ color: c.sub, fontSize: 12, marginTop: 1 }} numberOfLines={1}>
            {[j.stream, j.reference, j.mine === false && j.owner].filter(Boolean).join("  ·  ")}
          </Text>
          <Text style={{ color: c.brand, marginTop: 3, fontWeight: "700", fontSize: 13 }} numberOfLines={1}>
            {j.reason} · {waited(j.created_at)}
          </Text>
        </View>
        <Text style={{ color: c.sub, fontSize: 22 }}>›</Text>
      </View>
    </Pressable>
  );
}

function SentCard({ j, sees_all, onUndo }: { j: TodoJob; sees_all: boolean; onUndo: () => void }) {
  const c = useColors();
  return (
    <View style={[s.card, { flexDirection: "row", gap: 12, alignItems: "center", backgroundColor: c.greenSoft, borderColor: c.green + "33" }]}>
      <View style={{ width: 34, height: 34, borderRadius: 17, backgroundColor: c.green, alignItems: "center", justifyContent: "center" }}>
        <Text style={{ color: "#FFFFFF", fontWeight: "900", fontSize: 17 }}>✓</Text>
      </View>
      <View style={{ flex: 1 }}>
        <Text selectable style={{ color: c.text, fontSize: 15, fontWeight: "800" }} numberOfLines={1}>{j.erp_job_no}</Text>
        <Text style={{ color: c.text, fontSize: 13, marginTop: 1 }} numberOfLines={1}>{shortClient(j.client)}</Text>
        <BlLine j={j} size={13} />
        <Text style={{ color: c.green, fontSize: 12, marginTop: 2, fontWeight: "600" }}>
          Sent {when(j.checklist_sent_at).split(", ").pop()}{sees_all && j.owner ? `  ·  ${j.owner}` : ""}
        </Text>
      </View>
      <Pressable onPress={onUndo} hitSlop={10}><Text style={{ color: c.brand, fontWeight: "800" }}>Undo</Text></Pressable>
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
          {needs.map((j) => <Stopped key={j.id} j={j} />)}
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
          renderItem={({ item }) => <OnTheWay j={item} />}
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
