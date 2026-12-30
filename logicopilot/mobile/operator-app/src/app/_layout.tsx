import * as Notifications from "expo-notifications";
import { Stack, router, useSegments } from "expo-router";
import { StatusBar } from "expo-status-bar";
import { useEffect } from "react";
import { ActivityIndicator, View } from "react-native";

import { AuthProvider, useAuth } from "../lib/auth";
import { usePortalColour } from "../lib/portalColour";
import { useColors } from "../lib/ui";
import { useOtaUpdates } from "../lib/useOtaUpdates";

// Tapping a push: a ticket reply opens the ticket; a To do / Needs you push opens Jobs; anything else
// (old container-tracking alerts - tracking is stopped) opens Home.
function openFromNotification(data: unknown) {
  const d = data as { url?: string; screen?: string; ticket_id?: string } | undefined;
  if (d?.ticket_id) router.push(`/help/${d.ticket_id}`);
  else if (d?.screen === "todo") router.push("/jobs");
  else router.push("/");
}

function Gate() {
  useOtaUpdates();
  const { ready, signedIn } = useAuth();
  const segments = useSegments();
  const c = useColors();
  const portal = usePortalColour(signedIn);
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
        headerStyle: { backgroundColor: portal },
        headerTintColor: "#FFFFFF",
        contentStyle: { backgroundColor: c.bg },
      }}
    >
      <Stack.Screen name="(tabs)" options={{ headerShown: false }} />
      <Stack.Screen name="login" options={{ headerShown: false }} />
      <Stack.Screen name="stage" options={{ title: "Pending" }} />
      <Stack.Screen name="help/new" options={{ title: "New ticket" }} />
      <Stack.Screen name="help/[id]" options={{ title: "Ticket" }} />
    </Stack>
  );
}

function Bar() {
  // White status bar text on the navy header once signed in; the login page is light.
  const { signedIn } = useAuth();
  return <StatusBar style={signedIn ? "light" : "dark"} />;
}

export default function RootLayout() {
  return (
    <AuthProvider>
      <Bar />
      <Gate />
    </AuthProvider>
  );
}
