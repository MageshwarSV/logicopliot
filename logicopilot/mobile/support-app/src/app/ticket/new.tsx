// New ticket by chat: speak (Tamil or English) or type what is wrong or what is needed. The AI
// asks at most 3 questions and fills the card below. Nothing is saved until Save ticket.
// Opened from a job with ?job=JOB-xxxx&text=... to start with that job filled in.
import {
  RecordingPresets, requestRecordingPermissionsAsync, setAudioModeAsync, useAudioRecorder,
} from "expo-audio";
import * as ImagePicker from "expo-image-picker";
import * as SecureStore from "expo-secure-store";
import { router, useLocalSearchParams } from "expo-router";
import { useEffect, useRef, useState } from "react";
import {
  ActivityIndicator, Alert, Image, KeyboardAvoidingView, Platform, Pressable, ScrollView, Text, TextInput, View,
} from "react-native";

import { api, upload } from "../../lib/api";
import {
  PRIORITY_LABEL, type ChatDraft, type ChatTurn, type Ticket, type TicketOptions, type TicketPriority,
} from "../../lib/types";
import { Button, Card, Chip, ErrorLine, Icon, T, s, useColors } from "../../lib/ui";

type Msg = { role: "user" | "assistant"; content: string };
type Photo = { uri: string; name: string; type: string };

const EMPTY: ChatDraft = {
  kind: "defect", title: "", details: "", priority: "medium", module: "", product: "Cargora",
  tenant_id: null, customer: "", job_ref: "", job: null, assigned_to_id: null, assigned_to: "",
};
const K_LANG = "cargora.voiceLang";
const PRIORITIES: TicketPriority[] = ["blocker", "critical", "high", "medium", "low"];

