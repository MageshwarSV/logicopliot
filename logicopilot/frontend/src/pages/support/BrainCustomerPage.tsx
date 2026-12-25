/** Production Support - Cargora Brain, the page to show a customer: how much stays as Cargora entered it. No field names. */
import { useEffect, useState } from "react";
import { Brain } from "lucide-react";
import * as brainApi from "../../api/brain";
import type { BrainCustomer } from "../../api/brain";
import { Alert } from "../../components/ui/Alert";
import { Tabs } from "../../components/ui/Tabs";
import { BrainFilters, BrainJobs, BrainScore, ShareTable, WeekBars, useBrainFilters } from "./brainUi";
import { SectionCard, SupportFrame } from "./supportUi";

export function BrainCustomerPage() {
  const f = useBrainFilters();
  const [tab, setTab] = useState("overview");
  const [data, setData] = useState<BrainCustomer | null>(null);
  const [error, setError] = useState(false);

  useEffect(() => {
    if (!f.tenant) return;
    let live = true;
    setData(null); setError(false);
    brainApi.getCustomer({ tenant_id: f.tenant, date_from: f.from, date_to: f.to, stream: f.stream || undefined, importer: f.importer || undefined })
      .then((d) => live && setData(d)).catch(() => live && setError(true));
    return () => { live = false; };
  }, [f.tenant, f.from, f.to, f.stream, f.importer]);

  const loading = !data && !error;
  return (
    <SupportFrame title={data ? `Cargora Brain - ${data.customer}` : "Cargora Brain"} icon={<Brain className="h-6 w-6" />}
      subtitle="How much stays as Cargora entered it.">
      <div className="space-y-4">
        <BrainFilters f={f} importers={data?.volume.importers ?? []} />
        {(error || f.failed) && <Alert>Could not load. Please try again.</Alert>}
        <BrainScore total={data?.after.total} before={data?.before} entered={data?.volume.total.jobs} />
        <Tabs value={tab} onChange={setTab} items={[{ key: "overview", label: "Overview" }, { key: "jobs", label: "Jobs", count: data?.after.total.jobs }]} />
        {tab === "overview" && (
          <div className="grid grid-cols-1 items-start gap-4 xl:grid-cols-2">
            <SectionCard title="Correct, week by week">
              <WeekBars weeks={(data?.after.weeks ?? []).map((w) => ({ week: w.week, jobs: w.jobs, value: w.kept_pct }))} />
            </SectionCard>
            <ShareTable title="By shipment type" rows={data?.after.streams ?? []} loading={loading} />
          </div>
        )}
        {tab === "jobs" && <BrainJobs rows={data?.after.jobs ?? []} loading={loading} />}
      </div>
    </SupportFrame>
  );
}
