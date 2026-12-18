import Ionicons from "@expo/vector-icons/Ionicons";
import { Tabs } from "expo-router/js-tabs";
import type { ColorValue } from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";

import { type IconName, T, useColors } from "../../lib/ui";

const icon = (on: IconName, off: IconName) =>
  ({ color, focused }: { color: ColorValue; focused: boolean }) => <Ionicons name={focused ? on : off} size={24} color={color as string} />;

export default function TabsLayout() {
  const c = useColors();
  // Room for Android's own buttons / gesture bar below the tabs (a fixed height hid the tabs
  // behind them in OTA 5).
  const insets = useSafeAreaInsets();
  return (
    <Tabs
      screenOptions={{
        headerStyle: { backgroundColor: c.bg },
        headerShadowVisible: false,
        headerTitleStyle: { fontSize: T.title, fontWeight: "700" },
        headerTintColor: c.text,
        tabBarStyle: { backgroundColor: c.card, borderTopColor: c.line, height: 64 + insets.bottom, paddingTop: 8,
          paddingBottom: 8 + insets.bottom },
        tabBarLabelStyle: { fontSize: T.caption, fontWeight: "700" },
        tabBarActiveTintColor: c.brand,
        tabBarInactiveTintColor: c.sub,
        sceneStyle: { backgroundColor: c.bg },
      }}
    >
      <Tabs.Screen name="index" options={{ title: "Home", headerShown: false, tabBarIcon: icon("home", "home-outline") }} />
      <Tabs.Screen name="issues" options={{ title: "Needs action", tabBarIcon: icon("alert-circle", "alert-circle-outline") }} />
      <Tabs.Screen name="tickets" options={{ title: "Tickets", tabBarIcon: icon("ticket", "ticket-outline") }} />
      <Tabs.Screen name="known" options={{ title: "Known issues", tabBarIcon: icon("bulb", "bulb-outline") }} />
    </Tabs>
  );
}
