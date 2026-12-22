// After a call (2026-12-22) - "How did it go?": what happened, the next step and when (always one, unless
// it was a wrong number / not interested - then a reason), a note, the ERP if we don't know it yet, and the jobs
// a month after a talk (Outreach collects job volume, 2026-12-23).
// Opens by itself when the person comes back to the app after tapping Call (?call=1&secs=), from Done on a
// follow-up (?fu=), or from "Log" on the lead for a WhatsApp / meeting / email / note. One save:
// POST /sales/leads/{id}/after-call - the server closes what was due and plans the next step. Next step Demo
// (2026-12-22) books the demo right here (online / at their office, when, who joins): the lead moves to Demo
// Scheduled, and for an online demo the person can send the time and link on WhatsApp.
import { Stack, router, useLocalSearchParams } from "expo-router";
import { useState } from "react";
import { Alert, KeyboardAvoidingView, Platform, ScrollView, Text, View } from "react-native";

import { api } from "../../../lib/api";
import {
  KIND_LABEL, NO_ANSWER_WHATSAPP, RESULTS, isPast, whatsapp, type CallResult, type Kind, type LeadFull,
} from "../../../lib/sales";
import { DemoFields, ErpChips, Field, NEW_DEMO, NextStepPicker, demoBody, demoMessage, demoReady, type DemoPick, type NextPick } from "../../../lib/salesUi";
import { Button, Card, Chip, ErrorLine, Icon, Label, T, s, useColors, when } from "../../../lib/ui";
import { useLoad } from "../../../lib/useLoad";

const KINDS_HERE: (Kind | "note")[] = ["call", "whatsapp", "meeting", "email", "note"];
const ENDS: CallResult[] = ["wrong_number", "not_interested"];
const mins = (secs: number) => `${Math.floor(secs / 60)}m ${secs % 60}s`;

