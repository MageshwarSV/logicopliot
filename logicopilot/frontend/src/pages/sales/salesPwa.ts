/** Axiora Sales as a phone app (PWA) - 2026-12-05. Everything here is only for /sales: the manifest and
 * Apple tags are added to <head> while the portal is open, and the service worker (public/sales-sw.js)
 * has scope /sales/, so the rest of Cargora is not affected. The worker caches nothing.
 *
 * Phones: Android Chrome shows "Install app" (beforeinstallprompt) - one tap. iPhone (iOS 16.4+) has no
 * install button: Share > Add to Home Screen, then open the app from the home screen; notifications
 * only work inside the installed app there. */
import * as S from "../../api/sales";

const SCOPE = "/sales/";
let installEvent: (Event & { prompt: () => Promise<void>; userChoice: Promise<{ outcome: string }> }) | null = null;
const listeners = new Set<() => void>();
const changed = () => listeners.forEach((f) => f());

if (typeof window !== "undefined") {
  window.addEventListener("beforeinstallprompt", (e) => { e.preventDefault(); installEvent = e as typeof installEvent; changed(); });
  window.addEventListener("appinstalled", () => { installEvent = null; changed(); });
}

export const onPwaChange = (f: () => void) => { listeners.add(f); return () => { listeners.delete(f); }; };

/** Add the manifest + phone tags to <head> (once) and register the worker. Safe to call on every render. */
export function setupSalesPwa(): void {
  if (typeof document === "undefined" || document.getElementById("sales-manifest")) return;
  const add = (tag: string, attrs: Record<string, string>) => {
    const el = document.createElement(tag);
    Object.entries(attrs).forEach(([k, v]) => el.setAttribute(k, v));
    document.head.appendChild(el);
  };
  add("link", { id: "sales-manifest", rel: "manifest", href: "/sales.webmanifest" });
  // the site has its own icon for iPhone in index.html: the app needs this one, so replace it, not add a second
  document.querySelectorAll('link[rel="apple-touch-icon"], meta[name="theme-color"]').forEach((el) => el.remove());
  add("link", { rel: "apple-touch-icon", href: "/sales-icons/apple-touch-icon.png" });
  // room for the iPhone's bottom bar (env(safe-area-inset-bottom)), and the phone styles in index.css
  document.querySelector('meta[name="viewport"]')?.setAttribute("content", "width=device-width, initial-scale=1.0, viewport-fit=cover");
  document.documentElement.classList.add("sales-app");
  add("meta", { name: "theme-color", content: "#7c3aed" });
  add("meta", { name: "apple-mobile-web-app-capable", content: "yes" });
  add("meta", { name: "mobile-web-app-capable", content: "yes" });
  add("meta", { name: "apple-mobile-web-app-title", content: "Axiora Sales" });
  add("meta", { name: "apple-mobile-web-app-status-bar-style", content: "default" });
  if ("serviceWorker" in navigator) {
    navigator.serviceWorker.register("/sales-sw.js", { scope: SCOPE }).catch(() => { /* old browser / private mode */ });
  }
}

export const isIos = () => /iphone|ipad|ipod/i.test(navigator.userAgent) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
export const isInstalled = () =>
  window.matchMedia?.("(display-mode: standalone)").matches || (navigator as Navigator & { standalone?: boolean }).standalone === true;
export const canInstall = () => installEvent !== null;
export const permission = () => ("Notification" in window ? Notification.permission : "default");
export const BLOCKED = "Notifications are blocked on this phone. Open the phone's Settings > Notifications > Axiora Sales, allow them, then open this app again.";
/** The person tapped Turn off on this phone: do not ask, and do not turn it on again by itself. */
const OFF = "sales-push-off";
export const turnedOffHere = () => { try { return localStorage.getItem(OFF) === "1"; } catch { return false; } };
const setOff = (off: boolean) => { try { if (off) localStorage.setItem(OFF, "1"); else localStorage.removeItem(OFF); } catch { /* private window */ } };
export const pushSupported = () => "serviceWorker" in navigator && "PushManager" in window && "Notification" in window;

