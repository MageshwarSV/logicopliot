/** Demos to come, big and bright so that none is missed (30 Dec 2026, Senthil): the next one as a card with the time in
 * large type, on the demo day in orange with the minutes counted down; the others as rows with their date in a block.
 * Invite opens the person's own WhatsApp or mail app with the message written - they press Send. */
import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { BellRing, Mail, MapPin, MessageCircle, Phone, Send, User, Users, Video } from "lucide-react";
import * as S from "../../api/sales";
import { Button } from "../../components/ui/Button";
import { Input } from "../../components/ui/Input";
import { Modal } from "../../components/ui/Modal";
import { useDemoPeople } from "./DemoPeople";
import { Company, JobsBadge, ErrorText, apiError, numbersOf, phoneKey, telOf, useSales, waOf } from "./crm";

const TZ = "Asia/Kolkata";
const fmt = (o: Intl.DateTimeFormatOptions, locale = "en-GB") => new Intl.DateTimeFormat(locale, { timeZone: TZ, ...o });
const TIME = fmt({ hour: "numeric", minute: "2-digit", hour12: true }, "en-US");
const LONG = fmt({ weekday: "long", day: "numeric", month: "short" });
const DAY = fmt({ year: "numeric", month: "2-digit", day: "2-digit" }, "en-CA");
const WD = fmt({ weekday: "short" }), DD = fmt({ day: "numeric" }), MM = fmt({ month: "short" });
const isLink = (s: string) => /^https?:\/\//i.test(s.trim());

/** Whole days from today (IST) to that moment. */
export const daysTo = (at: string) => Math.round((Date.parse(DAY.format(new Date(at))) - Date.parse(DAY.format(new Date()))) / 86400000);
function inWords(at: string): string {
  const days = daysTo(at);
  if (days === 1) return "Tomorrow";
  if (days > 1) return `In ${days} days`;
  const min = Math.ceil((new Date(at).getTime() - Date.now()) / 60000);
  if (min <= 0) return "Now";
  if (min < 60) return `In ${min} minute${min === 1 ? "" : "s"}`;
  return `In ${Math.floor(min / 60)} h ${min % 60} min`;
}
function useMinute() {
  const [, tick] = useState(0);
  useEffect(() => { const t = setInterval(() => tick((n) => n + 1), 20000); return () => clearInterval(t); }, []);
}
const NO_LINK = "No meeting link yet";
const BTN = "inline-flex min-h-11 items-center justify-center gap-1.5 rounded-lg px-2 text-sm font-bold";

