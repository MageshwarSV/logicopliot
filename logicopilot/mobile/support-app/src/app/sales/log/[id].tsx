// Log what happened with a lead, and the next step. With a follow-up that is due (?fu=, or one due by
// now on the lead), it is closed as Done with this outcome (POST /sales/followups/{id}/done - the
// server asks for a next follow-up or a reason); otherwise it is logged as an activity and the next
// follow-up planned. Same rules as the website.
import { Stack, router, useLocalSearchParams } from "expo-router";
import { useEffect, useState } from "react";
import { KeyboardAvoidingView, Platform, ScrollView, Text, View } from "react-native";

import { api } from "../../../lib/api";
import { DUE_CHOICES, KINDS, KIND_LABEL, OUTCOMES, dueAt, type Kind, type LeadFull } from "../../../lib/sales";
import { Field } from "../../../lib/salesUi";
import { Button, Chip, ErrorLine, Label, T, s, useColors, when } from "../../../lib/ui";
import { useLoad } from "../../../lib/useLoad";

type Next = (typeof DUE_CHOICES)[number]["key"] | "none";

export default function LogScreen() {
  const c = useColors();
  const { id, fu } = useLocalSearchParams<{ id: string; fu?: string }>();
  const { data: lead, error: loadError } = useLoad<LeadFull>(`/sales/leads/${id}`);
  const [kind, setKind] = useState<Kind | "note">("call");
  const [outcome, setOutcome] = useState("");
  const [note, setNote] = useState("");
  const [next, setNext] = useState<Next>("3days");
  const [nextKind, setNextKind] = useState<Kind>("call");
  const [reason, setReason] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // The follow-up this closes: the one tapped, else one on this lead due by now.
  const due = lead?.followups.find((f) => f.status === "open" && (fu ? f.id === fu : new Date(f.due_at).getTime() <= Date.now()));
  useEffect(() => { if (due) setKind(due.kind); }, [due?.id]);

  const save = async () => {
    setError(null);
    if (!outcome && !note.trim()) { setError("Pick what happened or write a line."); return; }
    if (next === "none" && !reason.trim()) { setError("Say why there is no next follow-up."); return; }
    const said = [outcome, note.trim()].filter(Boolean).join(" - ");
    const plan = next === "none" ? null : { kind: nextKind, due_at: dueAt(next), note: "" };
    setSaving(true);
    try {
      if (due) {
        await api(`/sales/followups/${due.id}/done`, { method: "POST",
          body: { outcome: said, next: plan, no_next_reason: next === "none" ? reason.trim() : "" } });
      } else {
        await api(`/sales/leads/${id}/activity`, { method: "POST", body: { kind, outcome: outcome.slice(0, 30), note: note.trim() } });
        if (plan) await api(`/sales/leads/${id}/followups`, { method: "POST", body: plan });
        else await api(`/sales/leads/${id}`, { method: "PATCH", body: { no_followup_reason: reason.trim() } });
      }
      router.back();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setSaving(false);
    }
  };

  return (
    <KeyboardAvoidingView style={{ flex: 1, backgroundColor: c.bg }} behavior={Platform.OS === "ios" ? "padding" : undefined}>
      <Stack.Screen options={{ title: lead?.company ?? "Log" }} />
      <ScrollView contentContainerStyle={{ padding: 16, paddingBottom: 48 }} keyboardShouldPersistTaps="handled">
        <ErrorLine text={loadError} />
        {due ? (
          <Text style={{ color: c.sub, fontSize: T.body, marginBottom: 12 }}>
            Closes the {KIND_LABEL[due.kind]?.toLowerCase() ?? due.kind} due {when(due.due_at)}.
          </Text>
        ) : null}

        {!due && (
          <>
            <Label text="What was it" />
            <View style={[s.row, { flexWrap: "wrap", marginBottom: 16 }]}>
              {[...KINDS, "note" as const].map((k) => (
                <Chip key={k} tone="brand" active={kind === k} label={KIND_LABEL[k]} onPress={() => setKind(k)} />
              ))}
            </View>
          </>
        )}

        <Label text="What happened" />
        <View style={[s.row, { flexWrap: "wrap", marginBottom: 12 }]}>
          {OUTCOMES.map((o) => (
            <Chip key={o} tone="brand" active={outcome === o} label={o} onPress={() => setOutcome(outcome === o ? "" : o)} />
          ))}
        </View>
        <Field label="Note" value={note} onChangeText={setNote} multiline placeholder="What they said, rates asked, who decides…" />

        <Label text="Next follow-up" />
        <View style={[s.row, { flexWrap: "wrap", marginBottom: 12 }]}>
          {DUE_CHOICES.map((d) => (
            <Chip key={d.key} tone="brand" active={next === d.key} label={d.label} onPress={() => setNext(d.key)} />
          ))}
          <Chip tone="brand" active={next === "none"} label="No next step" onPress={() => setNext("none")} />
        </View>
        {next !== "none" ? (
          <View style={[s.row, { flexWrap: "wrap", marginBottom: 16 }]}>
            {KINDS.map((k) => (
              <Chip key={k} active={nextKind === k} tone="brand" label={KIND_LABEL[k]} onPress={() => setNextKind(k)} />
            ))}
          </View>
        ) : (
          <Field label="Why no next step" value={reason} onChangeText={setReason} placeholder="e.g. Not interested this year" />
        )}

        <ErrorLine text={error} />
        <View style={s.row}>
          <Button icon="checkmark" label={due ? "Done" : "Save"} onPress={save} busy={saving} disabled={!lead} />
        </View>
      </ScrollView>
    </KeyboardAvoidingView>
  );
}
