// Sales bottom menu (2026-12-21) - what a sales login sees, in the Sales portal's colour: Today
// (follow-ups due), Leads, Add lead, Log (after a call or meeting). Same look as the Support tabs.
import Ionicons from "@expo/vector-icons/Ionicons";
import { Tabs } from "expo-router/js-tabs";
import { type ColorValue, View } from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";

import { shade, usePortalColour } from "../../lib/portalColour";
import { useAfterCall } from "../../lib/salesUi";
import { type IconName, T, useColors } from "../../lib/ui";

const icon = (on: IconName, off: IconName) =>
  ({ color, focused }: { color: ColorValue; focused: boolean }) => (
    <View style={{ width: 56, height: 32, borderRadius: 16, alignItems: "center", justifyContent: "center",
      backgroundColor: focused ? "rgba(255,255,255,0.22)" : "transparent" }}>
      <Ionicons name={focused ? on : off} size={22} color={color as string} />
    </View>
  );

export default function SalesTabs() {
  const c = useColors();
  const portal = usePortalColour();
  const insets = useSafeAreaInsets();
  useAfterCall();                       // back from a call made in the app: the after-call sheet opens
  return (
    <Tabs
      screenOptions={{
        headerStyle: { backgroundColor: portal },
        headerShadowVisible: false,
        headerTitleStyle: { fontSize: T.title, fontWeight: "700", color: "#FFFFFF" },
        headerTintColor: "#FFFFFF",
        tabBarStyle: { backgroundColor: shade(portal, -0.08), borderTopWidth: 0, height: 68 + insets.bottom,
          paddingTop: 8, paddingBottom: 8 + insets.bottom, elevation: 12 },
        tabBarLabelStyle: { fontSize: T.caption, fontWeight: "700", marginTop: 4 },
        tabBarActiveTintColor: "#FFFFFF",
        tabBarInactiveTintColor: "rgba(255,255,255,0.72)",
        sceneStyle: { backgroundColor: c.bg },
      }}
    >
      <Tabs.Screen name="today" options={{ title: "Today", headerShown: false, tabBarIcon: icon("today", "today-outline") }} />
      <Tabs.Screen name="leads" options={{ title: "Leads", tabBarIcon: icon("briefcase", "briefcase-outline") }} />
      <Tabs.Screen name="add" options={{ title: "Add lead", tabBarIcon: icon("person-add", "person-add-outline") }} />
      <Tabs.Screen name="log" options={{ title: "Log", tabBarIcon: icon("create", "create-outline") }} />
    </Tabs>
  );
}
