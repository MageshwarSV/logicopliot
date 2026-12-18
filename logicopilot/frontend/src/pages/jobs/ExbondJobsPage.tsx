import { useEffect, useState } from "react";
import axios from "axios";
import { ChevronDown, ChevronRight, Warehouse } from "lucide-react";
import { AppShell } from "../../components/AppShell";
import { Card } from "../../components/ui/Card";
import { DataTable, type Column } from "../../components/ui/DataTable";
import { EmptyState } from "../../components/ui/EmptyState";
import { Alert } from "../../components/ui/Alert";
import { StatusBadge, Pill, type Tone } from "../../components/ui/StatusBadge";
import * as api from "../../api/exbondJobs";
import { pollWhileVisible } from "../../utils/visiblePoll";

const BOE_LABEL: Record<string, [string, Tone]> = {
  waiting: ["Waiting", "amber"],
  running: ["Running", "brand"],
  done: ["Done", "emerald"],
  failed: ["Failed", "rose"],
  check: ["Check ERP", "amber"],
  skipped: ["Not entered", "slate"],
};

function when(iso: string | null): string {
  return iso ? new Date(iso).toLocaleString("en-IN", { dateStyle: "short", timeStyle: "short" }) : "";
}

function boesLine(m: api.ExbondMail): string {
  if (m.boes_total === 0) return "No BOE read";
  const done = m.counts.done || 0;
  const busy = (m.counts.waiting || 0) + (m.counts.running || 0);
  const failed = (m.counts.failed || 0) + (m.counts.check || 0);
  const skipped = m.counts.skipped || 0;
  return `${done} of ${m.boes_total} done`
    + (busy ? ` · ${busy} in progress` : "")
    + (failed ? ` · ${failed} failed` : "")
    + (skipped ? ` · ${skipped} not entered` : "");
}

function mailStatus(m: api.ExbondMail): string {
  if (m.status === "waiting" || m.status === "running") return "Running";
  if ((m.counts.failed || 0) + (m.counts.check || 0) > 0 || (m.boes_total === 0 && m.status === "failed")) return "Failed";
  return "Done";
}

/** Ex-Bond Jobs (18 Dec 2026): the Ex-Bond mails the signed-in person sent, and per BOE the job
 *  number or the exact reason it failed / was not entered. View only - see the backend's
 *  app/api/v1/exbond_jobs.py; who sees this page is the Super Admin's per-user switch. */
export function ExbondJobsPage() {
  const [mails, setMails] = useState<api.ExbondMail[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [open, setOpen] = useState<Set<string>>(new Set());

  useEffect(() => {
    let alive = true;
    const load = () => {
      api.listExbondJobs()
        .then((rows) => { if (alive) { setMails(rows); setError(null); } })
        .catch((err) => {
          if (alive) setError(axios.isAxiosError(err) ? err.response?.data?.detail ?? "Could not load." : "Could not load.");
        });
    };
    load();
    const stop = pollWhileVisible(load, 30000);
    return () => { alive = false; stop(); };
  }, []);

  function toggle(id: string) {
    setOpen((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id); else next.add(id);
      return next;
    });
  }

  const boeColumns: Column<api.ExbondBoe>[] = [
    { header: "BOE", render: (b) => <span className="font-medium text-ink">{b.boe}</span>, className: "whitespace-nowrap" },
    {
      header: "Status",
      render: (b) => {
        const [label, tone] = BOE_LABEL[b.status] ?? [b.status, "slate" as Tone];
        return <Pill tone={tone}>{label}</Pill>;
      },
    },
    {
      header: "Job No / Reason",
      render: (b) =>
        b.job_no ? <span className="font-semibold text-emerald-700">{b.job_no}</span>
          : b.reason ? <span className="text-slate-600">{b.reason}</span>
            : <span className="text-slate-400">—</span>,
    },
  ];

  const columns: Column<api.ExbondMail>[] = [
    {
      header: "Received",
      render: (m) => (
        <span className="flex items-center gap-2 whitespace-nowrap text-slate-600">
          {open.has(m.id) ? <ChevronDown className="h-4 w-4 text-slate-400" /> : <ChevronRight className="h-4 w-4 text-slate-400" />}
          {when(m.created_at)}
        </span>
      ),
    },
    {
      header: "Mail",
      render: (m) => (
        <div className="min-w-0 max-w-xl">
          <p className="truncate font-medium text-ink" title={m.subject ?? ""}>{m.subject || "(no subject)"}</p>
          <p className="truncate text-xs text-slate-500">{m.sender}</p>
        </div>
      ),
    },
    { header: "Status", render: (m) => <StatusBadge status={mailStatus(m)} /> },
    { header: "BOEs", render: (m) => <span className="whitespace-nowrap text-slate-600">{boesLine(m)}</span> },
    {
      header: "Reply",
      render: (m) => m.replied_at
        ? <span className="whitespace-nowrap text-xs text-emerald-700">sent {when(m.replied_at)}</span>
        : <span className="text-xs text-slate-400">—</span>,
    },
  ];

  return (
    <AppShell title="Ex-Bond Jobs">
      <div className="mb-5">
        <h1 className="text-xl font-semibold text-ink">Ex-Bond Jobs</h1>
        <p className="mt-1 text-sm text-slate-500">
          The Ex-Bond mails you sent and what happened to each BOE: its job number when it went into the ERP,
          or the exact reason it failed or was not entered. Updates by itself every 30 seconds.
        </p>
      </div>

      {error && <div className="mb-4"><Alert>{error}</Alert></div>}

      <Card>
        {mails === null && !error ? (
          <p className="px-5 py-10 text-center text-sm text-slate-400">Loading…</p>
        ) : mails && mails.length === 0 ? (
          <EmptyState icon={<Warehouse />} title="No Ex-Bond mails yet"
            text="Ex-Bond mails you send to the Cargora mailbox show up here with each BOE's job number." />
        ) : (
          <DataTable
            columns={columns}
            rows={mails ?? []}
            keyFor={(m) => m.id}
            onRowClick={(m) => toggle(m.id)}
            renderExpanded={(m) => open.has(m.id) ? (
              <div className="bg-slate-50 px-5 py-3">
                {m.items.length === 0 ? (
                  <p className="text-sm text-rose-700">{m.note || "No BOE could be read from this mail."}</p>
                ) : (
                  <DataTable columns={boeColumns} rows={m.items} keyFor={(b) => b.id} />
                )}
              </div>
            ) : null}
          />
        )}
      </Card>
    </AppShell>
  );
}
