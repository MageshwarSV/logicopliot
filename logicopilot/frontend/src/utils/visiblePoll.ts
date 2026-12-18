/**
 * Polling that pauses while the browser tab is hidden and catches up the moment it is shown
 * again. A tab left open in the background used to keep polling all day: on 18 Dec 2026 the
 * Jobs screens' polls (badge counts, list, notifications, duplicate mails) were most of the
 * ~500 GB a day the database server sent, until it hit its bandwidth cap and production stopped.
 * Returns the clean-up for a useEffect.
 */
export function pollWhileVisible(fn: () => void, ms: number): () => void {
  const tick = () => {
    if (!document.hidden) fn();
  };
  const t = window.setInterval(tick, ms);
  document.addEventListener("visibilitychange", tick);
  return () => {
    window.clearInterval(t);
    document.removeEventListener("visibilitychange", tick);
  };
}
