/** Sales > Outreach (2026-12-23, the phone app's "Final Menu & Goals" 4 on the website): generate more
 * opportunities. A big + Add New Lead, today's batch of never-called New leads (Ready ERP first; Skip puts one back
 * for the team), hot / warm leads going cold, and every New lead. Introduce Cargora, ask the ERP and the jobs a
 * month, book a demo with the interested ones. Backend GET /sales/today (+ the pick's skip). */
import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { MessageCircle, Phone, Plus, SkipForward, Snowflake, Sparkles } from "lucide-react";
import * as S from "../../api/sales";
import { Button } from "../../components/ui/Button";
import { Card } from "../../components/ui/Card";
import { DataTable } from "../../components/ui/DataTable";
import { Company, ErpPill, ErrorText, FIT_LABEL, Section, apiError, edgeOf, telOf, useLoad, waOf } from "./crm";
import { LeadFormModal } from "./LeadsPage";
import { OutreachCalls } from "./OutreachCalls";
import { isPhone } from "./PhoneApp";
import { lastContact } from "./leadParts";

type Row = S.Lead & { pick_id?: string; cold_days?: number | null };
const stop = (e: { stopPropagation: () => void }) => e.stopPropagation();
const link = "inline-flex items-center gap-1 rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50";

/** A phone gets the simple calling screen; a computer the full lists. */
export function OutreachPage() {
  return isPhone() ? <OutreachCalls /> : <OutreachLists />;
}

function OutreachLists() {
  const nav = useNavigate();
  const { data, error, setData } = useLoad(S.getToday);
  const [adding, setAdding] = useState(false);
  const [skipping, setSkipping] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const skip = async (pickId: string) => {
    setSkipping(pickId); setMsg(null);
    try { setData(await S.skipPick(pickId)); } catch (e) { setMsg(apiError(e, "Could not skip.")); } finally { setSkipping(null); }
  };
  const company = (l: Row) => (
    <div>
      <Company id={l.id} name={l.company} className="font-medium text-ink" />
      <div className="text-xs text-slate-500">{[l.contact_name, l.area || l.city].filter(Boolean).join(" · ")}</div>
    </div>
  );
  const erp = (l: Row) => (l.erp ? <ErpPill erp={`${l.erp}${l.erp_fit !== "unknown" ? ` · ${FIT_LABEL[l.erp_fit]}` : ""}`} fit={l.erp_fit} /> : <span className="text-slate-400">Ask</span>);
  const reach = (l: Row) => (
    <>
      {l.phone && <a href={telOf(l.phone)} data-lead={l.id} className={link}><Phone className="h-3.5 w-3.5" />Call</a>}
      {waOf(l.phone) && <a href={waOf(l.phone)} target="_blank" rel="noreferrer" className={link}><MessageCircle className="h-3.5 w-3.5" />WhatsApp</a>}
    </>
  );

  return (
    <div className="space-y-5">
      <Card className={`flex flex-wrap items-center justify-between gap-4 p-5 ${edgeOf("accent")}`}>
        <div>
          <p className="text-lg font-bold text-ink">Find the next customer</p>
          <p className="text-sm text-slate-600">Introduce Cargora, ask their ERP and jobs a month, and book a demo with the interested ones.</p>
        </div>
        <Button onClick={() => setAdding(true)}><span className="inline-flex items-center gap-2"><Plus className="h-5 w-5" />Add New Lead</span></Button>
      </Card>
      <ErrorText msg={error ?? msg} />

      <Section icon={<Sparkles />} title={data ? `New leads to call today · ${data.new_batch.done} of ${data.new_batch.target} done` : "New leads to call today"}
        actions={<Link to="/sales/leads?stage=new" className="text-sm font-medium text-brand-700 hover:underline">All New leads</Link>}>
        {data && (
          <DataTable<Row> rows={data.new_leads} keyFor={(l) => l.pick_id ?? l.id} onRowClick={(l) => nav(`/sales/lead/${l.id}`)}
            emptyMessage={data.new_batch.target && data.new_batch.done >= data.new_batch.target
              ? `All ${data.new_batch.target} new leads called today - a fresh batch comes tomorrow.` : "No new lead to call - add one, or import a list."}
            columns={[
              { header: "Company", render: company },
              { header: "ERP", render: erp },
              { header: "Jobs / month", render: (l) => (l.jobs_month ? l.jobs_month.toLocaleString("en-IN") : <span className="text-slate-400">Ask</span>) },
              { header: "Why", render: (l) => <span className="text-xs text-slate-600">{[...l.why, "Never called"].join(" · ")}</span> },
              { header: "", className: "text-right", render: (l) => (
                <span className="inline-flex gap-2" onClick={stop}>
                  {reach(l)}
                  {l.pick_id && <Button size="sm" variant="secondary" isLoading={skipping === l.pick_id} onClick={() => void skip(l.pick_id!)}>
                    <span className="inline-flex items-center gap-1"><SkipForward className="h-3.5 w-3.5" />Skip</span></Button>}
                </span>) },
            ]} />
        )}
        <p className="mt-2 text-xs text-slate-500">Ready-ERP leads come first. How many a day is set per person under Team. Log the call on the lead.</p>
      </Section>

      <Section icon={<Snowflake />} title={data && data.counts.cold > data.cold.length ? `Going cold · best ${data.cold.length} of ${data.counts.cold}` : "Going cold"}>
        {data && (
          <DataTable<Row> rows={data.cold} keyFor={(l) => l.id} onRowClick={(l) => nav(`/sales/lead/${l.id}`)}
            emptyMessage="No hot or warm lead going cold."
            columns={[
              { header: "Company", render: company },
              { header: "ERP", render: erp },
              { header: "Last spoke", render: (l) => (l.cold_days != null ? `${l.cold_days} days ago` : lastContact(l.last_contact_at)) },
              { header: "", className: "text-right", render: (l) => <span className="inline-flex gap-2" onClick={stop}>{reach(l)}</span> },
            ]} />
        )}
      </Section>

      {adding && <LeadFormModal onClose={() => setAdding(false)} onSaved={(id) => nav(`/sales/lead/${id}`)} />}
    </div>
  );
}
