// New ticket to the Cargora support team by chat: speak (Tamil or English) or type. The AI asks at
// most 3 questions and fills the card below. Nothing is sent until Send to support.
import {
  RecordingPresets, requestRecordingPermissionsAsync, setAudioModeAsync, useAudioRecorder,
} from "expo-audio";
import * as ImagePicker from "expo-image-picker";
import * as SecureStore from "expo-secure-store";
import { router } from "expo-router";
import { useEffect, useRef, useState } from "react";
import {
  ActivityIndicator, Alert, Image, KeyboardAvoidingView, Platform, Pressable, ScrollView, Text, TextInput, View,
} from "react-native";

import { api, upload } from "../../lib/api";
import type { HelpDraft, HelpTicket, HelpTurn, TicketPriority } from "../../lib/types";
import { Button, Card, Chip, ErrorLine, s, useColors } from "../../lib/ui";

type Msg = { role: "user" | "assistant"; content: string };
type Photo = { uri: string; name: string; type: string };

const EMPTY: HelpDraft = { kind: "defect", title: "", details: "", priority: "medium", module: "", job_ref: "", job: null };
const K_LANG = "cargora.voiceLang";
// Customers choose how urgent, in their words; the team can change it.
const URGENCY: { key: TicketPriority; label: string }[] = [
  { key: "blocker", label: "Work stopped" }, { key: "high", label: "Urgent" },
  { key: "medium", label: "Normal" }, { key: "low", label: "Small" },
];

