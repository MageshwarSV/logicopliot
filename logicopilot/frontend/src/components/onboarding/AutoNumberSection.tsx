import { useEffect, useState } from "react";
import { Hash } from "lucide-react";
import { addAutoNumber, changeAutoNumber, deleteAutoNumber, listAutoNumbers, type AutoNumberInput, type AutoNumberSeries } from "../../api/autoNumbers";
import { apiError, type LiveGroup } from "../../api/onboardingTemplate";
import { Alert } from "../ui/Alert";
import { Button } from "../ui/Button";
import { Card } from "../ui/Card";
import { DataTable, type Column } from "../ui/DataTable";
import { Input, Select } from "../ui/Input";
import { SectionHeading } from "../ui/SectionHeading";
import { Toggle } from "../ui/Toggle";

const EMPTY: AutoNumberInput = {
  field_label: "", by_label: "", by_value: "", prefix: "", pad_width: 0, next_no: 1, only_when_empty: true, is_active: false,
};

/** Template Settings > Auto number: a field no document prints gets the next number of its own series,
 *  per value of another field (Branch). Every series starts switched off. */
export function AutoNumberSection({ group }: { group: LiveGroup }) {
  const [rows, setRows] = useState<AutoNumberSeries[]>([]);
  const [form, setForm] = useState<AutoNumberInput>(EMPTY);
  const [editing, setEditing] = useState<string | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  // Fields that hold one value per job, under the name the operator sees.
  const fields = [
    ...group.documents.flatMap((d) => d.marks.filter((m) => !m.is_multi_value)),
    ...(group.custom_fields ?? []).filter((c) => !c.per_row && !c.multi_value_from_document),
  ];
  const shown = new Map(fields.map((f) => [f.label_name, f.display_label || f.label_name]));
  const options = [...shown].sort((a, b) => a[1].localeCompare(b[1]));
  // A box on a document can carry a closed list too, though the shared Mark type does not name it.
  const byField = fields.find((f) => f.label_name === form.by_label) as { fixed_options?: string[] | null } | undefined;
  const byOptions = byField?.fixed_options ?? null;

  const load = () => listAutoNumbers(group.id).then(setRows).catch((e) => setError(apiError(e, "Could not load the series.")));
  useEffect(() => { void load(); /* eslint-disable-next-line react-hooks/exhaustive-deps */ }, [group.id]);

  async function run(fn: () => Promise<void>) {
    setBusy(true);
    setError("");
    try {
      await fn();
      await load();
      return true;
    } catch (e) {
      setError(apiError(e, "Could not save."));
      return false;
    } finally {
      setBusy(false);
    }
  }
  const set = (change: Partial<AutoNumberInput>) => setForm((f) => ({ ...f, ...change }));
  const bodyOf = ({ field_label, by_label, by_value, prefix, pad_width, next_no, only_when_empty, is_active }: AutoNumberSeries): AutoNumberInput =>
    ({ field_label, by_label, by_value, prefix, pad_width, next_no, only_when_empty, is_active });
  const close = () => { setEditing(null); setForm(EMPTY); };
  async function save() {
    const id = editing;
    if (await run(() => (id ? changeAutoNumber(id, form) : addAutoNumber(group.id, form)))) close();
  }

  const columns: Column<AutoNumberSeries>[] = [
    { header: "Field", render: (s) => shown.get(s.field_label) ?? s.field_label },
    { header: "For", render: (s) => (s.by_label ? `${shown.get(s.by_label) ?? s.by_label}: ${s.by_value}` : "Every job") },
    { header: "Next number", render: (s) => <span className="font-semibold tabular-nums">{s.next_text}</span> },
    { header: "Given", render: (s) => <span className="tabular-nums">{s.given}</span> },
    { header: "When", render: (s) => (s.only_when_empty ? "Only when empty" : "Always") },
    {
      header: "On", render: (s) => (
        <Toggle checked={s.is_active} disabled={busy} label={`Auto number for ${s.by_value || "every job"}`}
          onChange={() => void run(() => changeAutoNumber(s.id, { ...bodyOf(s), is_active: !s.is_active }))} />
      ),
    },
    {
      header: "Actions", render: (s) => (
        <div className="flex gap-1">
          <Button size="sm" variant="ghost" disabled={busy} onClick={() => { setEditing(s.id); setForm(bodyOf(s)); }}>Edit</Button>
          {s.given === 0 && (
            <Button size="sm" variant="ghost" disabled={busy}
              onClick={() => { if (window.confirm("Delete this series? It has given no number yet.")) void run(() => deleteAutoNumber(s.id)); }}>Delete</Button>
          )}
        </div>
      ),
    },
  ];

  return (
    <Card className="p-5">
      <SectionHeading icon={<Hash />} title="Auto number" className="mb-1" />
      <p className="mb-4 text-sm text-slate-500">
        Gives a field the next number of its own series when a job is read, for example a consignment number the paper does not carry. A
        number an operator typed is never replaced, a job keeps its number, and no number is given twice.
      </p>
      {error && <div className="mb-4"><Alert>{error}</Alert></div>}
      <DataTable columns={columns} rows={rows} keyFor={(s) => s.id} emptyMessage="No series yet. Fields are read from the documents only." />
      <div className="mt-4 grid gap-3 border-t border-slate-200 pt-4 sm:grid-cols-2 lg:grid-cols-3">
        <Select label="Field to fill" value={form.field_label} onChange={(e) => set({ field_label: e.target.value })}>
          <option value="">Choose a field</option>
          {options.map(([k, v]) => <option key={k} value={k}>{v}</option>)}
        </Select>
        <Select label="Separate series by" value={form.by_label} onChange={(e) => set({ by_label: e.target.value, by_value: "" })}>
          <option value="">One series for every job</option>
          {options.filter(([k]) => k !== form.field_label).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
        </Select>
        {form.by_label && (byOptions?.length ? (
          <Select label="For this value" value={form.by_value} onChange={(e) => set({ by_value: e.target.value })}>
            <option value="">Choose</option>
            {byOptions.map((o) => <option key={o} value={o}>{o}</option>)}
          </Select>
        ) : (
          <Input label="For this value" value={form.by_value} onChange={(e) => set({ by_value: e.target.value })} />
        ))}
        <Input label="Next number" type="number" min={0} value={form.next_no} onChange={(e) => set({ next_no: Number(e.target.value) })} />
        <Input label="Digits (zeros in front, 0 = none)" type="number" min={0} max={12} value={form.pad_width} onChange={(e) => set({ pad_width: Number(e.target.value) })} />
        <Input label="Letters in front (optional)" value={form.prefix} onChange={(e) => set({ prefix: e.target.value })} />
        <Select label="When" value={form.only_when_empty ? "empty" : "always"} onChange={(e) => set({ only_when_empty: e.target.value === "empty" })}>
          <option value="empty">Only when no number was read</option>
          <option value="always">Always, in place of a number that was read</option>
        </Select>
      </div>
      <div className="mt-4 flex items-center gap-2">
        <Button size="sm" isLoading={busy} disabled={!form.field_label || (Boolean(form.by_label) && !form.by_value.trim())} onClick={() => void save()}>
          {editing ? "Save changes" : "Add series"}
        </Button>
        {editing && <Button size="sm" variant="secondary" onClick={close}>Cancel</Button>}
        {!editing && <span className="text-sm text-slate-500">A new series is off until you switch it on.</span>}
      </div>
    </Card>
  );
}
