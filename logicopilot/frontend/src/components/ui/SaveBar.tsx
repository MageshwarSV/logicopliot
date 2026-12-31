import { CheckCircle2 } from "lucide-react";
import { Button } from "./Button";

/** The save line of a settings page: stays in view at the bottom, says whether something is not saved yet. */
export function SaveBar({ dirty, saving, saved, error, onReset, submit = false, onSave }: {
  dirty: boolean; saving: boolean; saved: boolean; error?: string | null; onReset: () => void;
  /** True inside a form: the button submits it. */
  submit?: boolean; onSave?: () => void;
}) {
  return (
    <div className="sticky bottom-3 z-20 flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-slate-200 bg-white px-5 py-3 shadow-lg shadow-slate-900/10">
      <p className={`flex items-center gap-1.5 text-sm ${error ? "text-rose-600" : dirty ? "text-amber-700" : saved ? "text-emerald-700" : "text-slate-500"}`}>
        {!error && !dirty && saved && <CheckCircle2 className="h-4 w-4" />}
        {error || (dirty ? "You have changes that are not saved." : saved ? "Saved." : "No changes.")}
      </p>
      <div className="flex gap-2">
        {dirty && <Button type="button" variant="secondary" size="sm" disabled={saving} onClick={onReset}>Undo changes</Button>}
        <Button type={submit ? "submit" : "button"} size="sm" disabled={saving || !dirty} onClick={onSave}>{saving ? "Saving…" : "Save"}</Button>
      </div>
    </div>
  );
}
