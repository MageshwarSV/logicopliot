/** Super Admin > ERP & Integrations > ERP Job Register (moved out of Skill Studio 16 Dec 2026: the register
 *  is a copy of Live IMPEX's job list kept by the robot - OOC Copy Automation and the coverage report read
 *  it - not a skill). Same screen as before: the register, Read now / Stop, the gap list, Quotation read. */
import { ClipboardList } from "lucide-react";
import { AppShell } from "../../components/AppShell";
import { ErpRegister } from "../skills/ErpRegister";

export function ErpRegisterPage() {
  return (
    <AppShell
      title="ERP Job Register"
      icon={<ClipboardList className="h-6 w-6" />}
      subtitle="Live IMPEX's jobs, read by the robot with the spare login: BE number, quotation name + branch, report status."
    >
      <ErpRegister />
    </AppShell>
  );
}