export async function install(): Promise<boolean> {
  if (!installEvent) return false;
  await installEvent.prompt();
  const { outcome } = await installEvent.userChoice;
  installEvent = null;
  changed();
  return outcome === "accepted";
}

/** The /sales/ worker once it is active. Not navigator.serviceWorker.ready: that can wait forever. */
async function worker(ms = 8000): Promise<ServiceWorkerRegistration> {
  const until = Date.now() + ms;
  let reg = await navigator.serviceWorker.getRegistration(SCOPE);
  if (!reg) reg = await navigator.serviceWorker.register("/sales-sw.js", { scope: SCOPE });
  while (!reg.active) {
    if (Date.now() > until) throw new Error("The app is still starting. Close it, open it again and retry.");
    await new Promise((r) => setTimeout(r, 200));
  }
  return reg;
}

function keyBytes(b64: string): Uint8Array {
  const s = atob((b64 + "=".repeat((4 - (b64.length % 4)) % 4)).replace(/-/g, "+").replace(/_/g, "/"));
  return Uint8Array.from(s, (c) => c.charCodeAt(0));
}

function asSub(sub: PushSubscription): S.PushSub {
  const j = sub.toJSON();
  return { endpoint: sub.endpoint, keys: { p256dh: j.keys?.p256dh ?? "", auth: j.keys?.auth ?? "" } };
}

/** This phone's subscription, if there is one (does not ask anything). */
export async function currentSub(): Promise<PushSubscription | null> {
  if (!pushSupported()) return null;
  const reg = await navigator.serviceWorker.getRegistration(SCOPE);
  return reg ? reg.pushManager.getSubscription() : null;
}

/** Ask the phone, subscribe it and tell the server. Throws a message to show. */
export async function turnOn(publicKey: string): Promise<void> {
  if (!pushSupported()) throw new Error(isIos() ? "On iPhone, add the app to the Home Screen first and open it from there." : "This browser cannot show notifications.");
  const perm = await Notification.requestPermission();
  if (perm !== "granted") throw new Error(perm === "denied" ? BLOCKED : "Tap Allow when the phone asks.");
  const reg = await worker();
  let sub = await reg.pushManager.getSubscription();
  const key = keyBytes(publicKey);
  if (sub) {
    // a subscription made with another server key cannot be used: make a new one
    const old = sub.options.applicationServerKey ? new Uint8Array(sub.options.applicationServerKey) : null;
    if (!old || old.length !== key.length || old.some((b, i) => b !== key[i])) { await sub.unsubscribe(); sub = null; }
  }
  sub = sub ?? await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: key as BufferSource });
  await S.pushAction("subscribe", asSub(sub));
  setOff(false);
}

export async function turnOff(): Promise<void> {
  setOff(true);
  const sub = await currentSub();
  if (!sub) return;
  await S.pushAction("unsubscribe", asSub(sub)).catch(() => { /* still unsubscribe the phone */ });
  await sub.unsubscribe();
}

export async function sendTest(): Promise<void> {
  const sub = await currentSub();
  if (!sub) throw new Error("Turn notifications on first.");
  await S.pushAction("test", asSub(sub));
}

/** The app is open: unread notifications are read (icon number back to 0, like WhatsApp). */
export async function markSeen(): Promise<void> {
  const nav = navigator as Navigator & { clearAppBadge?: () => Promise<void> };
  try { await nav.clearAppBadge?.(); } catch { /* unsupported */ }
  if (!("serviceWorker" in navigator)) return;
  try {
    const reg = await navigator.serviceWorker.getRegistration(SCOPE);
    reg?.active?.postMessage({ type: "seen" });
  } catch { /* no worker yet */ }
}
