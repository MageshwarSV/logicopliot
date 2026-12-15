import { useCallback, useEffect, useState } from "react";
import axios from "axios";
import { FileCheck2, Inbox, ListChecks, RefreshCw } from "lucide-react";
import { AppShell } from "../../components/AppShell";
import { Card } from "../../components/ui/Card";
import { Button } from "../../components/ui/Button";
import { Select } from "../../components/ui/Input";
import { Alert } from "../../components/ui/Alert";
import { EmptyState } from "../../components/ui/EmptyState";
import { SectionHeading } from "../../components/ui/SectionHeading";
import { Pill } from "../../components/ui/StatusBadge";
import { DataTable, type Column } from "../../components/ui/DataTable";
import * as api from "../../api/oocCopies";

/** Super Admin > OOC Copy Automation. First step (read-only): pick a customer mailbox already
 *  connected in Mail intake (e.g. 4S's ICEGATE mailbox imp1@) and see which ICEGATE copies arrive
 *  in it, by type, with the latest final OOC copies and their Bill of Entry number and date.
 *  Nothing is saved, forwarded or attached yet - the automation is built on this page next. */

const STORE_KEY = "ooc-copies-source";
const DAY_OPTIONS = [1, 3, 7, 14, 30];

function when(iso: string | null): string {
  return iso ? new Date(iso).toLocaleString("en-IN", { dateStyle: "medium", timeStyle: "short" }) : "-";
}

function errText(e: unknown): string {
  if (axios.isAxiosError(e)) return (e.response?.data as { detail?: string } | undefined)?.detail ?? e.message;
  return e instanceof Error ? e.message : "Something went wrong";
}

export function OocCopiesPage() {
  const [sourceId, setSourceId] = useState<string | null>(() => localStorage.getItem(STORE_KEY));
  const [days, setDays] = useState(7);
  const [data, setData] = useState<api.OocOverview | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      setData(await api.getOverview(sourceId, days));
    } catch (e) {
      setError(errText(e));
    } finally {
      setLoading(false);
    }
  }, [sourceId, days]);

  useEffect(() => { void load(); }, [load]);

  const pick = (id: string) => {
    const next = id || null;
    setSourceId(next);
    if (next) localStorage.setItem(STORE_KEY, next); else localStorage.removeItem(STORE_KEY);
  };

  const columns: Column<api.OocCopy>[] = [
    { header: "Bill of Entry No", render: (r) => <span className="font-medium text-ink">{r.be_no || "-"}</span> },
    { header: "BE date", render: (r) => r.be_date || "-" },
    { header: "Read by Cargora", render: (r) => when(r.received_at) },
    { header: "Subject", render: (r) => <span className="text-slate-600">{r.subject}</span> },
  ];

  return (
    <AppShell
      title="OOC Copy Automation"
      icon={<FileCheck2 className="h-6 w-6" />}
      subtitle="ICEGATE copy mails (OOC, first copy, e-Gatepass, LEO) from the customer's ICEGATE mailbox."
    >
      <div className="flex flex-col gap-5">
        <Card className="flex flex-wrap items-end gap-4 px-5 py-4">
          <div className="min-w-72">
            <Select label="ICEGATE mailbox" value={sourceId ?? ""} onChange={(e) => pick(e.target.value)}>
              <option value="">Choose a mailbox from Mail intake</option>
              {(data?.sources ?? []).map((s) => (
                <option key={s.id} value={s.id}>{s.email}{s.tenant ? ` - ${s.tenant}` : ""}</option>
              ))}
            </Select>
          </div>
          <div className="w-40">
            <Select label="Period" value={String(days)} onChange={(e) => setDays(Number(e.target.value))}>
              {DAY_OPTIONS.map((d) => <option key={d} value={d}>Last {d} day{d === 1 ? "" : "s"}</option>)}
            </Select>
          </div>
          <Button variant="secondary" onClick={() => void load()} disabled={loading}>
            <RefreshCw className="h-4 w-4" /> Refresh
          </Button>
          <p className="basis-full text-sm text-slate-500">
            Read-only for now: this shows what arrives. Nothing is saved, forwarded or attached to jobs yet.
            The mailbox is read by Mail intake (keep it in Watch only, so nothing is copied into Cargora as a pre-alert).
          </p>
        </Card>

        {error && <Alert>{error}</Alert>}

        {!data?.source ? (
          <Card className="px-5 py-4">
            <EmptyState icon={<Inbox className="h-6 w-6" />} title="Choose the customer's ICEGATE mailbox"
              text="Any mailbox connected under Mail intake can be chosen, e.g. imp1@4slogistics.com for 4S." />
          </Card>
        ) : (
          <>
            <Card className="px-5 py-4">
              <SectionHeading icon={<ListChecks className="h-5 w-5" />}
                title={`Mails by type - ${data.source.email}, last ${data.days} day${data.days === 1 ? "" : "s"}`}
                actions={<Pill tone="slate">{data.total} mails</Pill>} />
              {data.kinds.length === 0 ? (
                <p className="text-sm text-slate-500">No mails read from this mailbox in this period.</p>
              ) : (
                <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
                  {data.kinds.map((k) => (
                    <div key={k.kind} className={`rounded-xl border px-4 py-3 ${k.kind === "ooc_boe" ? "border-emerald-200 bg-emerald-50" : "border-slate-200"}`}>
                      <p className="text-2xl font-semibold text-ink">{k.count}</p>
                      <p className="text-sm text-slate-600">{k.label}</p>
                    </div>
                  ))}
                </div>
              )}
            </Card>

            <Card>
              <div className="px-5 pt-4">
                <SectionHeading icon={<FileCheck2 className="h-5 w-5" />} title="Latest final OOC copies"
                  actions={<Pill tone="emerald">{data.latest_ooc.length}</Pill>} />
              </div>
              <DataTable columns={columns} rows={data.latest_ooc} keyFor={(r) => `${r.be_no}-${r.received_at}-${r.subject}`}
                emptyMessage="No final OOC copy in this period." />
            </Card>
          </>
        )}
      </div>
    </AppShell>
  );
}
