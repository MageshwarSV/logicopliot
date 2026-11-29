import { AppShell } from "../../components/AppShell";
import { PrintingSettingsPanel } from "../../components/PrintingSettingsPanel";

/** Tenant Admin > Printers: office printing for this company (agents, printers, options, recent prints). */
export function PrintersPage() {
  return (
    <AppShell title="Printers" subtitle="Print job documents on your office printers - through a small print agent on an office computer.">
      <div className="max-w-5xl">
        <PrintingSettingsPanel canAllow={false} />
      </div>
    </AppShell>
  );
}
