/** Axiora Sales as a phone app (28 Dec 2026): what the portal adds on a phone. iPhone has no store app, so it is
 * the website on the home screen (salesPwa.ts). Three things: the menu at the bottom, the first-open cards (add to
 * the home screen, then turn on notifications) and "How did it go?" when the person comes back from a call. */
import { useCallback, useEffect, useState } from "react";
import { NavLink } from "react-router-dom";
import { Bell, Phone, Share, SquarePlus, X, type LucideIcon } from "lucide-react";
import * as S from "../../api/sales";
import { Button } from "../../components/ui/Button";
import { Input } from "../../components/ui/Input";
import { Modal } from "../../components/ui/Modal";
import { JobsBadge, ErpPicker, ErrorText, TextArea, apiError, istInput, istToIso, num, waOf } from "./crm";
import * as Pwa from "./salesPwa";

export const isPhone = () => window.matchMedia?.("(pointer: coarse)").matches && Math.min(window.innerWidth, window.innerHeight) < 768;
const say = (e: unknown) => (e instanceof Error && !("isAxiosError" in e) ? e.message : apiError(e, "Something went wrong."));

function store(key: string, value?: string | null): string | null {
  try {
    if (value === undefined) return localStorage.getItem(key);
    if (value === null) localStorage.removeItem(key); else localStorage.setItem(key, value);
  } catch { /* private window */ }
  return null;
}

// ------------------------------------------------------------------ the menu at the bottom

export function PhoneTabs({ tabs }: { tabs: { to: string; label: string; Icon: LucideIcon }[] }) {
  return (
    <>
      <div aria-hidden className="h-20 lg:hidden" />
      <nav aria-label="Sales" className="fixed inset-x-0 bottom-0 z-20 grid border-t border-slate-200 bg-white lg:hidden"
        style={{ gridTemplateColumns: `repeat(${tabs.length}, minmax(0, 1fr))`, paddingBottom: "env(safe-area-inset-bottom)" }}>
        {tabs.map((t) => (
          <NavLink key={t.to} to={t.to} end={t.to === "/sales"}
            className={({ isActive }) => `flex min-h-14 flex-col items-center justify-center gap-0.5 text-xs font-medium ${isActive ? "font-semibold text-accent-700" : "text-slate-500"}`}>
            <t.Icon className="h-5 w-5" />{t.label}
          </NavLink>
        ))}
      </nav>
    </>
  );
}

// ------------------------------------------------------------------ first open: home screen, then notifications

const LATER = "sales-setup-later";

export function IphoneSteps() {
  return (
    <ol className="list-decimal space-y-1.5 pl-5 text-sm text-slate-700">
      <li>Open this page in <b>Safari</b>.</li>
      <li>Tap <b>Share</b> <Share className="inline h-4 w-4 text-brand-600" aria-hidden /> (on a new iPhone it may be under <b>•••</b>).</li>
      <li>Scroll down and tap <b>Add to Home Screen</b> <SquarePlus className="inline h-4 w-4 text-brand-600" aria-hidden />, then <b>Add</b>.</li>
      <li>Open <b>Axiora Sales</b> from the home screen and sign in once.</li>
    </ol>
  );
}

