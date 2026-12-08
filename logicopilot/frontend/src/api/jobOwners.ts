import { apiClient } from "./client";

/** Which jobs an operator owns when a job arrives with no owner: each an empty list = any. */
export interface OwnerRule { clients: string[]; branches: string[]; streams: string[] }
export interface OwnerOperator { id: string; name: string; email: string; rule: OwnerRule }
export interface UnassignedJob { id: string; reference: string; created_at: string | null; status: string; client: string; branch: string; stream: string }
export interface JobOwners { operators: OwnerOperator[]; streams: string[]; branches: string[]; unassigned: UnassignedJob[] }

export const getJobOwners = () => apiClient.get<JobOwners>("/job-owners").then((r) => r.data);
export const getOwnerClients = (q: string, stream = "") =>
  apiClient.get<{ clients: { name: string; jobs: number }[] }>("/job-owners/clients", { params: { q, stream: stream || undefined } }).then((r) => r.data.clients);
export const getOwnerSuggestions = () =>
  apiClient.get<{ suggestions: Record<string, OwnerRule> }>("/job-owners/suggest").then((r) => r.data.suggestions);
export const saveOwnerRule = (userId: string, rule: OwnerRule) =>
  apiClient.put<{ id: string; rule: OwnerRule }>(`/job-owners/${userId}`, rule).then((r) => r.data);
export const assignJob = (jobId: string, userId: string, addClient: boolean) =>
  apiClient.post<{ client_added: string }>("/job-owners/assign", { job_id: jobId, user_id: userId, add_client: addClient }).then((r) => r.data);
