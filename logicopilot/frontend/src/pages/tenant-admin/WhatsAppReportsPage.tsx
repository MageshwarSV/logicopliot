import { AppShell } from "../../components/AppShell";
import { WhatsAppReportsPanel } from "../../components/WhatsAppReportsPanel";

/** Tenant Admin > WhatsApp Reports: link the company's WhatsApp, tick groups, test, history. */
export function WhatsAppReportsPage() {
  return (
    <AppShell title="WhatsApp Reports" subtitle="Send import snapshots as pictures to your WhatsApp groups.">
      <div className="max-w-4xl">
        <WhatsAppReportsPanel canAllow={false} />
      </div>
    </AppShell>
  );
}
