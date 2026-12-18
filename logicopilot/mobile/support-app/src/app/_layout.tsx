import * as Notifications from "expo-notifications";
import { Stack, router, useSegments } from "expo-router";
import { StatusBar } from "expo-status-bar";
import { useEffect } from "react";
import { ActivityIndicator, View } from "react-native";

import { AuthProvider, useAuth } from "../lib/auth";
import { useColors } from "../lib/ui";
import { useOtaUpdates } from "../lib/useOtaUpdates";

function openFromNotification(data: unknown) {
  const d = (data ?? {}) as { job_id?: string; ticket_id?: string };
  if (d.ticket_id) router.push(`/ticket/${d.ticket_id}`);
  else router.push(d.job_id ? `/job/${d.job_id}` : "/issues");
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

  // Tapping an alert opens that ticket or job (or the Needs action list when it is about several).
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
        headerStyle: { backgroundColor: c.bg },
        headerShadowVisible: false,
        headerTitleStyle: { fontSize: 16, fontWeight: "700" },
        headerTintColor: c.text,
        contentStyle: { backgroundColor: c.bg },
      }}
    >
      <Stack.Screen name="(tabs)" options={{ headerShown: false }} />
      <Stack.Screen name="login" options={{ headerShown: false }} />
      <Stack.Screen name="job/[id]" options={{ title: "Job" }} />
      <Stack.Screen name="known/[key]" options={{ title: "Known issue" }} />
      <Stack.Screen name="ticket/new" options={{ title: "New ticket" }} />
      <Stack.Screen name="ticket/[id]" options={{ title: "Ticket" }} />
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
