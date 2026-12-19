import { useCallback, useEffect, useState } from "react";
import axios from "axios";
import { ArrowDown, ArrowUp, ArrowUpDown, ChevronDown, ChevronRight, Warehouse } from "lucide-react";
import { AppShell } from "../../components/AppShell";
import { Card } from "../../components/ui/Card";
import { Button } from "../../components/ui/Button";
import { Modal } from "../../components/ui/Modal";
import { Tabs } from "../../components/ui/Tabs";
import { DataTable, type Column } from "../../components/ui/DataTable";
import { EmptyState } from "../../components/ui/EmptyState";
import { Alert } from "../../components/ui/Alert";
import { Input } from "../../components/ui/Input";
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

type SortKey = "received" | "status" | "boes";
// Status order when sorting by it: what needs a person first.
const STATUS_RANK: Record<string, number> = { Failed: 0, Running: 1, Done: 2 };

function sortValue(m: api.ExbondMail, key: SortKey): string | number {
  if (key === "status") return STATUS_RANK[mailStatus(m)] ?? 9;
  if (key === "boes") return m.boes_total;
  return m.created_at ?? "";
}

/** Ex-Bond Jobs (18 Dec 2026): the company's Ex-Bond mails - "My mails" (sent by the signed-in
 *  person) or "All mails" - and per BOE the job number, or the exact reason it failed / was not
 *  entered, the ERP screen and step log of the robot's run, Retry (a "Check ERP" BOE only after
 *  a warning that it may already be in the ERP) and Save job no. Who sees this page is
 *  the Super Admin's per-user switch; see the backend's app/api/v1/exbond_jobs.py. */
