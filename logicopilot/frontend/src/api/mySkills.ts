/** My Skills - a customer's Tenant Admin runs its own skills (backend app/api/v1/my_skills.py). */
import { apiClient } from "./client";
import type { SkillRule, TestResult } from "./skills";

export type MySkill = SkillRule & { own: boolean };
export interface MySkills {
  allowed: boolean; company?: string;
  apply?: { created: boolean; learned: boolean };
  watch?: { last: number; min_accuracy: number };
  rules?: MySkill[];
}
export const getMySkills = () => apiClient.get<MySkills>("/my-skills").then((r) => r.data);
export const testMySkill = (id: string) =>
  apiClient.post<{ result: TestResult; rule: MySkill }>(`/my-skills/${id}/test`, null, { timeout: 60000 }).then((r) => r.data);
export const setMySkillStatus = (id: string, status: "approved" | "draft" | "retired") =>
  apiClient.post<MySkill>(`/my-skills/${id}/status`, { status }).then((r) => r.data);
export const setMySkillActive = (id: string, active: boolean) =>
  apiClient.put<{ id: string; active: boolean }>(`/my-skills/${id}/active`, { active }).then((r) => r.data);
export const myNotForSkills = (id: string, reason = "") =>
  apiClient.post<{ retired: number }>(`/my-skills/${id}/not-for-skills`, { reason }).then((r) => r.data);
export const setMyApply = (kind: "created" | "learned", enabled: boolean) =>
  apiClient.put<{ created: boolean; learned: boolean }>("/my-skills/apply", { kind, enabled }).then((r) => r.data);
export const getMySkillsAllowed = () => apiClient.get<{ allowed: boolean; to_check: number }>("/my-skills/allowed").then((r) => r.data);
