/* Axiora Sales phone app - service worker (2026-12-05). Scope /sales/ only; the rest of Cargora is untouched.
   It caches NOTHING (every screen always comes fresh from the server); it only shows notifications
   sent by backend app/core/sales_push.py and opens the right page when one is tapped. */
self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", (e) => e.waitUntil(self.clients.claim()));

/* The app-icon number works like WhatsApp: +1 for every notification, back to 0 when the app is opened
   (the page sends "seen"). The count is the only thing stored - one number, not a page cache. */
const BADGE_KEY = "/__sales_unread__";
async function readUnread() {
  try { const r = await (await caches.open("sales-badge")).match(BADGE_KEY); return r ? Number(await r.text()) || 0 : 0; } catch (_) { return 0; }
}
async function writeUnread(n) {
  try { await (await caches.open("sales-badge")).put(BADGE_KEY, new Response(String(n))); } catch (_) { /* private mode */ }
  try {
    if (n > 0 && self.navigator.setAppBadge) await self.navigator.setAppBadge(n);
    else if (self.navigator.clearAppBadge) await self.navigator.clearAppBadge();
  } catch (_) { /* this phone shows no number */ }
}

self.addEventListener("message", (e) => {
  if (e.data && e.data.type === "seen") {
    e.waitUntil((async () => {
      await writeUnread(0);
      for (const n of await self.registration.getNotifications()) n.close();   // like WhatsApp: opened = read
    })());
  }
});

self.addEventListener("push", (e) => {
  let m = {};
  try { m = e.data ? e.data.json() : {}; } catch (_) { m = { body: e.data ? e.data.text() : "" }; }
  e.waitUntil((async () => {
    await writeUnread((await readUnread()) + 1);
    await self.registration.showNotification(m.title || "Axiora Sales", {
    body: m.body || "",
    icon: "/sales-icons/icon-192.png",
    badge: "/sales-icons/badge-96.png",
    tag: m.tag || undefined,
    renotify: !!m.tag,
    data: { url: m.url || "/sales/" },
  });
  })());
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
