import { useEffect, useMemo, useState } from "react";
import axios from "axios";
import { AppShell } from "../../components/AppShell";
import { Card } from "../../components/ui/Card";
import { Button } from "../../components/ui/Button";
import { Alert } from "../../components/ui/Alert";
import { DatabaseIcon, LayersIcon, PlusIcon } from "../../components/ui/icons";
import { FIELD_CLASS, OUTLINE_BTN } from "../../components/tenant-admin/masterDataUi";
import * as api from "../../api/masterData";
import type { ReturnableField, ReturnableRule, ReturnableSettings, ReturnableTemplate } from "../../api/masterData";

function errorText(err: unknown, fallback: string): string {
  return axios.isAxiosError(err) ? err.response?.data?.detail ?? fallback : fallback;
}

/** A crate line as the reader returns it, used only to show what the rules would produce. */
const SAMPLE: Record<string, string> = {
  item_material_code: "29535697",
  "Customer Part code": "GM5350H",
  item_quantity: "12",
  item_unit_price: "115.00",
  product_amount: "1380.00",
};

/** Tenant Admin -> Master Data -> Returnable Packaging.
 *
 *  An invoice's "DETAILS OF RETURNABLE PACKAGING" table prints a material number, a container
 *  marking, a count and a price. What the crate is CALLED, its unit of measure and its country
 *  of origin are not on the page at all - and for a given customer they are the same on every
 *  shipment. This is where those answers are set, per template, one row per field. */
