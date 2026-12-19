// One ticket to the Cargora support team: its status, the conversation (our replies and your
// company's messages), photos, and a box to write back.
import * as ImagePicker from "expo-image-picker";
import { Stack, useLocalSearchParams } from "expo-router";
import { useState } from "react";
import { Image, Modal, Pressable, RefreshControl, ScrollView, Text, TextInput, View } from "react-native";

import { api, authedSource, upload } from "../../lib/api";
import { TICKET_STATUS_LABEL, TICKET_STATUS_TONE, type HelpDetail } from "../../lib/types";
import { Button, Card, Chip, ErrorLine, TicketJob, agoIso, s, useColors, when } from "../../lib/ui";
import { useLoad } from "../../lib/useLoad";

export default function HelpTicketScreen() {
  const c = useColors();
  const { id } = useLocalSearchParams<{ id: string }>();
  const { data: t, error, refreshing, reload } = useLoad<HelpDetail>(`/customer/tickets/${id}`);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [big, setBig] = useState<string | null>(null);

  async function run(what: string, fn: () => Promise<unknown>) {
    setBusy(what); setActionError(null);
    try { await fn(); reload(); return true; } catch (e) { setActionError((e as Error).message); return false; } finally { setBusy(null); }
  }

  async function addPhoto(camera: boolean) {
    const perm = camera ? await ImagePicker.requestCameraPermissionsAsync() : await ImagePicker.requestMediaLibraryPermissionsAsync();
    if (!perm.granted) { setActionError(camera ? "Camera is off for this app in phone settings." : "Photos are off for this app in phone settings."); return; }
    const pick = { mediaTypes: ["images"] as ImagePicker.MediaType[], quality: 0.7 };
    const res = camera ? await ImagePicker.launchCameraAsync(pick) : await ImagePicker.launchImageLibraryAsync(pick);
    if (res.canceled) return;
    const a = res.assets[0];
    await run("photo", () => upload(`/customer/tickets/${id}/files`,
      { uri: a.uri, name: a.fileName || `photo-${Date.now()}.jpg`, type: a.mimeType || "image/jpeg" }));
  }

  const images = (t?.files ?? []).filter((f) => f.content_type.startsWith("image/"));
  const input = { borderWidth: 1, borderColor: c.line, backgroundColor: c.card, color: c.text, borderRadius: 12,
    padding: 12, fontSize: 14, minHeight: 70, textAlignVertical: "top" as const };

  return (
    <>
      <Stack.Screen options={{ title: t?.key ?? "Ticket" }} />
      <ScrollView contentContainerStyle={{ padding: 16, paddingBottom: 60 }} keyboardShouldPersistTaps="handled"
        refreshControl={<RefreshControl refreshing={refreshing} onRefresh={reload} tintColor={c.brand} />}>
        <ErrorLine text={error} />
        {t && (
          <>
            <Card>
              <View style={[s.row, { marginBottom: 8 }]}>
                <Chip label={t.archived ? "Archived" : TICKET_STATUS_LABEL[t.status]} tone={TICKET_STATUS_TONE[t.status]} />
                <Chip label={t.kind === "defect" ? "Problem" : "New need"} tone={t.kind === "defect" ? "red" : "blue"} />
              </View>
              <Text style={[s.h2, { color: c.text }]}>{t.title}</Text>
              <TicketJob job={t.job} />
              <Text style={{ color: c.sub, fontSize: 12, marginTop: 4 }}>
                {[t.key, !t.job && t.job_ref, `raised by ${t.mine ? "you" : t.raised_by}`, when(t.created_at)].filter(Boolean).join(" · ")}
              </Text>
              {t.details ? <Text style={{ color: c.text, marginTop: 10 }}>{t.details}</Text> : null}
            </Card>

            <Text style={[s.h2, { color: c.text, marginVertical: 8 }]}>Conversation</Text>
            {t.thread.map((e) => {
              if (e.kind === "created" || e.kind === "status") {
                const line = e.kind === "created" ? "Ticket sent to Cargora Support"
                  : `Status: ${TICKET_STATUS_LABEL[e.to_status!]}${e.to_status === "fixed" ? " - tell us if it is still wrong" : ""}`;
                return (
                  <Text key={e.id} style={{ color: c.sub, fontSize: 12, textAlign: "center", marginVertical: 6 }}>
                    {line} · {agoIso(e.at)}
                  </Text>
                );
              }
              const ours = e.kind === "reply";
              return (
                <View key={e.id} style={{ alignItems: ours ? "flex-start" : "flex-end", marginBottom: 8 }}>
                  <View style={{ maxWidth: "85%", borderRadius: 16, padding: 12, borderWidth: 1,
                    borderBottomLeftRadius: ours ? 4 : 16, borderBottomRightRadius: ours ? 16 : 4,
                    backgroundColor: ours ? c.card : c.brandSoft, borderColor: ours ? c.line : c.brandSoft }}>
                    <Text style={{ color: ours ? c.brand : c.sub, fontSize: 12, fontWeight: "700", marginBottom: 4 }}>{e.by}</Text>
                    <Text style={{ color: c.text, fontSize: 14 }}>{e.text}</Text>
                    <Text style={{ color: c.sub, fontSize: 11, marginTop: 4 }}>{when(e.at)}</Text>
                  </View>
                </View>
              );
            })}
            {!t.thread.some((e) => e.kind === "reply") && (
              <Text style={{ color: c.sub, textAlign: "center", marginVertical: 8 }}>The support team will reply here.</Text>
            )}

            <Card>
              <TextInput style={input} multiline value={text} onChangeText={setText}
                placeholder={t.status === "fixed" ? "Still wrong? Tell us here - the team will see it." : "Write to the support team"}
                placeholderTextColor={c.sub} />
              <View style={[s.row, { marginTop: 10 }]}>
                <Button label="Send" busy={busy === "send"} disabled={!text.trim() || !!busy} onPress={async () => {
                  const said = text.trim();
                  if (await run("send", () => api(`/customer/tickets/${id}/comments`, { method: "POST", body: { text: said } }))) setText("");
                }} />
              </View>
            </Card>
            <ErrorLine text={actionError} />

            <Card>
              <Text style={{ color: c.sub, fontSize: 12, fontWeight: "700", marginBottom: 8 }}>PHOTOS</Text>
              <View style={[s.row, { flexWrap: "wrap" }]}>
                {images.map((f) => (
                  <Pressable key={f.id} onPress={() => setBig(f.id)}>
                    <Image source={authedSource(`/customer/tickets/files/${f.id}`)}
                      style={{ width: 84, height: 84, borderRadius: 10, backgroundColor: c.bg }} />
                  </Pressable>
                ))}
              </View>
              {images.length === 0 && <Text style={{ color: c.sub }}>No photos yet.</Text>}
              <View style={[s.row, { marginTop: 10 }]}>
                <Button label="Camera" kind="secondary" busy={busy === "photo"} onPress={() => addPhoto(true)} />
                <Button label="Gallery" kind="secondary" disabled={busy === "photo"} onPress={() => addPhoto(false)} />
              </View>
            </Card>
          </>
        )}
      </ScrollView>

      <Modal visible={!!big} transparent animationType="fade" onRequestClose={() => setBig(null)}>
        <Pressable onPress={() => setBig(null)} style={{ flex: 1, backgroundColor: "#000000E6", justifyContent: "center" }}>
          {big && <Image source={authedSource(`/customer/tickets/files/${big}`)} style={{ width: "100%", height: "80%" }} resizeMode="contain" />}
        </Pressable>
      </Modal>
    </>
  );
}
