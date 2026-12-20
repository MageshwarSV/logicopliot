import { apiClient } from "./client";

/** One What's New announcement - a file in docs/announcements/ (see its README.md). */
export interface Announcement {
  key: string;
  title: string;
  /** Second line of the popup header, "" for none. */
  subtitle: string;
  /** Popup header icon name (see whatsNewContent.tsx), "" = sparkles. */
  icon: string;
  /** "major" opens once as a popup; "minor" is only in the list. */
  type: "major" | "minor";
  date: string;
  until: string;
  /** data-whatsnew key of the button to ring, "" for none. */
  highlight: string;
  /** Screen path for "Show me", "" for none. */
  link: string;
  /** File name in /whats-new/, "" for none. */
  image: string;
  body: string;
  seen: boolean;
  used: boolean;
  /** Super Admin only: who it is meant for. */
  audience?: { roles: string[]; customers: string[] };
}

export async function list(): Promise<{ items: Announcement[]; unseen: number }> {
  const { data } = await apiClient.get<{ items: Announcement[]; unseen: number }>("/announcements");
  return data;
}

export async function mark(keys: string[], kind: "seen" | "used" = "seen"): Promise<void> {
  if (!keys.length) return;
  await apiClient.post("/announcements/seen", { keys, kind });
}
