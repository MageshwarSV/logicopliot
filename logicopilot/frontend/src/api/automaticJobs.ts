import apiClient from "./client";

export type AutoStatus = "ok" | "running" | "waiting" | "failed" | "late" | "off" | "quiet";

export interface AutoLine {
  name: string;
  when: string;
  last_at: string | null;
  next_at: string | null;
  status: AutoStatus;
  note: string;
}

export interface AutoJob extends AutoLine {
  key: string;
  what: string;
  group: "fixed" | "often";
  page: string;
  lines: AutoLine[];
}

export async function getAutomaticJobs(): Promise<{ now: string; jobs: AutoJob[]; unread: string[] }> {
  return (await apiClient.get("/automatic-jobs")).data;
}
