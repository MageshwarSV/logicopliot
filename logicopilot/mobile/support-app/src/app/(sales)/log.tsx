// Sales > Log: just met or called someone - pick the lead, then say what happened and the next step.
import { router } from "expo-router";
import { Text } from "react-native";

import { LeadPicker } from "../../lib/salesUi";
import { T, useColors } from "../../lib/ui";

export default function Log() {
  const c = useColors();
  return (
    <LeadPicker
      header={<Text style={{ color: c.sub, fontSize: T.body, marginBottom: 12 }}>Just met or called someone? Pick the lead, then say what happened and when to follow up.</Text>}
      onPick={(l) => router.push(`/sales/log/${l.id}`)}
    />
  );
}
