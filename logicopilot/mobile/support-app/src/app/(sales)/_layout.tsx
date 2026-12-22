// Sales bottom menu (2026-12-23, "Cargora Sales App - Final Menu & Goals"), in the Sales portal's colour:
// Dashboard · Demo · Discussion · Outreach · Success - one tab per job to do, each moving leads one step on.
// Add New Lead is on Outreach; the search button (any lead) and the avatar (Me) sit at the top of every tab;
// the Pipeline board opens from the Dashboard. Logging happens on the lead and by itself after a call made in
// the app (useAfterCall).
import Ionicons from "@expo/vector-icons/Ionicons";
import { Tabs } from "expo-router/js-tabs";
import { type ColorValue, View } from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";

import { shade, usePortalColour } from "../../lib/portalColour";
import { Avatar, SearchButton, useAfterCall } from "../../lib/salesUi";
import { type IconName, T, useColors } from "../../lib/ui";

const icon = (on: IconName, off: IconName) =>
  ({ color, focused }: { color: ColorValue; focused: boolean }) => (
    <View style={{ width: 48, height: 32, borderRadius: 16, alignItems: "center", justifyContent: "center",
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
        headerRight: () => <View style={[{ marginRight: 16, flexDirection: "row", gap: 8 }]}><SearchButton /><Avatar /></View>,
        tabBarStyle: { backgroundColor: shade(portal, -0.08), borderTopWidth: 0, height: 68 + insets.bottom,
          paddingTop: 8, paddingBottom: 8 + insets.bottom, elevation: 12 },
        tabBarLabelStyle: { fontSize: T.caption, fontWeight: "700", marginTop: 4 },
        tabBarActiveTintColor: "#FFFFFF",
        tabBarInactiveTintColor: "rgba(255,255,255,0.72)",
        sceneStyle: { backgroundColor: c.bg },
      }}
    >
      <Tabs.Screen name="today" options={{ title: "Dashboard", headerShown: false, tabBarIcon: icon("grid", "grid-outline") }} />
      <Tabs.Screen name="demo" options={{ title: "Demo", tabBarIcon: icon("desktop", "desktop-outline") }} />
      <Tabs.Screen name="discussion" options={{ title: "Discussion", tabBarIcon: icon("chatbubbles", "chatbubbles-outline") }} />
      <Tabs.Screen name="outreach" options={{ title: "Outreach", tabBarIcon: icon("megaphone", "megaphone-outline") }} />
      <Tabs.Screen name="success" options={{ title: "Success", tabBarIcon: icon("trophy", "trophy-outline") }} />
    </Tabs>
  );
}
