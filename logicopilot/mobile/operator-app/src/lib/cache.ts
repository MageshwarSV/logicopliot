// The last answer of each screen, kept on the phone (19 Dec 2026): a screen shows it at once and
// refreshes from the server behind it, so nobody waits on a blank screen. In memory while the app
// runs, and as small JSON files so it is there again after the app was closed. Cleared on sign in
// and log out, so one person never sees another's list. Uses expo-file-system, already in the app.
import {
  deleteAsync, documentDirectory, makeDirectoryAsync, readAsStringAsync, writeAsStringAsync,
} from "expo-file-system/legacy";

const DIR = `${documentDirectory ?? ""}screens/`;
const mem = new Map<string, unknown>();
let dirReady: Promise<void> | null = null;

function fileOf(key: string): string {
  let h = 5381;
  for (let i = 0; i < key.length; i++) h = ((h << 5) + h + key.charCodeAt(i)) | 0;
  return `${DIR}${(h >>> 0).toString(36)}.json`;
}

/** What is already in memory - no waiting. */
export function cachedNow<T>(key: string): T | undefined {
  return mem.get(key) as T | undefined;
}

/** The saved copy from the phone's storage, or undefined. */
export async function readCache<T>(key: string): Promise<T | undefined> {
  if (mem.has(key)) return mem.get(key) as T;
  if (!documentDirectory) return undefined;
  try {
    const saved = JSON.parse(await readAsStringAsync(fileOf(key))) as { key: string; data: T };
    if (saved.key !== key) return undefined;
    mem.set(key, saved.data);
    return saved.data;
  } catch {
    return undefined;
  }
}

export function writeCache(key: string, data: unknown): void {
  mem.set(key, data);
  if (!documentDirectory) return;
  dirReady ??= makeDirectoryAsync(DIR, { intermediates: true }).catch(() => undefined);
  dirReady
    .then(() => writeAsStringAsync(fileOf(key), JSON.stringify({ key, data })))
    .catch(() => undefined);
}

export async function clearCache(): Promise<void> {
  mem.clear();
  dirReady = null;
  if (documentDirectory) await deleteAsync(DIR, { idempotent: true }).catch(() => undefined);
}
