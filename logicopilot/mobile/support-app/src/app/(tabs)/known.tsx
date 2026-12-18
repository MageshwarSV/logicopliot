import { router } from "expo-router";
import { FlatList, RefreshControl, Text, View } from "react-native";

import type { KnownGroup } from "../../lib/types";
import { Card, Chip, Empty, ErrorLine, Icon, T, s, useColors } from "../../lib/ui";
import { useLoad } from "../../lib/useLoad";

export default function Known() {
  const c = useColors();
  const { data, error, refreshing, reload } = useLoad<{ items: KnownGroup[] }>("/support/app/known-issues");

  return (
    <FlatList
      data={data?.items ?? []}
      keyExtractor={(g) => g.key}
      contentContainerStyle={{ padding: 16 }}
      refreshControl={<RefreshControl refreshing={refreshing} onRefresh={reload} tintColor={c.brand} />}
      ListHeaderComponent={
        <>
          <ErrorLine text={error} />
          <Text style={{ color: c.sub, fontSize: T.body, marginBottom: 16 }}>
            Open problems grouped by cause. Write the fix once - it shows on every job with the same cause.
          </Text>
        </>
      }
      ListEmptyComponent={data ? <Empty icon="bulb-outline" text="No known issues yet" hint="When jobs fail for the same cause they group here, so the fix is written once." /> : null}
      renderItem={({ item: g }) => (
          <Card tone={g.count ? (g.fix ? "blue" : "amber") : undefined}
            onPress={() => router.push({ pathname: "/known/[key]", params: { key: g.key, title: g.title, fix: g.fix ?? "" } })}>
            <View style={[s.row, { justifyContent: "space-between" }]}>
              <Text style={{ color: c.text, fontWeight: "700", fontSize: T.body, flex: 1 }}>{g.title}</Text>
              <Chip label={`${g.count} job${g.count === 1 ? "" : "s"}`} tone={g.count ? "red" : undefined} />
            </View>
            {g.fix ? (
              <View style={[s.row, { alignItems: "flex-start", marginTop: 8 }]}>
                <Icon name="bulb" size={16} color={c.green} />
                <Text style={{ color: c.green, fontSize: T.body, flex: 1 }} numberOfLines={3}>{g.fix}</Text>
              </View>
            ) : (
              <Text style={{ color: c.amber, fontSize: T.body, marginTop: 8 }}>No fix written yet - tap to add one</Text>
            )}
            {g.jobs.length > 0 && (
              <Text style={{ color: c.sub, fontSize: T.caption, marginTop: 8 }}>
                {g.jobs.map((j) => `${j.reference} (${j.client})`).join(", ")}
              </Text>
            )}
          </Card>
      )}
    />
  );
}
