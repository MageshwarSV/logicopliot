// Sales bottom menu (2026-12-22, redesign spec section 1), in the Sales portal's colour: Today · Leads ·
// ＋ (raised, add a lead) · Pipeline. "Me" opens from the avatar at the top right. Logging happens on the lead
// and by itself after a call made in the app (useAfterCall), so there is no Log tab.
import Ionicons from "@expo/vector-icons/Ionicons";
import { Tabs } from "expo-router/js-tabs";
import { type ColorValue, View } from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";

import { shade, usePortalColour } from "../../lib/portalColour";
import { Avatar, useAfterCall } from "../../lib/salesUi";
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
  const plus = () => (
    <View style={{ width: 56, height: 56, borderRadius: 28, marginTop: -24, alignItems: "center", justifyContent: "center",
      backgroundColor: "#FFFFFF", borderWidth: 4, borderColor: shade(portal, -0.08),
      shadowColor: c.shadow, shadowOpacity: 0.25, shadowRadius: 8, shadowOffset: { width: 0, height: 4 }, elevation: 6 }}>
      <Ionicons name="add" size={32} color={portal} />
    </View>
  );
  return (
    <Tabs
      screenOptions={{
        headerStyle: { backgroundColor: portal },
        headerShadowVisible: false,
        headerTitleStyle: { fontSize: T.title, fontWeight: "700", color: "#FFFFFF" },
        headerTintColor: "#FFFFFF",
        headerRight: () => <View style={{ marginRight: 16 }}><Avatar /></View>,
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
      <Tabs.Screen name="add" options={{ title: "Add lead", tabBarLabel: "", tabBarIcon: plus, tabBarAccessibilityLabel: "Add lead" }} />
      <Tabs.Screen name="pipeline" options={{ title: "Pipeline", tabBarIcon: icon("git-commit", "git-commit-outline") }} />
    </Tabs>
  );
}
