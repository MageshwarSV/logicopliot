/** Tenant Admin > OOC / LEO Copy Forwarding (16 Dec 2026; LEO 29 Dec): the customer's own list of who gets each final OOC (import) or LEO (export) copy -
 *  ERP quotation name + branch -> customer emails - and the Sent log of every mail sent for the customer.
 *  The OOC mailbox itself (mode, test, sending) stays with Super Admin. */
import { useState } from "react";
import { FileCheck2, Mail, ScrollText, Send } from "lucide-react";
import { AppShell } from "../../components/AppShell";
import { Alert } from "../../components/ui/Alert";
import { Card } from "../../components/ui/Card";
import { Tabs } from "../../components/ui/Tabs";
import type { CopyKind } from "../../api/oocCopies";
import { useAuth } from "../../auth/useAuth";
import { OocCustomerEmails, OocSendLogList } from "../super-admin/OocCopiesPage";

export function OocForwardingPage() {
  const { user } = useAuth();
  const [kind, setKind] = useState<CopyKind>("ooc");
  const [tab, setTab] = useState("emails");
  const [error, setError] = useState("");
  const [info, setInfo] = useState("");
  return (
    <AppShell
      title="OOC / LEO Copy Forwarding"
      icon={<FileCheck2 className="h-6 w-6" />}
      subtitle="ICEGATE's final OOC copy (import) and LEO copy (export) are forwarded to the emails set here for the job's ERP quotation name + branch."
    >
      <div className="flex flex-col gap-4">
        <Tabs value={kind} onChange={(k) => { setKind(k as CopyKind); setError(""); setInfo(""); }} items={[
          { key: "ooc", label: "OOC (Import)", icon: <FileCheck2 className="h-4 w-4" /> },
          { key: "leo", label: "LEO (Export)", icon: <Send className="h-4 w-4" /> },
        ]} />
        {error && <Alert>{error}</Alert>}
        {info && <Card className="border-emerald-200 bg-emerald-50 px-4 py-2.5 text-sm text-emerald-800">{info}</Card>}
        <Tabs value={tab} onChange={(k) => { setTab(k); setError(""); setInfo(""); }} items={[
          { key: "emails", label: "Customer emails", icon: <Mail className="h-4 w-4" /> },
          { key: "log", label: "Sent log", icon: <ScrollText className="h-4 w-4" /> },
        ]} />
        {user?.tenant_id && tab === "emails" && (
          <OocCustomerEmails key={kind} kind={kind} tenantId={user.tenant_id} tenantName=""
            onError={(s) => { setError(s); if (s) setInfo(""); }} onInfo={(s) => { setInfo(s); setError(""); }} />
        )}
        {user?.tenant_id && tab === "log" && <OocSendLogList key={kind} kind={kind} tenantId={user.tenant_id} onError={setError} />}
      </div>
    </AppShell>
  );
}
