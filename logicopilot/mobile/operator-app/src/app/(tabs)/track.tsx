// Track - one shipment by job number, BE / SB, HBL, MBL, invoice or client, with its steps and a short
// status to share with the client (it never names Cargora: the message is the company's own).
import { useLocalSearchParams } from "expo-router";
import { useEffect, useRef, useState } from "react";
import { Pressable, Share, Text, View } from "react-native";

import { api } from "../../lib/api";
import type { TrackItem } from "../../lib/manager";
import { Icon, Page, Panel, Pill } from "../../lib/managerUi";
import { SearchBox, day, s, shortClient, useColors, when } from "../../lib/ui";

/** "BE filed on 30 Dec 2026. OOC awaited." */
export function statusText(t: TrackItem): string {
  const ref = t.hbl_no ? `HBL ${t.hbl_no}` : t.invoice_no ? `Invoice ${t.invoice_no}` : `Job ${t.erp_job_no}`;
  const done = t.steps.filter((x) => x.state === "done" && x.label !== "Job received")
    .map((x) => (x.date ? `${x.label} on ${day(x.date)}` : x.label));
  return [`${ref} (${t.stream})`, t.number && `${t.stream.includes("Export") ? "SB" : "BE"} No: ${t.number}`,
    done.length ? `Completed: ${done.join(", ")}.` : "", `Status: ${t.status}.`].filter(Boolean).join("\n");
}

function Steps({ t }: { t: TrackItem }) {
  const c = useColors();
  return (
    <View style={{ marginTop: 10 }}>
      {t.steps.map((x) => (
        <View key={x.label} style={{ flexDirection: "row", alignItems: "center", gap: 11, paddingVertical: 7 }}>
          <View style={{ width: 24, height: 24, borderRadius: 12, alignItems: "center", justifyContent: "center",
            backgroundColor: x.state === "done" ? "#10B981" : x.state === "now" ? "#FFFFFF" : "#E6EBF4",
            borderWidth: x.state === "now" ? 6 : 0, borderColor: "#F09035" }}>
            {x.state === "done" && <Icon name="check" size={14} color="#FFFFFF" />}
          </View>
          <Text style={{ flex: 1, fontSize: 15, fontWeight: "600", color: x.state === "now" ? "#8A4510" : x.state === "done" ? c.text : c.sub }}>{x.label}</Text>
          <Text style={{ fontSize: 13, color: x.state === "now" ? "#8A4510" : c.sub }}>{x.date ? day(x.date) : x.state === "now" ? "Awaited" : ""}</Text>
        </View>
      ))}
    </View>
  );
}

export default function TrackScreen() {
  const c = useColors();
  const { q: asked } = useLocalSearchParams<{ q?: string }>();
  const [q, setQ] = useState("");
  const [items, setItems] = useState<TrackItem[] | null>(null);
  const [open, setOpen] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const last = useRef(0);

  useEffect(() => { if (asked) setQ(asked); }, [asked]);
  useEffect(() => {
    const words = q.trim(), mine = ++last.current;
    setError(null);
    if (words.length < 3) { setItems(null); setBusy(false); return; }
    setBusy(true);
    const t = setTimeout(async () => {
      try {
        const r = await api<{ items: TrackItem[] }>(`/operator/app/manager/track?q=${encodeURIComponent(words)}`);
        if (mine !== last.current) return;         // something else was typed meanwhile
        setItems(r.items);
        setOpen(r.items.length === 1 ? r.items[0].erp_job_no : "");
      } catch (e) {
        if (mine === last.current) { setItems(null); setError((e as Error).message); }
      } finally {
        if (mine === last.current) setBusy(false);
      }
    }, 400);
    return () => clearTimeout(t);
  }, [q]);

  return (
    <Page title="Track" sub="Job number, BE / SB, HBL, MBL, invoice or client" error={error}
      head={<View style={{ paddingHorizontal: 16, paddingTop: 12 }}><SearchBox value={q} onChangeText={setQ} placeholder="Type at least 3 letters or digits" /></View>}>
      {!items && !error && (
        <Panel><Text style={{ color: c.sub, fontSize: 15 }}>{busy ? "Searching…" : "Search any shipment to see where it stands."}</Text></Panel>
      )}
      {items && !items.length && <Panel><Text style={{ color: c.sub, fontSize: 15 }}>No shipment found with this.</Text></Panel>}
      {items?.map((t) => {
        const on = t.erp_job_no === open;
        const ids = [t.number && `${t.stream.includes("Export") ? "SB" : "BE"} ${t.number}`, t.hbl_no && `HBL ${t.hbl_no}`,
          t.mbl_no && `MBL ${t.mbl_no}`, t.invoice_no && `Invoice ${t.invoice_no}`].filter(Boolean) as string[];
        return (
          <Panel key={t.erp_job_no} top={on ? c.brand : undefined}>
            <Pressable onPress={() => setOpen(on ? "" : t.erp_job_no)} accessibilityRole="button" accessibilityState={{ expanded: on }}
              style={[s.row, { alignItems: "flex-start" }]}>
              <View style={{ flex: 1 }}>
                <Text style={{ color: c.text, fontSize: 16, fontWeight: "700" }}>{shortClient(t.client) || "No client name"}</Text>
                <Text selectable style={{ color: c.sub, fontSize: 13, marginTop: 2 }}>{t.erp_job_no} · {t.stream}</Text>
              </View>
              <Pill text={t.status} soft={t.finished ? "#D1FAE5" : "#FEF3C7"} ink={t.finished ? "#047857" : "#92400E"} />
            </Pressable>
            {on && (
              <>
                {ids.map((x) => <Text key={x} selectable style={{ color: c.text, fontSize: 14, marginTop: 4 }}>{x}</Text>)}
                <Steps t={t} />
                {!!t.owner && <Text style={{ color: c.sub, fontSize: 14, marginTop: 6 }}>Handled by <Text style={{ color: c.text, fontWeight: "700" }}>{t.owner}</Text></Text>}
                <Pressable onPress={() => Share.share({ message: statusText(t) }).catch(() => undefined)} accessibilityRole="button"
                  style={{ marginTop: 12, backgroundColor: c.brand, borderRadius: 11, minHeight: 46, flexDirection: "row", gap: 8, alignItems: "center", justifyContent: "center" }}>
                  <Icon name="share" size={18} color="#FFFFFF" />
                  <Text style={{ color: "#FFFFFF", fontSize: 15, fontWeight: "700" }}>Share status</Text>
                </Pressable>
                <Text style={{ color: c.sub, fontSize: 13, marginTop: 8, textAlign: "center" }}>As in the ERP on {when(t.read_at)}</Text>
              </>
            )}
          </Panel>
        );
      })}
    </Page>
  );
}
