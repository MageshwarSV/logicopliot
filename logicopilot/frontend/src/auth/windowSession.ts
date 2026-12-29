/**
 * A Job Buddy job window (/fix/<job>) with a sign-in of its own.
 *
 * The website's sign-in is a cookie every tab of the browser shares. When Job Buddy belongs to
 * somebody else than the website, the server sends the window here with a one-time link after "#"
 * (backend app/api/v1/auth.py open_job). The window swaps it for tokens kept in this window only,
 * so the job opens as the person of the extension and nobody else is signed out.
 */
import axios from "axios";

const KEY = "cargora-window";
const baseURL = import.meta.env.VITE_API_BASE_URL ?? "/api/v1";

interface Tokens { access_token: string; refresh_token: string }

function read(): Tokens | null {
  try {
    return JSON.parse(sessionStorage.getItem(KEY) ?? "null") as Tokens | null;
  } catch {
    return null;
  }
}

const link = window.location.pathname.startsWith("/fix/")
  ? new URLSearchParams(window.location.hash.slice(1)).get("w")
  : null;
if (link) {
  sessionStorage.removeItem(KEY);
  window.history.replaceState(window.history.state, "", window.location.pathname + window.location.search);
}

let own = Boolean(link) || read() !== null;

/** True for a window that is signed in by itself, apart from the browser's cookie. */
export const hasWindowSession = () => own;
export const windowToken = () => read()?.access_token ?? null;

const post = async (path: string, body: object) => {
  const res = await axios.post<{ tokens: Tokens }>(`${baseURL}${path}`, body, {
    headers: { "X-Requested-With": "XMLHttpRequest" },
  });
  sessionStorage.setItem(KEY, JSON.stringify(res.data.tokens));
};

/** Swaps the one-time link, once. Resolves at once for every ordinary page; rejects on a used or old link. */
export const windowReady: Promise<void> = link ? post("/auth/window", { t: link }) : Promise.resolve();
windowReady.catch(() => {
  window.alert("This link has already been used or is too old. Open the job again from Job Buddy.");
  window.close();
});

export const refreshWindow = () =>
  post("/auth/refresh", { refresh_token: read()?.refresh_token, token_response: true, window: true });

/** Somebody typed a login in this window: from here it is an ordinary page of the browser. */
export function leaveWindowSession(): void {
  sessionStorage.removeItem(KEY);
  own = false;
}

/** The sign-in ended: this window never falls back to the other person's cookie. */
export function endWindowSession(): void {
  sessionStorage.removeItem(KEY);
  own = true;
}
