/** My Skills - a customer's own skills; the Cargora team (SaaS Admin) gives every final approval.
 *  Backend: app/api/v1/my_skills.py (customer side), app/api/v1/skills.py /skills/requests (SaaS Admin). */
import { apiClient } from "./client";
import type { SkillRule, TestResult } from "./skills";

export type RequestKind = "approve" | "apply" | "stop" | "resume" | "skip_field";
export interface SkillRequest {
  id: string; kind: RequestKind; kind_text: string; detail: { kind?: "created" | "learned"; enabled?: boolean; field?: string };
  stage: "company" | "cargora"; status: "pending" | "approved" | "rejected" | "withdrawn"; note: string; answer: string;
  tenant_id: string; customer: string; rule_id: string | null; rule_title: string;
  requested_by: string; requested_role: string; company_by: string; company_at: string | null;
  decided_by: string; decided_at: string | null; at: string | null;
  rule?: (SkillRule & { use?: SkillRule["use"] }) | null;          // SaaS Admin list only
}
export type MySkill = SkillRule & {
  own: boolean; mine: boolean; can_work: boolean;
  waiting: { id: string; kind: RequestKind; stage: "company" | "cargora"; by: string; at: string | null } | null;
};
export interface MySkills {
  allowed: boolean; company?: string; role?: string;
  apply?: { created: boolean; learned: boolean }; apply_asked?: { created: boolean; learned: boolean };
  watch?: { last: number; min_accuracy: number };
  rules?: MySkill[]; requests?: SkillRequest[];
  news?: number;              // decisions this person has not seen yet
}
export interface SkillCardDraft { skill_id: string | null; skill_name: string; rule_type: string; title: string; plain: string;
  then: { field?: string; value?: unknown }; party_name: string; stream: string }
/** template_id empty + stream = the skill covers every template of that stream (the teach flow's way).
 *  only_if_empty: true = only when the documents leave the field empty; false = always. */
export interface SkillForm { note_id?: string | null; skill_id?: string | null; title: string; plain: string; template_id: string;
  stream?: string; job_field: string; job_field_display: string; value: string; party_name: string; only_if_empty?: boolean }
export interface StreamCount { stream: string; jobs: number; templates: number }
export interface ClientCount { name: string; jobs: number }

/** checklist = Skills from Checklists is switched on for the company (SaaS Admin, Customer access). */
export const getMySkillsAllowed = () => apiClient.get<{ allowed: boolean; to_check: number; news: number; checklist?: boolean }>("/my-skills/allowed").then((r) => r.data);
export const markRequestsSeen = () => apiClient.post<{ seen: number }>("/my-skills/requests/seen").then((r) => r.data);
export const sayMySkill = (audio: Blob, name: string) => {
  const form = new FormData();
  form.append("file", audio, name);
  return apiClient.post<{ note_id: string; text: string }>("/my-skills/teach/voice", form, { timeout: 180000 }).then((r) => r.data);
};
/** Built-in skills (what Cargora already does): Cargora's own + this company's template settings; read-only. */
export const getMyBuiltin = () => apiClient.get<{ rules: MySkill[] }>("/my-skills/builtin").then((r) => r.data.rules);
export const getMySkills = () => apiClient.get<MySkills>("/my-skills").then((r) => r.data);
export const getMyTemplates = () => apiClient.get<{ templates: { id: string; name: string; stream: string }[] }>("/my-skills/templates").then((r) => r.data.templates);
export const getMyJobFields = (templateId: string, stream = "") =>
  apiClient.get<{ fields: { label: string; display: string }[] }>("/my-skills/job-fields", { params: templateId ? { template_id: templateId } : { stream } }).then((r) => r.data.fields);
export const getMyStreams = () => apiClient.get<{ streams: StreamCount[] }>("/my-skills/streams").then((r) => r.data.streams);
export const getMyClients = (stream: string, q = "") =>
  apiClient.get<{ clients: ClientCount[]; party: "importer" | "exporter" }>("/my-skills/clients", { params: { stream, q } }).then((r) => r.data);
export const teachMySkill = (text: string, noteId: string | null = null, context: { stream?: string; party_name?: string } = {}) =>
  apiClient.post<{ note_id: string; english: string; cards: SkillCardDraft[]; questions: string[]; said_always?: boolean }>(
    "/my-skills/teach", { text, note_id: noteId, ...context }, { timeout: 90000 }).then((r) => r.data);
export const saveMySkill = (f: SkillForm) => apiClient.post<MySkill>("/my-skills/rules", f).then((r) => r.data);
export const changeMySkill = (id: string, f: SkillForm) => apiClient.patch<MySkill>(`/my-skills/${id}`, f).then((r) => r.data);
export const testMySkill = (id: string) =>
  apiClient.post<{ result: TestResult; rule: MySkill }>(`/my-skills/${id}/test`, null, { timeout: 60000 }).then((r) => r.data);
const act = (id: string, what: "submit" | "retire" | "stop" | "resume" | "not-for-skills", note = "") =>
  apiClient.post<MySkill>(`/my-skills/${id}/${what}`, { note }).then((r) => r.data);
export const deleteMySkill = (id: string) => apiClient.delete<{ deleted: string }>(`/my-skills/${id}`).then((r) => r.data);
export const submitMySkill = (id: string, note = "") => act(id, "submit", note);
export const retireMySkill = (id: string, note = "") => act(id, "retire", note);
export const stopMySkill = (id: string, note = "") => act(id, "stop", note);
export const resumeMySkill = (id: string, note = "") => act(id, "resume", note);
export const neverASkill = (id: string, note = "") => act(id, "not-for-skills", note);
export const setMyApply = (kind: "created" | "learned", enabled: boolean, note = "") =>
  apiClient.put<{ created: boolean; learned: boolean }>("/my-skills/apply", { kind, enabled, note }).then((r) => r.data);
export const forwardRequest = (id: string, note = "") => apiClient.post<SkillRequest>(`/my-skills/requests/${id}/forward`, { note }).then((r) => r.data);
export const sendBackRequest = (id: string, note = "") => apiClient.post<SkillRequest>(`/my-skills/requests/${id}/send-back`, { note }).then((r) => r.data);
export const withdrawRequest = (id: string) => apiClient.post<SkillRequest>(`/my-skills/requests/${id}/withdraw`).then((r) => r.data);

/** SaaS Admin (Skill Studio > Requests). */
export const getSkillRequests = (status: "pending" | "all" = "pending") =>
  apiClient.get<{ requests: SkillRequest[]; waiting: number }>("/skills/requests", { params: { status } }).then((r) => r.data);
export const decideSkillRequest = (id: string, approve: boolean, answer = "") =>
  apiClient.post<SkillRequest>(`/skills/requests/${id}/decide`, { approve, answer }).then((r) => r.data);
export const decideMyProposal = (id: string, use: boolean) => apiClient.post<MySkill>(`/my-skills/${id}/proposal`, { use }).then((r) => r.data);
