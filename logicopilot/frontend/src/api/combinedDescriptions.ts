import { apiClient } from "./client";
import type { CompositePiece } from "./jobs";

/** One saved Combined Description format (Settings > Combined Descriptions). branch "" = All branches. */
export interface CombinedFormat {
  id: string;
  template_id: string;
  template: string;
  shipment_type: string;
  field: string;
  party: string;
  branch: string;
  pieces: CompositePiece[];
  separators: string[];
  updated_at: string | null;
  updated_by: string;
  /** The format on the party's latest product line - "" = no job of theirs yet. */
  sample: string;
}
/** A template with a Combined Description field - what Add can pick. */
export interface CombinedTemplate { id: string; name: string; shipment_type: string; field: string }

export async function listFormats() {
  const { data } = await apiClient.get<{ formats: CombinedFormat[]; templates: CombinedTemplate[]; can_delete: boolean }>(
    "/combined-descriptions");
  return data;
}

/** Tenant Admin and Manager only. */
export async function deleteFormat(id: string) {
  await apiClient.delete(`/combined-descriptions/${id}`);
}
