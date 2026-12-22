import * as Notifications from "expo-notifications";
import { Stack, router, useSegments } from "expo-router";
import { StatusBar } from "expo-status-bar";
import { useEffect } from "react";
import { ActivityIndicator, View } from "react-native";

import { AuthProvider, useAuth } from "../lib/auth";
import { usePortalColour } from "../lib/portalColour";
import { useColors } from "../lib/ui";
import { useOtaUpdates } from "../lib/useOtaUpdates";

function openFromNotification(data: unknown, toSales: () => void) {
  const d = (data ?? {}) as { job_id?: string; ticket_id?: string; sales_url?: string };
  if (d.sales_url != null) {                     // a sales reminder: that lead, or Today
    toSales();
    const lead = /\/sales\/lead\/([\w-]+)/.exec(d.sales_url)?.[1];
    router.push(lead ? `/sales/lead/${lead}` : "/today");
  } else if (d.ticket_id) router.push(`/ticket/${d.ticket_id}`);
  else router.push(d.job_id ? `/job/${d.job_id}` : "/issues");
}

function Gate() {
  useOtaUpdates();
  const { ready, signedIn, mode, role, switchMode } = useAuth();
  const segments = useSegments();
  const c = useColors();
  const last = Notifications.useLastNotificationResponse();
  const portal = usePortalColour(ready && signedIn);

  // A sales login sees only Sales, a support login only Support; the Super Admin the side they picked.
  useEffect(() => {
    if (!ready) return;
    const first = segments[0] as string | undefined;
    const home = mode === "sales" ? "/today" : "/";
    const onSales = first === "(sales)" || first === "sales";
    if (!signedIn) { if (first !== "login") router.replace("/login"); return; }
    if (first === "login") router.replace(home);
    else if (mode === "sales" && !onSales) router.replace(home);
    else if (mode === "support" && onSales) router.replace(home);
  }, [ready, signedIn, segments, mode]);

  // Tapping an alert opens that ticket or job (or the Needs action list when it is about several).
  useEffect(() => {
    if (signedIn && last?.notification) {
      openFromNotification(last.notification.request.content.data, () => { if (role === "super_admin") switchMode("sales"); });
    }
  }, [signedIn, last]);

  if (!ready) {
    return (
      <View style={{ flex: 1, alignItems: "center", justifyContent: "center", backgroundColor: c.bg }}>
        <ActivityIndicator color={c.brand} />
      </View>
    );
  }
  return (
    <>
    {/* White clock / battery over the coloured headings; dark on the light login screen. */}
    <StatusBar style={signedIn ? "light" : "dark"} />
    <Stack
      screenOptions={{
        // Inner screens (job, ticket ...) get the same coloured heading as the tabs.
        headerStyle: { backgroundColor: portal },
        headerShadowVisible: false,
        headerTitleStyle: { fontSize: 16, fontWeight: "700", color: "#FFFFFF" },
        headerTintColor: "#FFFFFF",
        contentStyle: { backgroundColor: c.bg },
      }}
    >
      <Stack.Screen name="(tabs)" options={{ headerShown: false }} />
      <Stack.Screen name="(sales)" options={{ headerShown: false }} />
      <Stack.Screen name="sales/lead/[id]" options={{ title: "Lead" }} />
      <Stack.Screen name="sales/log/[id]" options={{ title: "Log" }} />
      <Stack.Screen name="sales/me" options={{ title: "Me" }} />
      <Stack.Screen name="sales/add" options={{ title: "Add New Lead" }} />
      <Stack.Screen name="sales/search" options={{ title: "Find a lead" }} />
      <Stack.Screen name="sales/board" options={{ title: "Pipeline board" }} />
      <Stack.Screen name="login" options={{ headerShown: false }} />
      <Stack.Screen name="job/[id]" options={{ title: "Job" }} />
      <Stack.Screen name="known/[key]" options={{ title: "Known issue" }} />
      <Stack.Screen name="ticket/new" options={{ title: "New ticket" }} />
      <Stack.Screen name="ticket/[id]" options={{ title: "Ticket" }} />
    </Stack>
    </>
  );
}

export default function RootLayout() {
  return (
    <AuthProvider>
      <Gate />
    </AuthProvider>
  );
}
