import { apiClient } from "./client";

export interface PortalThemes {
  themes: Record<string, string>;
  defaults: Record<string, string>;
  portals: Record<string, string>;
  palette: Record<string, string>;
}

export async function getPortalThemes(): Promise<PortalThemes> {
  return (await apiClient.get<PortalThemes>("/portal-themes")).data;
}

/** SaaS Admin only. */
export async function savePortalThemes(themes: Record<string, string>): Promise<PortalThemes> {
  return (await apiClient.put<PortalThemes>("/portal-themes", { themes })).data;
}
