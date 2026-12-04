/* Axiora Sales phone app - service worker (2026-12-05). Scope /sales/ only; the rest of Cargora is untouched.
   It caches NOTHING (every screen always comes fresh from the server); it only shows notifications
   sent by backend app/core/sales_push.py and opens the right page when one is tapped. */
self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", (e) => e.waitUntil(self.clients.claim()));

function setBadge(n) {
  try {
    if (typeof n !== "number") return;
    if (n > 0 && self.navigator.setAppBadge) self.navigator.setAppBadge(n);
    else if (self.navigator.clearAppBadge) self.navigator.clearAppBadge();
  } catch (_) { /* not supported on this phone */ }
}

self.addEventListener("push", (e) => {
  let m = {};
  try { m = e.data ? e.data.json() : {}; } catch (_) { m = { body: e.data ? e.data.text() : "" }; }
  setBadge(m.badge);
  e.waitUntil(self.registration.showNotification(m.title || "Axiora Sales", {
    body: m.body || "",
    icon: "/sales-icons/icon-192.png",
    badge: "/sales-icons/badge-96.png",
    tag: m.tag || undefined,
    renotify: !!m.tag,
    data: { url: m.url || "/sales/" },
  }));
});

self.addEventListener("notificationclick", (e) => {
  e.notification.close();
  const url = new URL((e.notification.data && e.notification.data.url) || "/sales/", self.location.origin).href;
  e.waitUntil((async () => {
    const wins = await self.clients.matchAll({ type: "window", includeUncontrolled: true });
    for (const w of wins) {
      if (!w.url.includes("/sales")) continue;
      // iPhone: focus()/navigate() can throw or do nothing - always fall back to opening a window.
      try {
        await w.focus();
        if ("navigate" in w) { await w.navigate(url); return; }
      } catch (_) { /* fall through */ }
    }
    await self.clients.openWindow(url);
  })());
});