/** What this phone still needs. Nothing on a computer, or once everything is on. */
export function PhoneSetup() {
  const [, redraw] = useState(0);
  const [push, setPush] = useState<S.PushStatus | null>(null);
  const [on, setOn] = useState<boolean | null>(null);
  const [hidden, setHidden] = useState(() => Number(store(LATER) ?? 0) > Date.now());
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [done, setDone] = useState(false);
  const phone = isPhone();
  const installed = Pwa.isInstalled();

  const check = useCallback(async () => {
    const sub = await Pwa.currentSub().catch(() => null);
    const st = await S.getPush(sub?.endpoint ?? "").catch(() => null);
    setPush(st);
    let mine = !!sub && !!st?.this_phone;
    // allowed before, but the phone or the server lost it: put it back without asking
    if (st?.configured && !mine && !Pwa.turnedOffHere() && Pwa.permission() === "granted") {
      mine = await Pwa.turnOn(st.public_key).then(() => true).catch(() => false);
    }
    setOn(mine);
  }, []);
  useEffect(() => { if (phone && installed) void check(); return Pwa.onPwaChange(() => redraw((n) => n + 1)); }, [phone, installed, check]);

  const later = () => { store(LATER, String(Date.now() + 24 * 3600_000)); setHidden(true); };
  const run = async (f: () => Promise<void>) => {
    setBusy(true); setMsg(null);
    try { await f(); } catch (e) { setMsg(say(e)); } finally { setBusy(false); }
  };
  if (!phone) return null;
  if (done) return <Note onClose={() => setDone(false)}>Notifications are on. A test is on its way to this phone.</Note>;
  if (hidden) return null;

  if (!installed) {
    if (!Pwa.isIos() && !Pwa.canInstall()) return null;
    return (
      <Box title="Use Axiora Sales as an app" Icon={SquarePlus} onLater={later}>
        {Pwa.isIos() ? <IphoneSteps />
          : <Button isLoading={busy} onClick={() => void run(async () => { await Pwa.install(); })}>Install the app</Button>}
        <ErrorText msg={msg} />
      </Box>
    );
  }
  if (on !== false || !push?.configured || Pwa.turnedOffHere()) return null;
  if (!Pwa.pushSupported()) {
    return <Box title="Update your iPhone for notifications" Icon={Bell} onLater={later}>
      <p className="text-sm text-slate-700">Notifications need iOS 16.4 or newer: Settings &gt; General &gt; Software Update.</p></Box>;
  }
  return (
    <Box title="Turn on notifications" Icon={Bell} onLater={later}>
      <p className="text-sm text-slate-700">Your day and its demos at 9:00, an hour before a demo, when a follow-up is due, and when a lead is given to you.</p>
      {Pwa.permission() === "denied" ? <p className="text-sm font-medium text-rose-700">{Pwa.BLOCKED}</p>
        : <Button className="w-full" isLoading={busy} onClick={() => void run(async () => {
            await Pwa.turnOn(push.public_key);
            setOn(true); setDone(true);
            await Pwa.sendTest().catch(() => { /* it is on; the test can be sent again from Alerts */ });
          })}>Turn on notifications</Button>}
      <ErrorText msg={msg} />
    </Box>
  );
}

function Box({ title, Icon, onLater, children }: { title: string; Icon: LucideIcon; onLater: () => void; children: React.ReactNode }) {
  return (
    <section aria-label={title} className="mb-4 space-y-3 rounded-2xl border border-brand-200 bg-brand-50 p-4">
      <div className="flex items-center gap-2">
        <Icon className="h-5 w-5 shrink-0 text-brand-600" />
        <h2 className="flex-1 text-base font-bold text-ink">{title}</h2>
        <button type="button" className="min-h-10 px-2 text-sm font-medium text-slate-600" onClick={onLater}>Not now</button>
      </div>
      {children}
    </section>
  );
}

function Note({ onClose, children }: { onClose: () => void; children: React.ReactNode }) {
  return (
    <p className="mb-4 flex items-center gap-2 rounded-xl bg-emerald-50 px-3.5 py-2.5 text-sm text-emerald-800">
      <span className="flex-1">{children}</span>
      <button type="button" aria-label="Close" onClick={onClose}><X className="h-4 w-4" /></button>
    </p>
  );
}

// ------------------------------------------------------------------ back from a call: how did it go?

const CALL = "sales-call-made";
const CALL_KEEPS = 2 * 3600_000;

/** Remembers a tap on Call (any <a href="tel:" data-lead>) and asks when the person is back in the app. Kept in
 *  the phone's storage: an iPhone may close the app during a long call. */