/** The next demo. On its day it is orange. */
export function NextDemo({ demo: d, onInvite }: { demo: S.Demo; onInvite: (d: S.Demo) => void }) {
  useMinute();
  const joins = useSales().me?.join_name;
  const today = daysTo(d.at) <= 0;
  const at = new Date(d.at);
  const online = d.demo_type === "online";
  const joinable = online && isLink(d.place);
  const place = online ? (joinable ? "" : NO_LINK) : d.place || "At their office";
  const tel = d.phone ? telOf(d.phone) : "";
  return (
    <section aria-label="Next demo" className={`rounded-2xl p-5 text-white shadow-sm ${today ? "bg-orange-700" : "bg-cyan-800"}`}>
      <p className="flex items-center justify-between gap-3 text-sm font-medium">{today ? "Demo today" : "Next demo"}
        <span className={`rounded-lg bg-white px-2.5 py-1 text-sm font-bold ${today ? "text-orange-800" : "text-cyan-800"}`}>{inWords(d.at)}</span></p>
      <div className="md:flex md:items-end md:justify-between md:gap-6">
        <div className="min-w-0">
          <p className="mt-2 text-4xl font-bold tabular-nums sm:text-5xl">{TIME.format(at)}</p>
          <p className="mt-1 text-lg font-semibold">{LONG.format(at)}</p>
          <Link to={`/sales/lead/${d.lead_id}`} className="mt-3 block text-xl font-bold hover:underline">{d.company} <JobsBadge id={d.lead_id} /></Link>
          <ul className="mt-2 space-y-1 text-sm">
            <li className="flex items-start gap-2"><User className="mt-0.5 h-4 w-4 shrink-0" /><span>Demo by <b>{d.with_name || "nobody yet"}</b>{joins && joins !== d.with_name ? `, ${joins} joins` : ""}</span></li>
            {(d.attendees || d.contact_name) && <li className="flex items-start gap-2"><Users className="mt-0.5 h-4 w-4 shrink-0" /><span>{d.attendees || d.contact_name}</span></li>}
            <li className="flex items-start gap-2">{online ? <Video className="mt-0.5 h-4 w-4 shrink-0" /> : <MapPin className="mt-0.5 h-4 w-4 shrink-0" />}
              <span>{online ? "Online" : place}{online && place && <b className="ml-1.5 rounded bg-white px-1.5 py-0.5 text-rose-700">{place}</b>}</span></li>
            {!!d.remind?.length && <li className="flex items-start gap-2"><BellRing className="mt-0.5 h-4 w-4 shrink-0" /><span>WhatsApp to {d.remind.map((p) => p.name || p.phone).join(", ")} 1 hour before</span></li>}
          </ul>
        </div>
        <div className="mt-4 grid auto-cols-fr grid-flow-col gap-2 md:w-96">
          {joinable && <a href={d.place.trim()} target="_blank" rel="noreferrer" className={`${BTN} ${today ? "bg-white text-orange-800" : "bg-accent-500 text-ink"}`}><Video className="h-4 w-4" />Join</a>}
          {tel && <a href={tel} data-lead={d.lead_id} className={`${BTN} ${today ? "bg-ink text-white" : "bg-white text-cyan-800"}`}><Phone className="h-4 w-4" />Call</a>}
          <button type="button" onClick={() => onInvite(d)} className={`${BTN} border border-white/60 text-white hover:bg-white/10`}><Send className="h-4 w-4" />Invite</button>
        </div>
      </div>
    </section>
  );
}

/** The demos after the next one. */
export function DemoRows({ demos, onInvite }: { demos: S.Demo[]; onInvite: (d: S.Demo) => void }) {
  return (
    <ul className="space-y-2.5">
      {demos.map((d) => {
        const at = new Date(d.at);
        const online = d.demo_type === "online";
        return (
          <li key={d.id} className="flex items-stretch overflow-hidden rounded-xl border border-slate-200 bg-white">
            <Link to={`/sales/lead/${d.lead_id}`} className="flex min-w-0 flex-1 hover:bg-slate-50">
              <span className="grid w-18 shrink-0 content-center bg-cyan-100 py-2.5 text-center text-sm font-medium text-cyan-900">
                {WD.format(at)}<b className="text-2xl leading-tight">{DD.format(at)}</b>{MM.format(at)}</span>
              <span className="min-w-0 flex-1 px-3 py-2.5">
                <span className="block text-lg font-bold leading-tight text-ink">{TIME.format(at)}</span>
                <Company id={d.lead_id} name={d.company} className="font-semibold text-ink" />
                <span className="block truncate text-xs text-slate-600">By {d.with_name || "nobody yet"} · {online ? "Online" : "At their office"}</span>
                {online && !isLink(d.place) && <span className="block text-xs font-semibold text-rose-600">{NO_LINK}</span>}
              </span>
            </Link>
            <button type="button" onClick={() => onInvite(d)} aria-label={`Invite ${d.company}`} className="grid w-12 shrink-0 place-items-center text-brand-600 hover:bg-slate-50"><Send className="h-5 w-5" /></button>
          </li>
        );
      })}
    </ul>
  );
}

/** What the customer gets. */
function inviteText(d: S.Demo, call: string): string {
  const at = new Date(d.at);
  const where = d.demo_type === "online" ? (isLink(d.place) ? `Join here: ${d.place.trim()}` : "") : d.place ? `Place: ${d.place}` : "";
  return [`Hello${d.contact_name ? ` ${d.contact_name}` : ""},`, "",
    `Your Cargora AI demo is on ${LONG.format(at)} at ${TIME.format(at)} (IST).`, ...(where ? [where] : []), "",
    `To change the time, please call ${call}.`, "", "Regards,", "Cargora AI team"].join("\n");
}

