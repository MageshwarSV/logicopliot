/** SaaS Admin > Platform Settings > Design System: every approved building block, live, as the
 *  reference for anyone building or changing a page (docs/knowledge/design/design-system.md). */
import { useEffect, useState, type ReactNode } from "react";
import {
  AlertTriangle, CheckCircle2, Copy, Download, FileText, Inbox, Layers, Plane, PlaneLanding, Plus,
  Check, Palette, Search, Ship, ShipWheel, Sparkles, Users,
} from "lucide-react";
import { getPortalThemes, savePortalThemes, type PortalThemes } from "../../api/portalThemes";
import { setPortalThemes } from "../../utils/portal";
import { AppShell } from "../../components/AppShell";
import { BrandLogo } from "../../components/BrandLogo";
import { Button } from "../../components/ui/Button";
import { Card, StatCard } from "../../components/ui/Card";
import { DataTable } from "../../components/ui/DataTable";
import { EmptyState } from "../../components/ui/EmptyState";
import { DateRangeFilter, FilterBar, FilterField, FilterSelect } from "../../components/ui/FilterBar";
import { Input, Select } from "../../components/ui/Input";
import { Modal } from "../../components/ui/Modal";
import { SectionHeading } from "../../components/ui/SectionHeading";
import { Pill, StatusBadge } from "../../components/ui/StatusBadge";
import { Tabs } from "../../components/ui/Tabs";
import { presetRange } from "../../utils/dateRanges";

function Block({ title, code, children }: { title: string; code: string; children: ReactNode }) {
  return (
    <Card className="p-6">
      <SectionHeading title={title} actions={<code className="rounded-md bg-slate-100 px-2 py-0.5 text-xs text-slate-600">{code}</code>} className="mb-4" />
      {children}
    </Card>
  );
}

const Swatch = ({ cls, name, hex }: { cls: string; name: string; hex: string }) => (
  <div className="flex items-center gap-3">
    <span className={`h-10 w-10 shrink-0 rounded-lg border border-slate-200 ${cls}`} />
    <span className="text-sm"><span className="block font-medium text-ink">{name}</span><span className="text-xs text-slate-500">{hex}</span></span>
  </div>
);

const ROWS = [
  { job: "JOB-75E434", bl: "4720797358", status: "In Review", who: "Neelavathy" },
  { job: "JOB-FBB415", bl: "4720797552", status: "ERP Submitted", who: "Vinoth" },
  { job: "JOB-61F814", bl: "45T0523243", status: "ERP Failed", who: "Unassigned" },
  { job: "JOB-29052F", bl: "618-22314455", status: "Duplicate", who: "Ajay" },
];

/** SaaS Admin: the sidebar colour of each portal. Everyone in a portal sees the same colour. */
function PortalColours() {
  const [data, setData] = useState<PortalThemes | null>(null);
  const [draft, setDraft] = useState<Record<string, string>>({});
  const [msg, setMsg] = useState("");
  const [saving, setSaving] = useState(false);
  useEffect(() => { getPortalThemes().then((d) => { setData(d); setDraft(d.themes); }).catch(() => setMsg("Could not load the portal colours.")); }, []);
  if (!data) return <p className="text-sm text-slate-500">{msg || "Loading..."}</p>;
  const changed = Object.keys(draft).some((k) => draft[k] !== data.themes[k]);
  const save = async () => {
    setSaving(true); setMsg("");
    try {
      const d = await savePortalThemes(draft);
      setData(d); setDraft(d.themes); setPortalThemes(d.themes);
      setMsg("Saved - every portal's sidebar now shows its colour.");
    } catch {
      setMsg("Could not save the colours.");
    } finally {
      setSaving(false);
    }
  };
  return (
    <div className="grid gap-3">
      {Object.entries(data.portals).map(([key, name]) => (
        <div key={key} className="flex flex-wrap items-center gap-3 rounded-lg border border-slate-200 px-3 py-2.5">
          <span className="h-8 w-8 shrink-0 rounded-lg" style={{ background: draft[key] }} />
          <span className="w-40 text-sm font-medium text-ink">{name}</span>
          <div className="flex flex-wrap gap-1.5">
            {Object.entries(data.palette).map(([label, hex]) => (
              <button key={hex} type="button" title={label} aria-label={`${name}: ${label}`} onClick={() => setDraft({ ...draft, [key]: hex })}
                className={`flex h-7 w-7 items-center justify-center rounded-md ring-offset-2 ${draft[key] === hex ? "ring-2 ring-brand-600" : ""}`} style={{ background: hex }}>
                {draft[key] === hex && <Check className="h-4 w-4 text-white" />}
              </button>
            ))}
          </div>
          {draft[key] !== data.defaults[key] && (
            <button type="button" className="text-xs font-medium text-brand-600 hover:text-brand-700" onClick={() => setDraft({ ...draft, [key]: data.defaults[key] })}>Default</button>
          )}
        </div>
      ))}
      <div className="flex items-center gap-3">
        <Button onClick={save} isLoading={saving} disabled={!changed}>Save colours</Button>
        {msg && <span className="text-sm text-slate-600">{msg}</span>}
      </div>
    </div>
  );
}

