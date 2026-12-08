// To do: the jobs Cargora put into the ERP whose checklist is not sent yet - like a mail inbox.
// Swipe a job to the right = "Checklist sent" (an Undo bar stays 5 s). Needs you (red) on top:
// jobs that stopped before the ERP, fixed on the website. Sent today: the swiped ones, with Undo.
import { useEffect, useRef, useState } from "react";
import { Animated, FlatList, Linking, PanResponder, Pressable, RefreshControl, Text, TextInput, View } from "react-native";

import { api, webUrl } from "../../lib/api";
import type { Todo, TodoJob } from "../../lib/types";
import { Card, Chip, Empty, ErrorLine, agoIso, s, shortClient, useColors, when } from "../../lib/ui";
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
      <View style={{ position: "absolute", top: 0, bottom: 0, left: 0, right: 0, borderRadius: 14, backgroundColor: c.green,
        justifyContent: "center", paddingLeft: 18 }}>
        <Text style={{ color: "#FFFFFF", fontWeight: "800", fontSize: 15 }}>✓ Checklist sent</Text>
      </View>
      <Animated.View style={{ transform: [{ translateX: x }] }} {...pan.panHandlers}>
        <View style={[s.card, { marginBottom: 0, backgroundColor: old ? c.amberSoft : c.card, borderColor: old ? c.amber + "55" : c.line }]}>
          <View style={[s.row, { justifyContent: "space-between" }]}>
            <Text selectable style={[s.h2, { color: c.text, flexShrink: 1 }]}>{j.erp_job_no}</Text>
            <Text style={{ color: old ? c.amber : c.sub, fontSize: 12 }}>{agoIso(j.in_erp_at)}</Text>
          </View>
          <Text style={{ color: c.text, marginTop: 4 }} numberOfLines={1}>{shortClient(j.client) || "Client not read"}</Text>
          <Text style={{ color: c.sub, marginTop: 2, fontSize: 13 }} numberOfLines={1}>
            {[j.stream, j.invoice_no && `Inv ${j.invoice_no}`, sees_all && j.owner].filter(Boolean).join(" · ")}
          </Text>
        </View>
      </Animated.View>
    </View>
  );
}

function Stopped({ j }: { j: TodoJob }) {
  const c = useColors();
  return (
    <Pressable onPress={() => Linking.openURL(webUrl(`/jobs/${j.id}`))}>
      <Card tone="red">
        <Text style={[s.h2, { color: c.text }]}>⚠ {shortClient(j.client) || j.reference}</Text>
        <Text style={{ color: c.sub, marginTop: 2, fontSize: 13 }}>{[j.stream, j.reference].filter(Boolean).join(" · ")}</Text>
        <Text style={{ color: c.red, marginTop: 6 }}>{j.reason}</Text>
        <Text style={{ color: c.sub, marginTop: 4, fontSize: 11 }}>Tap to open on the website</Text>
      </Card>
    </Pressable>
  );
}

