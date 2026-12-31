import { useState } from "react";
import axios from "axios";
import * as financeApi from "../../api/saasFinance";
import { AppShell } from "../../components/AppShell";
import { Card } from "../../components/ui/Card";
import { Button } from "../../components/ui/Button";
import { Alert } from "../../components/ui/Alert";
import { DataTable, type Column } from "../../components/ui/DataTable";
import type { FinanceInvoiceRow } from "../../api/saasFinance";
import { useFinanceInvoices } from "./useFinanceInvoices";
import { formatInr, isOverdue, monthLabel } from "./financeFormat";
import { ManualInvoicesPanel } from "./ManualInvoices";
import { InvoiceEmailModal, MailNotes, confirmPaid } from "./InvoiceEmailModal";

function InvoiceStatusBadge({ row }: { row: FinanceInvoiceRow }) {
  if (row.status === "paid") {
    return <span className="inline-flex items-center rounded-full bg-emerald-50 px-2 py-0.5 text-xs font-medium text-emerald-700 dark:bg-emerald-500/10 dark:text-emerald-300">Paid</span>;
  }
  if (isOverdue(row.period_end, row.status)) {
    return <span className="inline-flex items-center rounded-full bg-rose-50 px-2 py-0.5 text-xs font-medium text-rose-700 dark:bg-rose-500/10 dark:text-rose-300">Overdue</span>;
  }
  return <span className="inline-flex items-center rounded-full bg-amber-50 px-2 py-0.5 text-xs font-medium text-amber-700 dark:bg-amber-500/10 dark:text-amber-300">Unpaid</span>;
}

/** Cross-tenant invoice search. There is no separate "Generate" action to build - a past
 *  month's invoice is finalized lazily the moment it's viewed (see
 *  app/api/v1/saas_finance.py::list_finance_invoices), so simply loading this page finalizes
 *  every tenant's outstanding past months. */
export function SaasFinanceInvoicesPage() {
  const [statusFilter, setStatusFilter] = useState<"" | "unpaid" | "paid">("");
  const [tab, setTab] = useState<"usage" | "manual">("usage");
  const { rows, loading, error, markingId, markPaid, reload } = useFinanceInvoices(
    statusFilter ? { status: statusFilter } : {},
  );
  const [deletingId, setDeletingId] = useState<string | null>(null);
  const [emailing, setEmailing] = useState<{ kind: "usage"; invoiceId: string; tenantId: string } | null>(null);
  const [deleteError, setDeleteError] = useState<string | null>(null);

  async function remove(r: FinanceInvoiceRow) {
    if (!window.confirm(`Delete ${r.invoice_number} (${r.tenant_name}, ${monthLabel(r.period_start.slice(0, 7))})? `
      + "It was raised for a month before the customer's go-live date. This cannot be undone.")) return;
    setDeletingId(r.id);
    setDeleteError(null);
    try {
      await financeApi.deleteUsageInvoice(r.tenant_id, r.id);
      reload();
    } catch (err) {
      setDeleteError(axios.isAxiosError(err) ? err.response?.data?.detail ?? "Could not delete the invoice." : "Could not delete the invoice.");
    } finally {
      setDeletingId(null);
    }
  }

  const columns: Column<FinanceInvoiceRow>[] = [
    { header: "Customer", render: (r) => <span className="font-medium text-slate-900 dark:text-slate-100">{r.tenant_name}</span> },
    { header: "Invoice", render: (r) => (
      <div>{r.invoice_number}<span className="mt-0.5 block text-xs text-slate-500">{monthLabel(r.period_start.slice(0, 7))}</span></div>
    ) },
    { header: "Total Amount", render: (r) => <span className="font-medium">{formatInr(r.total_amount)}</span> },
    { header: "Status", render: (r) => (
      <div>
        <InvoiceStatusBadge row={r} />
        <MailNotes row={r} />
      </div>
    ) },
    {
      header: "",
      render: (r) => (
        <div className="flex items-center justify-end gap-2" onClick={(e) => e.stopPropagation()}>
          <button
            type="button"
            onClick={() => window.open(`/saas-finance/invoices/${r.tenant_id}/${r.id}/print`, "_blank", "noopener")}
            className="text-sm font-medium text-brand-600 hover:underline dark:text-brand-400"
          >
            Preview / Download
          </button>
          <Button variant="secondary" size="sm" onClick={() => setEmailing({ kind: "usage", invoiceId: r.id, tenantId: r.tenant_id })}>
            Email
          </Button>
          {r.status === "unpaid" && (
            <Button variant="secondary" size="sm" isLoading={markingId === r.id} onClick={() => { if (confirmPaid(r.invoice_number)) void markPaid(r.id, r.tenant_id); }}>
              Mark Paid
            </Button>
          )}
          {r.removable && (
            <Button variant="ghost" size="sm" isLoading={deletingId === r.id}
              title="Raised for a month before this customer's go-live date"
              onClick={() => remove(r)}
              className="text-rose-600 hover:text-rose-700 dark:text-rose-400">
              Delete
            </Button>
          )}
        </div>
      ),
    },
  ];

  return (
    <AppShell title="Invoices" subtitle="Every customer's invoice history, in one place.">
      <div className="mb-4 inline-flex rounded-xl border border-slate-200 bg-white p-1 shadow-sm dark:border-slate-700 dark:bg-slate-900">
        {([["usage", "Monthly usage invoices"], ["manual", "Manual invoices"]] as const).map(([k, l]) => (
          <button key={k} type="button" onClick={() => setTab(k)}
            className={`rounded-lg px-4 py-1.5 text-sm font-medium ${tab === k ? "bg-brand-600 text-white shadow-sm" : "text-slate-600 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800"}`}>
            {l}
          </button>
        ))}
      </div>
      {tab === "manual" ? <ManualInvoicesPanel /> : (<>
      <Card className="mb-4 flex items-center gap-3 p-4">
        <label className="text-sm font-medium text-slate-600 dark:text-slate-300">Status</label>
        <select
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value as "" | "unpaid" | "paid")}
          className="rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-sm dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100"
        >
          <option value="">All statuses</option>
          <option value="unpaid">Unpaid</option>
          <option value="paid">Paid</option>
        </select>
      </Card>

      {(error || deleteError) && <div className="mb-4"><Alert>{error || deleteError}</Alert></div>}

      <Card className="p-5">
        {loading ? (
          <p className="text-sm text-slate-400">Loading…</p>
        ) : (
          <DataTable columns={columns} rows={rows} keyFor={(r) => r.id} emptyMessage="No invoices raised yet." />
        )}
      </Card>
      </>)}
      <InvoiceEmailModal target={emailing} onClose={() => setEmailing(null)} onSent={reload} />
    </AppShell>
  );
}
