// Bottom menu in the Operations portal's colour (Cargora Navy, set by the SaaS Admin - the website's
// operations sidebar): Home · Jobs · My work · Help. White symbols, the current tab in a soft white
// pill. Text symbols, not an icon font: the 1.1.0 APK has no font module, and this must work as an
// over-the-air update. A manager whose company has the managers' screens on (lib/manager.tsx) gets
// Clearance · Pending · Track instead, with Help as an icon on top.
import { router } from "expo-router";
import { Tabs } from "expo-router/js-tabs";
import { ActivityIndicator, type ColorValue, Pressable, Text, View } from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";

import { ManagerProvider, useManager } from "../../lib/manager";
import { Icon } from "../../lib/managerUi";
import { shade, usePortalColour } from "../../lib/portalColour";
import { BrandTitle, useColors } from "../../lib/ui";

const icon = (ch: string) =>
  ({ color, focused }: { color: ColorValue; focused: boolean }) => (
    <View style={{ width: 56, height: 32, borderRadius: 16, alignItems: "center", justifyContent: "center",
      backgroundColor: focused ? "rgba(255,255,255,0.22)" : "transparent" }}>
      <Text style={{ color, fontSize: 20, fontWeight: "800" }}>{ch}</Text>
    </View>
  );

const picture = (name: string) =>
  ({ color, focused }: { color: ColorValue; focused: boolean }) => (
    <View style={{ width: 56, height: 32, borderRadius: 16, alignItems: "center", justifyContent: "center",
      backgroundColor: focused ? "rgba(255,255,255,0.22)" : "transparent" }}>
      <Icon name={name} size={22} color={color} />
    </View>
  );

export default function TabsLayout() {
  return <ManagerProvider><Menu /></ManagerProvider>;
}

function Menu() {
  const c = useColors();
  const portal = usePortalColour();
  // Android's own buttons / gesture bar sit over the bottom of the screen: the tab bar is made
  // taller by that much, or its labels hide behind them.
  const insets = useSafeAreaInsets();
  const { on } = useManager();
  if (on === null) {                     // first time on this phone: ask the server before drawing a menu
    return (
      <View style={{ flex: 1, alignItems: "center", justifyContent: "center", backgroundColor: c.bg }}>
        <ActivityIndicator color={c.brand} />
      </View>
    );
  }
  const only = (show: boolean) => (show ? {} : { href: null });
  return (
    <Tabs
      screenOptions={{
        headerStyle: { backgroundColor: portal },
        headerShadowVisible: false,
        headerTitleAlign: "left",
        headerTitle: () => <BrandTitle onDark />,
        headerRight: on ? () => (
          <Pressable onPress={() => router.navigate("/help")} hitSlop={8} accessibilityRole="button" accessibilityLabel="Help"
            style={{ width: 48, height: 48, alignItems: "center", justifyContent: "center", marginRight: 6 }}>
            <Icon name="help" size={24} color="#FFFFFF" />
          </Pressable>
        ) : undefined,
        tabBarStyle: { backgroundColor: shade(portal, 0.06), borderTopWidth: 0, height: 68 + insets.bottom,
          paddingTop: 8, paddingBottom: 8 + insets.bottom, elevation: 12 },
        tabBarLabelStyle: { fontSize: 12, fontWeight: "700", marginTop: 4 },
        tabBarActiveTintColor: "#FFFFFF",
        tabBarInactiveTintColor: "rgba(255,255,255,0.7)",
        sceneStyle: { backgroundColor: c.bg },
      }}
    >
      <Tabs.Screen name="index" options={on ? { title: "Clearance", tabBarIcon: picture("clearance") } : { title: "Home", tabBarIcon: icon("⌂") }} />
      <Tabs.Screen name="pending" options={{ title: "Pending", tabBarIcon: picture("pending"), ...only(on) }} />
      <Tabs.Screen name="track" options={{ title: "Track", tabBarIcon: picture("track"), ...only(on) }} />
      <Tabs.Screen name="jobs" options={{ title: "Jobs", tabBarIcon: icon("☰"), ...only(!on) }} />
      <Tabs.Screen name="mywork" options={{ title: "My work", tabBarIcon: icon("◎"), ...only(!on) }} />
      <Tabs.Screen name="help" options={{ title: "Help", tabBarIcon: icon("?"), ...only(!on) }} />
    </Tabs>
  );
}
