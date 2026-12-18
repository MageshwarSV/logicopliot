// Bottom menu in the Support portal's colour (the website's Production Support sidebar colour,
// set by the SaaS Admin) - white icons, the current tab in a soft white pill, like the sidebar.
import Ionicons from "@expo/vector-icons/Ionicons";
import { Tabs } from "expo-router/js-tabs";
import { type ColorValue, View } from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";

import { shade, usePortalColour } from "../../lib/portalColour";
import { type IconName, T, useColors } from "../../lib/ui";

const icon = (on: IconName, off: IconName) =>
  ({ color, focused }: { color: ColorValue; focused: boolean }) => (
    // A fixed-size pill: the tab bar gives the icon a small fixed box, and padding inside that box
    // squeezed the icon to nothing (OTA 7). A fixed width simply overflows the box, centred.
    <View style={{ width: 56, height: 32, borderRadius: 16, alignItems: "center", justifyContent: "center",
      backgroundColor: focused ? "rgba(255,255,255,0.22)" : "transparent" }}>
      <Ionicons name={focused ? on : off} size={22} color={color as string} />
    </View>
  );

export default function TabsLayout() {
  const c = useColors();
  const portal = usePortalColour();
  // Room for Android's own buttons / gesture bar below the tabs (a fixed height hid the tabs
  // behind them in OTA 5).
  const insets = useSafeAreaInsets();
  return (
    <Tabs
      screenOptions={{
        // Every tab's heading in the portal colour, like Home's band.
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
      <Tabs.Screen name="index" options={{ title: "Home", headerShown: false, tabBarIcon: icon("home", "home-outline") }} />
      <Tabs.Screen name="issues" options={{ title: "Needs action", tabBarIcon: icon("alert-circle", "alert-circle-outline") }} />
      <Tabs.Screen name="tickets" options={{ title: "Tickets", tabBarIcon: icon("ticket", "ticket-outline") }} />
      <Tabs.Screen name="known" options={{ title: "Known issues", tabBarIcon: icon("bulb", "bulb-outline") }} />
    </Tabs>
  );
}