export default function TodoScreen() {
  const c = useColors();
  const { data, error, refreshing, reload } = useLoad<Todo>("/operator/app/todo");
  const [tab, setTab] = useState<"todo" | "sent">("todo");
  const [q, setQ] = useState("");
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
  const hit = (j: TodoJob) => !words || [j.erp_job_no, j.client, j.invoice_no, j.reference].join(" ").toLowerCase().includes(words);
  const todo = (data?.todo ?? []).filter((j) => !hidden.has(j.id) && hit(j) && own(j));
  const done = (data?.sent_today ?? []).filter((j) => hit(j) && own(j));
  const needs = data?.needs_you ?? [];
  // A manager sees everyone's list: a row per person (to do · sent today · oldest); tapping one shows only theirs.
  const [who, setWho] = useState<string | null>(null);
  const team = data?.sees_all ? (data?.team ?? []) : [];
  const own = (j: TodoJob) => !who || (j.owner || "No owner") === who;

  return (
    <View style={{ flex: 1, backgroundColor: c.bg }}>
      <View style={{ padding: 12, paddingBottom: 4, gap: 8 }}>
        <TextInput value={q} onChangeText={setQ} placeholder="Search job no., client, invoice" placeholderTextColor={c.sub}
          style={{ backgroundColor: c.card, borderColor: c.line, borderWidth: 1, borderRadius: 12, paddingHorizontal: 12, paddingVertical: 10, color: c.text }} />
        {team.length > 0 && (
          <View style={{ backgroundColor: c.card, borderColor: c.line, borderWidth: 1, borderRadius: 12, paddingVertical: 4 }}>
            {team.map((r) => {
              const late = r.oldest_in_erp_at ? Date.now() - new Date(r.oldest_in_erp_at).getTime() > DAY_MS : false;
              const on = who === r.owner;
              return (
                <Pressable key={r.owner} onPress={() => setWho(on ? null : r.owner)}
                  style={{ flexDirection: "row", alignItems: "center", paddingHorizontal: 12, paddingVertical: 7,
                    backgroundColor: on ? c.brandSoft : "transparent" }}>
                  <Text style={{ color: c.text, fontWeight: "700", flex: 1 }} numberOfLines={1}>{r.owner}</Text>
                  <Text style={{ color: r.todo ? c.text : c.sub, width: 64, textAlign: "right" }}>{r.todo} to do</Text>
                  <Text style={{ color: c.green, width: 64, textAlign: "right" }}>{r.sent_today} sent</Text>
                  <Text style={{ color: late ? c.amber : c.sub, width: 78, textAlign: "right", fontSize: 12 }}>
                    {r.oldest_in_erp_at ? agoIso(r.oldest_in_erp_at).replace(" ago", "") : "—"}
                  </Text>
                </Pressable>
              );
            })}
            {who && <Text style={{ color: c.brand, fontSize: 12, paddingHorizontal: 12, paddingBottom: 4 }} onPress={() => setWho(null)}>Showing {who} only · show everyone</Text>}
          </View>
        )}
        <View style={s.row}>
          <Chip label={`To do · ${(data?.todo ?? []).filter((j) => !hidden.has(j.id)).length}`} tone="brand" active={tab === "todo"} onPress={() => setTab("todo")} />
          <Chip label={`Sent today · ${data?.sent_today.length ?? 0}`} tone="green" active={tab === "sent"} onPress={() => setTab("sent")} />
        </View>
      </View>
      <ErrorLine text={error || fail} />
      {tab === "todo" ? (
        <FlatList
          data={todo}
          keyExtractor={(j) => j.id}
          contentContainerStyle={{ padding: 12 }}
          refreshControl={<RefreshControl refreshing={refreshing} onRefresh={reload} />}
          ListHeaderComponent={needs.length > 0 ? (
            <View style={{ marginBottom: 6 }}>
              <Text style={{ color: c.red, fontWeight: "800", marginBottom: 6 }}>NEEDS YOU · {needs.length}</Text>
              {needs.map((j) => <Stopped key={j.id} j={j} />)}
              <Text style={{ color: c.sub, fontWeight: "800", marginTop: 6 }}>TO DO</Text>
            </View>
          ) : <Text style={{ color: c.sub, fontSize: 12, marginBottom: 8 }}>Swipe a job to the right when its checklist is sent.</Text>}
          renderItem={({ item }) => <JobRow j={item} sees_all={!!data?.sees_all} onSent={sent} />}
          ListEmptyComponent={data ? <Empty text={words ? "Nothing matches." : "All checklists sent. Nice work!"} /> : null}
        />
      ) : (
        <FlatList
          data={done}
          keyExtractor={(j) => j.id}
          contentContainerStyle={{ padding: 12 }}
          refreshControl={<RefreshControl refreshing={refreshing} onRefresh={reload} />}
          renderItem={({ item: j }) => (
            <Card tone="green">
              <View style={[s.row, { justifyContent: "space-between" }]}>
                <Text selectable style={[s.h2, { color: c.text, flexShrink: 1 }]}>{j.erp_job_no}</Text>
                <Pressable onPress={() => void mark(j, false)} hitSlop={8}><Text style={{ color: c.brand, fontWeight: "700" }}>Undo</Text></Pressable>
              </View>
              <Text style={{ color: c.text, marginTop: 4 }} numberOfLines={1}>{shortClient(j.client)}</Text>
              <Text style={{ color: c.sub, marginTop: 2, fontSize: 12 }}>Sent {when(j.checklist_sent_at)}{data?.sees_all && j.owner ? ` · ${j.owner}` : ""}</Text>
            </Card>
          )}
          ListEmptyComponent={data ? <Empty text="No checklists sent yet today." /> : null}
        />
      )}
      {undo && (
        <View style={{ position: "absolute", left: 12, right: 12, bottom: 16, backgroundColor: c.text, borderRadius: 12,
          paddingVertical: 12, paddingHorizontal: 16, flexDirection: "row", alignItems: "center", justifyContent: "space-between" }}>
          <Text style={{ color: c.card, flexShrink: 1 }} numberOfLines={1}>Checklist sent · {undo.erp_job_no}</Text>
          <Pressable onPress={doUndo} hitSlop={10}><Text style={{ color: c.brand, fontWeight: "800", marginLeft: 12 }}>UNDO</Text></Pressable>
        </View>
      )}
    </View>
  );
}
