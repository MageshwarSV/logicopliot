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
import { AgeChip, Button, Card, Chip, ErrorLine, Icon, Label, Section, T, Timeline, agoIso, s, useColors, when } from "../../lib/ui";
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
    borderRadius: 12, padding: 12, fontSize: T.body, minHeight: 60, textAlignVertical: "top" as const };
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
            <AgeChip item={t} />
            {t.from_customer ? <Chip label="From customer" icon="person" tone="amber" /> : null}
            {t.archived ? <Chip label="Archived" icon="archive-outline" /> : null}
            {t.module ? <Chip label={t.module} /> : null}
          </View>
          <Text style={[s.h1, { color: c.text }]}>{t.title}</Text>
          <Text style={{ color: c.sub, marginTop: 4, marginBottom: 12 }}>
            Raised by {t.raised_by} · {when(t.created_at)} · {t.source === "whatsapp" ? "WhatsApp" : "Others"}{t.customer ? ` · ${t.customer}` : ""}{t.fixed_at ? ` · Fixed ${when(t.fixed_at)}` : ""}
          </Text>

          <Label text="Status" />
          <View style={[s.row, { marginBottom: 12 }]}>
            {ORDER.map((st) => (
              <Pressable key={st} onPress={() => move(st)} disabled={!!busy}
                style={{ flex: 1, minHeight: 48, borderRadius: 12, alignItems: "center", justifyContent: "center", borderWidth: 1,
                  backgroundColor: t.status === st ? c[STATUS_TONE[st]] : c.card,
                  borderColor: t.status === st ? c[STATUS_TONE[st]] : c.line }}>
                <Text style={{ color: t.status === st ? c.card : c.text, fontWeight: "700" }}>{STATUS_LABEL[st]}</Text>
              </Pressable>
            ))}
          </View>
          {t.status === "fixed" ? (
            <View style={{ marginBottom: 12 }}>
              <Button label={t.archived ? "Bring back to Fixed" : "Archive now"} icon="archive-outline" kind="secondary"
                busy={busy === "archive"} disabled={!!busy}
                onPress={() => run("archive", () => api(`/support/items/${id}/archive`, { method: "POST", body: { archived: !t.archived } }))} />
            </View>
          ) : null}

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
            <Label text="Assigned to" />
            <Pressable onPress={() => setPicking(!picking)} style={[s.row, { minHeight: 44 }]}>
              <View style={{ width: 32, height: 32, borderRadius: 16, backgroundColor: c.brandSoft, alignItems: "center", justifyContent: "center" }}>
                <Text style={{ color: c.brand, fontWeight: "700" }}>{(t.assigned_to || "?")[0].toUpperCase()}</Text>
              </View>
              <Text style={{ color: c.text, fontSize: T.title, flex: 1 }}>{t.assigned_to || "Nobody yet"}</Text>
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
                {t.assigned_to_id && !opts?.default_owner_id && (
                  <Chip label="Nobody" onPress={async () => {
                    const ok = await run("assign", () => api(`/support/items/${id}`, { method: "PATCH", body: { clear: ["assigned_to_id"] } }));
                    if (ok) setPicking(false);
                  }} />
                )}
              </View>
            )}
            {t.job ? (
              <Pressable onPress={() => router.push(`/job/${t.job!.id}`)} style={{ marginTop: 12 }}>
                <Label text="Job" />
                <View style={s.row}>
                  <Text style={{ color: c.brand, fontSize: T.title, fontWeight: "700" }}>{t.job.reference}</Text>
                  <Icon name="chevron-forward" size={16} color={c.brand} />
                </View>
                {t.job.erp_reason ? <Text style={{ color: c.sub, marginTop: 2 }}>{t.job.erp_reason}</Text> : null}
              </Pressable>
            ) : t.job_ref ? (
              <Text style={{ color: c.sub, marginTop: 12 }}>Job: {t.job_ref}</Text>
            ) : null}
          </Card>
          <ErrorLine text={actionError} />

          {t.details ? (
            <Card>
              <Label text="Details" />
              <Text style={{ color: c.text, fontSize: T.body }}>{t.details}</Text>
            </Card>
          ) : null}

          <Card>
            <Label text="Photos" />
            <View style={[s.row, { flexWrap: "wrap" }]}>
              {images.map((f) => (
                <Pressable key={f.id} onPress={() => setBig(f.id)}>
                  <Image source={authedSource(`/support/items/files/${f.id}`)} style={{ width: 150, height: 150, borderRadius: 10, backgroundColor: c.bg }} />
                </Pressable>
              ))}
            </View>
            {images.length === 0 && <Text style={{ color: c.sub, fontSize: T.body }}>No photos yet.</Text>}
            {others.map((f) => <Text key={f.id} style={{ color: c.sub, marginTop: 6 }}>📎 {f.file_name} (open on the website)</Text>)}
            <View style={[s.row, { marginTop: 10 }]}>
              <Button label="Camera" icon="camera" kind="secondary" busy={busy === "photo"} onPress={() => addPhoto(true)} />
              <Button label="Gallery" icon="images" kind="secondary" disabled={busy === "photo"} onPress={() => addPhoto(false)} />
            </View>
          </Card>

          <Card>
            <Label text={t.from_customer ? "Reply to customer or internal note" : "Add a comment"} />
            {t.from_customer ? (
              <Text style={{ color: c.sub, fontSize: T.caption, marginBottom: 8 }}>
                The customer sees only replies and the status, never internal notes.
              </Text>
            ) : null}
            <TextInput style={input} multiline value={comment} onChangeText={setComment}
              placeholder={t.from_customer ? "Write here" : "What did you find or do?"} placeholderTextColor={c.sub} />
            <View style={[s.row, { marginTop: 10, flexWrap: "wrap" }]}>
              {t.from_customer ? (
                <>
                  <Button label="Reply to customer" icon="send" busy={busy === "reply"} disabled={!comment.trim() || !!busy}
                    onPress={async () => {
                      const ok = await run("reply", () => api(`/support/items/${id}/comments`, { method: "POST", body: { text: comment.trim(), to_customer: true } }));
                      if (ok) setComment("");
                    }} />
                  <Button label="Internal note" icon="lock-closed" kind="secondary" busy={busy === "comment"} disabled={!comment.trim() || !!busy}
                    onPress={async () => {
                      const ok = await run("comment", () => api(`/support/items/${id}/comments`, { method: "POST", body: { text: comment.trim() } }));
                      if (ok) setComment("");
                    }} />
                </>
              ) : (
                <Button label="Save comment" icon="send" busy={busy === "comment"} disabled={!comment.trim()}
                  onPress={async () => {
                    const ok = await run("comment", () => api(`/support/items/${id}/comments`, { method: "POST", body: { text: comment.trim() } }));
                    if (ok) setComment("");
                  }} />
              )}
            </View>
          </Card>

          <Section title="History" />
          <Card>
            <Timeline items={[...t.notes].reverse().map((n) => ({
              key: n.id,
              tone: n.kind === "status" && n.to_status ? STATUS_TONE[n.to_status] : undefined,
              title: n.kind === "status" && n.from_status && n.to_status
                ? `${STATUS_LABEL[n.from_status]} → ${STATUS_LABEL[n.to_status]}`
                : n.kind === "comment"
                  ? n.by_customer ? `${n.user_name} (customer) wrote` : n.to_customer ? `${n.user_name} replied to the customer` : `${n.user_name} commented`
                  : n.text,
              body: n.kind === "status" || n.kind === "comment" ? n.text || undefined : undefined,
              sub: `${n.user_name} · ${when(n.created_at)} · ${agoIso(n.created_at)}`,
            }))} />
          </Card>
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
