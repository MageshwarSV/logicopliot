import { useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import { Link, useSearchParams } from "react-router-dom";
import axios from "axios";
import { AppShell } from "../../components/AppShell";
import { ModeIcon } from "../../components/ModeIcon";
import { BUCKETS, GROUP_LABELS } from "../../components/JobsOverview";
import { Button } from "../../components/ui/Button";
import { Card } from "../../components/ui/Card";
import { DataTable, type Column } from "../../components/ui/DataTable";
import {
  ArrowPathIcon, CalendarIcon, CheckCircleIcon, DocumentIcon, DownloadIcon, ExclamationTriangleIcon,
  LayersIcon, MailIcon, PlusIcon, SearchIcon, SortIcon,
} from "../../components/ui/icons";
import * as duplicateApi from "../../api/duplicateEmails";
import { Modal } from "../../components/ui/Modal";
import { Select } from "../../components/ui/Input";
import { Alert } from "../../components/ui/Alert";
import * as jobsApi from "../../api/jobs";
import * as emailApi from "../../api/email";
import * as tenantsApi from "../../api/tenants";
import { displayStatusLabel } from "../../utils/statusDisplay";
import { formatDate, formatDateTime, formatTime } from "../../utils/dateTime";
import * as usersApi from "../../api/users";
import type { Job, JobEvent } from "../../types/jobs";
import type { Tenant } from "../../types/tenant";
import type { User } from "../../types/auth";
import { useAuth } from "../../auth/useAuth";

// How many rows load at a time — loading a tenant's entire history in one request is what
// was making this page slow to open. The FIRST batch is small on purpose, so something is on
// screen almost immediately; every batch after that loads automatically in the background
// (see the auto-continue effect below) rather than waiting for the operator to scroll down to
// it, so the rest streams in quietly instead of the page staying empty-feeling.
const INITIAL_BATCH_SIZE = 5;
const PAGE_SIZE = 20;
const QUICK_ALL = "__all__";
/** Assigned To filter: jobs with no operator. Same value the backend count understands. */
const UNASSIGNED = "__unassigned__";

// Quick filter / customer / status / assignee / date range used to live only in component
// state, so navigating away (Dashboard, a job's own detail page, anywhere) and back remounted
// this page from scratch and silently reset every one of them - group/bucket already survive
// this via the URL (see searchParams above); these six did not. Session-scoped, not
// permanent: a brand new tab or a fresh login starts clean, same as before this existed -
// only round-tripping within the same browser session now keeps what you set.
const JOBS_FILTERS_STORAGE_KEY = "jobs-list-filters";

/** The quick-filter choices. "custom" is not offered as a starting point - it is what the
 *  filter becomes when someone types their own dates into From/To, so the dropdown stops
 *  claiming a named range it no longer describes. */
type QuickKey =
  | "today" | "yesterday" | "7" | "30" | "this_month" | "prev_month" | "all" | "custom";

interface StoredJobsFilters {
  quick: QuickKey;
  customer: string;
  erpBranch: string;
  assignedTo: string;
  shipmentType: string;
  dateFrom: string;
  dateTo: string;
}

// The Jobs list's four screens - which one is active lives in the URL (?category=...), set
// by the real left-nav links (AppShell.tsx's jobCategoryLinks) - not in component state, the
// same way group/bucket (a dashboard box click) already work. Omitted entirely (a plain visit
// to /jobs, or a dashboard box click that sets group/bucket but not category) means "every
// category", unchanged from before this feature existed - only clicking one of the four nav
// links actually narrows it. See Job.category / _category_condition in api/v1/jobs.py.
//
// "completed" is kept here even though no nav link points at it any more (the old, separate
// "ERP Verified Jobs" screen was removed 2026-11-10) - a stale bookmark/link with
// ?category=completed still resolves to a real title instead of "undefined", and the backend
// still accepts it (identical to "submitted" now).
const CATEGORY_TITLES: Record<string, string> = {
  new: "New Jobs",
  missing: "Missing Documents",
  failed: "ERP Failed Jobs",
  submitted: "ERP Submitted Jobs",
  completed: "ERP Verified Jobs",
};

// Which screen a set of filters belongs to. The four sidebar screens each keep their
// own; a plain /jobs visit and a dashboard box click share the "all" bucket, since
// neither narrows to a category.
function filtersScope(category: string | undefined): string {
  return category ?? "all";
}

/** localStorage, NOT sessionStorage.
 *
 *  Opening a job opens a NEW TAB, and sessionStorage is per tab - the new tab starts with
 *  nothing, so coming back through "All jobs" landed on an unfiltered list every time. The
 *  filters survived navigating between screens and then silently reset on the one journey
 *  an operator makes constantly: open a job, come back.
 *
 *  localStorage is shared across every tab of the same site, so the filter an operator set
 *  is the filter they come back to, whichever tab they come back in.
 *
 *  Wrapped because every access can throw: a private window, blocked site data, or storage
 *  that is simply full. A filter is a convenience, never a reason to fail to render a
 *  screen - the same convention this file already uses for the remembered email address. */
const filtersStore = {
  read(): string | null {
    try {
      return window.localStorage.getItem(JOBS_FILTERS_STORAGE_KEY);
    } catch {
      return null;
    }
  },
  write(value: string): void {
    try {
      window.localStorage.setItem(JOBS_FILTERS_STORAGE_KEY, value);
    } catch {
      /* best effort - worst case the filters reset, exactly as before this existed */
    }
  },
};

function readStoredJobsFilters(category?: string): Partial<StoredJobsFilters> {
  try {
    const raw = filtersStore.read();
    if (!raw) return {};
    const parsed = JSON.parse(raw) as Record<string, Partial<StoredJobsFilters>>;
    // Written by an older build as one flat object shared by every screen. Reading it as
    // this screen's own is the closest honest answer, and the next write replaces it with
    // the per-screen shape anyway.
    if (parsed && typeof parsed === "object" && "quick" in parsed) {
      return parsed as Partial<StoredJobsFilters>;
    }
    return parsed?.[filtersScope(category)] ?? {};
  } catch {
    // A private window, blocked storage, or a malformed stored value - fall through to the
    // same defaults as before this existed rather than breaking the page over a convenience.
    return {};
  }
}

/** A filter's options plus the value currently applied, if the list does not have it.
 *  Without this, a <select> whose value is not among its options SHOWS its first option
 *  ("All assignees") while the list is still filtered by the hidden value - e.g. the menu's
 *  own default of "me" for a viewer who is not an operator, or a branch remembered from an
 *  earlier visit whose jobs are not loaded yet. Rows then vanish behind a filter nobody sees. */
function withSelected(options: string[], selected: string): string[] {
  if (!selected || selected === QUICK_ALL || selected === UNASSIGNED || options.includes(selected)) return options;
  return [...options, selected].sort((a, b) => a.localeCompare(b));
}

export function JobsPage() {
  const { user } = useAuth();
  const [searchParams, setSearchParams] = useSearchParams();
  // Set by pressing one of the operator dashboard's boxes — the list then shows exactly
  // what that box counted, server-side (see group/bucket in app/api/v1/jobs.py).
  const group = searchParams.get("group");
  const bucket = searchParams.get("bucket") ?? "all";
  // The Jobs list's own screen - set by one of the five real nav links (see AppShell.tsx).
  // undefined (not "new") when absent, so a plain /jobs visit or a dashboard box click still
  // shows everything, exactly as before this feature existed - see CATEGORY_TITLES above.
  const categoryParam = searchParams.get("category");
  const category: "new" | "missing" | "failed" | "submitted" | "completed" | undefined =
    categoryParam === "new" || categoryParam === "missing" || categoryParam === "failed" ||
    categoryParam === "submitted" || categoryParam === "completed"
      ? categoryParam
      : undefined;
  // Only these two roles ever see jobs outside their own tenant — the tenant filter and
  // column are pointless (and the /tenants call would just 403) for anyone else.
  const crossTenant = user?.role === "admin" || user?.role === "super_admin";
  // "Type of shipment" is Super Admin's own filter - explicitly narrower than crossTenant
  // above, which also includes admin.
  const isSuperAdmin = user?.role === "super_admin";
  const [jobs, setJobs] = useState<Job[]>([]);
  const jobsRef = useRef<Job[]>([]);
  useEffect(() => {
    jobsRef.current = jobs;
  }, [jobs]);
  const [hasMore, setHasMore] = useState(true);
  const [loadingMore, setLoadingMore] = useState(false);
  const [groups, setGroups] = useState<jobsApi.AvailableGroup[]>([]);
  const [tenants, setTenants] = useState<Tenant[]>([]);
  const [tenantFilter, setTenantFilter] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [modalOpen, setModalOpen] = useState(false);
  const [groupId, setGroupId] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [deletingId, setDeletingId] = useState<string | null>(null);
  const [checkingMail, setCheckingMail] = useState(false);
  const [mailMsg, setMailMsg] = useState<string | null>(null);
  // Clicking a row's own Date cell (not the row itself, which opens the job) pops up its full
  // status log with a timestamp on every entry - "when did this actually move" answered right
  // from the list, without opening the job just to find out.
  const [historyJob, setHistoryJob] = useState<Job | null>(null);
  const [historyRows, setHistoryRows] = useState<JobEvent[]>([]);
  const [historyLoading, setHistoryLoading] = useState(false);
  const [historyError, setHistoryError] = useState<string | null>(null);

  function openHistory(j: Job) {
    setHistoryJob(j);
    setHistoryRows([]);
    setHistoryError(null);
    setHistoryLoading(true);
    jobsApi
      .jobHistory(j.id)
      .then(setHistoryRows)
      .catch(() => setHistoryError("Could not load this job's history."))
      .finally(() => setHistoryLoading(false));
  }
  // Which row's "⋮" menu is open — one at a time, closed by its own backdrop click.
  const [openMenuId, setOpenMenuId] = useState<string | null>(null);
  // Where the row menu opens, in screen coordinates. The table sits in an overflow-x-auto box,
  // which clips anything absolutely positioned below its last row - with one job on the page
  // the Delete item was hidden. A fixed-position menu is not clipped by it.
  const [menuPos, setMenuPos] = useState<{ top?: number; bottom?: number; right: number }>({ right: 0 });
  useEffect(() => {
    if (!openMenuId) return;
    const close = () => setOpenMenuId(null);
    window.addEventListener("scroll", close, true);
    window.addEventListener("resize", close);
    return () => {
      window.removeEventListener("scroll", close, true);
      window.removeEventListener("resize", close);
    };
  }, [openMenuId]);
  // Mode tabs: a personal-assignment filter, not a general one — only shown for operator/gk2,
  // and only when that user actually has modes assigned (assigned_modes on their own profile,
  // already loaded at login — no extra request). "All" plus one tab per assigned mode.
  // Applied client-side to whatever has loaded so far, same as before pagination existed.
  const assignedModes = user?.modes ?? [];
  // A Tenant Admin has no personal mode assignment, so the tabs never showed on their jobs
  // workspace (the one their "Jobs" link opens). They oversee every shipment type, so they get
  // all four - the same tab row an operator sees.
  const modeTabModes =
    user?.role === "tenant_admin" ? ["Air Export", "Air Import", "Sea Export", "Sea Import"] : assignedModes;
  const showModeTabs =
    user?.role === "tenant_admin" ||
    ((user?.role === "operator" || user?.role === "gk2" || user?.role === "manager") && assignedModes.length > 0);
  const [activeModeTab, setActiveModeTab] = useState<string>("All");
  // A BL / HAWB is an import document. A user who only works export modes - or anyone looking
  // at an export tab - has no use for that column, so it is left out for them.
  const isExportMode = (m: string) => /export/i.test(m);
  const hideBlColumn =
    (assignedModes.length > 0 && assignedModes.every(isExportMode)) ||
    (activeModeTab !== "All" && isExportMode(activeModeTab));
  const [savingEtaId, setSavingEtaId] = useState<string | null>(null);
  // A Manager and a Tenant Admin work jobs as Gate Keeper 1 does (2026-12-06).
  const canEditEta = ["operator", "manager", "tenant_admin", "super_admin", "admin"].includes(user?.role ?? "");
  // Who can assign a job to an operator — same roles the backend's PATCH /jobs/{id}/assign
  // accepts. Always editable, even after a job already has someone assigned — reassigning
  // just overwrites the previous value, there is no lock to work around.
  const canAssign = ["operator", "manager", "tenant_admin", "super_admin", "admin"].includes(user?.role ?? "");
  const [operators, setOperators] = useState<User[]>([]);
  const [savingAssignId, setSavingAssignId] = useState<string | null>(null);
  // Quick filter — date range + customer. Lives here, not on the dashboard, so it only ever
  // narrows what you are already looking at. Applied client-side to whatever has loaded so
  // far (same as the mode tabs), since it is a personal refinement rather than the kind of
  // thing worth a dedicated server filter the way the dashboard's group/bucket boxes are.
  // Defaults to "today" for a plain visit to Jobs — but NOT when arriving from a dashboard
  // box (group/bucket set): that click already means "show me exactly what that box
  // counted", server-side, for whatever bucket was pressed (This Week/Month/Overall
  // included). Stacking a client-side "today" filter on top of an "Overall" bucket click
  // would have hidden almost everything the box just promised to show.
  const storedFilters = readStoredJobsFilters(categoryParam ?? undefined);
  // Set by the operator's own login redirect (see ROLE_HOME in LoginPage.tsx) - takes priority
  // over whatever was previously stored, the same way `group` already does, so every fresh
  // sign-in lands on the same default view regardless of what was left over from last time.
  //
  // Applied via an EFFECT, not a one-time useState initializer - found live: right after the
  // redirect from login, this page can mount a render or two before useSearchParams settles on
  // the final URL, so an initializer (which only ever runs once, at that very first render)
  // permanently missed quick=/assignedTo= and silently fell back to "today"/All assignees -
  // indistinguishable from the feature doing nothing, and only ever fixed by a full reload
  // (which has no such race, the URL is already final before this page mounts at all). An
  // effect re-applies these every time quickParam/assignedToParam actually change, so it keeps
  // working regardless of exactly when react-router's own state catches up.
  const quickParam = searchParams.get("quick");
  const assignedToParam = searchParams.get("assignedTo");
  const [quick, setQuick] = useState<QuickKey>(() => storedFilters.quick ?? "today");
  const [customer, setCustomer] = useState<string>(() => storedFilters.customer ?? QUICK_ALL);
  const [erpBranch, setErpBranch] = useState<string>(() => storedFilters.erpBranch ?? QUICK_ALL);
  const [assignedTo, setAssignedTo] = useState<string>(() => storedFilters.assignedTo ?? QUICK_ALL);
  // Search by Job No or BL / Air Waybill No (the "BL No" column - the HAWB on an air job).
  // Compared on letters and digits only, so "45T 0523984" and "45t-0523984" both find
  // 45T0523984. While it has text, the other filters are paused - a number typed in should
  // find its job even outside "Last 7 days" or someone else's queue.
  const [jobSearch, setJobSearch] = useState("");
  const searchKey = jobSearch.replace(/[^A-Za-z0-9]/g, "").toUpperCase();
  useEffect(() => {
    // EVERY client-side refinement (quick date range, customer, status, assignee, shipment
    // type) used to be stored in ONE set shared by all five screens, with no idea which it
    // was last set on - so a "Status: Duplicate" left over from New Jobs silently hid EVERY
    // job on, say, ERP Verified Jobs (none of which are ever "Duplicate") until the operator
    // noticed and pressed Reset by hand. Found live.
    //
    // Clearing them on every screen change fixed that, but at the cost of discarding a
    // filter the operator had deliberately set, every time they looked at another screen
    // and came back. They are now stored per screen instead, which settles both: see the
    // restore just below, and filtersScope() for the key each screen writes under.
    // A date filter named in the link itself (the top bar's "Fix now · Failed jobs" sends
    // quick=all) wins over whatever this screen last saved - otherwise the saved "Today" hid
    // the older failures the button was counting.
    const urlQuick: QuickKey | null =
      quickParam === "today" || quickParam === "7" || quickParam === "30" || quickParam === "all" ? quickParam : null;
    if (group || category) {
      // Restore what was last set ON THIS SCREEN, rather than clearing everything.
      //
      // Clearing was right while all five screens shared one stored set: a "Status:
      // Duplicate" picked on New Jobs then hid every job on ERP Verified Jobs, which has
      // none, and the screen looked empty for no visible reason. But it also discarded a
      // filter the operator had deliberately set, every time they glanced at another
      // screen and came back.
      //
      // Storing per screen settles both: nothing leaks between them, so that bug cannot
      // return, and nothing is lost either. A screen never visited before has nothing
      // stored and falls back to the same blank defaults clearing used to produce.
      const own = readStoredJobsFilters(category ?? undefined);
      setCustomer(own.customer ?? QUICK_ALL);
      setErpBranch(own.erpBranch ?? QUICK_ALL);
      setShipmentType(own.shipmentType ?? QUICK_ALL);
      setDateFrom(own.dateFrom ?? "");
      setDateTo(own.dateTo ?? "");
      // A screen that has been filtered before keeps exactly what was set there, date
      // range and assignee included. One opened for the first time has nothing stored and
      // falls through to the defaults below, the same ones clearing used to produce.
      if (category && own.quick && own.assignedTo) {
        setQuick(urlQuick ?? own.quick);
        setAssignedTo(own.assignedTo);
        return;
      }
    }
    // A dashboard box click means "show me exactly what this box counted" - "all time", every
    // assignee, no narrowing beyond what the box itself already applied server-side.
    if (group) {
      setQuick("all");
      setAssignedTo(QUICK_ALL);
      return;
    }
    // One of the five sidebar menus (New Jobs/Missing Documents/ERP Failed/Submitted/Verified)
    // means "show ME what's waiting on ME right now" - the user's own explicit default,
    // applied every time any of these five is opened, not just once at login (ROLE_HOME's
    // own quick=7&assignedTo=me for the very first New Jobs visit is just this same default,
    // reached a different way - redundant with this, not overridden by it).
    if (category) {
      setQuick(urlQuick ?? "7");
      // Needs user.full_name, which may not have loaded yet on the very first render - this
      // effect re-runs the moment it does (same mechanism the assignedToParam effect below
      // already uses), so it still lands on "me" rather than silently staying "all assignees".
      if (user?.full_name) setAssignedTo(user.full_name);
      return;
    }
    if (quickParam === "today" || quickParam === "7" || quickParam === "30" || quickParam === "all") {
      setQuick(quickParam);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [group, category, quickParam, user?.full_name]);
  useEffect(() => {
    if (assignedToParam === "me") {
      // Names the CURRENT operator, whose own display name isn't known until the user
      // profile itself has loaded - this effect simply re-runs once it has (same mechanism,
      // one more dependency).
      if (user?.full_name) setAssignedTo(user.full_name);
    } else if (assignedToParam) {
      setAssignedTo(assignedToParam);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [assignedToParam, user?.full_name]);
  // Type of shipment (mode) - "All" plus whatever modes actually have jobs among those
  // loaded. Reacts to the tenant filter for free: picking a tenant already narrows `jobs`
  // server-side, so this list naturally shows only that tenant's own created/assigned modes.
  const [shipmentType, setShipmentType] = useState<string>(() => storedFilters.shipmentType ?? QUICK_ALL);
  const [dateFrom, setDateFrom] = useState<string>(() => storedFilters.dateFrom ?? "");
  const [dateTo, setDateTo] = useState<string>(() => storedFilters.dateTo ?? "");

  // Keep the stored filters in sync with whatever is currently selected, so the NEXT time
  // this page mounts (coming back from Dashboard, a job, anywhere) it restores exactly this.
  useEffect(() => {
    try {
      // Under THIS screen's own key, merged into whatever the other screens have
      // stored, so saving New Jobs' filters never overwrites ERP Verified's.
      const raw = filtersStore.read();
      let all: Record<string, unknown> = {};
      try {
        const parsed = raw ? JSON.parse(raw) : {};
        // An older build's flat object is dropped rather than merged - its values belong
        // to no particular screen, and keeping them would reintroduce the leak.
        all = parsed && typeof parsed === "object" && !("quick" in parsed) ? parsed : {};
      } catch {
        all = {};
      }
      all[filtersScope(category)] = {
        quick, customer, erpBranch, assignedTo, shipmentType, dateFrom, dateTo,
      };
      filtersStore.write(JSON.stringify(all));
    } catch {
      // Best-effort only - worst case, filters just reset on the next visit, exactly like
      // before this existed.
    }
  }, [category, quick, customer, erpBranch, assignedTo, shipmentType, dateFrom, dateTo]);

  async function loadFirstPage() {
    setLoading(true);
    setError(null);
    try {
      const [jobList, groupList] = await Promise.all([
        jobsApi.listJobs({
          tenantId: tenantFilter || undefined,
          limit: INITIAL_BATCH_SIZE,
          offset: 0,
          group: group ?? undefined,
          bucket,
          category,
        }),
        jobsApi.listAvailableGroups(),
      ]);
      setJobs(jobList);
      setHasMore(jobList.length === INITIAL_BATCH_SIZE);
      setGroups(groupList);
      if (groupList[0]) setGroupId(groupList[0].id);
    } catch {
      setError("Failed to load jobs. Is the backend running?");
    } finally {
      setLoading(false);
    }
  }

  async function loadMore() {
    // The sentinel can already be "in view" the instant the page mounts — the table is
    // empty while `loading` is true, so the whole page is short enough to put it in the
    // viewport before loadFirstPage has even resolved. Without this guard that races
    // loadFirstPage's own fetch and appends a duplicate first page on top of it.
    if (loading || loadingMore || !hasMore || pastDateWindow) return;
    setLoadingMore(true);
    try {
      const more = await jobsApi.listJobs({
        tenantId: tenantFilter || undefined,
        limit: PAGE_SIZE,
        offset: jobsRef.current.length,
        group: group ?? undefined,
        bucket,
        category,
      });
      setJobs((prev) => [...prev, ...more]);
      setHasMore(more.length === PAGE_SIZE);
    } catch {
      // The sentinel just won't advance again until it re-enters view; rows already
      // loaded stay exactly as they are.
    } finally {
      setLoadingMore(false);
    }
  }

  // Re-fetches exactly the window already loaded, to catch status changes live (ERP outcomes,
  // a fresh GK2 approval, a Verified press moving a job off this screen entirely) WITHOUT
  // resetting scroll position or re-triggering "load more".
  async function refreshCurrentWindow() {
    const count = Math.max(jobsRef.current.length, PAGE_SIZE);
    try {
      const fresh = await jobsApi.listJobs({
        tenantId: tenantFilter || undefined,
        limit: count,
        offset: 0,
        group: group ?? undefined,
        bucket,
        category,
      });
      setJobs(fresh);
      setHasMore(fresh.length === count);
    } catch {
      // Leave the current view as-is — a missed refresh tick is not worth an error banner.
    }
  }

  useEffect(() => {
    if (crossTenant) tenantsApi.listTenants().then(setTenants).catch(() => {});
  }, [crossTenant]);

  // The assign dropdown's candidate list — every operator in the tenant, filtered per-row to
  // whichever ones are scoped to that job's own mode. Fetched once; nothing about it changes
  // per row so there is no reason to re-fetch it.
  // Also loaded for everyone else who sees the "Assigned To" filter (Tenant Admin, GK2,
  // Manager): without it a Tenant Admin's filter offered "All assignees" and nothing else.
  useEffect(() => {
    if (user) usersApi.listUsers().then(setOperators).catch(() => {});
  }, [user]);

  useEffect(() => {
    loadFirstPage();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [tenantFilter, group, bucket, category]);

  useEffect(() => {
    // 15s, not 4s - this re-fetches every row currently loaded (which grows with how far an
    // operator has scrolled, uncapped), fully enriched per job. A 4s interval across every
    // open Jobs list tab was part of what exhausted the database connection pool under real
    // concurrent use (see the dashboards' identical change) - 15s is still well inside "feels
    // live" for a status change, at well under half the request volume.
    const t = window.setInterval(refreshCurrentWindow, 15000);
    return () => window.clearInterval(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [tenantFilter, group, bucket, category]);

  // Auto-continue loading in the background: the fast 5-row first batch is what the operator
  // actually waits on, then every batch after that loads on its own, without needing a scroll
  // to trigger it — by the time anyone scrolls down, the rest is usually already there. Fires
  // again each time `jobs` grows (one batch finishing triggers the next) until hasMore is
  // false or the date filter says going further back is pointless (pastDateWindow).
  useEffect(() => {
    if (loading || loadingMore || !hasMore || pastDateWindow) return;
    loadMore();
    // quick/dateFrom/dateTo: so a filter change re-captures loadMore's CURRENT pastDateWindow
    // guard immediately, rather than only once jobs.length/hasMore/etc happen to change too.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [jobs.length, hasMore, loading, loadingMore, tenantFilter, group, bucket, category, quick, dateFrom, dateTo]);

  async function checkEmail() {
    setCheckingMail(true);
    setMailMsg(null);
    setError(null);
    try {
      const res = await emailApi.pullEmail();
      if (!res.ok) {
        setMailMsg(`Mailbox error: ${res.error ?? "unavailable"}`);
      } else if (res.note) {
        setMailMsg(res.note);
      } else {
        const created = (res.processed ?? []).filter((m) => m.job_id);
        setMailMsg(
          created.length
            ? `Pulled ${created.length} new job${created.length === 1 ? "" : "s"} from email.`
            : "Checked — no new document emails for you.",
        );
      }
      await loadFirstPage();
    } catch {
      setMailMsg("Could not check email.");
    } finally {
      setCheckingMail(false);
    }
  }

  async function handleCreate(e: FormEvent) {
    e.preventDefault();
    setSubmitting(true);
    setError(null);
    try {
      const job = await jobsApi.createJob({ group_id: groupId }); // Job No auto-generated
      setModalOpen(false);
      // Its own tab, like every other way of opening a job — the list the operator was
      // working through stays put behind it.
      window.open(`/jobs/${job.id}`, "_blank", "noopener");
    } catch (err) {
      if (axios.isAxiosError(err)) setError(err.response?.data?.detail ?? "Could not create the job.");
    } finally {
      setSubmitting(false);
    }
  }

  async function handleEtaChange(job: Job, value: string) {
    setSavingEtaId(job.id);
    setError(null);
    try {
      await jobsApi.setJobEta(job.id, value || null);
      await refreshCurrentWindow();
    } catch (err) {
      if (axios.isAxiosError(err)) setError(err.response?.data?.detail ?? "Could not set the ETA.");
    } finally {
      setSavingEtaId(null);
    }
  }

  async function handleAssignChange(job: Job, operatorId: string) {
    setSavingAssignId(job.id);
    setError(null);
    try {
      await jobsApi.assignJobOperator(job.id, operatorId || null);
      await refreshCurrentWindow();
    } catch (err) {
      if (axios.isAxiosError(err)) setError(err.response?.data?.detail ?? "Could not assign the operator.");
    } finally {
      setSavingAssignId(null);
    }
  }

  async function handleDelete(job: Job) {
    if (!window.confirm(`Delete job ${job.reference}? This removes its documents and extracted values.`)) return;
    setDeletingId(job.id);
    setError(null);
    try {
      await jobsApi.deleteJob(job.id);
      await refreshCurrentWindow();
    } catch (err) {
      if (axios.isAxiosError(err)) setError(err.response?.data?.detail ?? "Could not delete the job.");
    } finally {
      setDeletingId(null);
    }
  }

  // The busy words — extraction running, GK2's placeholder ERP prep, or the real ERP
  // submission in flight — get the same pulsing sky dot; everything else is a place the job
  // is WAITING, not something happening.
  const BUSY = new Set([
    "Running", "AI - Processing", "AI - Re-Extraction", "AI - Preparing for ERP",
    "ERP Entry Process Started", "Submitted", "Document Classifying",
  ]);

  function stageBadge(
    stage?: string | null,
    missingDocuments?: string[] | null,
    completedAt?: string | null,
    failedAt?: string | null,
    autoErp?: boolean,
  ) {
    const s = stage ?? "Document Capture";
    // The two words that mean the job is finished - the same pair the emerald styling below
    // keys off, so the date can never appear under a badge that is not actually a finish.
    const finished = s === "Completed" || s === "AI - ERP Submitted";
    const cls =
      s === "Completed" || s === "AI - ERP Submitted"
        ? "bg-emerald-50 text-emerald-700 dark:bg-emerald-500/10 dark:text-emerald-300"
        : s === "Failed"
          ? "bg-rose-50 text-rose-700 dark:bg-rose-500/10 dark:text-rose-300"
        : s === "Duplicate"
          ? "bg-orange-50 text-orange-700 dark:bg-orange-500/10 dark:text-orange-300"
        : s === "Possible Duplicate"
          ? "bg-amber-50 text-amber-800 ring-1 ring-amber-300 dark:bg-amber-500/10 dark:text-amber-300"
        : s === "Hold"
          ? "bg-amber-50 text-amber-800 ring-1 ring-amber-300 dark:bg-amber-500/10 dark:text-amber-300"
      : BUSY.has(s)
          ? "bg-sky-50 text-sky-700 dark:bg-sky-500/10 dark:text-sky-300"
        : s === "Pending GK2 Approval"
          ? "bg-indigo-50 text-indigo-700 dark:bg-indigo-500/10 dark:text-indigo-300"
        : s === "ERP Submission" || s === "Ready for Submission"
          ? "bg-indigo-50 text-indigo-700 dark:bg-indigo-500/10 dark:text-indigo-300"
          : s === "Data Validation" || s === "Data Extraction" || s === "Ready for Review" ||
            s === "Review in Progress" || s === "GK1 Review" || s === "GK1 Reviewing"
            ? "bg-amber-50 text-amber-700 dark:bg-amber-500/10 dark:text-amber-300"
            // "Pending Documents"/"Pre-Alert Received" kept here too, purely as a fallback for
            // a row the browser still has cached from before this was unified into one label.
            : s === "Missing Documents" || s === "Pending Documents" || s === "Pre-Alert Received"
              ? "bg-amber-50 text-amber-800 ring-1 ring-amber-300 dark:bg-amber-500/10 dark:text-amber-300"
              : "bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-300";
    return (
      <div className="flex flex-col gap-0.5">
        <span
          className={`inline-flex w-fit items-center gap-1 rounded-full px-2 py-0.5 text-xs font-medium ${cls}`}
          title={missingDocuments?.length ? `Missing: ${missingDocuments.join(", ")}` : undefined}
        >
          {BUSY.has(s) && <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-sky-500" />}
          {displayStatusLabel(s)}
        </span>
        {autoErp && (
          <span className="w-fit rounded bg-violet-50 px-1.5 py-0.5 text-[10px] font-semibold text-violet-700 dark:bg-violet-500/10 dark:text-violet-300"
            title="Sent to the ERP automatically after extraction - no review in Cargora">
            AUTO
          </span>
        )}
        {/* Named right here too, not only on hover - the whole point is an operator can tell
            WHICH document to go find without opening the job. */}
        {missingDocuments && missingDocuments.length > 0 && (
          <span className="max-w-[220px] truncate text-[11px] text-amber-700 dark:text-amber-400">
            {missingDocuments.join(", ")}
          </span>
        )}
        {/* WHEN it finished, under the badge that says it did. Not the same as the Date
            column, which is when the job was created - those fall on different days more
            often than not, and this is the one that answers "did this go to the ERP today?".
            Only rendered for a finished job, and only once the date exists: a job completed
            before the column did (and whose history was too old to backfill from) shows the
            badge alone, exactly as it did before. */}
        {finished && completedAt && (
          <span
            className="text-[11px] text-emerald-700 dark:text-emerald-400"
            title="When this job was submitted to the ERP"
          >
            {when(completedAt)}
          </span>
        )}
        {/* Likewise WHEN the ERP entry failed, under the badge that says it did. */}
        {s === "Failed" && failedAt && (
          <span
            className="text-[11px] text-rose-700 dark:text-rose-400"
            title="When the ERP entry failed"
          >
            {when(failedAt)}
          </span>
        )}
      </div>
    );
  }

  function when(iso?: string | null, withTime = true) {
    if (!iso) return "—";
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return "—";
    return withTime ? formatDateTime(d) : formatDate(d);
  }

  function fmtDuration(minutes?: number | null) {
    if (minutes == null || Number.isNaN(minutes)) return null;
    const total = Math.round(minutes);
    if (total < 1) return "<1m";
    const days = Math.floor(total / 1440);
    const hours = Math.floor((total % 1440) / 60);
    const mins = total % 60;
    const parts = [];
    if (days > 0) parts.push(`${days}d`);
    if (hours > 0) parts.push(`${hours}h`);
    if (mins > 0 || parts.length === 0) parts.push(`${mins}m`);
    return parts.join(" ");
  }

  function timeOnly(iso?: string | null) {
    if (!iso) return "";
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return "";
    return formatTime(d);
  }

  const customers = useMemo(() => {
    const s = new Set<string>();
    for (const j of jobs) if (j.customer_name) s.add(j.customer_name);
    return [...s].sort();
  }, [jobs]);

  // Every mode of transport (Sea Import, Air Export, ...) that has actually been created/
  // assigned among the jobs currently loaded - same client-side derivation as customers
  // above, so it narrows automatically to whichever tenant the Tenant filter has selected.
  const shipmentTypes = useMemo(() => {
    const s = new Set<string>();
    for (const j of jobs) if (j.mode) s.add(j.mode);
    return [...s].sort();
  }, [jobs]);

  // Exactly the same string the Status column itself shows — filtering by anything else
  // would let a person pick a status they can never actually match against a row.
  // ERP Branch filter: the branches the loaded jobs are entered on (their template's ERP script
  // branch field, e.g. Bangalore / Chennai).
  const branches = useMemo(() => {
    const s = new Set<string>();
    for (const j of jobs) if (j.erp_branch) s.add(j.erp_branch);
    return [...s].sort((a, b) => a.localeCompare(b));
  }, [jobs]);

  // Matches the Assigned To column's own display rule (operator name, else who it was pulled
  // from, else nothing) when filtering - never a raw operator id, which the operator picking
  // from the dropdown below would have no way to recognise or match.
  const assignedToLabel = (j: Job) => j.operator_name ?? j.pulled_from_sender ?? "";
  // The dropdown's own options: real users of this tenant (operators - see the effect above),
  // never derived from whichever jobs happen to be loaded, so a brand new user shows up the
  // moment they are created.
  // By request (2026-11-20): every operator of the tenant on the "All" tab, and on a shipment
  // tab every operator who handles that shipment type (or has no type restriction). The old
  // rule - same user type AND exactly the same set of modes as the viewer - left a GK1 with
  // several shipment types, and a Tenant Admin (no modes of their own), with an empty list.
  // By request (2026-11-21): a viewer limited to certain streams (e.g. a GK1 with only Sea
  // Import) sees only the users of THOSE streams - someone with no stream set, or only other
  // streams, is not theirs to filter by. A viewer with no stream limit (Tenant Admin) keeps the
  // rule above.
  const assignees = useMemo(() => {
    const tab = showModeTabs && activeModeTab !== "All" ? activeModeTab : null;
    const viewerModes = assignedModes;
    const scope = tab ? [tab] : viewerModes;
    const matching = operators.filter((o) => {
      if (o.role !== "operator" && o.role !== "gk2") return false;
      const modes = o.modes ?? [];
      if (viewerModes.length) return modes.some((m) => scope.includes(m));
      return !tab || !modes.length || modes.includes(tab);
    });
    return [...new Set(matching.map((o) => o.full_name).filter(Boolean))].sort();
  }, [operators, showModeTabs, activeModeTab, assignedModes]);

  // The calendar day a Date falls on in the OPERATOR'S OWN clock, not UTC. toISOString() always
  // converts to UTC first - for anyone east of Greenwich (India included, UTC+5:30) that silently
  // rewinds a local midnight (or any local morning timestamp) onto the PREVIOUS day's date, which
  // is exactly how "Today" ended up also matching everything from yesterday evening onward: the
  // filter's own start-of-day boundary rounded down a day before the comparison even began.
  function localDayKey(d: Date): string {
    const y = d.getFullYear();
    const m = String(d.getMonth() + 1).padStart(2, "0");
    const day = String(d.getDate()).padStart(2, "0");
    return `${y}-${m}-${day}`;
  }

  /** What each named range actually means, as two dates.
   *
   * ONE definition, used both to fill the From/To boxes when a range is picked and to work out
   * the window when nothing has been typed. Two separate definitions would be free to drift,
   * and the symptom of that drift is a screen showing dates it is not filtering by.
   *
   * Every range is CLOSED - it sets "to" as well as "from". "Today" used to leave "to" empty,
   * which read as "today onwards" and left the box blank with nothing to show the operator
   * what was being applied.
   *
   * Month boundaries are done with the Date constructor's own rollover rather than by
   * arithmetic on day numbers: day 0 of this month IS the last day of last month, whether that
   * is 28, 29, 30 or 31, and it is right in February without anybody thinking about February.
   */
  function rangeFor(key: QuickKey): { from: string; to: string } {
    const today = new Date();
    today.setHours(0, 0, 0, 0);
    const back = (days: number) => {
      const d = new Date(today);
      d.setDate(d.getDate() - days);
      return d;
    };
    switch (key) {
      case "today":
        return { from: localDayKey(today), to: localDayKey(today) };
      case "yesterday":
        return { from: localDayKey(back(1)), to: localDayKey(back(1)) };
      case "7":
        return { from: localDayKey(back(6)), to: localDayKey(today) };
      case "30":
        return { from: localDayKey(back(29)), to: localDayKey(today) };
      case "this_month":
        return {
          from: localDayKey(new Date(today.getFullYear(), today.getMonth(), 1)),
          to: localDayKey(today),
        };
      case "prev_month":
        return {
          from: localDayKey(new Date(today.getFullYear(), today.getMonth() - 1, 1)),
          to: localDayKey(new Date(today.getFullYear(), today.getMonth(), 0)),
        };
      default:
        return { from: "", to: "" };
    }
  }

  // The window actually being applied. Once a range is picked the From/To boxes hold it, so
  // they are the single source of truth and the two can never disagree; rangeFor is the
  // fallback for a filter restored from storage before the boxes were ever filled.
  //
  // A preset (Today, Yesterday, Last 7/30 days, This month, Last month) is always worked out
  // from TODAY's date. Only Custom keeps the dates in the boxes. Found live 23 Nov 2026:
  // "Today" was restored from the browser with the From/To saved on 21 Nov, so the ERP
  // Submitted list kept showing 21 Nov and a job submitted on the 23rd was missing.
  const quickRange = useMemo(() => {
    if (quick === "all") return { from: "", to: "" };
    if (quick !== "custom") return rangeFor(quick);
    if (dateFrom || dateTo) return { from: dateFrom, to: dateTo };
    return rangeFor(quick);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [quick, dateFrom, dateTo]);

  // Keep the From/To boxes showing the preset's real dates (they may have been restored from
  // an earlier day), so what is shown is what is applied.
  useEffect(() => {
    if (quick === "all" || quick === "custom") return;
    const r = rangeFor(quick);
    if (r.from !== dateFrom) setDateFrom(r.from);
    if (r.to !== dateTo) setDateTo(r.to);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [quick, dateFrom, dateTo]);

  function dayKey(iso: string | null | undefined): string {
    if (!iso) return "";
    const d = new Date(iso);
    return Number.isNaN(d.getTime()) ? "" : localDayKey(d);
  }

  /** WHICH date this screen is about.
   *
   * ERP Submitted and ERP Verified are read as "what went to the ERP, and when" - the stamp
   * printed under the status badge, which is completed_at. Every other screen is about when
   * the job arrived. The server already orders those two by that stamp (coalesce of
   * completed_at and created_at), but the filter below was still reading created_at alone, so
   * "Today" on ERP Submitted hid a job submitted this afternoon that had arrived yesterday -
   * exactly the row an operator opens that screen to find.
   *
   * Falls back to arrival for a job finished before completed_at existed, the same coalesce
   * the ordering uses, so the two can never disagree about which rows belong in a window. */
  const rowDate = (j: Job): string | null | undefined =>
    category === "submitted" || category === "completed"
      ? (j.completed_at ?? j.created_at)
      // ERP Failed Jobs: when the job was last SENT to the ERP (same rule as the server's
      // _erp_failed_when, which also orders the list by it, so paging never stops too early).
      : category === "failed"
        ? (j.erp_submitted_at ?? j.erp_failed_at ?? j.created_at)
        : j.created_at;

  // Jobs arrive newest-first (the server sorts by created_at desc). The quick/date-range,
  // customer and status filters below are applied client-side, on top of whatever has been
  // fetched so far — the server-side pagination knows nothing about them. Without this guard,
  // a narrow filter (the DEFAULT "Today" view, most of all) leaves very few visible rows, so
  // the infinite-scroll sentinel never leaves view and the loader keeps paging through the
  // WHOLE unfiltered history in the background, one page at a time — "Loading more…" blinking
  // long after the filtered view already shows everything it ever will.
  // Once the OLDEST job fetched so far is already older than the active date filter's own
  // start, every job the server would send next is older still (same descending sort), so a
  // "from" date filter can never gain anything from further pages — the search has already
  // gone further back than it needs to. A "to"-only filter has no such shortcut (the pages
  // still being skipped are the newest ones, and older pages may yet fall inside the window),
  // so it is deliberately left to page normally.
  const pastDateWindow = useMemo(() => {
    // A search looks through every job in this menu, so keep loading older pages.
    if (searchKey) return false;
    if (!quickRange.from || jobs.length === 0) return false;
    // The same date the filter uses, or this shortcut decides the search has gone far enough
    // back by one measure while the filter is still looking by another.
    const last = jobs[jobs.length - 1];
    const oldest = last ? dayKey(rowDate(last)) : "";
    return oldest !== "" && oldest < quickRange.from;
  }, [jobs, quickRange.from, category, searchKey]);

  // Display order only: earliest ETA first; jobs with no ETA at the bottom, newest created first.
  // Same ETA: newest created first. eta_date is always "YYYY-MM-DD", so string order is date
  // order. Sorts a copy of the filtered list - `jobs` keeps the server's created_at-desc order
  // that the background paging and pastDateWindow above rely on. Saving an ETA refreshes
  // `jobs`, which re-sorts the row into its new place.
  const visibleJobs = useMemo(() => {
    const createdMs = (j: Job) => (j.created_at ? Date.parse(j.created_at) || 0 : 0);
    return jobs.filter((j) => {
      if (showModeTabs && activeModeTab !== "All" && j.mode !== activeModeTab) return false;
      if (searchKey) {
        const key = (v: string | null | undefined) => (v ?? "").replace(/[^A-Za-z0-9]/g, "").toUpperCase();
        return key(j.reference).includes(searchKey) || key(j.hbl_no).includes(searchKey);
      }
      if (customer !== QUICK_ALL && (j.customer_name ?? "") !== customer) return false;
      if (erpBranch !== QUICK_ALL && (j.erp_branch ?? "") !== erpBranch) return false;
      if (assignedTo === UNASSIGNED) {
        if (j.operator_name) return false;
      } else if (assignedTo !== QUICK_ALL && assignedToLabel(j) !== assignedTo) return false;
      if (shipmentType !== QUICK_ALL && (j.mode ?? "") !== shipmentType) return false;
      const d = dayKey(rowDate(j));
      if (quickRange.from && d && d < quickRange.from) return false;
      if (quickRange.to && d && d > quickRange.to) return false;
      return true;
    }).sort((a, b) => {
      // ERP Failed Jobs: the most recent ERP submission first (the date the filter uses).
      if (category === "failed") {
        const fa = Date.parse(rowDate(a) ?? "") || 0;
        const fb = Date.parse(rowDate(b) ?? "") || 0;
        if (fa !== fb) return fb - fa;
        return createdMs(b) - createdMs(a);
      }
      // ERP Submitted Jobs: the most recent submission first (the green time under the badge).
      if (category === "submitted" || category === "completed") {
        const sa = a.completed_at ? Date.parse(a.completed_at) || 0 : 0;
        const sb = b.completed_at ? Date.parse(b.completed_at) || 0 : 0;
        if (sa !== sb) return sb - sa;
        return createdMs(b) - createdMs(a);
      }
      const ea = a.eta_date || "";
      const eb = b.eta_date || "";
      if (ea && !eb) return -1;
      if (!ea && eb) return 1;
      if (ea !== eb) return ea < eb ? -1 : 1;
      return createdMs(b) - createdMs(a);
    });
  }, [jobs, showModeTabs, activeModeTab, customer, erpBranch, assignedTo, shipmentType, quickRange, category, searchKey]);

  // Page-by-page display over the filtered list. Every job is still loaded in the background
  // (see the auto-continue effect) and filtered client-side above, so this only decides which
  // slice is on screen - the batch loading and live refresh underneath are untouched. Back to
  // page 1 whenever WHAT is listed changes (menu, tab, any filter, rows per page), but not
  // when a background batch simply adds more rows to the same list.
  const [sortBy, setSortBy] = useState<{ key: "date" | "job" | "bl"; dir: 1 | -1 } | null>(null);
  const [listPage, setListPage] = useState(1);
  const [listPageSize, setListPageSize] = useState(20);
  useEffect(() => {
    setListPage(1);
  }, [category, activeModeTab, customer, erpBranch, assignedTo, shipmentType, quickRange, listPageSize, tenantFilter, group, bucket, searchKey, sortBy]);
  // A search belongs to the menu it was typed on.
  useEffect(() => {
    setJobSearch("");
  }, [category, group]);
  // A header sort (Date / Job No / BL), when picked, overrides each screen's own order above;
  // a third click on the same header goes back to that order.
  const sortedJobs = useMemo(() => {
    if (!sortBy) return visibleJobs;
    const val = (j: Job) => sortBy.key === "date" ? (j.created_at ?? "")
      : sortBy.key === "job" ? (j.reference ?? "") : (j.hbl_no ?? "");
    return [...visibleJobs].sort((a, b) => val(a).localeCompare(val(b), undefined, { numeric: true }) * sortBy.dir);
  }, [visibleJobs, sortBy]);
  const toggleSort = (key: "date" | "job" | "bl") => setSortBy((cur) =>
    !cur || cur.key !== key ? { key, dir: key === "date" ? -1 : 1 }
      : cur.dir === (key === "date" ? -1 : 1) ? { key, dir: cur.dir === 1 ? -1 : 1 } : null);
  const sortHead = (key: "date" | "job" | "bl", label: string) => (
    <button type="button" onClick={() => toggleSort(key)}
      className="inline-flex items-center gap-1.5 font-semibold text-slate-700 hover:text-indigo-600 dark:text-slate-200 dark:hover:text-indigo-400"
      title="Sort">
      {label}
      <SortIcon className={`h-3.5 w-3.5 ${sortBy?.key === key ? "text-indigo-600 dark:text-indigo-400" : "text-slate-400"}`} />
    </button>
  );

  const listLastPage = Math.max(1, Math.ceil(sortedJobs.length / listPageSize));
  const currentListPage = Math.min(listPage, listLastPage);
  const pageJobs = sortedJobs.slice((currentListPage - 1) * listPageSize, currentListPage * listPageSize);
  // S.No counts across pages (page 2 of 20-per-page starts at 21), in the list's own order.
  const slNoById = useMemo(() => new Map(sortedJobs.map((j, i) => [j.id, i + 1])), [sortedJobs]);

  // The four boxes on top: the same counts as the sidebar badges (same filters), plus the
  // Duplicate Jobs queue. Re-read every 30 seconds, like the sidebar.
  const [cardCounts, setCardCounts] = useState<{ c: jobsApi.JobCategoryCounts; dup: number } | null>(null);
  useEffect(() => {
    let alive = true;
    const filters = {
      dateFrom: quickRange.from || undefined, dateTo: quickRange.to || undefined,
      assignedTo: assignedTo !== QUICK_ALL ? assignedTo : undefined,
      customer: customer !== QUICK_ALL ? customer : undefined,
      erpBranch: erpBranch !== QUICK_ALL ? erpBranch : undefined,
      shipmentType: shipmentType !== QUICK_ALL ? shipmentType : undefined,
    };
    const load = () => {
      Promise.all([
        jobsApi.getJobCategoryCounts(filters),
        duplicateApi.listDuplicateEmails().then((r) => r.length).catch(() => 0),
      ]).then(([c, dup]) => { if (alive) setCardCounts({ c, dup }); }).catch(() => {});
    };
    load();
    const t = window.setInterval(load, 30000);
    return () => { alive = false; window.clearInterval(t); };
  }, [quickRange.from, quickRange.to, assignedTo, customer, erpBranch, shipmentType]);

  // The list as a spreadsheet (CSV) - exactly the rows the filters show, in the shown order.
  function downloadCsv() {
    const cell = (v: unknown) => {
      const t = String(v ?? "");
      return /[",\n]/.test(t) ? `"${t.replace(/"/g, '""')}"` : t;
    };
    const head = ["S.No", "Date", "ETA", "Job No", ...(hideBlColumn ? [] : ["BL / HAWB"]), "Status",
      "Assigned To", "Importer/Exporter", "ERP Branch", "Shipment Type"];
    const lines = sortedJobs.map((j, i) => [
      i + 1, formatDateTime(j.created_at), j.eta_date ?? "", j.reference,
      ...(hideBlColumn ? [] : [j.hbl_no ?? ""]),
      displayStatusLabel(j.outer_status ?? j.stage), j.operator_name ?? j.pulled_from_sender ?? "",
      j.customer_name ?? "", j.erp_branch ?? "", j.mode ?? "",
    ].map(cell).join(","));
    const blob = new Blob(["\ufeff" + [head.join(","), ...lines].join("\r\n")], { type: "text/csv;charset=utf-8" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = `${(category ? CATEGORY_TITLES[category] : "Jobs").replace(/\s+/g, "-")}-${new Date().toISOString().slice(0, 10)}.csv`;
    a.click();
    URL.revokeObjectURL(a.href);
  }

  const columns: Column<Job>[] = [
    {
      header: "S.No",
      render: (j) => <span className="tabular-nums text-slate-500 dark:text-slate-400">{slNoById.get(j.id)}</span>,
    },
    {
      // A placeholder button only, for now — opens a blank tab of its own so a real E-docket
      // feature has somewhere to land later without this column having to change again.
      header: "E-docket",
      // Only when the job's template has a docket (Document Processing, 2026-11-30).
      render: (j) => !j.docket_format ? <span className="text-slate-300 dark:text-slate-600">—</span> : (
        <button
          type="button"
          onClick={(e) => {
            e.stopPropagation();
            window.open(`/jobs/${j.id}/e-docket`, "_blank", "noopener");
          }}
          title="E-docket"
          className="rounded-lg p-1.5 text-slate-600 hover:bg-indigo-50 hover:text-indigo-600 dark:text-slate-300 dark:hover:bg-indigo-500/10 dark:hover:text-indigo-300"
        >
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.7} strokeLinecap="round" strokeLinejoin="round" className="h-5 w-5" aria-hidden>
            <path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8l-5-5Z" /><path d="M14 3v5h5" />
            <path d="M9 17c1.5-1 3-3.5 3-6 0-1-1-1.2-1.2-.2-.4 2 2.7 5 5.2 5.7.9.3 1-.9.2-1.1-2.4-.6-6 .3-7.2 1.6Z" />
          </svg>
        </button>
      ),
    },
    {
      // Created date and ETA in one column: the created date/time on top (click for the status
      // history, as before), the ETA under it with a calendar icon that opens the date picker.
      header: "Date / ETA",
      headerNode: sortHead("date", "Date / ETA"),
      render: (j) => (
        <div className="flex flex-col gap-1">
          <button
            type="button"
            onClick={(e) => {
              e.stopPropagation();
              openHistory(j);
            }}
            title="View full status history"
            className="text-left text-slate-600 hover:text-indigo-600 dark:text-slate-300 dark:hover:text-indigo-400"
          >
            <span className="font-medium underline decoration-dotted underline-offset-2">{when(j.created_at, false)}</span>
            <span className="text-slate-500 dark:text-slate-400">, {timeOnly(j.created_at)}</span>
          </button>
          <EtaCell
            etaDate={j.eta_date ?? ""}
            canEdit={canEditEta}
            saving={savingEtaId === j.id}
            onChange={(v) => handleEtaChange(j, v)}
          />
        </div>
      ),
    },
    {
      header: "Job No",
      headerNode: sortHead("job", "Job No"),
      render: (j) => (
        <span className="font-mono font-semibold text-slate-900 dark:text-slate-100">{j.reference}</span>
      ),
    },
    ...(hideBlColumn
      ? []
      : [{
          header: "BL / HAWB",
          headerNode: sortHead("bl", "BL / HAWB"),
          render: (j: Job) => (
            <span className="font-mono text-slate-600 dark:text-slate-300">{j.hbl_no || "—"}</span>
          ),
        }]),
    {
      header: "Status",
      render: (j) => stageBadge(j.outer_status ?? j.stage, j.missing_documents, j.completed_at, j.erp_failed_at, j.auto_erp_submitted),
    },
    // Who this job is assigned to. Editable for operator/super_admin/admin — the candidate
    // list is narrowed to operators scoped to THIS job's own mode (a Sea Import job only
    // offers Sea Import operators), same idea as the mode tabs above but per-row instead of
    // a personal filter. Always editable, including after someone is already assigned —
    // picking a different name just reassigns it, nothing to unlock first. Read-only for
    // roles that cannot assign (gk2, manager see the name only, when they see this column at
    // all).
    ...(canAssign || crossTenant
      ? [{
          header: "Assigned To",
          render: (j: Job) => {
            if (!canAssign) {
              return (
                <span className="text-slate-600 dark:text-slate-300">
                  {j.operator_name ?? j.pulled_from_sender ?? "—"}
                </span>
              );
            }
            const eligible = operators.filter(
              (o) => o.role === "operator" && (o.modes ?? []).includes(j.mode ?? ""),
            );
            // The currently-assigned operator might not (any longer) be scoped to this job's
            // mode — still show them in the list so the dropdown reflects reality instead of
            // silently reverting to "Unassigned".
            const current = operators.find((o) => o.id === j.assigned_operator_id);
            const options = current && !eligible.some((o) => o.id === current.id)
              ? [current, ...eligible]
              : eligible;
            return (
              <div>
                <select
                  value={j.assigned_operator_id ?? ""}
                  disabled={savingAssignId === j.id}
                  onClick={(e) => e.stopPropagation()}
                  onChange={(e) => handleAssignChange(j, e.target.value)}
                  className="rounded-lg border border-slate-200 bg-white px-2 py-1 text-xs text-slate-700 outline-none focus:border-indigo-400 disabled:opacity-50 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200"
                >
                  <option value="">Unassigned</option>
                  {options.map((o) => (
                    <option key={o.id} value={o.id}>{o.full_name}</option>
                  ))}
                </select>
                {/* A hint for who this job likely belongs to, not a pick of its own - the
                    dropdown above is still the real assignment, and stays "Unassigned" so a
                    manually-created job is still visible to any teammate sharing its
                    template (see list_jobs' own OPERATOR visibility rule). Whoever emailed
                    it in, or failing that whoever actually created it - operator_name
                    already carries the creator (see _operator_name in jobs.py), the
                    dropdown just never showed it. */}
                {!j.assigned_operator_id && (j.pulled_from_sender || j.operator_name) && (
                  <div className="mt-0.5 truncate text-[11px] italic text-slate-400 dark:text-slate-500">
                    {j.pulled_from_sender ? `from ${j.pulled_from_sender}` : `created by ${j.operator_name}`}
                  </div>
                )}
              </div>
            );
          },
        } as Column<Job>]
      : []),
    {
      // The importer (an import job's consignee) or, on an export job, the exporter - read
      // off this job's own documents (see _customer_name in jobs.py), and ONLY that — blank rather than the
      // template's name before extraction has run or found one, so an empty cell reads as
      // "not known yet" instead of quietly answering with a different thing (the template).
      header: "Importer/Exporter",
      render: (j) => <span>{j.customer_name ?? "—"}</span>,
    },
    {
      header: "",
      className: "text-right",
      render: (j) => (
        <div className="relative flex justify-end">
          {/* The row itself opens the job, so no Open button. This has to stop the click
              from reaching the row, or the menu would also open the job underneath it. */}
          <button
            type="button"
            onClick={(e) => {
              e.stopPropagation();
              const r = e.currentTarget.getBoundingClientRect();
              const right = window.innerWidth - r.right;
              setMenuPos(window.innerHeight - r.bottom < 80
                ? { bottom: window.innerHeight - r.top + 4, right }
                : { top: r.bottom + 4, right });
              setOpenMenuId((id) => (id === j.id ? null : j.id));
            }}
            title="More"
            className="rounded p-1.5 text-slate-500 hover:bg-slate-100 dark:text-slate-400 dark:hover:bg-slate-800"
          >
            <svg viewBox="0 0 24 24" fill="currentColor" className="h-5 w-5" aria-hidden>
              <circle cx="5" cy="12" r="1.7" /><circle cx="12" cy="12" r="1.7" /><circle cx="19" cy="12" r="1.7" />
            </svg>
          </button>
          {openMenuId === j.id && (
            <>
              {/* Catches the next click anywhere to close the menu, without also triggering
                  whatever was under it (another row, the page behind it). */}
              <div
                className="fixed inset-0 z-10"
                onClick={(e) => {
                  e.stopPropagation();
                  setOpenMenuId(null);
                }}
              />
              <div
                style={menuPos}
                className="fixed z-20 w-32 rounded-lg border border-slate-200 bg-white py-1 shadow-lg dark:border-slate-700 dark:bg-slate-900"
                onClick={(e) => e.stopPropagation()}
              >
                <button
                  type="button"
                  disabled={deletingId === j.id}
                  onClick={() => {
                    setOpenMenuId(null);
                    handleDelete(j);
                  }}
                  className="block w-full px-3 py-1.5 text-left text-sm text-rose-600 hover:bg-rose-50 disabled:opacity-50 dark:text-rose-400 dark:hover:bg-rose-500/10"
                >
                  {deletingId === j.id ? "Deleting…" : "Delete"}
                </button>
              </div>
            </>
          )}
        </div>
      ),
    },
  ];

  const quickField =
    "rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm text-slate-700 focus:border-indigo-400 focus:outline-none dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200";

  const filterLabel = group && GROUP_LABELS[group as keyof typeof GROUP_LABELS]
    ? `${GROUP_LABELS[group as keyof typeof GROUP_LABELS]} · ${BUCKETS.find((b) => b.key === bucket)?.label ?? "Overall"}`
    : null;

  return (
    <AppShell
      title={category ? CATEGORY_TITLES[category] : "Jobs"}
      subtitle="Upload a transaction's documents, extract, and cross-verify."
      icon={category === "failed" ? <ExclamationTriangleIcon className="h-6 w-6" />
        : category === "submitted" || category === "completed" ? <CheckCircleIcon className="h-6 w-6" />
        : <DocumentIcon className="h-6 w-6" />}
      // The sidebar's own 5 badges, kept in step with whichever of these filters is actually
      // narrowing the list open right now (found live: a badge read 7 while its own filtered
      // list, "Last 7 days" + assigned to "malar", showed 1) - QUICK_ALL ("All customers"/"All
      // statuses"/etc, this page's own "no filter" sentinel) becomes undefined, not the literal
      // placeholder string, so an unset filter still counts everything on that dimension.
      categoryCountFilters={{
        dateFrom: quickRange.from || undefined,
        dateTo: quickRange.to || undefined,
        assignedTo: assignedTo !== QUICK_ALL ? assignedTo : undefined,
        customer: customer !== QUICK_ALL ? customer : undefined,
        erpBranch: erpBranch !== QUICK_ALL ? erpBranch : undefined,
        shipmentType: shipmentType !== QUICK_ALL ? shipmentType : undefined,
      }}
      actions={
        <div className="flex gap-2">
          {crossTenant && (
            <select
              value={tenantFilter}
              onChange={(e) => setTenantFilter(e.target.value)}
              className="rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-sm dark:border-slate-700 dark:bg-slate-900"
              title="Show only this tenant's jobs"
            >
              <option value="">All tenants</option>
              {tenants.map((t) => (
                <option key={t.id} value={t.id}>{t.name}</option>
              ))}
            </select>
          )}
          {user?.role !== "gk2" && (
            <>
              <Button size="sm" variant="secondary" onClick={checkEmail} isLoading={checkingMail}>
                <span className="inline-flex items-center gap-1.5"><MailIcon className="h-4 w-4" /> Check Email</span>
              </Button>
              <Button size="sm" onClick={() => setModalOpen(true)} disabled={groups.length === 0}>
                <span className="inline-flex items-center gap-1.5"><PlusIcon className="h-4 w-4" /> New Job</span>
              </Button>
            </>
          )}
        </div>
      }
    >
      {error && (
        <div className="mb-6">
          <Alert>{error}</Alert>
        </div>
      )}
      {mailMsg && (
        <div className="mb-6 rounded-lg border border-indigo-200 bg-indigo-50 px-4 py-3 text-sm text-indigo-800 dark:border-indigo-500/20 dark:bg-indigo-500/10 dark:text-indigo-300">
          {mailMsg}
        </div>
      )}
      {groups.length === 0 && !loading && (
        <div className="mb-6 rounded-lg border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-800 dark:border-amber-500/20 dark:bg-amber-500/10 dark:text-amber-300">
          No template sets available yet. A Super Admin needs to configure one in “Customer with Template Creation” first.
        </div>
      )}

      {filterLabel && (
        <div className="mb-4 flex items-center justify-between rounded-lg border border-indigo-200 bg-indigo-50 px-4 py-2.5 dark:border-indigo-500/30 dark:bg-indigo-500/10">
          <span className="text-sm font-medium text-indigo-800 dark:text-indigo-200">{filterLabel}</span>
          <button
            type="button"
            onClick={() => setSearchParams(category ? { category } : {})}
            className="text-xs font-medium text-indigo-700 hover:underline dark:text-indigo-300"
          >
            Clear filter
          </button>
        </div>
      )}

      {cardCounts && (
        <div className="mb-4 grid grid-cols-2 gap-3 xl:grid-cols-4">
          {([
            { key: "new", label: "New Jobs", n: cardCounts.c.new, to: "/jobs?category=new", Icon: DocumentIcon,
              box: "border-indigo-100 from-indigo-50/80 dark:border-slate-800", tile: "bg-indigo-100 text-indigo-600 dark:bg-indigo-500/15 dark:text-indigo-300" },
            { key: "submitted", label: "ERP Submitted", n: cardCounts.c.submitted, to: "/jobs?category=submitted", Icon: CheckCircleIcon,
              box: "border-emerald-100 from-emerald-50/80 dark:border-slate-800", tile: "bg-emerald-100 text-emerald-600 dark:bg-emerald-500/15 dark:text-emerald-300" },
            { key: "failed", label: "ERP Failed", n: cardCounts.c.failed, to: "/jobs?category=failed", Icon: ExclamationTriangleIcon,
              box: "border-rose-100 from-rose-50/80 dark:border-slate-800", tile: "bg-rose-100 text-rose-600 dark:bg-rose-500/15 dark:text-rose-300" },
            { key: "duplicate", label: "Duplicate Jobs", n: cardCounts.dup, to: "/duplicate-jobs", Icon: LayersIcon,
              box: "border-violet-100 from-violet-50/80 dark:border-slate-800", tile: "bg-violet-100 text-violet-600 dark:bg-violet-500/15 dark:text-violet-300" },
          ]).map((c) => (
            <Link key={c.key} to={c.to}
              className={`flex items-center gap-4 rounded-2xl border bg-gradient-to-br to-white p-4 shadow-sm transition hover:shadow-md dark:from-slate-900 dark:to-slate-900 ${c.box} ${category === c.key ? "ring-2 ring-indigo-300 dark:ring-indigo-500/40" : ""}`}>
              <span className={`flex h-12 w-12 shrink-0 items-center justify-center rounded-full ${c.tile}`}><c.Icon className="h-6 w-6" /></span>
              <span>
                <span className="block text-2xl font-bold tabular-nums text-slate-900 dark:text-slate-50">{c.n}</span>
                <span className="text-sm text-slate-600 dark:text-slate-300">{c.label}</span>
              </span>
            </Link>
          ))}
        </div>
      )}

      <Card className="mb-4 p-5">
        {showModeTabs && (
          <div className="-mt-1 mb-4 flex gap-1.5 overflow-x-auto border-b border-slate-100 pb-4 dark:border-slate-800">
            {["All", ...modeTabModes].map((mode) => (
              <button
                key={mode}
                type="button"
                onClick={() => setActiveModeTab(mode)}
                className={`flex shrink-0 items-center gap-1.5 whitespace-nowrap rounded-lg px-4 py-2 text-sm font-medium transition-colors ${
                  activeModeTab === mode
                    ? "bg-indigo-100 text-indigo-700 dark:bg-indigo-500/15 dark:text-indigo-300"
                    : "text-slate-600 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800"
                }`}
              >
                {mode !== "All" && <ModeIcon mode={mode} />}
                {mode}
              </button>
            ))}
          </div>
        )}
        <div className={`flex flex-wrap items-end gap-4 ${searchKey ? "opacity-50" : ""}`}>
          <div>
            <label className="mb-1 block text-xs font-medium text-slate-500">Quick filter</label>
            <select
              className={quickField}
              value={quick}
              onChange={(e) => {
                // Fills From/To instead of blanking them, so the operator can SEE the window
                // being applied and can then nudge either end by hand without first having to
                // work out what "Last 30 days" started on.
                const next = e.target.value as QuickKey;
                const { from, to } = rangeFor(next);
                setQuick(next);
                setDateFrom(from);
                setDateTo(to);
              }}
            >
              <option value="today">Today</option>
              <option value="yesterday">Yesterday</option>
              <option value="7">Last 7 days</option>
              <option value="30">Last 30 days</option>
              <option value="this_month">This month</option>
              <option value="prev_month">Previous month</option>
              <option value="all">All time</option>
              {quick === "custom" && <option value="custom">Custom range</option>}
            </select>
          </div>
          <div>
            <label className="mb-1 block text-xs font-medium text-slate-500">From</label>
            {/* Typing a date of your own stops the dropdown claiming a named range it no
                longer describes - the list refreshes off these two boxes either way. */}
            <input
              type="date"
              className={quickField}
              value={dateFrom}
              onChange={(e) => {
                setDateFrom(e.target.value);
                setQuick("custom");
              }}
            />
          </div>
          <div>
            <label className="mb-1 block text-xs font-medium text-slate-500">To</label>
            <input
              type="date"
              className={quickField}
              value={dateTo}
              onChange={(e) => {
                setDateTo(e.target.value);
                setQuick("custom");
              }}
            />
          </div>
          <div className="min-w-0 flex-1">
            <label className="mb-1 block text-xs font-medium text-slate-500">Customer</label>
            <select
              className={`${quickField} w-full`}
              value={customer}
              onChange={(e) => setCustomer(e.target.value)}
            >
              <option value={QUICK_ALL}>All customers</option>
              {withSelected(customers, customer).map((c) => (
                <option key={c} value={c}>{c}</option>
              ))}
            </select>
          </div>
          <div className="min-w-0 flex-1">
            <label className="mb-1 block text-xs font-medium text-slate-500">ERP Branch</label>
            <select
              className={`${quickField} w-full`}
              value={erpBranch}
              onChange={(e) => setErpBranch(e.target.value)}
            >
              <option value={QUICK_ALL}>All branches</option>
              {withSelected(branches, erpBranch).map((b) => (
                <option key={b} value={b}>{b}</option>
              ))}
            </select>
          </div>
          <div className="min-w-0 flex-1">
            <label className="mb-1 block text-xs font-medium text-slate-500">Assigned To</label>
            <select
              className={`${quickField} w-full`}
              value={assignedTo}
              onChange={(e) => setAssignedTo(e.target.value)}
            >
              <option value={QUICK_ALL}>All assignees</option>
              <option value={UNASSIGNED}>Unassigned</option>
              {withSelected(assignees, assignedTo).map((a) => (
                <option key={a} value={a}>{a}</option>
              ))}
            </select>
          </div>
          {isSuperAdmin && (
            <div className="min-w-0 flex-1">
              <label className="mb-1 block text-xs font-medium text-slate-500">Type of shipment</label>
              <select
                className={`${quickField} w-full`}
                value={shipmentType}
                onChange={(e) => setShipmentType(e.target.value)}
              >
                <option value={QUICK_ALL}>All shipment types</option>
                {withSelected(shipmentTypes, shipmentType).map((m) => (
                  <option key={m} value={m}>{m}</option>
                ))}
              </select>
            </div>
          )}
          {(dateFrom || dateTo || customer !== QUICK_ALL || erpBranch !== QUICK_ALL || assignedTo !== QUICK_ALL || shipmentType !== QUICK_ALL || quick !== "today") && (
            <button
              type="button"
              onClick={() => {
                setQuick("today");
                setDateFrom("");
                setDateTo("");
                setCustomer(QUICK_ALL);
                setErpBranch(QUICK_ALL);
                setAssignedTo(QUICK_ALL);
                setShipmentType(QUICK_ALL);
              }}
              className="inline-flex items-center gap-1.5 pb-2 text-sm font-medium text-indigo-600 hover:underline dark:text-indigo-400"
            >
              <ArrowPathIcon className="h-4 w-4" /> Reset
            </button>
          )}
        </div>
      </Card>

      <div className="mb-3 flex flex-wrap items-center gap-3">
        <p className="text-sm text-slate-600 dark:text-slate-300">
          {loading ? "Loading…" : sortedJobs.length === 0 ? "No jobs"
            : `Showing ${(currentListPage - 1) * listPageSize + 1} – ${Math.min(currentListPage * listPageSize, sortedJobs.length)} of ${sortedJobs.length} jobs`}
        </p>
        <div className="relative ml-auto w-full max-w-md">
          <SearchIcon className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
          <input
            id="job-search"
            type="search"
            value={jobSearch}
            onChange={(e) => setJobSearch(e.target.value)}
            placeholder={hideBlColumn ? "Search by Job No..." : "Search by Job No or BL / HAWB..."}
            aria-label="Search"
            className={`${quickField} h-10 w-full rounded-xl pl-9 shadow-sm`}
            autoComplete="off"
          />
        </div>
        <button type="button" onClick={downloadCsv} disabled={sortedJobs.length === 0}
          title="Download this list (CSV, opens in Excel)" aria-label="Download"
          className="flex h-10 w-10 items-center justify-center rounded-xl border border-slate-200 bg-white text-slate-600 shadow-sm hover:bg-slate-50 disabled:opacity-40 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-300 dark:hover:bg-slate-800">
          <DownloadIcon className="h-5 w-5" />
        </button>
        {searchKey && (
          <p className="w-full text-right text-xs text-indigo-700 dark:text-indigo-300">
            Searching every job in this menu - the date, customer, branch and assignee filters are
            paused while there is text here.
          </p>
        )}
      </div>

      <Card>
        {!loading && (
          <DataTable
            // Its own browser tab, the same as the Open button did — middle-click and
            // ctrl-click are lost this way, which is the price of losing the button. Carries
            // the screen this row was opened FROM so the job page's own "back"/"all jobs"
            // links can return here instead of the plain, uncategorized /jobs list (see
            // JobRunPage.tsx's backToJobsPath) - omitted when no category is active (a plain
            // /jobs visit, or a dashboard-box filtered view), same as before this existed.
            onRowClick={(j) => window.open(
              `/jobs/${j.id}${category ? `?from=${category}` : ""}`, "_blank", "noopener",
            )}
            columns={columns}
            rows={pageJobs}
            keyFor={(j) => j.id}
            headClassName="bg-slate-50/80 dark:bg-slate-800/40"
            emptyMessage={
              filterLabel
                ? "No jobs match this filter."
                : category === "submitted"
                  ? "Nothing waiting on verification — every AI-submitted job here has been confirmed."
                  : category === "completed"
                    ? "No completed jobs yet."
                    : "No jobs yet — create one to process a transaction."
            }
          />
        )}
        {!loading && sortedJobs.length > 0 && (
          <div className="flex flex-wrap items-center justify-between gap-3 border-t border-slate-100 px-5 py-3 dark:border-slate-800">
            <label className="flex items-center gap-2 text-sm text-slate-500 dark:text-slate-400">
              Rows per page
              <select
                value={listPageSize}
                onChange={(e) => setListPageSize(Number(e.target.value))}
                className="rounded-lg border border-slate-200 bg-white px-2 py-1.5 text-sm text-slate-700 outline-none focus:border-indigo-500 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200"
              >
                {[10, 20, 25, 50, 100].map((n) => <option key={n} value={n}>{n}</option>)}
              </select>
            </label>
            <div className="flex items-center gap-1">
              {([
                ["«", 1, "First page"], ["‹", currentListPage - 1, "Previous page"],
              ] as const).map(([t, n, l]) => (
                <button key={l} type="button" aria-label={l} disabled={currentListPage <= 1} onClick={() => setListPage(n)}
                  className="flex h-9 w-9 items-center justify-center rounded-lg text-lg text-slate-500 hover:bg-slate-100 disabled:opacity-30 dark:text-slate-400 dark:hover:bg-slate-800">{t}</button>
              ))}
              {Array.from({ length: listLastPage }, (_, i) => i + 1)
                .slice(Math.max(0, Math.min(currentListPage - 3, listLastPage - 5)), Math.max(0, Math.min(currentListPage - 3, listLastPage - 5)) + 5)
                .map((n) => (
                  <button key={n} type="button" onClick={() => setListPage(n)} aria-current={n === currentListPage ? "page" : undefined}
                    className={`flex h-9 min-w-9 items-center justify-center rounded-lg px-2 text-sm font-semibold ${n === currentListPage
                      ? "bg-indigo-600 text-white shadow-sm" : "text-slate-600 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800"}`}>{n}</button>
                ))}
              {([
                ["›", currentListPage + 1, "Next page"], ["»", listLastPage, "Last page"],
              ] as const).map(([t, n, l]) => (
                <button key={l} type="button" aria-label={l} disabled={currentListPage >= listLastPage} onClick={() => setListPage(n)}
                  className="flex h-9 w-9 items-center justify-center rounded-lg text-lg text-slate-500 hover:bg-slate-100 disabled:opacity-30 dark:text-slate-400 dark:hover:bg-slate-800">{t}</button>
              ))}
            </div>
          </div>
        )}
      </Card>
      {/* The next batch loads itself in the background (see the auto-continue effect) - this
          just shows that it's happening. */}
      <div className="flex justify-center py-4">
        {loadingMore && <span className="text-xs text-slate-400">Loading more…</span>}
      </div>

      <Modal open={modalOpen} onClose={() => setModalOpen(false)} title="New Job">
        <form className="flex flex-col gap-4" onSubmit={handleCreate}>
          <Select label="Template set (customer)" value={groupId} onChange={(e) => setGroupId(e.target.value)} required>
            {groups.map((g) => (
              <option key={g.id} value={g.id}>{g.name}</option>
            ))}
          </Select>
          <p className="text-xs text-slate-500">A Job No is generated automatically.</p>
          {error && <Alert>{error}</Alert>}
          <Button type="submit" isLoading={submitting} className="mt-1">Create &amp; open</Button>
        </form>
      </Modal>

      <Modal
        open={historyJob !== null}
        onClose={() => setHistoryJob(null)}
        title={historyJob ? `History · ${historyJob.reference}` : "History"}
      >
        {historyLoading && <p className="text-sm text-slate-400">Loading…</p>}
        {historyError && <Alert>{historyError}</Alert>}
        {!historyLoading && !historyError && (
          historyRows.length === 0 ? (
            <p className="text-sm text-slate-400">No history recorded for this job yet.</p>
          ) : (
            <ol className="flex flex-col gap-3">
              {[...historyRows].reverse().map((ev, i) => (
                <li key={ev.id} className="flex items-start gap-3 border-b border-slate-100 pb-3 last:border-0 last:pb-0 dark:border-slate-800">
                  <span className="mt-1 h-2 w-2 shrink-0 rounded-full bg-indigo-500" />
                  <div className="min-w-0 flex-1">
                    <p className="flex flex-wrap items-center gap-2 text-sm font-medium text-slate-900 dark:text-slate-100">
                      {ev.external_label ?? ev.label ?? ev.status}
                      {ev.stage && <span className="text-xs font-normal text-slate-400">({ev.stage})</span>}
                      {fmtDuration(ev.duration_minutes) && (
                        <span className="rounded-full bg-indigo-50 px-2 py-0.5 text-xs font-medium text-indigo-700 dark:bg-indigo-500/10 dark:text-indigo-300">
                          {i === 0 ? "ongoing · " : ""}
                          {fmtDuration(ev.duration_minutes)}
                        </span>
                      )}
                    </p>
                    {ev.note && <p className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">{ev.note}</p>}
                    <p className="mt-0.5 text-xs text-slate-400">{when(ev.at, true)}</p>
                  </div>
                </li>
              ))}
            </ol>
          )
        )}
      </Modal>
    </AppShell>
  );
}


/** "14 Oct, 2026" from the stored "2026-10-14" - parsed as a local calendar date, never through
 *  Date's UTC parsing, which would show the previous day west of UTC. */
function formatEta(iso: string): string {
  const [y, m, d] = iso.split("-").map(Number);
  if (!y || !m || !d) return iso;
  const dt = new Date(y, m - 1, d);
  return `${dt.toLocaleDateString("en-GB", { day: "2-digit", month: "short" })}, ${y}`;
}

/** The ETA line under a job's created date. The calendar icon opens the browser's own date
 *  picker on a hidden <input type="date">, so changing it saves exactly as the old ETA column
 *  did; without edit rights it is plain text. Every click stops here so it never also opens
 *  the job (the whole row is a link). */
function EtaCell({
  etaDate, canEdit, saving, onChange,
}: {
  etaDate: string;
  canEdit: boolean;
  saving: boolean;
  onChange: (value: string) => void;
}) {
  const inputRef = useRef<HTMLInputElement>(null);
  const label = etaDate ? `ETA: ${formatEta(etaDate)}` : "ETA: Not set";

  function openPicker(e: React.MouseEvent) {
    e.stopPropagation();
    const input = inputRef.current;
    if (!input || !canEdit || saving) return;
    try {
      input.showPicker();
    } catch {
      input.focus();
      input.click();
    }
  }

  return (
    <div className="relative flex items-center gap-1.5 text-xs text-slate-500 dark:text-slate-400" onClick={(e) => e.stopPropagation()}>
      {canEdit ? (
        <button
          type="button"
          onClick={openPicker}
          disabled={saving}
          title={etaDate ? "Change ETA" : "Set ETA"}
          aria-label={etaDate ? "Change ETA" : "Set ETA"}
          className="rounded p-0.5 text-slate-400 transition-colors hover:bg-indigo-50 hover:text-indigo-600 disabled:opacity-50 dark:hover:bg-indigo-500/10 dark:hover:text-indigo-400"
        >
          <CalendarIcon className="h-3.5 w-3.5" />
        </button>
      ) : (
        <CalendarIcon className="h-3.5 w-3.5 text-slate-300 dark:text-slate-600" />
      )}
      <span className={etaDate ? "" : "italic text-slate-400"}>{saving ? "Saving…" : label}</span>
      {canEdit && (
        <input
          ref={inputRef}
          type="date"
          value={etaDate}
          tabIndex={-1}
          aria-hidden="true"
          onChange={(e) => onChange(e.target.value)}
          className="pointer-events-none absolute left-0 top-full h-0 w-0 opacity-0"
        />
      )}
    </div>
  );
}
