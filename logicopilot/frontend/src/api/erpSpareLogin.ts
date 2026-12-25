import { apiClient } from "./client";

/** The spare read-only ERP login - see backend app/core/spare_login.py. The password is never sent back. */
export interface SpareLogin {
  /** saved = set on this screen; server = the server's own settings; none = not set at all. */
  source: "saved" | "server" | "none";
  url: string;
  username: string;
  branch: string;
  has_password: boolean;
  changed_by: string;
  changed_at: string | null;
  /** Which login the daily reads use: the branch logins while they are free, or this spare login. */
  reads_with: "branch" | "spare";
  check: { status?: "requested" | "running" | "ok" | "failed"; at?: string; note?: string };
}

export interface SpareLoginInput {
  url: string;
  username: string;
  branch: string;
  /** Empty keeps the saved one. */
  password: string;
}

export async function getSpareLogin(): Promise<SpareLogin> {
  const { data } = await apiClient.get<SpareLogin>("/erp-spare-login");
  return data;
}

/** Saves, and asks the ERP server to try the login. */
export async function saveSpareLogin(body: SpareLoginInput): Promise<SpareLogin> {
  const { data } = await apiClient.put<SpareLogin>("/erp-spare-login", body);
  return data;
}

export async function setReadsWith(reads_with: SpareLogin["reads_with"]): Promise<SpareLogin> {
  const { data } = await apiClient.put<SpareLogin>("/erp-spare-login/reads-with", { reads_with });
  return data;
}

export async function checkSpareLogin(): Promise<SpareLogin> {
  const { data } = await apiClient.post<SpareLogin>("/erp-spare-login/check");
  return data;
}
