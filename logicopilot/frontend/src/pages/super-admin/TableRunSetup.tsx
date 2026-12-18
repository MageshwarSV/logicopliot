import { useEffect, useState } from "react";
import { Workflow } from "lucide-react";
import { Button } from "../../components/ui/Button";
import { Input, Select, Textarea } from "../../components/ui/Input";

import { Toggle } from "../../components/ui/Toggle";
import { SectionHeading } from "../../components/ui/SectionHeading";
import * as emailPullerApi from "../../api/emailPullerMailboxes";
import { DEFAULT_TABLE_RUN_CONFIG, type TableRunConfig } from "../../api/mailTableRuns";
import { listErpScripts } from "../../api/erpScripts";
import type { ErpScript } from "../../types/erpScript";

/** Email Puller > a mailbox's drawer > "Enter the mail's table into the ERP": for the mails
 *  this mailbox sets aside (Ex-Bond), which ERP script runs once per group (BOE), how the mail's
 *  columns feed it, and whether the sender gets the table back with the job numbers. Any mail
 *  table can be set up the same way - nothing here is Ex-Bond only. */
export function TableRunSetup({
  mailbox,
  onSaved,
}: {
  mailbox: emailPullerApi.ConnectedMailbox;
  onSaved: (updated: emailPullerApi.ConnectedMailbox) => void;
}) {
  const [cfg, setCfg] = useState<TableRunConfig>(mailbox.table_run_config ?? DEFAULT_TABLE_RUN_CONFIG);
  const [scripts, setScripts] = useState<ErpScript[]>([]);
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState<string | null>(null);

  useEffect(() => {
    listErpScripts(mailbox.tenant_id ?? undefined).then(setScripts).catch(() => setScripts([]));
  }, [mailbox.tenant_id]);

  function set<K extends keyof TableRunConfig>(k: K, v: TableRunConfig[K]) {
    setCfg((c) => ({ ...c, [k]: v }));
  }
  function setColumn(i: number, patch: Partial<TableRunConfig["columns"][number]>) {
    setCfg((c) => ({ ...c, columns: c.columns.map((col, j) => (j === i ? { ...col, ...patch } : col)) }));
  }

  async function save() {
    setSaving(true);
    setMessage(null);
    try {
      const updated = await emailPullerApi.updateMailbox(mailbox.id, { table_run_config: cfg });
      onSaved(updated);
      setMessage("Saved.");
    } catch (err: any) {
      setMessage(err?.response?.data?.detail ?? "Could not save.");
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="flex max-w-4xl flex-col gap-3 rounded-lg border border-slate-200 bg-white p-4">
      <SectionHeading icon={<Workflow />} title="Enter the mail's table into the ERP" className="mb-0" />
      <p className="text-xs text-slate-500">
        For every mail set aside above: its table is read, grouped by one column, and each group runs
        the ERP script below in its own tab — on the branch's live login when there is one, otherwise
        one at a time. When all are finished, the sender (only the sender) gets the table back with the
        result column filled in, in the mail and as Excel. No Cargora job is made.
      </p>
      <div className="flex items-center gap-2 text-sm text-slate-700">
        <Toggle checked={cfg.enabled} onChange={() => set("enabled", !cfg.enabled)} label="Switched on" />
        Switched on
      </div>
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
        <Select label="ERP script to run per group" value={cfg.script_id ?? ""}
          onChange={(e) => set("script_id", e.target.value || null)}>
          <option value="">— choose a script —</option>
          {scripts.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
        </Select>
        <Input label="Name (shown in the list and the reply)" value={cfg.name}
          onChange={(e) => set("name", e.target.value)} />
        <Input label="Group the rows by — column" value={cfg.group_by}
          onChange={(e) => set("group_by", e.target.value)} />
        <Input label="Result column added to the reply" value={cfg.result_column}
          onChange={(e) => set("result_column", e.target.value)} />
        <Input label="Result = the value the script reads (capture name)" value={cfg.result_capture}
          onChange={(e) => set("result_capture", e.target.value)} />
        <Input label="Runs at once (at most — the branch login's tab limit also applies)" type="number"
          value={String(cfg.workers)} onChange={(e) => set("workers", Number(e.target.value) || 1)} />
      </div>

      <div>
        <p className="mb-1 text-xs font-medium text-slate-700">Mail column → script field</p>
        <div className="flex flex-col gap-2">
          {cfg.columns.map((c, i) => (
            <div key={i} className="grid grid-cols-1 items-end gap-2 sm:grid-cols-[1fr_1fr_auto_auto_auto]">
              <Input label="Mail column" value={c.column} onChange={(e) => setColumn(i, { column: e.target.value })} />
              <Input label="Script field" value={c.field} onChange={(e) => setColumn(i, { field: e.target.value })} />
              <div className="flex items-center gap-2 pb-2 text-xs text-slate-700">
                <Toggle checked={c.per_line} onChange={() => setColumn(i, { per_line: !c.per_line })} label="One value per line" />
                per line
              </div>
              <div className="flex items-center gap-2 pb-2 text-xs text-slate-700">
                <Toggle checked={!!c.optional} onChange={() => setColumn(i, { optional: !c.optional })}
                  label="A file without this column is still read" />
                may be missing
              </div>
              <Button size="sm" variant="ghost" onClick={() => set("columns", cfg.columns.filter((_, j) => j !== i))}>
                Remove
              </Button>
            </div>
          ))}
        </div>
        <Button size="sm" variant="secondary" className="mt-2"
          onClick={() => set("columns", [...cfg.columns, { column: "", field: "", per_line: false }])}>
          + Add column
        </Button>
      </div>

      <div className="flex flex-col gap-2">
        <div className="flex items-center gap-2 text-sm text-slate-700">
          <Toggle checked={!!cfg.ai_read} onChange={() => set("ai_read", !cfg.ai_read)}
            label="Let the AI read mails whose table is headed differently" />
          Let the AI read mails whose table is headed differently
        </div>
        <p className="text-xs text-slate-500">
          When no table in the mail has the columns above under any of their names, the AI reads the mail's
          words, its body tables and its Excel files and says which table holds the lines and which heading is
          each column (e.g. "RAW Material part no" = Part No). The values are then copied from the mail exactly
          as written — the AI never types a number. If it is not sure, nothing is entered and the run says why.
        </p>
        {cfg.ai_read && (
          <Textarea
            label="What the AI should know about these mails"
            rows={3}
            value={cfg.ai_hint ?? ""}
            onChange={(e) => set("ai_hint", e.target.value)}
            placeholder={"The quantity to enter is the quantity to be ex-bonded: consumed / matched / requested / to be cleared - never the original import quantity."}
          />
        )}
      </div>

      <Textarea
        label="Rules for this mailbox — which groups to enter, and on which branch"
        rows={5}
        value={cfg.rules ?? ""}
        onChange={(e) => set("rules", e.target.value)}
        placeholder={"Only sea: enter a BOE only when its Custom House ends in 1 (INMAA1, INKAT1, INENR1).\nCustom House ending in 4 or 6 is air - do not enter it for now.\nSea BOEs go to the Chennai branch.\nIf the mail subject says BLR, it is a Bangalore bond - use the Bangalore branch."}
        hint={"Plain words, one rule per line. For every mail the AI reads these rules, the mail's subject and each group's values, and decides per group: enter it or not (a group not entered is answered NOT ENTERED with the reason) and the branch. Empty = every group is entered and the script picks the branch."}
      />

      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
        <div className="flex items-center gap-2 text-sm text-slate-700">
          <Toggle checked={cfg.reply} onChange={() => set("reply", !cfg.reply)} label="Reply to the sender" />
          Reply to the sender with the table (mail + Excel)
        </div>
        {cfg.reply && (
          <div className="flex items-center gap-2 text-sm text-slate-700">
            <Toggle checked={cfg.reply_only_complete ?? true}
              onChange={() => set("reply_only_complete", !(cfg.reply_only_complete ?? true))}
              label="Reply only when every group has its result" />
            Reply by itself only when every group has its result (otherwise send it from Ex-Bond runs)
          </div>
        )}
        {cfg.reply && (
          <Input label="Send replies to — empty = the sender" type="email" value={cfg.reply_to ?? ""}
            onChange={(e) => set("reply_to", e.target.value)} placeholder="the sender of the mail" />
        )}
        <div className="flex items-center gap-2 text-sm text-slate-700">
          <Toggle checked={cfg.skip_existing ?? true} onChange={() => set("skip_existing", !(cfg.skip_existing ?? true))}
            label="Skip groups that already have a result" />
          Skip groups the mail already has a result for (off = enter them again)
        </div>
        <div className="flex items-center gap-2 text-sm text-slate-700">
          <Toggle checked={cfg.dry_run} onChange={() => set("dry_run", !cfg.dry_run)} label="Dry run" />
          Dry run — stop before saving in the ERP
        </div>
        {cfg.dry_run && (
          <Input label="Dry run stops before step #" type="number" value={cfg.dry_run_before_step ? String(cfg.dry_run_before_step) : ""}
            onChange={(e) => set("dry_run_before_step", e.target.value ? Number(e.target.value) : null)}
            placeholder="the ERP Save step" />
        )}
      </div>

      <div className="flex items-center gap-3">
        <Button onClick={save} isLoading={saving}>Save setup</Button>
        {message && <span className="text-xs text-slate-600">{message}</span>}
      </div>
    </div>
  );
}
