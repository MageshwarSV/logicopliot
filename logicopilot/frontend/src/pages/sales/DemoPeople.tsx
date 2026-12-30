/** Who at the customer gets a demo's WhatsApp reminder: one or several of the lead's people, ticked by name. Often the
 * owner agrees and the operations team sits in the demo, so with more than one person nobody is ticked for you. */
import { useEffect, useState } from "react";
import { Plus } from "lucide-react";
import * as S from "../../api/sales";
import { Button } from "../../components/ui/Button";
import { Input } from "../../components/ui/Input";
import { apiError, phoneKey } from "./crm";

export function useDemoPeople(leadId: string) {
  const [people, setPeople] = useState<S.DemoPerson[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    let on = true;
    S.reminderPeople(leadId).then((p) => { if (on) setPeople(p); }).catch((e) => { if (on) { setPeople([]); setError(apiError(e, "Could not load the lead's people.")); } });
    return () => { on = false; };
  }, [leadId]);
  return { people, error };
}

export function DemoPeople({ leadId, isNew, value, onChange }: { leadId: string; isNew: boolean; value: S.DemoPerson[]; onChange: (p: S.DemoPerson[]) => void }) {
  const { people, error } = useDemoPeople(leadId);
  const [extra, setExtra] = useState<S.DemoPerson[]>([]);
  const [add, setAdd] = useState<S.DemoPerson | null>(null);
  // the only person of a new demo is ticked; of several, the person who books chooses
  useEffect(() => { if (isNew && people?.length === 1) onChange([people[0]]); }, [people]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!people) return <p className="text-sm text-slate-500">Loading the lead's people…</p>;
  const on = new Set(value.map((p) => phoneKey(p.phone)));
  const seen = new Set<string>();
  const all = [...people, ...value, ...extra].filter((p) => { const k = phoneKey(p.phone); return !seen.has(k) && !!seen.add(k); });
  const toggle = (p: S.DemoPerson) => onChange(on.has(phoneKey(p.phone)) ? value.filter((v) => phoneKey(v.phone) !== phoneKey(p.phone)) : [...value, { name: p.name, phone: p.phone }]);
  const ready = add && add.name.trim() && phoneKey(add.phone).length === 10;
  return (
    <div className="space-y-2">
      <p className="text-sm text-slate-600">Who gets it? Tick one or more.</p>
      {error && <p className="text-sm text-rose-700">{error}</p>}
      {all.map((p) => (
        <label key={phoneKey(p.phone)} className={`flex min-h-12 items-center gap-3 rounded-lg border px-3 py-2 ${on.has(phoneKey(p.phone)) ? "border-brand-500 bg-brand-50" : "border-slate-200"}`}>
          <input type="checkbox" className="h-5 w-5 shrink-0" checked={on.has(phoneKey(p.phone))} onChange={() => toggle(p)} />
          <span className="min-w-0"><span className="block text-sm font-semibold text-ink">{p.name || "No name"}{p.role ? <span className="font-normal text-slate-500"> · {p.role}</span> : null}</span>
            <span className="block text-sm text-slate-600">{p.phone}</span></span>
        </label>))}
      {add ? (
        <div className="grid gap-3 rounded-lg border border-slate-200 p-3 sm:grid-cols-2">
          <Input label="Name" value={add.name} onChange={(e) => setAdd({ ...add, name: e.target.value })} />
          <Input label="WhatsApp number" inputMode="tel" value={add.phone} onChange={(e) => setAdd({ ...add, phone: e.target.value })} />
          <div className="flex gap-2 sm:col-span-2">
            <Button type="button" size="sm" disabled={!ready} onClick={() => { const p = { name: add.name.trim(), phone: add.phone.trim() }; setExtra([...extra, p]); if (!on.has(phoneKey(p.phone))) onChange([...value, p]); setAdd(null); }}>Add</Button>
            <Button type="button" size="sm" variant="secondary" onClick={() => setAdd(null)}>Cancel</Button>
          </div>
        </div>
      ) : <Button type="button" size="sm" variant="secondary" onClick={() => setAdd({ name: "", phone: "" })}><span className="inline-flex items-center gap-1"><Plus className="h-4 w-4" />Another person</span></Button>}
    </div>
  );
}
