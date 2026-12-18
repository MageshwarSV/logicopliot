import { router } from "expo-router";
import { Tabs } from "expo-router/js-tabs";
import { type ColorValue, Pressable, Text } from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";

import { BrandTitle, useColors } from "../../lib/ui";

function Glyph({ ch, color }: { ch: string; color: ColorValue }) {
  return <Text style={{ color, fontSize: 22, fontWeight: "700" }}>{ch}</Text>;
}

// The To do list opens first: it is what an operator checks during the day.
export const unstable_settings = { initialRouteName: "todo" };

export default function TabsLayout() {
  const c = useColors();
  // Android's own buttons / gesture bar sit over the bottom of the screen: the tab bar is made
  // taller by that much, or its labels hide behind them.
  const insets = useSafeAreaInsets();
  return (
    <Tabs
      screenOptions={{
        headerStyle: { backgroundColor: c.card },
        headerShadowVisible: false,
        headerTitleAlign: "left",
        headerTitle: () => <BrandTitle />,
        // The bell opens Home, where the latest alerts are.
        headerRight: () => (
          <Pressable onPress={() => router.push("/")} hitSlop={10} style={{ paddingHorizontal: 16 }}
            accessibilityRole="button" accessibilityLabel="Alerts">
            <Text style={{ color: c.text, fontSize: 20 }}>🔔</Text>
          </Pressable>
        ),
        tabBarStyle: { backgroundColor: c.card, borderTopColor: c.line, height: 62 + insets.bottom, paddingBottom: 8 + insets.bottom, paddingTop: 6 },
        tabBarLabelStyle: { fontSize: 12, fontWeight: "600" },
        tabBarActiveTintColor: c.brand,
        tabBarInactiveTintColor: c.sub,
        sceneStyle: { backgroundColor: c.bg },
      }}
    >
      <Tabs.Screen name="todo" options={{ title: "To do", tabBarIcon: ({ color }) => <Glyph ch="☑" color={color} /> }} />
      <Tabs.Screen name="index" options={{ title: "Home", tabBarIcon: ({ color }) => <Glyph ch="⌂" color={color} /> }} />
      <Tabs.Screen name="shipments" options={{ title: "Shipments", tabBarIcon: ({ color }) => <Glyph ch="⚓" color={color} /> }} />
      <Tabs.Screen name="help" options={{ title: "Help", tabBarIcon: ({ color }) => <Glyph ch="?" color={color} /> }} />
    </Tabs>
  );
}
