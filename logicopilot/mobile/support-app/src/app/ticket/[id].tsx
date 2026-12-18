// One ticket: details, Open / In Progress / Fixed (moving back needs a reason), Assign to,
// comments, photos and history - the same as the website's ticket page.
import * as ImagePicker from "expo-image-picker";
import { Stack, router, useLocalSearchParams } from "expo-router";
import { useState } from "react";
import { Image, Modal, Pressable, RefreshControl, ScrollView, Text, TextInput, View } from "react-native";

import { api, authedSource, upload } from "../../lib/api";
import {
  PRIORITY_LABEL, PRIORITY_TONE, STATUS_LABEL, STATUS_TONE,
  type TicketDetail, type TicketOptions, type TicketStatus,
} from "../../lib/types";
import { Button, Card, Chip, ErrorLine, agoIso, s, useColors, when } from "../../lib/ui";
import { useLoad } from "../../lib/useLoad";

const ORDER: TicketStatus[] = ["open", "in_progress", "fixed"];

export default function TicketScreen() {
  const c = useColors();
  const { id } = useLocalSearchParams<{ id: string }>();
  const { data: t, error, refreshing, reload } = useLoad<TicketDetail>(`/support/items/${id}`);
  const { data: opts } = useLoad<TicketOptions>("/support/items/options");
  const [comment, setComment] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [back, setBack] = useState<TicketStatus | null>(null);     // asking why it moves back
  const [reason, setReason] = useState("");
  const [picking, setPicking] = useState(false);                   // choosing who to assign
  const [big, setBig] = useState<string | null>(null);             // photo shown full screen

  const run = async (what: string, fn: () => Promise<unknown>) => {
    setBusy(what); setActionError(null);
    try { await fn(); reload(); return true; }
    catch (e) { setActionError((e as Error).message); return false; }
    finally { setBusy(null); }
  };

  const move = (to: TicketStatus) => {
    if (!t || to === t.status) return;
    if (ORDER.indexOf(to) < ORDER.indexOf(t.status)) { setBack(to); setReason(""); return; }
    run(to, () => api(`/support/items/${id}/status`, { method: "POST", body: { status: to, comment: "" } }));
  };

  const addPhoto = async (camera: boolean) => {
    const perm = camera ? await ImagePicker.requestCameraPermissionsAsync() : await ImagePicker.requestMediaLibraryPermissionsAsync();
    if (!perm.granted) { setActionError(camera ? "Camera is off for this app in phone settings." : "Photos are off for this app in phone settings."); return; }
    const pick = { mediaTypes: ["images"] as ImagePicker.MediaType[], quality: 0.7 };
    const res = camera ? await ImagePicker.launchCameraAsync(pick) : await ImagePicker.launchImageLibraryAsync(pick);
    if (res.canceled) return;
    const a = res.assets[0];
    run("photo", () => upload(`/support/items/${id}/files`,
      { uri: a.uri, name: a.fileName || `photo-${Date.now()}.jpg`, type: a.mimeType || "image/jpeg" }));
  };

  const input = { borderWidth: 1, borderColor: c.line, backgroundColor: c.card, color: c.text,
    borderRadius: 12, padding: 12, fontSize: 15, minHeight: 60, textAlignVertical: "top" as const };
  const images = (t?.files ?? []).filter((f) => f.content_type.startsWith("image/"));
  const others = (t?.files ?? []).filter((f) => !f.content_type.startsWith("image/"));

  return (
    <ScrollView contentContainerStyle={{ padding: 16, paddingBottom: 48 }} keyboardShouldPersistTaps="handled"
      refreshControl={<RefreshControl refreshing={refreshing} onRefresh={reload} tintColor={c.brand} />}>
      <Stack.Screen options={{ title: t?.key ?? "Ticket" }} />
      <ErrorLine text={error} />
      {t && (
        <>
          <View style={[s.row, { flexWrap: "wrap", marginBottom: 6 }]}>
            <Text style={{ color: c.sub, fontWeight: "700" }}>{t.key}</Text>
            <Chip label={t.kind === "defect" ? "Defect" : "Requirement"} tone={t.kind === "defect" ? "red" : "blue"} />
            <Chip label={PRIORITY_LABEL[t.priority]} tone={PRIORITY_TONE[t.priority]} />
            {t.module ? <Chip label={t.module} /> : null}
          </View>
          <Text style={[s.h1, { color: c.text }]}>{t.title}</Text>
          <Text style={{ color: c.sub, marginTop: 4, marginBottom: 12 }}>
            Raised by {t.raised_by} · {when(t.created_at)}{t.customer ? ` · ${t.customer}` : ""}
          </Text>

          <Text style={{ color: c.sub, fontSize: 12, fontWeight: "700", marginBottom: 6 }}>STATUS</Text>
          <View style={[s.row, { marginBottom: 12 }]}>
            {ORDER.map((st) => (
              <Pressable key={st} onPress={() => move(st)} disabled={!!busy}
                style={{ flex: 1, paddingVertical: 12, borderRadius: 12, alignItems: "center", borderWidth: 1,
                  backgroundColor: t.status === st ? c[STATUS_TONE[st]] : c.card,
                  borderColor: t.status === st ? c[STATUS_TONE[st]] : c.line }}>
                <Text style={{ color: t.status === st ? c.card : c.text, fontWeight: "700" }}>{STATUS_LABEL[st]}</Text>
              </Pressable>
            ))}
          </View>

          {back && (
            <Card tone="amber">
              <Text style={{ color: c.text, fontWeight: "700", marginBottom: 6 }}>
                Why is it moving back to {STATUS_LABEL[back]}?
              </Text>
              <TextInput style={input} multiline value={reason} onChangeText={setReason} autoFocus
                placeholder="For example: still happening on JOB-1234" placeholderTextColor={c.sub} />
              <View style={[s.row, { marginTop: 8 }]}>
                <Button label="Cancel" kind="secondary" onPress={() => setBack(null)} />
                <Button label="Move back" busy={busy === "back"} disabled={!reason.trim()}
                  onPress={async () => {
                    const ok = await run("back", () => api(`/support/items/${id}/status`,
                      { method: "POST", body: { status: back, comment: reason.trim() } }));
                    if (ok) setBack(null);
                  }} />
              </View>
            </Card>
          )}

          <Card>
            <Text style={{ color: c.sub, fontSize: 12, fontWeight: "700" }}>ASSIGNED TO</Text>
            <Pressable onPress={() => setPicking(!picking)} style={[s.row, { marginTop: 4 }]}>
              <Text style={{ color: c.text, fontSize: 16, flex: 1 }}>{t.assigned_to || "Nobody yet"}</Text>
              <Text style={{ color: c.brand, fontWeight: "700" }}>{picking ? "Close" : "Change"}</Text>
            </Pressable>
            {picking && (
              <View style={[s.row, { flexWrap: "wrap", marginTop: 10 }]}>
                {(opts?.people ?? []).map((p) => (
                  <Chip key={p.id} tone="brand" active={t.assigned_to_id === p.id}
                    label={p.id === opts?.me ? `${p.name} (me)` : p.name}
                    onPress={async () => {
                      const ok = await run("assign", () => api(`/support/items/${id}`, { method: "PATCH", body: { assigned_to_id: p.id } }));
                      if (ok) setPicking(false);
                    }} />
                ))}
                {t.assigned_to_id && (
                  <Chip label="Nobody" onPress={async () => {
                    const ok = await run("assign", () => api(`/support/items/${id}`, { method: "PATCH", body: { clear: ["assigned_to_id"] } }));
                    if (ok) setPicking(false);
                  }} />
                )}
              </View>
            )}
            {t.job ? (
              <Pressable onPress={() => router.push(`/job/${t.job!.id}`)} style={{ marginTop: 12 }}>
                <Text style={{ color: c.sub, fontSize: 12, fontWeight: "700" }}>JOB</Text>
                <Text style={{ color: c.brand, fontSize: 16, marginTop: 2 }}>{t.job.reference} →</Text>
                {t.job.erp_reason ? <Text style={{ color: c.sub, marginTop: 2 }}>{t.job.erp_reason}</Text> : null}
              </Pressable>
            ) : t.job_ref ? (
              <Text style={{ color: c.sub, marginTop: 12 }}>Job: {t.job_ref}</Text>
            ) : null}
          </Card>
          <ErrorLine text={actionError} />

          {t.details ? (
            <Card>
              <Text style={{ color: c.sub, fontSize: 12, fontWeight: "700", marginBottom: 4 }}>DETAILS</Text>
              <Text style={{ color: c.text, fontSize: 15 }}>{t.details}</Text>
            </Card>
          ) : null}

          <Card>
            <Text style={[s.h2, { color: c.text, marginBottom: 8 }]}>Photos</Text>
            <View style={[s.row, { flexWrap: "wrap" }]}>
              {images.map((f) => (
                <Pressable key={f.id} onPress={() => setBig(f.id)}>
                  <Image source={authedSource(`/support/items/files/${f.id}`)} style={{ width: 84, height: 84, borderRadius: 10, backgroundColor: c.bg }} />
                </Pressable>
              ))}
            </View>
            {images.length === 0 && <Text style={{ color: c.sub }}>No photos yet.</Text>}
            {others.map((f) => <Text key={f.id} style={{ color: c.sub, marginTop: 6 }}>📎 {f.file_name} (open on the website)</Text>)}
            <View style={[s.row, { marginTop: 10 }]}>
              <Button label="📷 Camera" kind="secondary" busy={busy === "photo"} onPress={() => addPhoto(true)} />
              <Button label="🖼 Gallery" kind="secondary" disabled={busy === "photo"} onPress={() => addPhoto(false)} />
            </View>
          </Card>

          <Card>
            <Text style={[s.h2, { color: c.text, marginBottom: 8 }]}>Add a comment</Text>
            <TextInput style={input} multiline value={comment} onChangeText={setComment}
              placeholder="What did you find or do?" placeholderTextColor={c.sub} />
            <View style={[s.row, { marginTop: 10 }]}>
              <Button label="Save comment" busy={busy === "comment"} disabled={!comment.trim()}
                onPress={async () => {
                  const ok = await run("comment", () => api(`/support/items/${id}/comments`, { method: "POST", body: { text: comment.trim() } }));
                  if (ok) setComment("");
                }} />
            </View>
          </Card>

          <Text style={[s.h2, { color: c.text, marginVertical: 8 }]}>History</Text>
          {[...t.notes].reverse().map((n) => (
            <Card key={n.id}>
              {n.kind === "status" && n.from_status && n.to_status ? (
                <Text style={{ color: c.text, fontWeight: "700" }}>
                  {STATUS_LABEL[n.from_status]} → {STATUS_LABEL[n.to_status]}
                </Text>
              ) : null}
              {n.text ? <Text style={{ color: c.text, marginTop: n.kind === "status" ? 4 : 0 }}>{n.text}</Text> : null}
              <Text style={{ color: c.sub, fontSize: 12, marginTop: 4 }}>{n.user_name} · {when(n.created_at)} · {agoIso(n.created_at)}</Text>
            </Card>
          ))}
        </>
      )}

      <Modal visible={!!big} transparent animationType="fade" onRequestClose={() => setBig(null)}>
        <Pressable onPress={() => setBig(null)} style={{ flex: 1, backgroundColor: "#000000E6", justifyContent: "center" }}>
          {big && <Image source={authedSource(`/support/items/files/${big}`)} style={{ width: "100%", height: "80%" }} resizeMode="contain" />}
        </Pressable>
      </Modal>
    </ScrollView>
  );
}