export default function NewHelpTicket() {
  const c = useColors();
  const [msgs, setMsgs] = useState<Msg[]>([]);
  const [text, setText] = useState("");
  const [thinking, setThinking] = useState(false);
  const [draft, setDraft] = useState<HelpDraft>(EMPTY);
  const [turn, setTurn] = useState<HelpTurn | null>(null);
  const [photos, setPhotos] = useState<Photo[]>([]);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [recording, setRecording] = useState(false);
  const [hearing, setHearing] = useState(false);
  const recorder = useAudioRecorder(RecordingPresets.HIGH_QUALITY);
  const [lang, setLang] = useState<"en" | "ta">("en");
  useEffect(() => {
    SecureStore.getItemAsync(K_LANG).then((v) => { if (v === "ta" || v === "en") setLang(v); }).catch(() => undefined);
  }, []);
  const chooseLang = (v: "en" | "ta") => { setLang(v); SecureStore.setItemAsync(K_LANG, v).catch(() => undefined); };
  const scroll = useRef<ScrollView>(null);

  const set = <K extends keyof HelpDraft>(k: K, v: HelpDraft[K]) => setDraft((d) => ({ ...d, [k]: v }));

  async function toggleVoice() {
    setError(null);
    if (recording) {
      setRecording(false);
      setHearing(true);
      try {
        await recorder.stop();
        await setAudioModeAsync({ allowsRecording: false });
        const uri = recorder.uri;
        if (!uri) throw new Error("Nothing was recorded. Try again.");
        const out = await upload<{ text: string }>("/customer/tickets/chat/voice",
          { uri, name: "voice.m4a", type: "audio/mp4" }, { language: lang });
        const t = (out.text || "").trim();
        if (!t) setError("Could not hear anything. Speak again, a little closer.");
        else setText(t);        // a new recording replaces what is in the box
      } catch (e) {
        setError((e as Error).message);
      } finally {
        setHearing(false);
      }
      return;
    }
    const perm = await requestRecordingPermissionsAsync();
    if (!perm.granted) {
      setError("Microphone is off for this app. Turn it on in phone settings, or type instead.");
      return;
    }
    try {
      await setAudioModeAsync({ allowsRecording: true, playsInSilentMode: true });
      await recorder.prepareToRecordAsync();
      recorder.record();
      setRecording(true);
    } catch (e) {
      setError(`Could not start the microphone: ${(e as Error).message}`);
    }
  }

  async function send() {
    const said = text.trim();
    if (!said || thinking) return;
    const next: Msg[] = [...msgs, { role: "user", content: said }];
    setMsgs(next); setText(""); setThinking(true); setError(null);
    try {
      const out = await api<HelpTurn>("/customer/tickets/chat", { method: "POST", body: { messages: next } });
      setTurn(out);
      setMsgs([...next, { role: "assistant", content: out.reply }]);
      setDraft(out.draft);
    } catch (e) {
      setError(`The AI could not answer: ${(e as Error).message}. Fill the card by hand, or try again.`);
    } finally {
      setThinking(false);
      setTimeout(() => scroll.current?.scrollToEnd({ animated: true }), 100);
    }
  }

  async function addPhoto(camera: boolean) {
    setError(null);
    const perm = camera ? await ImagePicker.requestCameraPermissionsAsync()
      : await ImagePicker.requestMediaLibraryPermissionsAsync();
    if (!perm.granted) {
      setError(camera ? "Camera is off for this app in phone settings." : "Photos are off for this app in phone settings.");
      return;
    }
    const pick = { mediaTypes: ["images"] as ImagePicker.MediaType[], quality: 0.7 };
    const res = camera ? await ImagePicker.launchCameraAsync(pick) : await ImagePicker.launchImageLibraryAsync(pick);
    if (res.canceled) return;
    const a = res.assets[0];
    setPhotos((p) => [...p, { uri: a.uri, name: a.fileName || `photo-${Date.now()}.jpg`, type: a.mimeType || "image/jpeg" }]);
  }

  async function save() {
    if (draft.title.trim().length < 3) { setError("Give it a title (at least 3 letters)."); return; }
    setSaving(true); setError(null);
    try {
      const said = msgs.filter((m) => m.role === "user").map((m) => m.content).join("\n");
      const item = await api<HelpTicket>("/customer/tickets", {
        method: "POST",
        body: {
          kind: draft.kind, title: draft.title.trim(), details: draft.details, priority: draft.priority,
          module: draft.module, job_ref: draft.job_ref, source: said ? "chat" : "form", original_text: said,
        },
      });
      let failed = 0;
      for (const p of photos) {
        try { await upload(`/customer/tickets/${item.id}/files`, p); } catch { failed += 1; }
      }
      if (failed) Alert.alert("Sent", `${item.key} is sent, but ${failed} photo(s) did not upload. Add them again on the ticket.`);
      router.replace(`/help/${item.id}`);
    } catch (e) {
      setError(`Could not send: ${(e as Error).message}`);
      setSaving(false);
    }
  }

  const input = { borderWidth: 1, borderColor: c.line, backgroundColor: c.card, color: c.text,
    borderRadius: 12, padding: 12, fontSize: 14 };
  const label = { color: c.sub, fontSize: 12, fontWeight: "700" as const, letterSpacing: 0.4, marginTop: 16, marginBottom: 8 };

  return (
    <KeyboardAvoidingView style={{ flex: 1 }} behavior={Platform.OS === "ios" ? "padding" : undefined}>
      <ScrollView ref={scroll} contentContainerStyle={{ padding: 16, paddingBottom: 60 }} keyboardShouldPersistTaps="handled">
        <View style={{ backgroundColor: c.brandSoft, borderRadius: 16, padding: 16, marginBottom: 16 }}>
          <Text style={{ color: c.text, fontSize: 14 }}>
            Tell us what is wrong or what you need - speak or type. Give the job no., BL / AWB or invoice no. if it is about a job.
            I ask at most 3 questions and fill the ticket below. Nothing is sent until you press Send to support.
          </Text>
        </View>

        {msgs.map((m, i) => (
          <View key={i} style={{ alignItems: m.role === "user" ? "flex-end" : "flex-start", marginBottom: 8 }}>
            <View style={{ maxWidth: "85%", borderRadius: 16, padding: 12,
              borderBottomRightRadius: m.role === "user" ? 4 : 16, borderBottomLeftRadius: m.role === "user" ? 16 : 4,
              backgroundColor: m.role === "user" ? c.brand : c.card, borderWidth: 1, borderColor: m.role === "user" ? c.brand : c.line }}>
              <Text style={{ color: m.role === "user" ? "#FFFFFF" : c.text, fontSize: 14 }}>{m.content}</Text>
            </View>
          </View>
        ))}
        {thinking && <View style={[s.row, { marginBottom: 8 }]}><ActivityIndicator color={c.brand} /><Text style={{ color: c.sub }}>Thinking…</Text></View>}

        <View style={[s.row, { justifyContent: "center", marginTop: 8 }]}>
          <Text style={{ color: c.sub }}>I speak:</Text>
          <Chip label="English" tone="brand" active={lang === "en"} onPress={recording || hearing ? undefined : () => chooseLang("en")} />
          <Chip label="தமிழ்" tone="brand" active={lang === "ta"} onPress={recording || hearing ? undefined : () => chooseLang("ta")} />
        </View>
        <View style={{ alignSelf: "center", width: 120, height: 120, borderRadius: 60, marginVertical: 16,
          alignItems: "center", justifyContent: "center", backgroundColor: recording ? c.redSoft : c.brandSoft }}>
          <Pressable onPress={toggleVoice} disabled={hearing || thinking} accessibilityRole="button"
            accessibilityLabel={recording ? "Stop recording" : "Start recording"}
            style={({ pressed }) => ({ width: 88, height: 88, borderRadius: 44, alignItems: "center", justifyContent: "center",
              backgroundColor: recording ? c.red : c.brand, opacity: hearing || thinking ? 0.5 : 1,
              transform: [{ scale: pressed ? 0.95 : 1 }], elevation: 6 })}>
            {hearing ? <ActivityIndicator color="#FFFFFF" />
              : <Text style={{ color: "#FFFFFF", fontSize: 34, fontWeight: "800" }}>{recording ? "■" : "🎤"}</Text>}
          </Pressable>
        </View>
        <Text style={{ color: recording ? c.red : c.sub, fontWeight: recording ? "700" : "400", textAlign: "center", marginBottom: 16 }}>
          {recording ? "Listening… tap to stop" : hearing ? "Turning your voice into text…" : "Tap to talk"}
        </Text>

        <TextInput style={[input, { minHeight: 60, textAlignVertical: "top" }]} multiline value={text} onChangeText={setText}
          placeholder="Or type here…" placeholderTextColor={c.sub} />
        <View style={[s.row, { marginTop: 8 }]}>
          <Button label="Send" onPress={send} busy={thinking} disabled={!text.trim() || recording || hearing} />
        </View>
        <ErrorLine text={error} />

        {turn?.similar?.length ? (
          <Card tone="amber">
            <Text style={{ color: c.amber, fontWeight: "700", marginBottom: 4 }}>Your company may have raised this already:</Text>
            {turn.similar.map((x) => (
              <Pressable key={x.id} onPress={() => router.push(`/help/${x.id}`)}>
                <Text style={{ color: c.text, marginTop: 4 }}>{x.key} · {x.title} →</Text>
              </Pressable>
            ))}
          </Card>
        ) : null}

        <Card>
          <Text style={[s.h2, { color: c.text }]}>Ticket {turn?.ready ? "✓ ready" : "draft"}</Text>
          <Text style={label}>TYPE</Text>
          <View style={[s.row, { flexWrap: "wrap" }]}>
            <Chip label="Problem" tone="red" active={draft.kind === "defect"} onPress={() => set("kind", "defect")} />
            <Chip label="New need / change" tone="blue" active={draft.kind === "requirement"} onPress={() => set("kind", "requirement")} />
          </View>
          <Text style={label}>TITLE</Text>
          <TextInput style={input} value={draft.title} onChangeText={(v) => set("title", v)}
            placeholder="Short title" placeholderTextColor={c.sub} />
          <Text style={label}>DETAILS</Text>
          <TextInput style={[input, { minHeight: 90, textAlignVertical: "top" }]} multiline value={draft.details}
            onChangeText={(v) => set("details", v)} placeholder="What happens, where…" placeholderTextColor={c.sub} />
          <Text style={label}>HOW URGENT</Text>
          <View style={[s.row, { flexWrap: "wrap" }]}>
            {URGENCY.map((u) => (
              <Chip key={u.key} label={u.label} tone="brand" active={draft.priority === u.key ||
                (u.key === "blocker" && draft.priority === "critical")} onPress={() => set("priority", u.key)} />
            ))}
          </View>
          <Text style={label}>JOB</Text>
          <TextInput style={input} value={draft.job_ref} onChangeText={(v) => set("job_ref", v)} autoCapitalize="characters"
            placeholder="Job no., BL / AWB or invoice no. (optional)" placeholderTextColor={c.sub} />
          {draft.job && !draft.job.found ? (
            <Text style={{ color: c.amber, marginTop: 6 }}>{draft.job.reference} was not found in your company's jobs.</Text>
          ) : null}

          <Text style={label}>PHOTOS</Text>
          <View style={[s.row, { flexWrap: "wrap" }]}>
            {photos.map((p, i) => (
              <Pressable key={p.uri} onLongPress={() => setPhotos((all) => all.filter((_, j) => j !== i))}>
                <Image source={{ uri: p.uri }} style={{ width: 72, height: 72, borderRadius: 10 }} />
              </Pressable>
            ))}
          </View>
          {photos.length > 0 && <Text style={{ color: c.sub, fontSize: 12, marginTop: 4 }}>Press and hold a photo to remove it.</Text>}
          <View style={[s.row, { marginTop: 8 }]}>
            <Button label="Camera" kind="secondary" onPress={() => addPhoto(true)} />
            <Button label="Gallery" kind="secondary" onPress={() => addPhoto(false)} />
          </View>
        </Card>

        <View style={[s.row, { marginTop: 4 }]}>
          <Button label="Send to support" onPress={save} busy={saving} disabled={recording || hearing || thinking} />
        </View>
      </ScrollView>
    </KeyboardAvoidingView>
  );
}
