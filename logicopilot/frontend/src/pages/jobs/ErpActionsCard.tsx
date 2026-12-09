// Job actions: ERP scripts offered as buttons on a finished job ("Get checklist"). Each opens
// the job in the ERP by its job number and brings something back - a file kept with the job,
// shown under "Picked from the ERP". See app/core/job_actions.py.
import axios from "axios";
import { useCallback, useEffect, useRef, useState } from "react";
import * as jobsApi from "../../api/jobs";
import { Alert } from "../../components/ui/Alert";
import { Button } from "../../components/ui/Button";
import { Card } from "../../components/ui/Card";

interface Props {
  jobId: string;
  /** Reload the job once an action has finished, so its file shows straight away. */
  onFinished?: () => void;
}

export function ErpActionsCard({ jobId, onFinished }: Props) {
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

  if (actions.length === 0) return null;

  const run = async (a: jobsApi.ErpJobAction) => {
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

  return (
    <Card className="p-5">
      <h3 className="mb-1 text-sm font-semibold text-slate-900">From the ERP</h3>
      <p className="mb-3 text-xs text-slate-500">
        Opens this job in the ERP by its job number and brings the document back here.
      </p>
      {error && <div className="mb-3"><Alert>{error}</Alert></div>}
      <div className="flex flex-col gap-2">
        {actions.map((a) => (
          <div key={a.script_id} className="flex flex-wrap items-center gap-3">
            <Button
              size="sm"
              onClick={() => run(a)}
              isLoading={a.state === "running"}
              disabled={!a.available || a.state === "running"}
            >
              {a.state === "done" ? `${a.label} again` : a.label}
            </Button>
            <span className="text-xs text-slate-500">
              {!a.available ? "Available once the job is in the ERP (it has an ERP job number)."
                : a.state === "running" ? "Running in the ERP…"
                : a.state === "done" ? `Done${a.note ? ` - ${a.note}` : ""}`
                : a.state === "failed" ? <span className="text-rose-600">Failed{a.note ? ` - ${a.note}` : ""}</span>
                : ""}
            </span>
          </div>
        ))}
      </div>
    </Card>
  );
}
