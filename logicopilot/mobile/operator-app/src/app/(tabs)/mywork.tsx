// My work: the Shipment Types, branches and clients I work on (several each; none = all). Jobs and
// Home show my own jobs plus every job that fits. No approval needed. Nothing picked = my login's
// Shipment Types, all branches, all clients. Saved on the server (GET/PUT /operator/app/my-work).
import { useCallback, useEffect, useState } from "react";
import { ActivityIndicator, Pressable, RefreshControl, ScrollView, Text, View } from "react-native";

import { api } from "../../lib/api";
import type { MyWork, MyWorkRule, TeamWork } from "../../lib/types";
import { Button, Card, Chip, ErrorLine, SearchBox, s, shortClient, useColors } from "../../lib/ui";
import { useLoad } from "../../lib/useLoad";

const EMPTY: MyWorkRule = { clients: [], branches: [], streams: [] };

export default function MyWorkScreen() {
  const c = useColors();
  const [w, setW] = useState<MyWork | null>(null);
  const [pick, setPick] = useState<MyWorkRule>(EMPTY);
  const [q, setQ] = useState("");
  const [found, setFound] = useState<{ name: string; jobs: number }[]>([]);
  const [searching, setSearching] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);

  const load = useCallback(async () => {
    try {
      const out = await api<MyWork>("/operator/app/my-work");
      setW(out);
      // Nothing chosen yet: start from nothing ticked (= today's access), not from the defaults.
      setPick(out.chosen ? { clients: out.clients, branches: out.branches, streams: out.streams } : EMPTY);
      setError(null);
    } catch (e) {
      setError((e as Error).message);
    }
  }, []);
  useEffect(() => { void load(); }, [load]);

  // Clients: search as you type (Cargora's jobs + the ERP's job register).
  useEffect(() => {
    if (!w?.can_pick) return;
    const t = setTimeout(async () => {
      setSearching(true);
      try {
        const out = await api<{ clients: { name: string; jobs: number }[] }>(`/operator/app/my-work/clients?q=${encodeURIComponent(q.trim())}`);
        setFound(out.clients);
      } catch {
        setFound([]);
      } finally {
        setSearching(false);
      }
    }, 350);
    return () => clearTimeout(t);
  }, [q, w?.can_pick]);

  const toggle = (k: keyof MyWorkRule, v: string) => {
    setSaved(false);
    setPick((p) => ({ ...p, [k]: p[k].includes(v) ? p[k].filter((x) => x !== v) : [...p[k], v] }));
  };

  async function save(rule: MyWorkRule) {
    setBusy(true); setError(null);
    try {
      const out = await api<MyWork>("/operator/app/my-work", { method: "PUT", body: rule });
      setW(out);
      setPick(out.chosen ? { clients: out.clients, branches: out.branches, streams: out.streams } : EMPTY);
      setSaved(true);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const label = { color: c.sub, fontSize: 12, fontWeight: "700" as const, letterSpacing: 0.4, marginTop: 16, marginBottom: 8 };

  if (w && !w.can_pick) return <TeamView />;

  return (
    <ScrollView contentContainerStyle={{ padding: 16, paddingBottom: 40 }} keyboardShouldPersistTaps="handled"
      refreshControl={<RefreshControl refreshing={false} onRefresh={load} tintColor={c.brand} />}>
      <Text style={[s.h1, { color: c.text }]}>My work</Text>
      <Text style={{ color: c.sub, marginBottom: 4 }}>
        Pick what you work on. You see your own jobs and every job that fits - and so does anyone else who picked
        the same. Nothing ticked in a row = all of them.
      </Text>
      {w && !w.chosen && (
        <Text style={{ color: c.amber, marginTop: 6 }}>
          Not picked yet - you see {w.streams.length ? w.streams.join(", ") : "every Shipment Type"}, all branches, all clients.
        </Text>
      )}
      <ErrorLine text={error} />
      {!w && !error && <ActivityIndicator color={c.brand} style={{ marginTop: 24 }} />}

      {w && (
        <>
          <Text style={label}>SHIPMENT TYPES</Text>
          <View style={[s.row, { flexWrap: "wrap" }]}>
            {w.options.streams.map((x) => (
              <Chip key={x} label={x} tone="brand" active={pick.streams.includes(x)} onPress={() => toggle("streams", x)} />
            ))}
            {w.options.streams.length === 0 && <Text style={{ color: c.sub }}>None set up yet.</Text>}
          </View>

          <Text style={label}>BRANCHES</Text>
          <View style={[s.row, { flexWrap: "wrap" }]}>
            {w.options.branches.map((x) => (
              <Chip key={x} label={x} tone="brand" active={pick.branches.includes(x)} onPress={() => toggle("branches", x)} />
            ))}
            {w.options.branches.length === 0 && <Text style={{ color: c.sub }}>No branches set up yet.</Text>}
          </View>

          <Text style={label}>CLIENTS</Text>
          {pick.clients.length > 0 && (
            <View style={[s.row, { flexWrap: "wrap", marginBottom: 10 }]}>
              {pick.clients.map((x) => (
                <Chip key={x} label={`${shortClient(x)}  ✕`} tone="brand" active onPress={() => toggle("clients", x)} />
              ))}
            </View>
          )}
          <SearchBox value={q} onChangeText={setQ} placeholder="Search a client to add" />
          <View style={{ marginTop: 8 }}>
            {searching && <ActivityIndicator color={c.brand} />}
            {found.filter((f) => !pick.clients.includes(f.name)).slice(0, 12).map((f) => (
              <Pressable key={f.name} onPress={() => toggle("clients", f.name)}
                style={{ flexDirection: "row", alignItems: "center", paddingVertical: 10, borderBottomWidth: 1, borderBottomColor: c.line }}>
                <Text style={{ color: c.text, flex: 1 }} numberOfLines={1}>{shortClient(f.name)}</Text>
                <Text style={{ color: c.sub, fontSize: 12, marginRight: 10 }}>{f.jobs} jobs</Text>
                <Text style={{ color: c.brand, fontWeight: "800" }}>＋ Add</Text>
              </Pressable>
            ))}
          </View>

          <View style={[s.row, { marginTop: 20 }]}>
            <Button label={saved ? "Saved ✓" : "Save my work"} busy={busy} onPress={() => save(pick)} />
          </View>
          {w.chosen && (
            <Pressable onPress={() => save(EMPTY)} hitSlop={10} style={{ alignItems: "center", marginTop: 14 }}>
              <Text style={{ color: c.sub, fontWeight: "700" }}>Clear - see all of my Shipment Types again</Text>
            </Pressable>
          )}
          <Text style={{ color: c.sub, fontSize: 12, marginTop: 16 }}>
            Your picks also decide who owns a new job that arrives with no owner (Job Owners on the website).
          </Text>
        </>
      )}
    </ScrollView>
  );
}


/** A manager / customer admin: what each operator follows, and what nobody follows. Read-only here -
 *  operators pick on their phones; a manager can change someone's on the website (Job Owners). */
function TeamView() {
  const c = useColors();
  const { data, error, refreshing, reload } = useLoad<TeamWork>("/operator/app/team-work");
  const part = (xs: string[], all: string, short = false) =>
    xs.length ? xs.map((x) => (short ? shortClient(x) : x)).join(", ") : all;
  return (
    <ScrollView contentContainerStyle={{ padding: 16, paddingBottom: 40 }}
      refreshControl={<RefreshControl refreshing={refreshing} onRefresh={reload} tintColor={c.brand} />}>
      <Text style={[s.h1, { color: c.text }]}>Team</Text>
      <Text style={{ color: c.sub, marginBottom: 12 }}>
        You see every job of the company. Each operator picks what they follow on their own phone.
      </Text>
      <ErrorLine text={error} />
      {data && data.gaps.length > 0 && (
        <Card tone="amber">
          <Text style={{ color: c.amber, fontWeight: "800", marginBottom: 4 }}>Nobody follows</Text>
          {data.gaps.map((g) => (
            <Text key={`${g.stream}-${g.branch}`} style={{ color: c.text, marginTop: 4 }}>
              {g.stream}{g.branch ? ` · ${g.branch}` : ""}{g.partly ? " (only some clients)" : ""}
            </Text>
          ))}
          <Text style={{ color: c.sub, fontSize: 12, marginTop: 8 }}>
            Jobs here reach only their owner, or you when they have none. Ask someone to add it in My work.
          </Text>
        </Card>
      )}
      {data && data.gaps.length === 0 && (
        <Card tone="green"><Text style={{ color: c.green, fontWeight: "700" }}>Every Shipment Type and branch has someone following it.</Text></Card>
      )}
      {data?.operators.map((o) => (
        <Card key={o.id}>
          <View style={[s.row, { justifyContent: "space-between" }]}>
            <Text style={{ color: c.text, fontWeight: "800", fontSize: 15 }}>{o.name}</Text>
            {!o.chosen && <Chip label="Not picked yet" tone="amber" />}
          </View>
          <Text style={{ color: c.sub, marginTop: 6 }}>{part(o.streams, "All Shipment Types")}</Text>
          <Text style={{ color: c.sub, marginTop: 2 }}>{part(o.branches, "All branches")}</Text>
          <Text style={{ color: c.sub, marginTop: 2 }} numberOfLines={3}>{part(o.clients, "All clients", true)}</Text>
        </Card>
      ))}
      {data && data.operators.length === 0 && <Text style={{ color: c.sub }}>No operators yet.</Text>}
    </ScrollView>
  );
}
