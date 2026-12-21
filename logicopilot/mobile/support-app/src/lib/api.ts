// Talks to the Cargora backend with the Bearer token the server hands to apps
// (/auth/login with token_response=true). Tokens live in the phone's secure store.
// A 401 refreshes once (rotation: the new refresh token replaces the old) and retries.
import Constants from "expo-constants";
import { FileSystemUploadType, uploadAsync } from "expo-file-system/legacy";
import * as SecureStore from "expo-secure-store";

const K_SERVER = "cargora.server";
const K_ACCESS = "cargora.access";
const K_REFRESH = "cargora.refresh";
const K_EMAIL = "cargora.email";
// "Remember me": the password, kept ONLY in the phone's secure storage (Android Keystore /
// iOS Keychain), so the app can sign in again by itself when the server's session ends. Cleared
// on Log out or when Remember me is unticked.
const K_PASS = "cargora.pass";
// The login's role (support / super_admin / sales): a sales login sees only Sales (2026-12-21).
const K_ROLE = "cargora.role";
export const APP_ROLES = ["support", "super_admin", "sales"];

export const BUILD_LABEL: string =
  (Constants.expoConfig?.extra as { buildLabel?: string } | undefined)?.buildLabel ?? "dev";

export const DEFAULT_SERVER: string =
  (Constants.expoConfig?.extra as { defaultServer?: string } | undefined)?.defaultServer ??
  "https://cargora.axioralabs.ai";

// The backend refuses a POST/PUT/DELETE without this header (its CSRF check - app/main.py),
// exactly as the website's own client sends it.
const BASE_HEADERS = { "Content-Type": "application/json", "X-Requested-With": "XMLHttpRequest" };

let server = DEFAULT_SERVER;
let access: string | null = null;
let refresh: string | null = null;
let onSignedOut: (() => void) | null = null;

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

export function setSignedOutHandler(fn: (() => void) | null) {
  onSignedOut = fn;
}

export function getServer() {
  return server;
}

export async function loadSession(): Promise<{ server: string; signedIn: boolean; email: string; remember: boolean; role: string }> {
  server = (await SecureStore.getItemAsync(K_SERVER)) || DEFAULT_SERVER;
  access = await SecureStore.getItemAsync(K_ACCESS);
  refresh = await SecureStore.getItemAsync(K_REFRESH);
  const email = (await SecureStore.getItemAsync(K_EMAIL)) || "";
  const remembered = !!(await SecureStore.getItemAsync(K_PASS));
  const role = (await SecureStore.getItemAsync(K_ROLE)) || "";
  return { server, signedIn: !!refresh || remembered, email, remember: remembered || !email, role };
}

async function saveTokens(a: string | null, r: string | null) {
  access = a;
  refresh = r;
  if (a) await SecureStore.setItemAsync(K_ACCESS, a);
  else await SecureStore.deleteItemAsync(K_ACCESS);
  if (r) await SecureStore.setItemAsync(K_REFRESH, r);
  else await SecureStore.deleteItemAsync(K_REFRESH);
}

