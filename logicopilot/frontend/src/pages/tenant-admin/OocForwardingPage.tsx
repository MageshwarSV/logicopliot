/** Tenant Admin > OOC Copy Forwarding (16 Dec 2026): the customer's own list of who gets each final OOC copy -
 *  ERP quotation name + branch -> customer emails. Only the pairs added here are forwarded. The OOC mailbox
 *  itself (mode, test, sending) stays with Super Admin. */
import { useState } from "react";
import { FileCheck2 } from "lucide-react";
import { AppShell } from "../../components/AppShell";
import { Alert } from "../../components/ui/Alert";
import { useAuth } from "../../auth/useAuth";
import { OocCustomerEmails } from "../super-admin/OocCopiesPage";

export function OocForwardingPage() {
  const { user } = useAuth();
  const [error, setError] = useState("");
  const [info, setInfo] = useState("");
  return (
    <AppShell
      title="OOC Copy Forwarding"
      icon={<FileCheck2 className="h-6 w-6" />}
      subtitle="ICEGATE's final OOC copy is forwarded to the emails set here for the job's ERP quotation name + branch."
    >
      <div className="flex flex-col gap-4">
        {error && <Alert>{error}</Alert>}
        {info && <p className="rounded-lg bg-emerald-50 px-3.5 py-2.5 text-sm text-emerald-800">{info}</p>}
        {user?.tenant_id && (
          <OocCustomerEmails tenantId={user.tenant_id} tenantName=""
            onError={(s) => { setError(s); if (s) setInfo(""); }} onInfo={(s) => { setInfo(s); setError(""); }} />
        )}
      </div>
    </AppShell>
  );
}
