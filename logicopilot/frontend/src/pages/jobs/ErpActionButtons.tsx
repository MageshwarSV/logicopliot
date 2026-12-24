// Job actions: ERP scripts offered as buttons on a finished job ("Get checklist"), shown beside
// "Download ERP Excel". Once an action's file is on the job the button becomes "Download <file>"
// (a resubmit - an action that sends the job's Excel again - keeps its button beside its files);
// before the job is in the ERP (no ERP job number) nothing shows. See app/core/job_actions.py.
import axios from "axios";
import { useCallback, useEffect, useRef, useState } from "react";
import * as jobsApi from "../../api/jobs";
import { Button } from "../../components/ui/Button";
import { DownloadIcon } from "../../components/ui/icons";

interface Props {
  jobId: string;
  /** Reload the job once an action has finished, so its file shows straight away. */
  onFinished?: () => void;
}

export function ErpActionButtons({ jobId, onFinished }: Props) {
  const [actions, setActions] = useState<jobsApi.ErpJobAction[]>([]);
  const [error, setError] = useState<string | null>(null);
  const wasRunning = useRef(false);
  // Held in a ref: the job screen passes a new function on every render, which must not refetch.
  const finished = useRef(onFinished);
  finished.current = onFinished;

  const load = useCallback(() => {
    jobsApi.getErpActions(jobId)
      .then((list) => {
        setActions(list);
        const running = list.some((a) => a.state === "running");
        if (wasRunning.current && !running) finished.current?.();
        wasRunning.current = running;
      })
      .catch(() => setActions([]));
  }, [jobId]);

  useEffect(() => { load(); }, [load]);

  // While one runs, look again every few seconds.
  const anyRunning = actions.some((a) => a.state === "running");
  useEffect(() => {
    if (!anyRunning) return;
    const t = window.setInterval(load, 4000);
    return () => window.clearInterval(t);
  }, [anyRunning, load]);

  const run = async (a: jobsApi.ErpJobAction) => {
    // A resubmit overwrites what the ERP job holds now - said plainly before it starts.
    if (a.resubmit && !window.confirm(
      `${a.label}: send this job's ERP Excel again into ERP job ${a.erp_job_no || "(no number)"}?\n\n`
      + "What that ERP job holds now is replaced by this job's current values, and a new checklist is fetched.",
    )) return;
    setError(null);
    try {
      await jobsApi.runErpAction(jobId, a.script_id);
      load();
    } catch (err) {
      setError(axios.isAxiosError(err)
        ? (err.response?.data?.detail as string | undefined) ?? `Could not start ${a.label}.`
        : `Could not start ${a.label}.`);
    }
  };

  const shown = actions.filter((a) => a.files.length > 0 || a.available);
  if (shown.length === 0) return null;

  return (
    <>
      {shown.map((a) => {
        const fileButtons = a.files.map((f) => (
          <Button
            key={`${a.script_id}:${f.file}`}
            variant="secondary"
            onClick={() => window.open(jobsApi.capturedFileUrl(jobId, f.file), "_blank", "noopener")}
            title={`Download ${f.label} (kept with this job)`}
            className="whitespace-nowrap"
          >
            <DownloadIcon className="h-4 w-4" />
            Download {f.label.replace(/^ERP\s+/i, "")}
          </Button>
        ));
        // A fetch-once action becomes its file; a resubmit keeps its button beside its files.
        if (a.files.length > 0 && !a.resubmit) return fileButtons;
        return (
          <span key={a.script_id} className="inline-flex items-start gap-2">
            {a.resubmit && fileButtons}
            {a.available && (
              <span className="inline-flex flex-col items-end">
                <Button
                  variant="secondary"
                  onClick={() => run(a)}
                  isLoading={a.state === "running"}
                  disabled={a.state === "running"}
                  title={a.resubmit
                    ? `Send this job's ERP Excel again into ERP job ${a.erp_job_no ?? ""}`
                    : "Fetch it from the ERP by this job's ERP job number"}
                  className="whitespace-nowrap"
                >
                  {a.state === "running" ? (a.resubmit ? "Sending…" : "Getting…") : a.label}
                </Button>
                {(error || a.state === "failed") && (
                  <span className="mt-1 max-w-xs text-right text-xs text-rose-600">
                    {error ?? `Failed${a.note ? ` - ${a.note}` : ""}`}
                  </span>
                )}
                {!error && a.resubmit && a.state === "done" && a.note && (
                  <span className="mt-1 max-w-xs text-right text-xs text-emerald-700">{a.note}</span>
                )}
              </span>
            )}
          </span>
        );
      })}
    </>
  );
}