export function ReturnablePackagingPage() {
  const [templates, setTemplates] = useState<ReturnableTemplate[] | null>(null);
  const [groupId, setGroupId] = useState("");
  // "" is a real choice, not "none picked": it means every customer of this template.
  const [consignee, setConsignee] = useState("");
  const [settings, setSettings] = useState<ReturnableSettings | null>(null);
  const [rules, setRules] = useState<ReturnableRule[]>([]);
  const [preview, setPreview] = useState<Record<string, string> | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  useEffect(() => {
    api.listReturnableTemplates()
      .then((list) => {
        setTemplates(list);
        setGroupId((g) => (list.some((t) => t.group_id === g) ? g : list[0]?.group_id ?? ""));
      })
      .catch((err) => {
        setError(errorText(err, "Could not load the templates."));
        setLoading(false);
      });
  }, []);

  useEffect(() => {
    if (!groupId) return;
    setLoading(true);
    setPreview(null);
    api.getReturnableSettings(groupId)
      .then((s) => {
        setSettings(s);
        setRules(s.rules);
        setConsignee("");
        setError(null);
      })
      .catch((err) => setError(errorText(err, "Could not load this template's settings.")))
      .finally(() => setLoading(false));
  }, [groupId]);

  /** The rules of the customer being edited, with their position in the full list. */
  const mine: { rule: ReturnableRule; index: number }[] = useMemo(
    () => rules.map((rule, index) => ({ rule, index }))
      .filter((r) => r.rule.consignee_key === consignee && !r.rule.skip_rows),
    [rules, consignee],
  );

  /** "This customer declares none at this branch" - one per branch, for the customer shown.
   *  One ERP consignee can be several plants and they do not all declare crates: Allison ship
   *  them from Bangalore and not from Chennai (branch ORAGADAM) under one name. */
  const skips: { rule: ReturnableRule; index: number }[] = useMemo(
    () => rules.map((rule, index) => ({ rule, index }))
      .filter((r) => r.rule.consignee_key === consignee && r.rule.skip_rows),
    [rules, consignee],
  );

  const unused: ReturnableField[] = useMemo(
    () => (settings?.fields ?? []).filter((f) => !mine.some((r) => r.rule.label_name === f.label_name)),
    [settings, mine],
  );

  /** Fields this customer does not set, but the template-wide rules do - shown so nobody
   *  wonders why a field fills itself on a customer that has no rule for it. */
  const inherited: ReturnableRule[] = useMemo(
    () => (consignee
      ? rules.filter((r) => !r.consignee_key && !mine.some((m) => m.rule.label_name === r.label_name))
      : []),
    [rules, consignee, mine],
  );

  function update(index: number, patch: Partial<ReturnableRule>) {
    setRules((list) => list.map((r, i) => (i === index ? { ...r, ...patch } : r)));
    setNotice(null);
    setPreview(null);
  }

  async function save() {
    if (!groupId) return;
    setSaving(true);
    setError(null);
    try {
      // Every customer's rules are saved together: the screen edits one customer at a time
      // but the whole set is what the API replaces, so dropping the others would delete them.
      // A skip rule carries no value of its own - without this the save would drop it.
      const saved = await api.saveReturnableRules(
        groupId, rules.filter((r) => r.skip_rows || r.value_pattern.trim()));
      setRules(saved);
      setTemplates((list) => list?.map((t) => (t.group_id === groupId ? { ...t, rules: saved.length } : t)) ?? null);
      const forThis = saved.filter((r) => r.consignee_key === consignee).length;
      setNotice(
        saved.length === 0
          ? "Saved. This template has no returnable-packaging rules, so crate lines are left exactly as read."
          : `Saved. ${forThis} field${forThis === 1 ? "" : "s"} for ${consignee || "every customer of this template"}, ${saved.length} in all, from the next extraction onwards.`,
      );
    } catch (err) {
      setError(errorText(err, "Could not save."));
    } finally {
      setSaving(false);
    }
  }

  async function showPreview() {
    if (!groupId) return;
    setError(null);
    try {
      setPreview(await api.previewReturnableRow(groupId, rules, SAMPLE, consignee));
    } catch (err) {
      setError(errorText(err, "Could not work out the preview."));
    }
  }

  const label = (name: string) =>
    settings?.fields.find((f) => f.label_name === name)?.display_label ?? name;

  /** The spellings the chosen customer's jobs also arrive under - all covered by one rule. */
  const alsoSpelt = useMemo(
    () => settings?.consignees.find((c) => c.name === consignee)?.also ?? [],
    [settings, consignee],
  );

  return (
    <AppShell
      title="Returnable Packaging"
      subtitle="What a customer's crate lines should say. The invoice prints only a material number, a container marking, a count and a price - the rest is set here."
      icon={<DatabaseIcon className="h-6 w-6" />}
    >
      <div className="space-y-5">
        {error && <Alert>{error}</Alert>}
        {notice && (
          <div role="status" className="rounded-lg border border-emerald-200 bg-emerald-50 px-3.5 py-2.5 text-sm text-emerald-700 dark:border-emerald-500/20 dark:bg-emerald-500/10 dark:text-emerald-300">
            {notice}
          </div>
        )}

        {templates && templates.length === 0 ? (
          <Card className="p-10 text-center text-sm text-slate-500 dark:text-slate-400">No template in your account yet.</Card>
        ) : (
          <Card className="overflow-hidden">
            <div className="flex flex-wrap items-center gap-3 border-b border-slate-200 px-6 py-4 dark:border-slate-700">
              <label className="flex items-center gap-2">
                <LayersIcon className="h-4 w-4 text-slate-400" />
                <select
                  value={groupId}
                  onChange={(e) => setGroupId(e.target.value)}
                  className={`${FIELD_CLASS} w-60`}
                  aria-label="Template"
                  title="Template"
                >
                  {(templates ?? []).map((t) => (
                    <option key={t.group_id} value={t.group_id}>
                      {t.name}{t.rules ? ` (${t.rules})` : ""}
                    </option>
                  ))}
                </select>
              </label>
              <label className="flex items-center gap-2 text-sm text-slate-500 dark:text-slate-400">
                Customer
                <select
                  value={consignee}
                  onChange={(e) => { setConsignee(e.target.value); setPreview(null); setNotice(null); }}
                  className={`${FIELD_CLASS} w-72`}
                  aria-label="Customer (consignee)"
                  title="Whose crate lines these rules are for"
                >
                  <option value="">Every customer of this template</option>
                  {(settings?.consignees ?? []).map((c) => (
                    <option key={c.name} value={c.name}>
                      {c.name}{c.rules ? ` (${c.rules})` : ""}
                      {c.also.length ? ` - also spelt ${c.also.length} other way${c.also.length === 1 ? "" : "s"}` : ""}
                    </option>
                  ))}
                </select>
              </label>
              <div className="ml-auto flex items-center gap-2">
                <button type="button" className={OUTLINE_BTN} onClick={showPreview} disabled={loading || !rules.length}>
                  Preview a crate line
                </button>
                <Button onClick={save} disabled={saving || loading}>
                  {saving ? "Saving..." : "Save"}
                </Button>
              </div>
            </div>

            <div className="space-y-4 px-6 py-5">
              <p className="text-sm text-slate-500 dark:text-slate-400">
                These are used only on lines read from a <span className="font-medium text-slate-700 dark:text-slate-200">returnable packaging</span> table,
                and by default only where the line came back empty. Tick <span className="font-medium text-slate-700 dark:text-slate-200">Always use this value</span>{" "}
                for a field the crate table never prints but the reader fills anyway - the country of origin, which it copies from the goods on the same invoice.
                A value can quote that same line's other fields in braces, for example{" "}
                <code className="rounded bg-slate-100 px-1.5 py-0.5 font-mono text-xs dark:bg-slate-800">
                  MATERIAL #{"{item_material_code}"}/CNTR#{"{Customer Part code}"}
                </code>.
              </p>

              {consignee && alsoSpelt.length > 0 && (
                <p className="text-xs text-slate-500 dark:text-slate-400">
                  These rules also cover this customer's other spellings:{" "}
                  <span className="font-medium text-slate-700 dark:text-slate-200">{alsoSpelt.join(", ")}</span>.
                </p>
              )}

              {loading ? (
                <p className="py-6 text-sm text-slate-500 dark:text-slate-400">Loading...</p>
              ) : (
                <>
                  {mine.length === 0 && (
                    <p className="rounded-lg border border-dashed border-slate-300 px-4 py-6 text-center text-sm text-slate-500 dark:border-slate-600 dark:text-slate-400">
                      {consignee
                        ? "No rules for this customer. Its crate lines use whatever is set for every customer of this template."
                        : "No rules yet. Crate lines are saved exactly as they are read."}
                    </p>
                  )}

                  {mine.map(({ rule, index: i }) => (
                    <div key={rule.label_name} className="rounded-lg border border-slate-200 p-4 dark:border-slate-700">
                      <div className="flex flex-wrap items-center gap-3">
                        <span className="text-sm font-semibold text-slate-700 dark:text-slate-200">{label(rule.label_name)}</span>
                        <code className="rounded bg-slate-100 px-1.5 py-0.5 font-mono text-xs text-slate-500 dark:bg-slate-800 dark:text-slate-400">
                          {rule.label_name}
                        </code>
                        <label
                          className="ml-auto flex items-center gap-2 text-xs text-slate-500 dark:text-slate-400"
                          title="On: this value is used even when the line already has one. Off: only when the invoice says nothing."
                        >
                          <input
                            type="checkbox"
                            checked={rule.always_apply}
                            onChange={(e) => update(i, { always_apply: e.target.checked })}
                          />
                          Always use this value
                        </label>
                        <label className="flex items-center gap-2 text-xs text-slate-500 dark:text-slate-400">
                          <input
                            type="checkbox"
                            checked={rule.is_active}
                            onChange={(e) => update(i, { is_active: e.target.checked })}
                          />
                          Active
                        </label>
                        <button
                          type="button"
                          className="text-xs font-medium text-rose-600 hover:underline dark:text-rose-400"
                          onClick={() => { setRules((l) => l.filter((_, j) => j !== i)); setPreview(null); }}
                        >
                          Remove
                        </button>
                      </div>
                      <textarea
                        value={rule.value_pattern}
                        onChange={(e) => update(i, { value_pattern: e.target.value })}
                        rows={2}
                        className={`${FIELD_CLASS} mt-3 w-full font-mono`}
                        placeholder="The value for this field on every crate line"
                        aria-label={`Value for ${label(rule.label_name)}`}
                      />
                    </div>
                  ))}

                  {unused.length > 0 && (
                    <div className="flex flex-wrap items-center gap-2 pt-1">
                      <span className="text-xs font-medium text-slate-500 dark:text-slate-400">Add a field:</span>
                      {unused.map((f) => (
                        <button
                          key={f.label_name}
                          type="button"
                          className="inline-flex items-center gap-1 rounded-full border border-slate-200 px-3 py-1 text-xs text-slate-600 hover:border-brand-400 hover:text-brand-600 dark:border-slate-700 dark:text-slate-300"
                          onClick={() => {
                            setRules((l) => [...l, { consignee_key: consignee, branch_key: "", skip_rows: false, label_name: f.label_name, value_pattern: "", is_active: true, always_apply: false }]);
                            setPreview(null);
                          }}
                        >
                          <PlusIcon className="h-3 w-3" />
                          {f.display_label}
                        </button>
                      ))}
                    </div>
                  )}

                  {consignee && (
                    <div className="rounded-lg border border-amber-200 bg-amber-50/50 p-4 dark:border-amber-500/30 dark:bg-amber-500/10">
                      <p className="text-sm font-semibold text-slate-700 dark:text-slate-200">
                        Branches that declare no returnable packaging
                      </p>
                      <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
                        One customer can be several plants, and they do not all declare crates.
                        Name a branch here and its crate lines are taken off the job instead of
                        being filled - every other branch of this customer is unchanged. The
                        branch is the job's ERP importer branch, e.g. ORAGADAM.
                      </p>
                      <div className="mt-3 flex flex-col gap-2">
                        {skips.map(({ rule, index }) => (
                          <div key={index} className="flex items-center gap-2">
                            <input
                              className={FIELD_CLASS}
                              aria-label="Branch that declares no returnable packaging"
                              value={rule.branch_key}
                              placeholder="ORAGADAM"
                              onChange={(e) => update(index, { branch_key: e.target.value })}
                            />
                            <Button
                              size="sm"
                              variant="ghost"
                              onClick={() => {
                                setRules((l) => l.filter((_, i) => i !== index));
                                setPreview(null);
                              }}
                            >
                              Remove
                            </Button>
                          </div>
                        ))}
                        <Button
                          size="sm"
                          variant="secondary"
                          className="self-start"
                          onClick={() => {
                            setRules((l) => [...l, {
                              consignee_key: consignee, branch_key: "", skip_rows: true,
                              label_name: "", value_pattern: "", is_active: true, always_apply: false,
                            }]);
                            setPreview(null);
                          }}
                        >
                          + Add a branch
                        </Button>
                      </div>
                    </div>
                  )}

                  {inherited.length > 0 && (
                    <p className="text-xs text-slate-500 dark:text-slate-400">
                      Also used on this customer, from the rules for every customer of this template:{" "}
                      <span className="font-medium text-slate-700 dark:text-slate-200">
                        {inherited.map((r) => label(r.label_name)).join(", ")}
                      </span>. Add the same field here to give this customer its own wording instead.
                    </p>
                  )}

                  {preview && (
                    <div className="rounded-lg border border-brand-200 bg-brand-50/60 p-4 dark:border-brand-500/30 dark:bg-brand-500/10">
                      <p className="mb-2 text-xs font-semibold uppercase tracking-wide text-brand-700 dark:text-brand-300">
                        A crate line reading material {SAMPLE.item_material_code}, container {SAMPLE["Customer Part code"]}
                      </p>
                      <dl className="grid gap-x-6 gap-y-1 sm:grid-cols-2">
                        {Object.entries(preview).map(([key, value]) => (
                          <div key={key} className="flex gap-2 text-sm">
                            <dt className="shrink-0 text-slate-500 dark:text-slate-400">{label(key)}:</dt>
                            <dd className="font-medium text-slate-800 dark:text-slate-100">{value || "-"}</dd>
                          </div>
                        ))}
                      </dl>
                    </div>
                  )}
                </>
              )}
            </div>
          </Card>
        )}
      </div>
    </AppShell>
  );
}
