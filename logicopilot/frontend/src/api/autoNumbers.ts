import { apiClient } from "./client";

// Template Settings > Auto number (backend app/api/v1/auto_numbers.py): a field nobody prints gets the
// customer's own next number.

export interface AutoNumberInput {
  field_label: string;
  /** Only for jobs whose `by_label` field holds `by_value`; both empty = every job. */
  by_label: string;
  by_value: string;
  prefix: string;
  pad_width: number;
  next_no: number;
  only_when_empty: boolean;
  is_active: boolean;
}

export interface AutoNumberSeries extends AutoNumberInput {
  id: string;
  next_text: string;
  given: number;
}

export async function listAutoNumbers(groupId: string): Promise<AutoNumberSeries[]> {
  const { data } = await apiClient.get<AutoNumberSeries[]>(`/onboarding/template/groups/${groupId}/auto-numbers`);
  return data;
}

export async function addAutoNumber(groupId: string, body: AutoNumberInput): Promise<void> {
  await apiClient.post(`/onboarding/template/groups/${groupId}/auto-numbers`, body);
}

export async function changeAutoNumber(id: string, body: AutoNumberInput): Promise<void> {
  await apiClient.put(`/onboarding/template/auto-numbers/${id}`, body);
}

export async function deleteAutoNumber(id: string): Promise<void> {
  await apiClient.delete(`/onboarding/template/auto-numbers/${id}`);
}
