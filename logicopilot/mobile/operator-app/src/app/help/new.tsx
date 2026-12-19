// New ticket in one tap (19 Dec 2026): say what is wrong (Tamil or English) and / or add photos, press
// Send - the ticket is made at once. The server's AI writes the title and details from the words
// (POST /customer/tickets/quick); there are no questions and no form. What was heard shows in the box
// and can be corrected or typed instead.
import {
  RecordingPresets, requestRecordingPermissionsAsync, setAudioModeAsync, useAudioRecorder,
} from "expo-audio";
import * as ImagePicker from "expo-image-picker";
import * as SecureStore from "expo-secure-store";
import { router } from "expo-router";
import { useEffect, useState } from "react";
import {
  ActivityIndicator, Alert, Image, KeyboardAvoidingView, Platform, Pressable, ScrollView, Text, TextInput, View,
} from "react-native";

import { api, upload } from "../../lib/api";
import type { HelpTicket } from "../../lib/types";
import { Button, Chip, ErrorLine, s, useColors } from "../../lib/ui";

type Photo = { uri: string; name: string; type: string };

const K_LANG = "cargora.voiceLang";

export default function NewHelpTicket() {
  const c = useColors();
  const [text, setText] = useState("");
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
        else setText((old) => (old.trim() ? `${old.trim()}\n${t}` : t));      // speaking again adds to it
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

  const ready = !!text.trim() || photos.length > 0;

  async function send() {
    if (!ready || saving) return;
    setSaving(true); setError(null);
    try {
      const item = await api<HelpTicket>("/customer/tickets/quick", {
        method: "POST", body: { text: text.trim(), photos: photos.length },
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

  const busy = recording || hearing || saving;

  return (
    <KeyboardAvoidingView style={{ flex: 1 }} behavior={Platform.OS === "ios" ? "padding" : undefined}>
      <ScrollView contentContainerStyle={{ padding: 16, paddingBottom: 120 }} keyboardShouldPersistTaps="handled">
        <Text style={{ color: c.text, fontSize: 15, textAlign: "center", marginBottom: 8 }}>
          Tap the mic and say what is wrong. If it is about a job, say its job no., BL / AWB or invoice no. Add a photo if it helps. Then press Send.
        </Text>

        <View style={[s.row, { justifyContent: "center", marginTop: 8 }]}>
          <Chip label="English" tone="brand" active={lang === "en"} onPress={busy ? undefined : () => chooseLang("en")} />
          <Chip label="தமிழ்" tone="brand" active={lang === "ta"} onPress={busy ? undefined : () => chooseLang("ta")} />
        </View>
        <View style={{ alignSelf: "center", width: 136, height: 136, borderRadius: 68, marginVertical: 16,
          alignItems: "center", justifyContent: "center", backgroundColor: recording ? c.redSoft : c.brandSoft }}>
          <Pressable onPress={toggleVoice} disabled={hearing || saving} accessibilityRole="button"
            accessibilityLabel={recording ? "Stop recording" : "Start recording"}
            style={({ pressed }) => ({ width: 104, height: 104, borderRadius: 52, alignItems: "center", justifyContent: "center",
              backgroundColor: recording ? c.red : c.brand, opacity: hearing || saving ? 0.5 : 1,
              transform: [{ scale: pressed ? 0.95 : 1 }], elevation: 6 })}>
            {hearing ? <ActivityIndicator color="#FFFFFF" />
              : <Text style={{ color: "#FFFFFF", fontSize: 40, fontWeight: "800" }}>{recording ? "■" : "🎤"}</Text>}
          </Pressable>
        </View>
        <Text style={{ color: recording ? c.red : c.sub, fontWeight: recording ? "700" : "400", textAlign: "center", marginBottom: 16 }}>
          {recording ? "Listening… tap to stop" : hearing ? "Turning your voice into text…" : "Tap to talk"}
        </Text>

        <TextInput multiline value={text} onChangeText={setText} editable={!busy}
          placeholder="What you say shows here - or type it" placeholderTextColor={c.sub}
          style={{ borderWidth: 1, borderColor: c.line, backgroundColor: c.card, color: c.text, borderRadius: 12,
            padding: 12, fontSize: 15, minHeight: 72, textAlignVertical: "top" }} />

        <View style={[s.row, { flexWrap: "wrap", marginTop: 16 }]}>
          {photos.map((p, i) => (
            <Pressable key={p.uri} onLongPress={() => setPhotos((all) => all.filter((_, j) => j !== i))}>
              <Image source={{ uri: p.uri }} style={{ width: 72, height: 72, borderRadius: 12 }} />
            </Pressable>
          ))}
        </View>
        {photos.length > 0 && <Text style={{ color: c.sub, fontSize: 12, marginTop: 4 }}>Press and hold a photo to remove it.</Text>}
        <View style={[s.row, { marginTop: 8 }]}>
          <Button label="📷  Camera" kind="secondary" onPress={() => addPhoto(true)} />
          <Button label="🖼  Gallery" kind="secondary" onPress={() => addPhoto(false)} />
        </View>
        <ErrorLine text={error} />
      </ScrollView>
      <View style={{ position: "absolute", left: 16, right: 16, bottom: 16, flexDirection: "row" }}>
        <Button label={saving ? "Sending…" : "Send"} onPress={send} busy={saving} disabled={!ready || recording || hearing} />
      </View>
    </KeyboardAvoidingView>
  );
}
