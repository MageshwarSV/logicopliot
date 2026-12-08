import { Tabs } from "expo-router/js-tabs";
import { type ColorValue, Text } from "react-native";

import { useColors } from "../../lib/ui";

function Glyph({ ch, color }: { ch: string; color: ColorValue }) {
  return <Text style={{ color, fontSize: 20 }}>{ch}</Text>;
}

// The To do list opens first: it is what an operator checks during the day.
export const unstable_settings = { initialRouteName: "todo" };

export default function TabsLayout() {
  const c = useColors();
  return (
    <Tabs
      screenOptions={{
        headerStyle: { backgroundColor: c.card },
        headerTintColor: c.text,
        tabBarStyle: { backgroundColor: c.card, borderTopColor: c.line },
        tabBarActiveTintColor: c.brand,
        tabBarInactiveTintColor: c.sub,
        sceneStyle: { backgroundColor: c.bg },
      }}
    >
      <Tabs.Screen name="todo" options={{ title: "To do", tabBarIcon: ({ color }) => <Glyph ch="✓" color={color} /> }} />
      <Tabs.Screen name="index" options={{ title: "Home", tabBarIcon: ({ color }) => <Glyph ch="⌂" color={color} /> }} />
      <Tabs.Screen name="shipments" options={{ title: "Shipments", tabBarIcon: ({ color }) => <Glyph ch="⚓" color={color} /> }} />
    </Tabs>
  );
}