export function AfterCall({ onSaved }: { onSaved: () => void }) {
  const [lead, setLead] = useState<string | null>(null);
  useEffect(() => {
    if (!isPhone()) return;
    const back = () => {
      if (document.visibilityState !== "visible") return;
      const [id, at] = (store(CALL) ?? "").split("|");
      if (!id) return;
      if (Date.now() - Number(at) > CALL_KEEPS) store(CALL, null); else setLead(id);
    };
    const tap = (e: MouseEvent) => {
      const a = (e.target as Element | null)?.closest?.("a[href^='tel:'][data-lead]");
      const id = a?.getAttribute("data-lead");
      if (id) store(CALL, `${id}|${Date.now()}`);
    };
    back();
    document.addEventListener("click", tap, true);
    document.addEventListener("visibilitychange", back);
    return () => { document.removeEventListener("click", tap, true); document.removeEventListener("visibilitychange", back); };
  }, []);
  if (!lead) return null;
  const close = () => { store(CALL, null); setLead(null); };
  return <AfterCallModal key={lead} leadId={lead} onClose={close} onDone={() => { close(); onSaved(); }} />;
}

const RESULTS: { key: S.CallResult; label: string }[] = [
  { key: "spoke", label: "Spoke" }, { key: "no_answer", label: "Ringing – Not Picked" }, { key: "busy", label: "Busy, call back" },
  { key: "wrong_number", label: "Wrong number" }, { key: "not_interested", label: "Not interested" },
];
const STEPS: { key: S.NextStep; label: string }[] = [
  { key: "call", label: "Call" }, { key: "demo", label: "Demo" }, { key: "meeting", label: "Meeting" },
  { key: "send_details", label: "Send details" }, { key: "proposal", label: "Send proposal" }, { key: "wait", label: "Wait for them" },
];
const WHENS = [{ label: "Tomorrow", days: 1 }, { label: "In 3 days", days: 3 }, { label: "Next week", days: 7 }];

function Chips<K extends string>({ label, items, value, onPick }: { label: string; items: { key: K; label: string }[]; value: string; onPick: (k: K) => void }) {
  return (
    <fieldset>
      <legend className="mb-1.5 text-sm font-medium text-slate-700">{label}</legend>
      <div className="flex flex-wrap gap-2">
        {items.map((x) => (
          <button key={x.key} type="button" aria-pressed={value === x.key} onClick={() => onPick(x.key)}
            className={`min-h-11 rounded-lg border px-3.5 text-sm font-medium ${value === x.key ? "border-brand-600 bg-brand-600 text-white" : "border-slate-200 bg-white text-slate-700"}`}>{x.label}</button>
        ))}
      </div>
    </fieldset>
  );
}

type Then = "" | "on_hold" | "lost";
/** After the last attempt (30 Dec 2026): try once more, put it On Hold with a call-back date, or close it. */
const THENS: { key: Then; label: string }[] = [
  { key: "", label: "Try one more time" }, { key: "on_hold", label: "On Hold" }, { key: "lost", label: "Lost - no response" },
];