export function InviteModal({ demo: d, onClose, onDone }: { demo: S.Demo; onClose: () => void; onDone: () => void }) {
  const [phone, setPhone] = useState(numbersOf(d.phone ?? "").length > 1 ? "" : d.phone ?? "")
  const { people } = useDemoPeople(d.lead_id);;
  const [email, setEmail] = useState(d.email ?? "");
  const { me } = useSales();
  const [text, setText] = useState(() => inviteText(d, [me?.contact_name || "Viswa", me?.contact_phone].filter(Boolean).join(": ")));
  const [error, setError] = useState<string | null>(null);
  const wa = waOf(phone);
  const mailOk = /^[^@\s,;?&]+@[^@\s,;?&]+\.[^@\s,;?&]+$/.test(email.trim());
  const open = (via: "whatsapp" | "email") => {
    // opened straight from the tap: the iPhone blocks a window opened after a wait
    if (via === "whatsapp") window.open(`${wa}?text=${encodeURIComponent(text)}`, "_blank", "noopener");
    else window.location.href = `mailto:${email.trim()}?subject=${encodeURIComponent(`Cargora AI demo - ${LONG.format(new Date(d.at))}, ${TIME.format(new Date(d.at))}`)}&body=${encodeURIComponent(text)}`;
    S.noteInvite(d.id, via, via === "whatsapp" ? phone : email.trim()).then(onDone).catch((e) => setError(apiError(e, "The invite opened, but was not noted on the lead.")));
  };
  return (
    <Modal open onClose={onClose} title={`Invite - ${d.company ?? ""}`} maxWidth="max-w-xl">
      <div className="space-y-4">
        {d.demo_type === "online" && !isLink(d.place) && <p className="rounded-lg bg-rose-50 px-3.5 py-2.5 text-sm text-rose-700">This demo has no meeting link yet. Add it in the demo's details first.</p>}
        <label className="block text-sm font-medium text-slate-700">Message
          <textarea rows={10} value={text} onChange={(e) => setText(e.target.value)} className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-base text-ink sm:text-sm" /></label>
        {(people?.length ?? 0) > 1 && (
          <div className="flex flex-wrap gap-2" role="group" aria-label="Who gets the invite">
            <span className="w-full text-sm text-slate-600">Who is this for?</span>
            {people!.map((p) => (
              <button key={p.phone} type="button" aria-pressed={phoneKey(p.phone) === phoneKey(phone)}
                onClick={() => { setPhone(p.phone); setText((t) => t.replace(/^Hello[^,\n]*,/, () => `Hello${p.name ? ` ${p.name}` : ""},`)); }}
                className={`min-h-11 rounded-lg border px-3 py-1.5 text-left text-sm font-medium ${phoneKey(p.phone) === phoneKey(phone) ? "border-brand-600 bg-brand-600 text-white" : "border-slate-300 bg-white text-ink hover:bg-slate-50"}`}>{p.name || p.phone}</button>))}
          </div>)}
        <div className="flex items-end gap-2">
          <div className="min-w-0 flex-1"><Input label="Mobile number" inputMode="tel" value={phone} onChange={(e) => setPhone(e.target.value)} /></div>
          <Button type="button" className="w-32 shrink-0" disabled={!wa} onClick={() => open("whatsapp")}><span className="inline-flex items-center gap-1.5"><MessageCircle className="h-4 w-4" />WhatsApp</span></Button>
        </div>
        <div className="flex items-end gap-2">
          <div className="min-w-0 flex-1"><Input label="Email" type="email" value={email} onChange={(e) => setEmail(e.target.value)} /></div>
          <Button type="button" className="w-32 shrink-0" disabled={!mailOk} onClick={() => open("email")}><span className="inline-flex items-center gap-1.5"><Mail className="h-4 w-4" />Email</span></Button>
        </div>
        <p className="text-xs text-slate-500">Opens your own WhatsApp or mail app with this message. Press Send there.</p>
        <ErrorText msg={error} />
      </div>
    </Modal>
  );
}
