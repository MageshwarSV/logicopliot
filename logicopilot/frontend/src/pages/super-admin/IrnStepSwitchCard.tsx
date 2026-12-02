import { setIrnStepEnabled, useIrnStepEnabled } from "../../features/irnStep";
import { DocumentIcon } from "../../components/ui/icons";

/** Platform Settings -> Controls: show or hide the IRN Documents Upload step in the job screen's
 *  Job Progress menu (2026-12-02). Screen only - see features/irnStep.ts for what it does and
 *  why it is remembered in the browser. */
export function IrnStepSwitchCard() {
  const on = useIrnStepEnabled();
  return (
    <div className="px-5 pb-5">
      <div className="flex flex-wrap items-center gap-4 rounded-2xl border border-slate-200 bg-white p-5 shadow-sm sm:flex-nowrap dark:border-slate-800 dark:bg-slate-900">
        <span className="flex h-14 w-14 shrink-0 items-center justify-center rounded-xl bg-violet-100/70 text-violet-600 dark:bg-violet-500/15 dark:text-violet-300">
          <DocumentIcon className="h-7 w-7" />
        </span>
        <div className="min-w-0 flex-1 basis-full sm:basis-auto">
          <p className="text-lg font-bold text-slate-900 dark:text-slate-50">IRN Documents Upload</p>
          <p className="text-sm text-slate-500 dark:text-slate-400">
            {on
              ? "Shown — the job screen's Job Progress menu has the IRN Documents Upload step."
              : "Hidden — the job screen's Job Progress menu goes from Cross Docs Verification straight to Final Submit."}
            {" "}Remembered in this browser.
          </p>
          <span className={`mt-2 inline-flex items-center gap-1.5 rounded-full px-3 py-1 text-xs font-semibold ${on
            ? "bg-emerald-50 text-emerald-700 dark:bg-emerald-500/10 dark:text-emerald-300"
            : "bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-300"}`}>
            <span className={`h-1.5 w-1.5 rounded-full ${on ? "bg-emerald-500" : "bg-slate-400"}`} />
            {on ? "On" : "Off"}
          </span>
        </div>
        <button
          type="button"
          role="switch"
          aria-checked={on}
          aria-label="Show the IRN Documents Upload step"
          title={on ? "Turn off - hide the IRN Documents Upload step" : "Turn on - show the IRN Documents Upload step"}
          onClick={() => setIrnStepEnabled(!on)}
          className={`relative inline-flex h-7 w-12 shrink-0 items-center rounded-full transition-colors focus:outline-none focus-visible:ring-2 focus-visible:ring-indigo-500 focus-visible:ring-offset-2 ${on
            ? "bg-indigo-600"
            : "bg-slate-300 dark:bg-slate-600"}`}
        >
          <span className={`inline-block h-5 w-5 transform rounded-full bg-white shadow transition-transform ${on ? "translate-x-6" : "translate-x-1"}`} />
        </button>
      </div>
    </div>
  );
}