/** The phone app's after-call sheet on the website: what happened, then always a next step (or why there is none). */
/** `result`: already known (Outreach asked), so it is not asked again. */
export function AfterCallModal({ leadId, result: known = "", onClose, onDone }: { leadId: string; result?: S.CallResult | ""; onClose: () => void; onDone: () => void }) {
  const [lead, setLead] = useState<S.LeadFull | null>(null);
  const [result, setResult] = useState<S.CallResult | "">(known);
  const [step, setStep] = useState<S.NextStep | "">(known === "no_answer" || known === "busy" ? "call" : "");
  const [then, setThen] = useState<Then>("");
  const [at, setAt] = useState(istInput(1, 11));
  const [note, setNote] = useState("");
  const [erp, setErp] = useState("");
  const [jobs, setJobs] = useState("");
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => { S.getLead(leadId).then((l) => { setLead(l); setJobs((x) => x || String(l.jobs_month ?? "")); }).catch((e) => setError(apiError(e, "Could not open the lead."))); }, [leadId]);
  const ends = result === "wrong_number" || result === "not_interested";
  const missed = result === "no_answer" || result === "busy";
  const tries = (lead?.no_answer_count ?? 0) + 1;
  const last = missed && tries >= S.TRIES;
  const lost = last && then === "lost";
  const pickThen = (k: Then) => { setThen(k); setStep("call"); setAt(istInput(k === "on_hold" ? 30 : 1, 11)); };
  const pick = (r: S.CallResult) => { setResult(r); setThen(""); if ((r === "no_answer" || r === "busy") && !step) setStep("call"); };
  const save = async () => {
    if (!result) { setError("Pick what happened."); return; }
    if (!lost && !step && !(ends && reason.trim())) { setError(ends ? "Pick a next step, or say why there is none." : "Pick the next step - a lead always has one."); return; }
    if (!lost && step && !at) { setError("Pick when."); return; }
    setBusy(true); setError(null);
    try {
      await S.afterCall(leadId, {
        kind: "call", result, then: last ? then : "", next_step: lost ? "" : step, when: !lost && step && step !== "demo" ? istToIso(at) : null, note: note.trim(), erp: erp.trim(),
        no_next_reason: step ? "" : reason.trim(), demo: !lost && step === "demo" ? { at: istToIso(at), demo_type: "online" } : null,
        jobs_month: result === "spoke" ? num(jobs) || null : null,
      });
      onDone();
    } catch (e) { setError(say(e)); } finally { setBusy(false); }
  };
  const closed = lead && (lead.stage === "won" || lead.stage === "lost");
  const wa = lead ? waOf(lead.phone) : "";
  return (
    <Modal open onClose={onClose} title="How did the call go?" maxWidth="max-w-xl">
      <div className="space-y-4">
        {lead && <p className="flex items-center gap-2 text-base font-bold text-ink"><Phone className="h-4 w-4 text-brand-600" />{lead.company} <JobsBadge id={lead.id} /></p>}
        {closed ? <p className="text-sm text-slate-600">This lead is closed, so there is nothing to log.</p> : (
          <>
            {!known && <Chips label="What happened *" items={RESULTS} value={result} onPick={pick} />}
            {missed && lead && !last && <p className="text-sm text-slate-600">Attempt {tries} of {S.TRIES}.</p>}
            {last && (
              <div className="space-y-3 rounded-lg bg-amber-50 p-3.5">
                <p className="text-sm font-semibold text-amber-900">{tries} attempts, not reached.{wa && <> <a className="underline" href={wa} target="_blank" rel="noreferrer">Send a WhatsApp</a></>}</p>
                <Chips label="What now?" items={THENS} value={then} onPick={pickThen} />
              </div>
            )}
            {!lost && then !== "on_hold" && <Chips label={ends ? "Next step" : "Next step *"} items={STEPS} value={step} onPick={(k) => setStep(ends && step === k ? "" : k)} />}
            {lost ? null : step ? (
              <div className="space-y-2">
                <Input label={step === "demo" ? "Demo date and time (IST) *" : then === "on_hold" ? "Call back on (IST) *" : "When (IST) *"} type="datetime-local" value={at} onChange={(e) => setAt(e.target.value)} />
                <div className="flex flex-wrap gap-2">
                  {WHENS.map((w) => <Button key={w.days} type="button" size="sm" variant="secondary" onClick={() => setAt(istInput(w.days, 11))}>{w.label}</Button>)}
                </div>
              </div>
            ) : ends && <Input label="Why no next step *" value={reason} onChange={(e) => setReason(e.target.value)} placeholder="Has their own team, not this year" />}
            {result === "spoke" && <Input label="Jobs a month" inputMode="numeric" value={jobs} onChange={(e) => setJobs(e.target.value.replace(/\D/g, ""))} placeholder="200" />}
            <details className="rounded-lg border border-slate-200 px-3.5 py-2">
              <summary className="min-h-8 cursor-pointer py-1 text-sm font-medium text-slate-700">Add a note or details</summary>
              <div className="space-y-4 py-2">
                <TextArea label="Note" value={note} onChange={(e) => setNote(e.target.value)} placeholder="What they said, who decides…" />
                {result === "spoke" && lead && !lead.erp && <ErpPicker value={erp} onChange={setErp} />}
              </div>
            </details>
          </>
        )}
        <ErrorText msg={error} />
        <div className="flex gap-2 border-t border-slate-100 pt-4">
          <Button type="button" variant="secondary" className="flex-1" onClick={onClose}>{closed ? "Close" : "Not now"}</Button>
          {!closed && <Button type="button" className="flex-1" isLoading={busy} disabled={!lead} onClick={() => void save()}>Save</Button>}
        </div>
      </div>
    </Modal>
  );
}