export function ExbondJobsPage() {
  const [scope, setScope] = useState<"mine" | "all">("mine");
  const [mails, setMails] = useState<api.ExbondMail[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [open, setOpen] = useState<Set<string>>(new Set());
  const [sort, setSort] = useState<{ key: SortKey; desc: boolean }>({ key: "received", desc: true });
  const [busy, setBusy] = useState<string | null>(null);
  const [confirmRun, setConfirmRun] = useState<{ run: api.ExbondMail; boe?: api.ExbondBoe } | null>(null);
  const [shot, setShot] = useState<{ url: string; boe: string } | null>(null);
  const [confirmReply, setConfirmReply] = useState<api.ExbondMail | null>(null);
  const [jobNoFor, setJobNoFor] = useState<api.ExbondBoe | null>(null);
  const [jobNo, setJobNo] = useState("");
  const [logFor, setLogFor] = useState<{ boe: string; text: string } | null>(null);

  const load = useCallback(() => {
    return api.listExbondJobs(scope)
      .then((rows) => { setMails(rows); setError(null); })
      .catch((err) => {
        setError(axios.isAxiosError(err) ? err.response?.data?.detail ?? "Could not load." : "Could not load.");
      });
  }, [scope]);

  useEffect(() => {
    setMails(null);
    load();
    return pollWhileVisible(load, 30000);
  }, [load]);

  function toggle(id: string) {
    setOpen((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id); else next.add(id);
      return next;
    });
  }

  function sortBy(key: SortKey) {
    setSort((s) => (s.key === key ? { key, desc: !s.desc } : { key, desc: key === "received" }));
  }

  async function retry() {
    if (!confirmRun) return;
    const { run, boe } = confirmRun;
    setBusy(run.id);
    setError(null);
    try {
      const n = await api.retryExbond(run.id, boe ? [boe.id] : undefined, boe?.status === "check");
      setNotice(`${n} BOE${n === 1 ? "" : "s"} of "${run.subject ?? "this mail"}" sent to the ERP again.`);
      setConfirmRun(null);
      await load();
    } catch (err) {
      setError(axios.isAxiosError(err) ? err.response?.data?.detail ?? "Could not run it again." : "Could not run it again.");
      setConfirmRun(null);
    } finally {
      setBusy(null);
    }
  }

  async function sendReply() {
    if (!confirmReply) return;
    const run = confirmReply;
    setBusy(run.id);
    setError(null);
    try {
      const to = await api.sendExbondReply(run.id);
      setNotice(`The reply for "${run.subject ?? "this mail"}" was sent to ${to}.`);
      await load();
    } catch (err) {
      setError(axios.isAxiosError(err) ? err.response?.data?.detail ?? "Could not send the reply." : "Could not send the reply.");
    } finally {
      setConfirmReply(null);
      setBusy(null);
    }
  }

  async function saveJobNo() {
    if (!jobNoFor || !jobNo.trim()) return;
    setBusy(jobNoFor.id);
    setError(null);
    try {
      await api.saveExbondJobNo(jobNoFor.id, jobNo.trim());
      setNotice(`BOE ${jobNoFor.boe} saved with job number ${jobNo.trim()}. The reply goes again once nothing is running.`);
      setJobNoFor(null);
      await load();
    } catch (err) {
      setError(axios.isAxiosError(err) ? err.response?.data?.detail ?? "Could not save the job number." : "Could not save the job number.");
    } finally {
      setBusy(null);
    }
  }

  async function showLog(b: api.ExbondBoe) {
    setError(null);
    try {
      setLogFor({ boe: b.boe, text: await api.exbondLog(b.id) });
    } catch {
      setError("The robot's log for this BOE could not be opened.");
    }
  }

  async function showScreen(b: api.ExbondBoe) {
    setError(null);
    try {
      setShot({ url: await api.exbondScreenshot(b.id), boe: b.boe });
    } catch {
      setError("The ERP screen for this BOE could not be opened.");
    }
  }

  const sorted = mails ? [...mails].sort((a, b) => {
    const x = sortValue(a, sort.key), y = sortValue(b, sort.key);
    const c = x < y ? -1 : x > y ? 1 : 0;
    return sort.desc ? -c : c;
  }) : [];

  function sortHead(label: string, key: SortKey) {
    const Icon = sort.key !== key ? ArrowUpDown : sort.desc ? ArrowDown : ArrowUp;
    return (
      <button type="button" onClick={() => sortBy(key)} className="inline-flex items-center gap-1 hover:text-ink">
        {label}
        <Icon className={`h-3.5 w-3.5 ${sort.key === key ? "text-brand-600" : "text-slate-300"}`} />
      </button>
    );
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
          : b.reason ? <p className="max-w-lg whitespace-normal text-slate-600">{b.reason}</p>
            : <span className="text-slate-400">—</span>,
    },
    {
      header: "",
      className: "whitespace-nowrap text-right",
      render: (b) => (
        <span className="inline-flex gap-1">
          {b.has_screenshot && (
            <Button size="sm" variant="ghost" onClick={() => showScreen(b)}>Screen</Button>
          )}
          {b.has_log && (
            <Button size="sm" variant="ghost" onClick={() => showLog(b)}>Log</Button>
          )}
          {(b.status === "failed" || b.status === "check") && (
            <Button size="sm" variant="ghost" disabled={busy !== null}
              onClick={() => { setJobNo(""); setJobNoFor(b); }}>
              Save job no
            </Button>
          )}
          {(b.status === "failed" || b.status === "check") && (
            <Button size="sm" variant="ghost" disabled={busy !== null}
              onClick={() => {
                const run = mails?.find((m) => m.items.some((i) => i.id === b.id));
                if (run) setConfirmRun({ run, boe: b });
              }}>
              Retry
            </Button>
          )}
        </span>
      ),
    },
  ];

  const columns: Column<api.ExbondMail>[] = [
    {
      header: "Received",
      headerNode: sortHead("Received", "received"),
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
        <div className="min-w-0 max-w-md">
          <p className="truncate font-medium text-ink" title={m.subject ?? ""}>{m.subject || "(no subject)"}</p>
          <p className="truncate text-xs text-slate-500">{m.sender}</p>
        </div>
      ),
    },
    { header: "Status", headerNode: sortHead("Status", "status"), render: (m) => <StatusBadge status={mailStatus(m)} /> },
    { header: "BOEs", headerNode: sortHead("BOEs", "boes"), render: (m) => <span className="whitespace-nowrap text-slate-600">{boesLine(m)}</span> },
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
          Ex-Bond mails and what happened to each BOE: its job number when it went into the ERP, or the exact
          reason it failed or was not entered. A BOE is Done only once the ERP gave its job number. Open a mail
          to see the ERP screen of a BOE, type a job number you found in the ERP, run a BOE again or send the
          reply again. Updates by itself every 30 seconds.
        </p>
      </div>

      <Tabs className="mb-4" value={scope} onChange={(k) => setScope(k as "mine" | "all")}
        items={[{ key: "mine", label: "My mails" }, { key: "all", label: "All mails" }]} />

      {error && <div className="mb-4"><Alert>{error}</Alert></div>}
      {notice && (
        <p className="mb-4 rounded-lg bg-emerald-50 px-3.5 py-2.5 text-sm text-emerald-800">{notice}</p>
      )}

      <Card>
        {mails === null && !error ? (
          <p className="px-5 py-10 text-center text-sm text-slate-400">Loading…</p>
        ) : mails && mails.length === 0 ? (
          <EmptyState icon={<Warehouse />} title={scope === "mine" ? "No Ex-Bond mails from you yet" : "No Ex-Bond mails yet"}
            text="Ex-Bond mails sent to the Cargora mailbox show up here with each BOE's job number." />
        ) : (
          <DataTable
            columns={columns}
            rows={sorted}
            keyFor={(m) => m.id}
            onRowClick={(m) => toggle(m.id)}
            renderExpanded={(m) => open.has(m.id) ? (
              <div>
                {m.items.length === 0 ? (
                  <p className="text-sm text-rose-700">{m.note || "No BOE could be read from this mail."}</p>
                ) : (
                  <>
                    <DataTable columns={boeColumns} rows={m.items} keyFor={(b) => b.id} />
                    <div className="mt-2 flex justify-end gap-2">
                      {(m.counts.failed || 0) > 1 && (
                        <Button size="sm" variant="ghost" disabled={busy !== null} onClick={() => setConfirmRun({ run: m })}>
                          Retry all failed BOEs
                        </Button>
                      )}
                      {!(m.counts.waiting || m.counts.running) && (
                        <Button size="sm" variant="ghost" disabled={busy !== null} onClick={() => setConfirmReply(m)}>
                          Send the reply again
                        </Button>
                      )}
                    </div>
                  </>
                )}
              </div>
            ) : null}
          />
        )}
      </Card>

      <Modal open={confirmRun !== null} onClose={() => setConfirmRun(null)} title="Run it again in the ERP?">
        {confirmRun && (
          <>
            {confirmRun.boe?.status === "check" && (
              <div className="mb-3">
                <Alert>
                  BOE <b>{confirmRun.boe.boe}</b> may already be saved in the ERP: the robot pressed Save but could not
                  read the job number. Search the ERP for this BOE first. If it is there, use <b>Save job no</b> instead -
                  running it again would enter it twice.
                </Alert>
              </div>
            )}
            <p className="text-sm text-slate-600">
              {confirmRun.boe
                ? <>BOE <b>{confirmRun.boe.boe}</b> will be entered in the ERP again.</>
                : <>Every failed BOE of this mail ({confirmRun.run.counts.failed}) will be entered in the ERP again.</>}
              {" "}Fix the reason first (e.g. the part or quantity in the ERP), or it fails the same way.
              The reply mail goes again when it finishes.
            </p>
            <div className="mt-4 flex justify-end gap-2">
              <Button variant="ghost" onClick={() => setConfirmRun(null)}>Cancel</Button>
              <Button onClick={retry} isLoading={busy !== null}
                variant={confirmRun.boe?.status === "check" ? "danger" : "primary"}>
                {confirmRun.boe?.status === "check" ? "It is not in the ERP - run again" : "Run again"}
              </Button>
            </div>
          </>
        )}
      </Modal>

      <Modal open={confirmReply !== null} onClose={() => setConfirmReply(null)} title="Send the reply again?">
        {confirmReply && (
          <>
            <p className="text-sm text-slate-600">
              The reply with every BOE's job number or reason goes back to the person who sent this mail:{" "}
              <b>{confirmReply.sender}</b>.
            </p>
            <div className="mt-4 flex justify-end gap-2">
              <Button variant="ghost" onClick={() => setConfirmReply(null)}>Cancel</Button>
              <Button onClick={sendReply} isLoading={busy !== null}>Send</Button>
            </div>
          </>
        )}
      </Modal>

      <Modal open={jobNoFor !== null} onClose={() => setJobNoFor(null)} title="Save job no">
        {jobNoFor && (
          <form onSubmit={(e) => { e.preventDefault(); saveJobNo(); }}>
            <p className="mb-3 text-sm text-slate-600">
              Type the ERP job number of BOE <b>{jobNoFor.boe}</b> (search the ERP's Import Job list by its BE No).
              The BOE becomes Done and the reply goes again with it.
            </p>
            <Input label="ERP job number" value={jobNo} autoFocus placeholder="e.g. MAA/SI/04428/26-27"
              onChange={(e) => setJobNo(e.target.value)} />
            <div className="mt-4 flex justify-end gap-2">
              <Button type="button" variant="ghost" onClick={() => setJobNoFor(null)}>Cancel</Button>
              <Button type="submit" disabled={!jobNo.trim()} isLoading={busy !== null}>Save</Button>
            </div>
          </form>
        )}
      </Modal>

      <Modal open={logFor !== null} onClose={() => setLogFor(null)} title={logFor ? `Robot log — BOE ${logFor.boe}` : ""} maxWidth="max-w-5xl">
        {logFor && (
          <pre className="max-h-[70vh] overflow-auto whitespace-pre-wrap rounded-lg bg-slate-50 p-3 text-xs text-slate-700">
            {logFor.text || "No log was kept for this run."}
          </pre>
        )}
      </Modal>

      <Modal open={shot !== null} onClose={() => setShot(null)} title={shot ? `ERP screen — BOE ${shot.boe}` : ""} maxWidth="max-w-5xl">
        {shot && <img src={shot.url} alt={`The ERP screen at the end of BOE ${shot.boe}'s run`} className="w-full rounded-lg border border-slate-200" />}
      </Modal>
    </AppShell>
  );
}