export default function AfterCall() {
  const c = useColors();
  const { id, fu, call, secs } = useLocalSearchParams<{ id: string; fu?: string; call?: string; secs?: string }>();
  const fromCall = call === "1";
  const { data: lead, error: loadError } = useLoad<LeadFull>(`/sales/leads/${id}`);
  const [kind, setKind] = useState<Kind | "note">("call");
  const [result, setResult] = useState<CallResult | "">("");
  const [next, setNext] = useState<NextPick>({ step: "", when: "" });
  const [note, setNote] = useState("");
  const [erp, setErp] = useState("");
  const [jobs, setJobs] = useState<string | null>(null);      // null = untouched: the lead's own number shows
  const [reason, setReason] = useState("");
  const [noNext, setNoNext] = useState(false);
  const [demo, setDemo] = useState<DemoPick>(NEW_DEMO);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const isCall = kind === "call";
  const ends = isCall && !!result && ENDS.includes(result as CallResult);
  const misses = (lead?.no_answer_count ?? 0) + (result === "no_answer" ? 1 : 0);
  const tryWhatsapp = isCall && result === "no_answer" && misses >= NO_ANSWER_WHATSAPP && !!lead?.phone;
  const booking = !noNext && next.step === "demo";
  const talked = isCall ? result === "spoke" : kind === "meeting";
  const jobsText = jobs ?? (lead?.jobs_month ? String(lead.jobs_month) : "");
  const jobsNum = jobs != null && jobs.trim() ? Number(jobs.replace(/[^\d]/g, "")) : null;
  const people = lead ? [...lead.contacts.map((p) => ({ name: p.name, phone: p.phone })), { name: lead.contact_name, phone: lead.phone }] : [];
  const due = lead?.followups.find((f) => f.status === "open" && (fu ? f.id === fu : isPast(f.due_at, true)));

  const pickResult = (r: CallResult) => {
    setResult(r);
    if (!ENDS.includes(r)) setNoNext(false);
    if ((r === "no_answer" || r === "busy") && !next.step) setNext((n) => ({ ...n, step: "call" }));
  };

  const save = async () => {
    setError(null);
    if (isCall && !result) { setError("Pick what happened."); return; }
    if (!isCall && !note.trim()) { setError("Write a line on what happened."); return; }
    if (booking && !demoReady(demo)) { setError("Pick the demo's date and time."); return; }
    if (talked && jobsNum !== null && !(jobsNum > 0)) { setError("Jobs a month must be a number above 0, or leave it empty."); return; }
    if (!booking && (noNext ? !reason.trim() : !(next.step && next.when))) {
      setError(noNext ? "Say why there is no next step." : "Pick the next step and when - a lead always has one.");
      return;
    }
    setSaving(true);
    try {
      await api(`/sales/leads/${id}/after-call`, { method: "POST", body: {
        kind, result: isCall ? result : "spoke", note: note.trim(), erp: erp.trim(), followup_id: fu || due?.id || null,
        next_step: noNext ? "" : next.step, when: noNext || booking ? null : next.when, no_next_reason: noNext ? reason.trim() : "",
        seconds: fromCall && result === "spoke" && secs ? Number(secs) : null,
        demo: booking ? demoBody(demo) : null,
        jobs_month: talked && jobsNum && jobsNum !== lead?.jobs_month ? jobsNum : null,
      } });
      const sendTo = booking && demo.type === "online" && lead
        ? people.find((p) => demo.who.includes(p.name) && p.phone)?.phone || lead.phone : "";
      if (sendTo && lead) {
        Alert.alert("Demo booked", "Send the time and link on WhatsApp?", [
          { text: "Not now", style: "cancel", onPress: () => router.back() },
          { text: "Send on WhatsApp", onPress: () => { whatsapp(sendTo, demoMessage(lead.company, demo)); router.back(); } },
        ]);
      } else {
        router.back();
      }
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setSaving(false);
    }
  };

  const skip = () => Alert.alert("Not now?", "The call is not logged and the lead keeps its old next step.", [
    { text: "Stay", style: "cancel" }, { text: "Skip", style: "destructive", onPress: () => router.back() },
  ]);

  return (
    <KeyboardAvoidingView style={{ flex: 1, backgroundColor: c.bg }} behavior={Platform.OS === "ios" ? "padding" : undefined}>
      <Stack.Screen options={{ title: fromCall ? "How did it go?" : "Log" }} />
      <ScrollView contentContainerStyle={{ padding: 16, paddingBottom: 48 }} keyboardShouldPersistTaps="handled">
        <ErrorLine text={loadError} />
        {lead ? (
          <View style={{ marginBottom: 16 }}>
            <Text style={{ color: c.text, fontSize: T.display, fontWeight: "700" }} numberOfLines={2}>{lead.company}</Text>
            <Text style={{ color: c.sub, fontSize: T.body, marginTop: 4 }}>
              {[lead.contact_name, fromCall && secs ? `Call · ${mins(Number(secs))}` : "",
                due ? `closes the ${KIND_LABEL[due.kind]?.toLowerCase() ?? due.kind} due ${when(due.due_at)}` : ""].filter(Boolean).join(" · ")}
            </Text>
          </View>
        ) : null}

        {!fromCall && (
          <>
            <Label text="What was it" />
            <View style={[s.row, { flexWrap: "wrap", marginBottom: 16 }]}>
              {KINDS_HERE.map((k) => (
                <Chip key={k} tone="brand" active={kind === k} label={KIND_LABEL[k]} onPress={() => { setKind(k); if (k !== "call") setResult(""); }} />
              ))}
            </View>
          </>
        )}

        {isCall && (
          <>
            <Label text="What happened *" />
            <View style={[s.row, { flexWrap: "wrap", marginBottom: 16 }]}>
              {RESULTS.map((r) => (
                <Chip key={r.key} tone="brand" icon={r.icon as never} active={result === r.key} label={r.label} onPress={() => pickResult(r.key)} />
              ))}
            </View>
          </>
        )}

        {tryWhatsapp ? (
          <Card tone="amber">
            <View style={s.row}>
              <Icon name="logo-whatsapp" size={20} color={c.green} />
              <Text style={{ color: c.text, fontSize: T.body, fontWeight: "700", flex: 1 }}>{misses} calls with no answer</Text>
            </View>
            <Text style={{ color: c.sub, fontSize: T.body, marginTop: 4 }}>Send a WhatsApp instead - many reply there first.</Text>
            <View style={[s.row, { marginTop: 12 }]}>
              <Button kind="secondary" icon="logo-whatsapp" label="Open WhatsApp" onPress={() => whatsapp(lead?.phone ?? "")} />
            </View>
          </Card>
        ) : null}

        {noNext ? (
          <Field label="Why no next step" required value={reason} onChangeText={setReason} placeholder="e.g. Has their own team, not this year" />
        ) : (
          <NextStepPicker value={next} onChange={setNext} noWhen={["demo"]} />
        )}
        {booking ? <DemoFields value={demo} onChange={setDemo} people={people} /> : null}
        {ends ? (
          <View style={[s.row, { marginBottom: 12 }]}>
            <Chip tone="brand" icon={noNext ? "checkbox" : "square-outline"} active={noNext} label="No next step" onPress={() => setNoNext(!noNext)} />
          </View>
        ) : null}

        <Field label="Note" value={note} onChangeText={setNote} multiline required={!isCall}
          placeholder="What they said, rates asked, who decides…" />
        {lead && !lead.erp.trim() ? <ErpChips value={erp} onChange={setErp} /> : null}
        {talked ? (
          <Field label="Jobs a month (all Shipment Types)" value={jobsText} onChangeText={setJobs} keyboardType="number-pad"
            placeholder="Ask how many jobs they do a month, e.g. 300" />
        ) : null}

        <ErrorLine text={error} />
        <View style={s.row}>
          <Button icon="checkmark" label={booking ? "Save & book demo" : "Save"} onPress={save} busy={saving} disabled={!lead} />
          {fromCall ? <Button kind="secondary" label="Not now" onPress={skip} /> : null}
        </View>
      </ScrollView>
    </KeyboardAvoidingView>
  );
}
