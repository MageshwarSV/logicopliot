// Bottom menu in the Operations portal's colour (Cargora Navy, set by the SaaS Admin - the website's
// operations sidebar): Home · Jobs · My work · Help. White symbols, the current tab in a soft white
// pill. Text symbols, not an icon font: the 1.1.0 APK has no font module, and this must work as an
// over-the-air update.
import { Tabs } from "expo-router/js-tabs";
import { type ColorValue, Text, View } from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";

import { shade, usePortalColour } from "../../lib/portalColour";
import { BrandTitle, useColors } from "../../lib/ui";

const icon = (ch: string) =>
  ({ color, focused }: { color: ColorValue; focused: boolean }) => (
    <View style={{ width: 56, height: 32, borderRadius: 16, alignItems: "center", justifyContent: "center",
      backgroundColor: focused ? "rgba(255,255,255,0.22)" : "transparent" }}>
      <Text style={{ color, fontSize: 20, fontWeight: "800" }}>{ch}</Text>
    </View>
  );

export default function TabsLayout() {
  const c = useColors();
  const portal = usePortalColour();
  // Android's own buttons / gesture bar sit over the bottom of the screen: the tab bar is made
  // taller by that much, or its labels hide behind them.
  const insets = useSafeAreaInsets();
  return (
    <Tabs
      screenOptions={{
        headerStyle: { backgroundColor: portal },
        headerShadowVisible: false,
        headerTitleAlign: "left",
        headerTitle: () => <BrandTitle onDark />,
        tabBarStyle: { backgroundColor: shade(portal, 0.06), borderTopWidth: 0, height: 68 + insets.bottom,
          paddingTop: 8, paddingBottom: 8 + insets.bottom, elevation: 12 },
        tabBarLabelStyle: { fontSize: 12, fontWeight: "700", marginTop: 4 },
        tabBarActiveTintColor: "#FFFFFF",
        tabBarInactiveTintColor: "rgba(255,255,255,0.7)",
        sceneStyle: { backgroundColor: c.bg },
      }}
    >
      <Tabs.Screen name="index" options={{ title: "Home", tabBarIcon: icon("⌂") }} />
      <Tabs.Screen name="jobs" options={{ title: "Jobs", tabBarIcon: icon("☰") }} />
      <Tabs.Screen name="mywork" options={{ title: "My work", tabBarIcon: icon("◎") }} />
      <Tabs.Screen name="help" options={{ title: "Help", tabBarIcon: icon("?") }} />
    </Tabs>
  );
}