export default function NewTicket() {
  const c = useColors();
  const params = useLocalSearchParams<{ job?: string; text?: string }>();
  const [opts, setOpts] = useState<TicketOptions | null>(null);
  const [msgs, setMsgs] = useState<Msg[]>([]);
  const [text, setText] = useState("");
  const [thinking, setThinking] = useState(false);
  const [draft, setDraft] = useState<ChatDraft>(EMPTY);
  const [turn, setTurn] = useState<ChatTurn | null>(null);
  const [photos, setPhotos] = useState<Photo[]>([]);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [recording, setRecording] = useState(false);
  const [hearing, setHearing] = useState(false);
  const recorder = useAudioRecorder(RecordingPresets.HIGH_QUALITY);
  // Which language you speak - told to the speech-to-text so it does not guess (it guessed
  // Hindi for English). Remembered on this phone.
  const [lang, setLang] = useState<"en" | "ta">("en");
  useEffect(() => {
    SecureStore.getItemAsync(K_LANG).then((v) => { if (v === "ta" || v === "en") setLang(v); }).catch(() => undefined);
  }, []);
  const chooseLang = (v: "en" | "ta") => { setLang(v); SecureStore.setItemAsync(K_LANG, v).catch(() => undefined); };
  const scroll = useRef<ScrollView>(null);
  // "Job JOB-xxxx:" when opened from a job - kept in front of a new recording until the first Send.
  const jobLead = useRef("");

  useEffect(() => { api<TicketOptions>("/support/items/options").then(setOpts).catch(() => undefined); }, []);
  useEffect(() => {
    const job = params.job || "";
    const said = params.text || "";
    if (job || said) {
      setDraft((d) => ({ ...d, job_ref: job }));
      jobLead.current = job ? `Job ${job}:` : "";
      setText([jobLead.current, said].filter(Boolean).join(" "));
    }
  }, [params.job, params.text]);

  const set = <K extends keyof ChatDraft>(k: K, v: ChatDraft[K]) => setDraft((d) => ({ ...d, [k]: v }));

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
        const out = await upload<{ text: string }>("/support/items/chat/voice",
          { uri, name: "voice.m4a", type: "audio/mp4" }, { language: lang });
        const t = (out.text || "").trim();
        if (!t) setError("Could not hear anything. Speak again, a little closer.");
        // A new recording replaces what is in the box (it used to be added on).
        else setText([jobLead.current, t].filter(Boolean).join(" "));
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
    jobLead.current = "";
    try {
      const out = await api<ChatTurn>("/support/items/chat", { method: "POST", body: { messages: next } });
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
    setPhotos((p) => [...p, {
      uri: a.uri, name: a.fileName || `photo-${Date.now()}.jpg`, type: a.mimeType || "image/jpeg",
    }]);
  }

  async function save() {
    if (draft.title.trim().length < 3) { setError("Give it a title (at least 3 letters)."); return; }
    setSaving(true); setError(null);
    try {
      const said = msgs.filter((m) => m.role === "user").map((m) => m.content).join("\n");
      const item = await api<Ticket>("/support/items", {
        method: "POST",
        body: {
          kind: draft.kind, title: draft.title.trim(), details: draft.details, priority: draft.priority,
          module: draft.module, product: draft.product || "Cargora", tenant_id: draft.tenant_id || null,
          job_ref: draft.job_ref, assigned_to_id: draft.assigned_to_id || null,
          source: said ? "chat" : "form", original_text: said,
        },
      });
      let failed = 0;
      for (const p of photos) {
        try { await upload(`/support/items/${item.id}/files`, p); } catch { failed += 1; }
      }
      if (failed) Alert.alert("Saved", `${item.key} is saved, but ${failed} photo(s) did not upload. Add them again on the ticket.`);
      router.replace(`/ticket/${item.id}`);
    } catch (e) {
      setError(`Could not save: ${(e as Error).message}`);
      setSaving(false);
    }
  }

  const input = { borderWidth: 1, borderColor: c.line, backgroundColor: c.card, color: c.text,
    borderRadius: 12, padding: 12, fontSize: T.body };
  const label = { color: c.sub, fontSize: T.caption, fontWeight: "700" as const, letterSpacing: 0.4, marginTop: 16, marginBottom: 8 };

  return (
    <KeyboardAvoidingView style={{ flex: 1 }} behavior={Platform.OS === "ios" ? "padding" : undefined}>
      <ScrollView ref={scroll} contentContainerStyle={{ padding: 16, paddingBottom: 60 }} keyboardShouldPersistTaps="handled">
        <View style={[s.row, { alignItems: "flex-start", backgroundColor: c.brandSoft, borderRadius: 16, padding: 16, marginBottom: 16 }]}>
          <Icon name="sparkles" size={20} color={c.brand} />
          <Text style={{ color: c.text, fontSize: T.body, flex: 1 }}>
            Tell me what is wrong or what you need - speak or type. I ask at most 3 questions and fill the
            ticket below. Nothing is saved until you press Save ticket.
          </Text>
        </View>

        {msgs.map((m, i) => (
          <View key={i} style={{ alignItems: m.role === "user" ? "flex-end" : "flex-start", marginBottom: 8 }}>
            <View style={{ maxWidth: "85%", borderRadius: 16, padding: 12,
              borderBottomRightRadius: m.role === "user" ? 4 : 16, borderBottomLeftRadius: m.role === "user" ? 16 : 4,
              backgroundColor: m.role === "user" ? c.brand : c.card, borderWidth: 1, borderColor: m.role === "user" ? c.brand : c.line }}>
              <Text style={{ color: m.role === "user" ? "#FFFFFF" : c.text, fontSize: T.body }}>{m.content}</Text>
            </View>
          </View>
        ))}
        {thinking && <View style={[s.row, { marginBottom: 8 }]}><ActivityIndicator color={c.brand} /><Text style={{ color: c.sub, fontSize: T.body }}>Thinking…</Text></View>}

        <View style={[s.row, { justifyContent: "center", marginTop: 8 }]}>
          <Text style={{ color: c.sub, fontSize: T.body }}>I speak:</Text>
          <Chip label="English" tone="brand" active={lang === "en"} onPress={recording || hearing ? undefined : () => chooseLang("en")} />
          <Chip label="தமிழ்" tone="brand" active={lang === "ta"} onPress={recording || hearing ? undefined : () => chooseLang("ta")} />
        </View>
        {/* Soft glow ring behind the mic; red while listening. */}
        <View style={{ alignSelf: "center", width: 120, height: 120, borderRadius: 60, marginVertical: 16,
          alignItems: "center", justifyContent: "center", backgroundColor: recording ? c.redSoft : c.brandSoft }}>
          <Pressable onPress={toggleVoice} disabled={hearing || thinking} accessibilityRole="button"
            accessibilityLabel={recording ? "Stop recording" : "Start recording"}
            style={({ pressed }) => ({ width: 88, height: 88, borderRadius: 44, alignItems: "center", justifyContent: "center",
              backgroundColor: recording ? c.red : c.brand, opacity: hearing || thinking ? 0.5 : 1,
              transform: [{ scale: pressed ? 0.95 : 1 }], shadowColor: recording ? c.red : c.brand,
              shadowOpacity: 0.4, shadowRadius: 16, shadowOffset: { width: 0, height: 6 }, elevation: 6 })}>
            {hearing ? <ActivityIndicator color="#FFFFFF" /> : <Icon name={recording ? "stop" : "mic"} size={40} color="#FFFFFF" />}
          </Pressable>
        </View>
        <Text style={{ color: recording ? c.red : c.sub, fontSize: T.body, fontWeight: recording ? "700" : "400", textAlign: "center", marginBottom: 16 }}>
          {recording ? "Listening… tap to stop" : hearing ? "Turning your voice into text…" : "Tap to talk"}
        </Text>

        <TextInput style={[input, { minHeight: 60, textAlignVertical: "top" }]} multiline value={text} onChangeText={setText}
          placeholder="Or type here…" placeholderTextColor={c.sub} />
        <View style={[s.row, { marginTop: 8 }]}>
          <Button label="Send" icon="send" onPress={send} busy={thinking} disabled={!text.trim() || recording || hearing} />
        </View>
        <ErrorLine text={error} />

        {turn?.similar?.length ? (
          <Card tone="amber">
            <Text style={{ color: c.amber, fontWeight: "700", marginBottom: 4 }}>Maybe already raised:</Text>
            {turn.similar.map((x) => (
              <Pressable key={x.id} onPress={() => router.push(`/ticket/${x.id}`)}>
                <Text style={{ color: c.text, marginTop: 4 }}>{x.key} · {x.title} →</Text>
              </Pressable>
            ))}
          </Card>
        ) : null}

        <Card>
          <Text style={[s.h2, { color: c.text }]}>Ticket {turn?.ready ? "✓ ready" : "draft"}</Text>
          <Text style={label}>TYPE</Text>
          <View style={[s.row, { flexWrap: "wrap" }]}>
            <Chip label="Defect" tone="red" active={draft.kind === "defect"} onPress={() => set("kind", "defect")} />
            <Chip label="Requirement" tone="blue" active={draft.kind === "requirement"} onPress={() => set("kind", "requirement")} />
          </View>
          <Text style={label}>TITLE</Text>
          <TextInput style={input} value={draft.title} onChangeText={(v) => set("title", v)}
            placeholder="Short title" placeholderTextColor={c.sub} />
          <Text style={label}>DETAILS</Text>
          <TextInput style={[input, { minHeight: 90, textAlignVertical: "top" }]} multiline value={draft.details}
            onChangeText={(v) => set("details", v)} placeholder="What happens, where, steps…" placeholderTextColor={c.sub} />
          <Text style={label}>PRIORITY</Text>
          <View style={[s.row, { flexWrap: "wrap" }]}>
            {PRIORITIES.map((p) => (
              <Chip key={p} label={PRIORITY_LABEL[p]} tone="brand" active={draft.priority === p} onPress={() => set("priority", p)} />
            ))}
          </View>
          <Text style={label}>MODULE</Text>
          <View style={[s.row, { flexWrap: "wrap" }]}>
            {(opts?.modules ?? []).map((m) => (
              <Chip key={m} label={m} tone="brand" active={draft.module === m} onPress={() => set("module", draft.module === m ? "" : m)} />
            ))}
          </View>
          <Text style={label}>JOB</Text>
          <TextInput style={input} value={draft.job_ref} onChangeText={(v) => set("job_ref", v)} autoCapitalize="characters"
            placeholder="JOB-… (optional)" placeholderTextColor={c.sub} />
          {draft.customer ? <Text style={{ color: c.sub, marginTop: 6 }}>Customer: {draft.customer}</Text> : null}
          <Text style={label}>ASSIGN TO</Text>
          <View style={[s.row, { flexWrap: "wrap" }]}>
            <Chip label={opts?.people.find((p) => p.id === opts.default_owner_id)?.name ?? "Nobody yet"} tone="brand" active={!draft.assigned_to_id || draft.assigned_to_id === opts?.default_owner_id} onPress={() => set("assigned_to_id", null)} />
            {(opts?.people ?? []).filter((p) => p.id !== opts?.default_owner_id).map((p) => (
              <Chip key={p.id} label={p.id === opts?.me ? `${p.name} (me)` : p.name} tone="brand"
                active={draft.assigned_to_id === p.id} onPress={() => set("assigned_to_id", p.id)} />
            ))}
          </View>

          <Text style={label}>PHOTOS</Text>
          <View style={[s.row, { flexWrap: "wrap" }]}>
            {photos.map((p, i) => (
              <Pressable key={p.uri} onLongPress={() => setPhotos((all) => all.filter((_, j) => j !== i))}>
                <Image source={{ uri: p.uri }} style={{ width: 72, height: 72, borderRadius: 10 }} />
              </Pressable>
            ))}
          </View>
          {photos.length > 0 && <Text style={{ color: c.sub, fontSize: T.caption, marginTop: 4 }}>Press and hold a photo to remove it.</Text>}
          <View style={[s.row, { marginTop: 8 }]}>
            <Button label="Camera" icon="camera" kind="secondary" onPress={() => addPhoto(true)} />
            <Button label="Gallery" icon="images" kind="secondary" onPress={() => addPhoto(false)} />
          </View>
        </Card>

        <View style={[s.row, { marginTop: 4 }]}>
          <Button label="Save ticket" icon="checkmark-circle" onPress={save} busy={saving} disabled={recording || hearing || thinking} />
        </View>
      </ScrollView>
    </KeyboardAvoidingView>
  );
}
