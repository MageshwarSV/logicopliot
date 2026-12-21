import { useEffect, useState } from "react";
import { Image, KeyboardAvoidingView, Platform, Pressable, ScrollView, Text, TextInput, View } from "react-native";

import { BUILD_LABEL, DEFAULT_SERVER, loadSession } from "../lib/api";
import { useAuth } from "../lib/auth";
import { Button, ErrorLine, Icon, T, s, useColors } from "../lib/ui";

export default function Login() {
  const c = useColors();
  const { signIn } = useAuth();
  const [server, setServer] = useState(DEFAULT_SERVER);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [showPass, setShowPass] = useState(false);
  const [remember, setRemember] = useState(true);
  const [showServer, setShowServer] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    loadSession().then((x) => {
      setServer(x.server);
      setEmail(x.email);
      setRemember(x.remember);
    });
  }, []);

  const go = async () => {
    setBusy(true);
    setError(null);
    try {
      await signIn(server, email, password, remember);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const input = { borderWidth: 1, borderColor: c.line, backgroundColor: c.card, color: c.text,
    borderRadius: 12, padding: 14, fontSize: T.title, marginBottom: 12 } as const;

  return (
    <KeyboardAvoidingView style={{ flex: 1, backgroundColor: c.bg }} behavior={Platform.OS === "ios" ? "padding" : undefined}>
      <ScrollView contentContainerStyle={{ padding: 24, paddingTop: 96 }} keyboardShouldPersistTaps="handled">
        <View style={[s.row, { marginBottom: 6 }]}>
          <Image source={require("../../assets/icon.png")} style={{ width: 48, height: 48, borderRadius: 12 }} />
          <Text style={[s.h1, { color: c.text }]}>Cargora Support</Text>
        </View>
        <Text style={{ color: c.sub, marginBottom: 32, fontSize: T.body }}>
          Production Support and Sales logins - jobs and alerts for Support; leads and follow-ups for Sales.
        </Text>

        <TextInput style={input} placeholder="Email" placeholderTextColor={c.sub} autoCapitalize="none"
          keyboardType="email-address" autoComplete="username" textContentType="username" importantForAutofill="yes" value={email} onChangeText={setEmail} />
        <View style={{ justifyContent: "center" }}>
          <TextInput style={[input, { paddingRight: 52 }]} placeholder="Password" placeholderTextColor={c.sub}
            secureTextEntry={!showPass} autoCapitalize="none" autoCorrect={false}
            autoComplete="password" textContentType="password" importantForAutofill="yes" value={password} onChangeText={setPassword} onSubmitEditing={go} />
          <Pressable onPress={() => setShowPass((v) => !v)} hitSlop={12} accessibilityRole="button"
            accessibilityLabel={showPass ? "Hide password" : "Show password"}
            style={{ position: "absolute", right: 14, top: 0, bottom: 12, justifyContent: "center" }}>
            <Icon name={showPass ? "eye-off" : "eye"} size={20} />
          </Pressable>
        </View>

        <Pressable onPress={() => setRemember((v) => !v)} hitSlop={8} accessibilityRole="checkbox"
          accessibilityState={{ checked: remember }}
          style={[s.row, { marginBottom: 16 }]}>
          <View style={{ width: 22, height: 22, borderRadius: 6, borderWidth: 2, alignItems: "center", justifyContent: "center",
            borderColor: remember ? c.brand : c.line, backgroundColor: remember ? c.brand : "transparent" }}>
            {remember && <Icon name="checkmark" size={16} color="#FFFFFF" />}
          </View>
          <View style={{ flex: 1 }}>
            <Text style={{ color: c.text, fontWeight: "700" }}>Remember me</Text>
            <Text style={{ color: c.sub, fontSize: T.caption }}>Stay logged in on this phone until you tap Log out</Text>
          </View>
        </Pressable>

        {showServer ? (
          <>
            <Text style={{ color: c.sub, marginBottom: 6 }}>Server (production, or SIT for testing)</Text>
            <TextInput style={input} autoCapitalize="none" autoCorrect={false} keyboardType="url"
              value={server} onChangeText={setServer} />
          </>
        ) : (
          <Pressable onPress={() => setShowServer(true)} hitSlop={8}>
            <Text style={{ color: c.sub, marginBottom: 16 }}>Server: {server.replace(/^https?:\/\//, "")} · change</Text>
          </Pressable>
        )}

        <ErrorLine text={error} />
        <View style={s.row}>
          <Button label="Log in" onPress={go} busy={busy} disabled={!email || !password} />
        </View>
        <Text style={{ color: c.sub, fontSize: T.caption, textAlign: "center", marginTop: 24 }}>Build {BUILD_LABEL}</Text>
      </ScrollView>
    </KeyboardAvoidingView>
  );
}
