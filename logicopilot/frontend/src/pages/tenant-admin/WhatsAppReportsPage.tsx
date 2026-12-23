import { BarChart3 } from "lucide-react";
import { AppShell } from "../../components/AppShell";
import { BiSnapshotsPanel } from "../../components/BiSnapshotsPanel";

/** Tenant Admin > BI Snapshots (was WhatsApp Reports): people, which snapshot goes to whom and
 *  when, and the Sent log. Messages go from Cargora's official WhatsApp number. */
export function WhatsAppReportsPage() {
  return (
    <AppShell title="BI Snapshots" icon={<BarChart3 className="h-6 w-6" />}
      subtitle="Your business snapshots as WhatsApp pictures - to the people you choose, when you choose.">
      <div className="max-w-4xl">
        <BiSnapshotsPanel canAllow={false} />
      </div>
    </AppShell>
  );
}
