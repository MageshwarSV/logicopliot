import { apiClient } from "./client";

/** Today's numbers for the live dashboard (India time) - see backend app/core/live_dashboard.py. */
export interface LiveData {
  date: string; updated_at: string;
  received: number; received_by_stream: Record<string, number>;
  done: number; done_by_stream: Record<string, number>; done_by_branch: Record<string, number>;
  attention: { arriving_soon: number; waiting_documents: number; not_entered: number; duplicates: number };
  work: { reading: number; checklist: number; approval: number; to_erp: number };
  top_clients?: { name: string; jobs: number }[];
  week: { day: string; received: number; done: number }[];
  yesterday: { received: number; done: number };
  company?: string; screen?: string;
}
export interface Screen { id: string; name: string; enabled: boolean; created_by: string; created_at: string | null; last_used_at: string | null; token?: string }

export const getLive = () => apiClient.get<LiveData>("/live-dashboard").then((r) => r.data);
export const getTv = (token: string) => apiClient.get<LiveData>(`/public/tv/${encodeURIComponent(token)}`).then((r) => r.data);
export const listScreens = () => apiClient.get<{ screens: Screen[] }>("/live-dashboard/screens").then((r) => r.data.screens);
export const addScreen = (name: string) => apiClient.post<Screen>("/live-dashboard/screens", { name }).then((r) => r.data);
export const renewScreen = (id: string) => apiClient.post<Screen>(`/live-dashboard/screens/${id}/renew`).then((r) => r.data);
export const setScreen = (id: string, enabled: boolean) => apiClient.patch<Screen>(`/live-dashboard/screens/${id}`, { enabled }).then((r) => r.data);
export const deleteScreen = (id: string) => apiClient.delete(`/live-dashboard/screens/${id}`).then((r) => r.data);
export const tvUrl = (token: string) => `${window.location.origin}/tv/${token}`;