function cleanServer(s: string) {
  let v = s.trim().replace(/\/+$/, "");
  if (v && !/^https?:\/\//i.test(v)) v = `https://${v}`;
  return v || DEFAULT_SERVER;
}

async function detail(res: Response): Promise<string> {
  try {
    const body = await res.json();
    if (typeof body?.detail === "string") return body.detail;
    if (Array.isArray(body?.detail)) return body.detail.map((d: { msg?: string }) => d.msg).join("; ");
  } catch {
    // not JSON
  }
  return `Request failed (${res.status})`;
}

export type Me = { id: string; email: string; full_name: string | null; role: string };

export async function login(serverUrl: string, email: string, password: string, remember = true): Promise<Me> {
  const s = cleanServer(serverUrl);
  const res = await fetch(`${s}/api/v1/auth/login`, {
    method: "POST",
    headers: BASE_HEADERS,
    body: JSON.stringify({ email: email.trim(), password, token_response: true }),
  });
  if (!res.ok) throw new ApiError(res.status, await detail(res));
  const body = await res.json();
  const user: Me = body.user;
  if (!APP_ROLES.includes(user.role)) {
    throw new ApiError(403, "This app is for Production Support and Sales logins only.");
  }
  server = s;
  await SecureStore.setItemAsync(K_SERVER, s);
  await SecureStore.setItemAsync(K_EMAIL, email.trim());
  await SecureStore.setItemAsync(K_ROLE, user.role);
  if (remember) await SecureStore.setItemAsync(K_PASS, password);
  else await SecureStore.deleteItemAsync(K_PASS);
  await saveTokens(body.tokens.access_token, body.tokens.refresh_token);
  return user;
}

// "offline" is NOT "signed out". No signal (or the server restarting during a deploy) at the
// moment the access token expired used to wipe the session and show the login screen.
type Renew = "ok" | "offline" | "failed";

/** The server's session ended: sign in again with the remembered email + password, if
 *  Remember me was on. */
async function reLogin(): Promise<Renew> {
  const email = await SecureStore.getItemAsync(K_EMAIL);
  const pass = await SecureStore.getItemAsync(K_PASS);
  if (!email || !pass) return "failed";
  try {
    await login(server, email, pass, true);
    return "ok";
  } catch (e) {
    if (e instanceof ApiError && (e.status === 401 || e.status === 403)) {
      // Wrong password now (changed on the website) - forget it and ask.
      await SecureStore.deleteItemAsync(K_PASS);
      return "failed";
    }
    if (e instanceof ApiError && e.status < 500) return "failed";
    return "offline";      // network error or 5xx: keep the session, try again later
  }
}

let refreshing: Promise<Renew> | null = null;

async function doRefresh(): Promise<Renew> {
  if (!refresh) return reLogin();
  let res: Response;
  try {
    res = await fetch(`${server}/api/v1/auth/refresh`, {
      method: "POST",
      headers: BASE_HEADERS,
      body: JSON.stringify({ refresh_token: refresh, token_response: true }),
    });
  } catch {
    return "offline";
  }
  if (res.status >= 500) return "offline";
  if (!res.ok) return reLogin();
  try {
    const body = await res.json();
    await saveTokens(body.tokens.access_token, body.tokens.refresh_token);
    return "ok";
  } catch {
    return "offline";
  }
}

function refreshOnce(): Promise<Renew> {
  if (!refreshing) refreshing = doRefresh().finally(() => (refreshing = null));
  return refreshing;
}

export async function api<T>(path: string, init: { method?: string; body?: unknown } = {}): Promise<T> {
  const call = () =>
    fetch(`${server}/api/v1${path}`, {
      method: init.method ?? "GET",
      headers: {
        ...BASE_HEADERS,
        ...(access ? { Authorization: `Bearer ${access}` } : {}),
      },
      body: init.body === undefined ? undefined : JSON.stringify(init.body),
    });
  let res = await call();
  if (res.status === 401) {
    const renewed = await refreshOnce();
    if (renewed === "offline") throw new ApiError(0, "Can't reach Cargora - check the connection and pull to refresh.");
    if (renewed === "ok") res = await call();
  }
  if (res.status === 401) {
    await saveTokens(null, null);
    onSignedOut?.();
    throw new ApiError(401, "Signed out - please log in again.");
  }
  if (!res.ok) throw new ApiError(res.status, await detail(res));
  return (await res.json()) as T;
}

/** Sends one file (a voice recording or a photo) as multipart form data. It goes through
 *  expo-file-system's native uploader, NOT fetch: Expo replaces fetch with its own (expo/fetch),
 *  which cannot send a FormData part given as { uri } - the 1.0.3 voice button failed on that. */
export async function upload<T>(path: string, file: { uri: string; name: string; type: string },
  fields?: Record<string, string>): Promise<T> {
  const call = () =>
    uploadAsync(`${server}/api/v1${path}`, file.uri, {
      httpMethod: "POST",
      uploadType: FileSystemUploadType.MULTIPART,
      fieldName: "file",
      mimeType: file.type,
      ...(fields ? { parameters: fields } : {}),
      headers: { "X-Requested-With": "XMLHttpRequest", ...(access ? { Authorization: `Bearer ${access}` } : {}) },
    });
  let res: Awaited<ReturnType<typeof call>>;
  try {
    res = await call();
    if (res.status === 401 && (await refreshOnce()) === "ok") res = await call();
  } catch (e) {
    throw new ApiError(0, `Could not send the file - check the connection and try again. (${(e as Error).message})`);
  }
  let body: unknown = null;
  try { body = JSON.parse(res.body || "null"); } catch { /* not JSON */ }
  if (res.status < 200 || res.status >= 300) {
    const d = (body as { detail?: unknown } | null)?.detail;
    throw new ApiError(res.status, typeof d === "string" ? d : `Upload failed (${res.status})`);
  }
  return body as T;
}

/** Full address + login headers, for showing a ticket photo with <Image source={...} />. */
export function authedSource(path: string) {
  return {
    uri: `${server}/api/v1${path}`,
    headers: { "X-Requested-With": "XMLHttpRequest", ...(access ? { Authorization: `Bearer ${access}` } : {}) },
  };
}

/** The role of a session kept from before the app remembered it (OTA 11): asked once. */
export async function fetchRole(): Promise<string> {
  const me = await api<Me>("/auth/me");
  await SecureStore.setItemAsync(K_ROLE, me.role);
  return me.role;
}

/** Called once at start: no session but Remember me is on - sign in by itself. With no
 *  signal the remembered password still counts: open the app, and sign in once it's back. */
export async function ensureSession(): Promise<boolean> {
  if (refresh) return true;
  return (await reLogin()) !== "failed";
}

export async function logout(pushToken: string | null) {
  try {
    if (pushToken) await api("/support/app/devices/remove", { method: "POST", body: { token: pushToken } });
    if (refresh) {
      await fetch(`${server}/api/v1/auth/logout`, {
        method: "POST",
        headers: BASE_HEADERS,
        body: JSON.stringify({ refresh_token: refresh }),
      });
    }
  } catch {
    // signing out locally is what matters
  }
  await saveTokens(null, null);
  await SecureStore.deleteItemAsync(K_PASS);
  await SecureStore.deleteItemAsync(K_ROLE);
}
