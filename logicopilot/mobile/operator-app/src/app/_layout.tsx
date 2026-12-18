import * as Notifications from "expo-notifications";
import { Stack, router, useSegments } from "expo-router";
import { StatusBar } from "expo-status-bar";
import { useEffect } from "react";
import { ActivityIndicator, Linking, View } from "react-native";

import { webUrl } from "../lib/api";
import { AuthProvider, useAuth } from "../lib/auth";
import { useColors } from "../lib/ui";
import { useOtaUpdates } from "../lib/useOtaUpdates";

// Tapping an alert opens that shipment's tracking page on the website (the same screen as on the
// computer); the daily summary opens the tracking list; a To do push opens the To do list.
function openFromNotification(data: unknown) {
  const d = data as { url?: string; screen?: string; ticket_id?: string } | undefined;
  if (d?.ticket_id) router.push(`/help/${d.ticket_id}`);
  else if (d?.screen === "todo") router.push("/todo");
  else if (d?.url) void Linking.openURL(webUrl(d.url));
  else router.push("/");
}

function Gate() {
  useOtaUpdates();
  const { ready, signedIn } = useAuth();
  const segments = useSegments();
  const c = useColors();
  const last = Notifications.useLastNotificationResponse();

  useEffect(() => {
    if (!ready) return;
    const onLogin = segments[0] === "login";
    if (!signedIn && !onLogin) router.replace("/login");
    else if (signedIn && onLogin) router.replace("/");
  }, [ready, signedIn, segments]);

  useEffect(() => {
    if (signedIn && last?.notification) openFromNotification(last.notification.request.content.data);
  }, [signedIn, last]);

  if (!ready) {
    return (
      <View style={{ flex: 1, alignItems: "center", justifyContent: "center", backgroundColor: c.bg }}>
        <ActivityIndicator color={c.brand} />
      </View>
    );
  }
  return (
    <Stack
      screenOptions={{
        headerStyle: { backgroundColor: c.card },
        headerTintColor: c.text,
        contentStyle: { backgroundColor: c.bg },
      }}
    >
      <Stack.Screen name="(tabs)" options={{ headerShown: false }} />
      <Stack.Screen name="login" options={{ headerShown: false }} />
      <Stack.Screen name="help/new" options={{ title: "New ticket" }} />
      <Stack.Screen name="help/[id]" options={{ title: "Ticket" }} />
    </Stack>
  );
}

export default function RootLayout() {
  return (
    <AuthProvider>
      <StatusBar style="auto" />
      <Gate />
    </AuthProvider>
  );
}