export function DesignSystemPage() {
  const [tab, setTab] = useState("all");
  const [r] = useState(() => presetRange("this_month")!);
  const [dates, setDates] = useState({ from: r[0], to: r[1], preset: "this_month" });
  const [modal, setModal] = useState(false);

  return (
    <AppShell title="Brand & Appearance" subtitle="The approved building blocks. Every page is made from these - see Knowledge Hub > Design System for the rules.">
      <div className="grid gap-6">
        <Block title="Portal menu colours" code="SaaS Admin setting · /portal-themes">
          <p className="mb-4 flex items-center gap-2 text-sm text-slate-600"><Palette className="h-4 w-4 text-brand-600" /> The sidebar colour of each portal. Everyone in a portal sees the same colour; users and customers cannot change it.</p>
          <PortalColours />
        </Block>

        <Block title="Logo" code="BrandLogo · src/brand.ts">
          <div className="flex flex-wrap items-center gap-8">
            <BrandLogo size={44} />
            <span className="rounded-xl bg-portal-tenant px-5 py-4"><BrandLogo dark size={30} sub="Tenant Admin" /></span>
          </div>
        </Block>

        <Block title="Colours" code="index.css @theme">
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <Swatch cls="bg-brand-600" name="Primary - brand-600" hex="#2C65EB" />
            <Swatch cls="bg-cyan-500" name="Technology accent - cyan-500" hex="#5BC5E4" />
            <Swatch cls="bg-accent-500" name="Highlight - accent-500" hex="#F09035" />
            <Swatch cls="bg-ink" name="Headings - ink" hex="#09153A" />
            <Swatch cls="bg-sun-500" name="Growth highlight - sun-500" hex="#F6C549" />
            <Swatch cls="bg-emerald-600" name="Success - emerald-600" hex="#059669" />
            <Swatch cls="bg-amber-500" name="Warning - amber" hex="#F59E0B" />
            <Swatch cls="bg-rose-600" name="Error - rose-600" hex="#E11D48" />
            <Swatch cls="bg-violet-600" name="Info - violet-600" hex="#7C3AED" />
          </div>
          <p className="mb-3 mt-6 text-xs font-medium text-slate-600">Default portal sidebar colours (change them above)</p>
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <Swatch cls="bg-portal-saas" name="SaaS Admin" hex="Brand Blue" />
            <Swatch cls="bg-portal-tenant" name="Tenant Admin" hex="Dark Navy" />
            <Swatch cls="bg-portal-operations" name="Operations" hex="Cargora Navy" />
            <Swatch cls="bg-portal-finance" name="Finance" hex="Green" />
            <Swatch cls="bg-portal-support" name="Support" hex="Slate Blue" />
            <Swatch cls="bg-portal-product" name="Product / Skill Studio" hex="Purple" />
            <Swatch cls="bg-portal-sales" name="Sales" hex="Orange" />
          </div>
        </Block>

        <Block title="Typography - Inter" code="text-2xl font-bold text-ink ...">
          <div className="grid gap-2">
            <p className="text-2xl font-bold text-ink">Page title - 24 bold</p>
            <p className="text-base font-semibold text-ink">Section heading - 16 semibold</p>
            <p className="text-sm text-slate-700">Body text - 14 regular. Every shipment, from email to ERP.</p>
            <p className="text-xs font-medium text-slate-600">Label above a field - 12 medium</p>
            <p className="text-xs text-slate-500">Help text - 12 regular</p>
          </div>
        </Block>

        <Block title="Buttons" code="ui/Button variant size">
          <div className="flex flex-wrap items-center gap-3">
            <Button><Plus className="h-4 w-4" /> Primary</Button>
            <Button variant="secondary"><Download className="h-4 w-4" /> Secondary</Button>
            <Button variant="ghost">Ghost</Button>
            <Button variant="danger">Danger</Button>
            <Button variant="accent"><Sparkles className="h-4 w-4" /> Highlight (once per page)</Button>
            <Button size="sm">Small</Button>
            <Button isLoading>Saving</Button>
          </div>
        </Block>

        <Block title="Number boxes" code="ui/Card StatCard tinted tone icon">
          <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
            <StatCard tinted tone="brand" icon={<FileText className="h-5 w-5" />} label="New Jobs" value={87} />
            <StatCard tinted tone="emerald" icon={<CheckCircle2 className="h-5 w-5" />} label="ERP Submitted" value={668} />
            <StatCard tinted tone="rose" icon={<AlertTriangle className="h-5 w-5" />} label="ERP Failed" value={13} />
            <StatCard tinted tone="violet" icon={<Layers className="h-5 w-5" />} label="Duplicate Jobs" value={0} />
          </div>
        </Block>

        <Block title="Tabs" code="ui/Tabs">
          <Tabs value={tab} onChange={setTab} items={[
            { key: "all", label: "All", count: 87 },
            { key: "ai", label: "Air Import", icon: <PlaneLanding className="h-4 w-4" /> },
            { key: "ae", label: "Air Export", icon: <Plane className="h-4 w-4" /> },
            { key: "si", label: "Sea Import", icon: <Ship className="h-4 w-4" /> },
            { key: "se", label: "Sea Export", icon: <ShipWheel className="h-4 w-4" /> },
          ]} />
        </Block>

        <Block title="Filter bar" code="ui/FilterBar · DateRangeFilter · FilterField">
          <FilterBar onReset={() => setDates({ from: r[0], to: r[1], preset: "this_month" })}>
            <DateRangeFilter from={dates.from} to={dates.to} preset={dates.preset} onChange={(from, to, preset) => setDates({ from, to, preset })} />
            <FilterField label="Customer"><FilterSelect><option>All customers</option></FilterSelect></FilterField>
            <FilterField label="ERP Branch"><FilterSelect><option>All branches</option></FilterSelect></FilterField>
            <FilterField label="Assigned To"><FilterSelect><option>All assignees</option></FilterSelect></FilterField>
          </FilterBar>
        </Block>

        <Block title="Table and status badges" code="ui/DataTable · ui/StatusBadge">
          <div className="overflow-hidden rounded-xl border border-slate-200">
            <DataTable headClassName="bg-slate-50" rows={ROWS} keyFor={(x) => x.job} columns={[
              { header: "Job No", render: (x) => <span className="font-semibold text-ink">{x.job}</span> },
              { header: "BL / HAWB", render: (x) => x.bl },
              { header: "Status", render: (x) => <StatusBadge status={x.status} /> },
              { header: "Assigned To", render: (x) => x.who },
            ]} />
          </div>
          <div className="mt-4 flex flex-wrap gap-2">
            {["Draft", "In Review", "Approved", "ERP Submitted", "ERP Failed", "Duplicate", "Missing documents"].map((s) => <StatusBadge key={s} status={s} />)}
            <Pill tone="brand">Pill: brand</Pill>
          </div>
        </Block>

        <Block title="Section heading" code="ui/SectionHeading">
          <SectionHeading icon={<Users />} title="Clients - most typed by hand first" actions={<Button size="sm" variant="secondary">Export</Button>} />
        </Block>

        <Block title="Form fields" code="ui/Input · ui/Select">
          <div className="grid max-w-2xl gap-4 sm:grid-cols-2">
            <Input label="Full name" placeholder="Jane Doe" />
            <Select label="Role"><option>Gate Keeper 1 (Operator)</option><option>Gate Keeper 2</option><option>Manager</option></Select>
            <Input label="Email" error="Enter a valid email address." defaultValue="jane@" />
            <Input label="Search" placeholder="Job No or BL / HAWB" trailingAdornment={<Search className="h-4 w-4 text-slate-400" />} />
          </div>
        </Block>

        <Block title="Empty state" code="ui/EmptyState">
          <EmptyState icon={<Inbox />} title="No jobs yet" text="Jobs appear here as soon as a mail arrives or someone presses New Job." action={<Button size="sm"><Plus className="h-4 w-4" /> New Job</Button>} />
        </Block>

        <Block title="Pop-up" code="ui/Modal">
          <Button variant="secondary" onClick={() => setModal(true)}><Copy className="h-4 w-4" /> Open a pop-up</Button>
          <Modal open={modal} onClose={() => setModal(false)} title="Delete this user?">
            <p className="text-sm text-slate-700">They will no longer be able to sign in. Jobs they worked on stay as they are.</p>
            <div className="mt-6 flex justify-end gap-2">
              <Button variant="secondary" onClick={() => setModal(false)}>Cancel</Button>
              <Button variant="danger" onClick={() => setModal(false)}>Delete</Button>
            </div>
          </Modal>
        </Block>

        <Block title="Icons - Lucide" code="lucide-react · 16 / 20 px">
          <div className="flex flex-wrap items-center gap-5 text-slate-700">
            {[FileText, CheckCircle2, AlertTriangle, Layers, Users, Plane, Ship, Search, Download, Plus].map((I, i) => <I key={i} className="h-5 w-5" strokeWidth={1.75} />)}
          </div>
        </Block>
      </div>
    </AppShell>
  );
}
