import { apiClient } from "./client";

/** Super Admin > OOC Copy Automation (first step, read-only): ICEGATE copy mails seen in a
 *  customer mailbox connected in Mail intake. */
export interface OocSource { id: string; email: string; name: string; mode: string; tenant: string }
export interface OocKind { kind: string; label: string; count: number }
export interface OocCopy { received_at: string | null; be_no: string; be_date: string; subject: string; sender: string }
export interface OocOverview {
  sources: OocSource[];
  source: OocSource | null;
  days: number;
  total: number;
  kinds: OocKind[];
  latest_ooc: OocCopy[];
}

export async function getOverview(sourceId: string | null, days: number): Promise<OocOverview> {
  const { data } = await apiClient.get<OocOverview>("/ooc-copies/overview", {
    params: { ...(sourceId ? { source_id: sourceId } : {}), days },
  });
  return data;
}
