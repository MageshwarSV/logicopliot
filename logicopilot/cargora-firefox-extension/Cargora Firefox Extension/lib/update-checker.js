// Tells the person when a newer Job Buddy is on GitHub Releases. It only tells: Chrome does not let an
// extension that was put in with "Load unpacked" replace its own files, so a person does that (sidepanel.js
// shows the steps). Installed from the Chrome Web Store (or a hosted CRX), Chrome updates it by itself and
// none of this runs - see managedByChrome.
export const UPDATE = {
  repository: "https://github.com/senthilpitchai/cargora-job-buddy",   // public, holds only the release zips
  includePrereleases: false,
  everyMinutes: 6 * 60,
  notAgainWithinMs: 30 * 60 * 1000,      // Chrome opened and closed a few times: still one question to GitHub
};

export function repoPath(url) {
  const m = /^https:\/\/github\.com\/([\w.-]+\/[\w.-]+?)(?:\.git)?\/?$/.exec(url || "");
  return m ? m[1] : "";
}

// "v1.10.0" -> [1, 10, 0]; anything else (no three numbers, "latest", a -beta tag) -> null.
export function parseVersion(tag, prereleases = false) {
  const m = /^v?(\d{1,5})\.(\d{1,5})\.(\d{1,5})(-[0-9A-Za-z.-]+)?$/i.exec(String(tag || "").trim());
  return m && (!m[4] || prereleases) ? [Number(m[1]), Number(m[2]), Number(m[3])] : null;
}
export function isNewer(a, b) {
  const x = parseVersion(a, true), y = parseVersion(b, true);
  if (!x || !y) return false;
  for (let i = 0; i < 3; i += 1) if (x[i] !== y[i]) return x[i] > y[i];
  return false;
}

// GitHub's answer -> what is kept, or null when it cannot be used. Links are taken only when they are this
// repository's own pages on github.com.
export function readRelease(r, repo, prereleases = false) {
  if (!r || typeof r !== "object" || r.draft || (r.prerelease && !prereleases)) return null;
  if (!parseVersion(r.tag_name, prereleases)) return null;
  const base = `https://github.com/${repo}/releases/`.toLowerCase();
  const own = (u, part) => (typeof u === "string" && u.toLowerCase().startsWith(base + part) ? u : "");
  const zip = (Array.isArray(r.assets) ? r.assets : []).find((a) => a && /\.zip$/i.test(a.name || "") && own(a.browser_download_url, "download/"));
  const version = String(r.tag_name).trim().replace(/^v/i, "");
  return { version, name: String(r.name || `Version ${version}`).slice(0, 120), notes: String(r.body || "").trim().slice(0, 3000),
           published: r.published_at || "", url: own(r.html_url, "tag/") || `https://github.com/${repo}/releases`,
           zip: zip ? zip.browser_download_url : "" };
}

// Firefox: the browser updates a signed add-on by itself, and the GitHub releases hold the Chrome version only.
export const managedByChrome = (manifest) => !!manifest.update_url || !!manifest.browser_specific_settings;

// One question to GitHub. Returns the new state; a failure keeps what was known and never throws.
export async function askGitHub(state, { force = false, now = Date.now(), get = fetch, cfg = UPDATE } = {}) {
  const repo = repoPath(cfg.repository);
  if (!repo) return { ...state, error: "The update address is not set up." };
  if (now < (state.retryAt || 0)) return state;                                      // GitHub said: not before
  if (!force && now - (state.checkedAt || 0) < cfg.notAgainWithinMs) return state;
  const next = { ...state, checkedAt: now, retryAt: 0, error: "" };
  const sameRepo = state.repo === repo;                                              // the address was changed: start clean
  if (!sameRepo) Object.assign(next, { repo, etag: "", latest: null });
  try {
    const res = await get(`https://api.github.com/repos/${repo}/releases${cfg.includePrereleases ? "?per_page=10" : "/latest"}`, {
      headers: { Accept: "application/vnd.github+json", ...(next.etag ? { "If-None-Match": next.etag } : {}) },
      cache: "no-store", credentials: "omit", signal: AbortSignal.timeout(15000),
    });
    if (res.status === 304) return next;                                             // nothing new since last time
    if (res.status === 404) return { ...next, etag: "", latest: null };              // no release published yet
    if (res.status === 403 || res.status === 429) {
      const wait = Number(res.headers.get("retry-after")) * 1000 || Number(res.headers.get("x-ratelimit-reset")) * 1000 - now;
      return { ...next, retryAt: now + Math.min(Math.max(wait || 0, 60e3), 6 * 3600e3), error: "GitHub is busy. Job Buddy will look again later." };
    }
    if (!res.ok) return { ...next, error: "GitHub did not answer. Job Buddy will look again later." };
    const data = await res.json();
    const all = (Array.isArray(data) ? data : [data]).map((r) => readRelease(r, repo, cfg.includePrereleases)).filter(Boolean);
    const latest = all.reduce((best, r) => (!best || isNewer(r.version, best.version) ? r : best), null);
    if (!latest) return { ...next, error: "The latest release has no usable version number." };
    return { ...next, latest, etag: res.headers.get("etag") || "" };
  } catch (e) {
    return { ...next, error: "No connection to GitHub. Job Buddy will look again later." };
  }
}

// What the panel and the badge show, for the version that is installed.
export function updateView(state, installed) {
  const latest = (state && state.latest) || null;
  const available = !!latest && isNewer(latest.version, installed);
  return { installed, latest, available, checkedAt: (state && state.checkedAt) || 0, error: (state && state.error) || "",
           badge: available && state.acknowledged !== latest.version,
           notReplaced: available && state.restartedFrom === installed };
}
