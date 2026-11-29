import { useEffect, useState, type FormEvent, type ReactNode } from "react";
import { Navigate, useLocation, useNavigate } from "react-router-dom";
import axios from "axios";
import { useAuth } from "../auth/useAuth";
import { ROLE_HOME } from "../auth/roleHome";
import { Button } from "../components/ui/Button";
import { Input } from "../components/ui/Input";
import { Alert } from "../components/ui/Alert";
import { EyeIcon, EyeSlashIcon } from "../components/ui/icons";

// The only thing ever remembered is the email address itself - never the password, and only
// when the user explicitly ticks the box. Wrapped in try/catch everywhere it's touched, same
// convention as sessionStorage elsewhere (JobsPage.tsx) - a private window or blocked storage
// must never break the form, just silently not remember anything.
const REMEMBERED_EMAIL_KEY = "cargora-remembered-email";

function readRememberedEmail(): string {
  try {
    return window.localStorage.getItem(REMEMBERED_EMAIL_KEY) ?? "";
  } catch {
    return "";
  }
}

type IconProps = { className?: string };
const svg = (paths: ReactNode) => ({ className }: IconProps) => (
  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.8} strokeLinecap="round" strokeLinejoin="round" className={className} aria-hidden>
    {paths}
  </svg>
);
const DocIcon = svg(<><path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z" /><path d="M14 3v5h5M9 13h6M9 17h6" /></>);
const ShieldIcon = svg(<><path d="M12 3l7 3v5c0 4.5-3 8.3-7 10-4-1.7-7-5.5-7-10V6z" /><path d="M9 12l2 2 4-4" /></>);
// A screen with a lightning bolt on it: the robot entering the job into the ERP by itself.
const AutoEntryIcon = svg(<><rect x="3" y="4" width="18" height="12.5" rx="2" /><path d="M8 20.5h8M12 16.5v4" /><path d="M12.8 6.8 9.6 11h2.8l-.8 3.2 3.2-4.2H12z" fill="currentColor" stroke="none" /></>);
const BoltIcon = svg(<path d="M13 2L4 14h7l-1 8 9-12h-7z" fill="currentColor" stroke="none" />);
const ChartIcon = svg(<><path d="M4 20v-4M9 20v-7M14 20v-5M19 20V9" /><path d="M4 11l5-4 4 3 7-6" /><path d="M16 4h4v4" /></>);
const LockIcon = svg(<><rect x="5" y="10.5" width="14" height="10" rx="2" fill="currentColor" stroke="none" /><path d="M8 10.5V7a4 4 0 0 1 8 0v3.5" /></>);
const TargetIcon = svg(<><circle cx="12" cy="12" r="8.5" /><circle cx="12" cy="12" r="4.5" /><path d="M12 12l7-7M16 5h3v3" /></>);
const EyeLineIcon = svg(<><path d="M2 12s3.5-6.5 10-6.5S22 12 22 12s-3.5 6.5-10 6.5S2 12 2 12z" /><circle cx="12" cy="12" r="3" fill="currentColor" /></>);
const PeopleIcon = svg(<><circle cx="8" cy="8" r="2.6" fill="currentColor" stroke="none" /><circle cx="16.5" cy="8" r="2.6" fill="currentColor" stroke="none" /><path d="M3.5 19c.6-3 2.4-4.5 4.5-4.5S11.9 16 12.5 19M12 19c.6-3 2.4-4.5 4.5-4.5S20.4 16 21 19" /></>);

const FEATURES = [
  { Icon: DocIcon, title: "Reads every document", body: "Invoices, packing lists, B/L, AWB, even zips and Excel" },
  { Icon: ShieldIcon, title: "Checks before the ERP does", body: "Mandatory fields, codes and ICEGATE tariff validation" },
  { Icon: AutoEntryIcon, title: "Auto enters it for you", body: "Straight into your existing ERP, with every step tracked" },
];

// Benefit titles in two columns, read row by row (same order as the reference design).
const BENEFITS = [
  { Icon: BoltIcon, tone: "text-amber-300", title: "Faster clearance" },
  { Icon: TargetIcon, tone: "text-amber-300", title: "Fewer errors and rejections" },
  { Icon: ChartIcon, tone: "text-amber-200", title: "Handle more shipments" },
  { Icon: EyeLineIcon, tone: "text-indigo-100", title: "Full visibility" },
  { Icon: LockIcon, tone: "text-amber-300", title: "Compliance built in" },
  { Icon: PeopleIcon, tone: "text-indigo-50", title: "Your people on real work" },
];

export function LoginPage() {
  const { user, login, logout } = useAuth();
  const location = useLocation();
  const navigate = useNavigate();
  const rememberedEmail = readRememberedEmail();
  const [email, setEmail] = useState(rememberedEmail);
  const [password, setPassword] = useState("");
  // Unchecked unless a previously-remembered email exists - never checked by default.
  const [rememberMe, setRememberMe] = useState(rememberedEmail !== "");
  const [showPassword, setShowPassword] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [isSubmitting, setIsSubmitting] = useState(false);
  // Read ONCE into local state, because the flag itself is about to be thrown away below.
  const [sessionExpired] = useState(
    () => (location.state as { expired?: boolean } | null)?.expired === true,
  );
  // A browser restores history.state on a RELOAD, and router state lives there - so the
  // "expired" flag AuthContext set when the session actually died came back on every F5 of
  // the login page afterwards, re-announcing an expiry that had already happened once and
  // been dealt with. Strip it from the history entry as soon as it has been read, keeping
  // `from` (the page to return to after signing in), which still has to survive the reload.
  useEffect(() => {
    if (!sessionExpired) return;
    const { expired: _read, ...rest } = (location.state ?? {}) as {
      expired?: boolean;
      from?: string;
    };
    navigate(location.pathname, {
      replace: true,
      state: Object.keys(rest).length > 0 ? rest : null,
    });
    // Once, on mount: `navigate` rewrites location.state, and re-running on that would
    // simply undo its own work every render.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sessionExpired]);

  if (user) {
    const redirectTo = (location.state as { from?: string } | null)?.from ?? ROLE_HOME[user.role];
    return <Navigate to={redirectTo} replace />;
  }

  async function handleSubmit(event: FormEvent) {
    event.preventDefault();
    setError(null);
    setIsSubmitting(true);
    try {
      const signedIn = await login(email, password);
      // A mobile app login has no page in this portal - every route here refuses it
      // server-side - so it is turned away with the reason rather than let through to a
      // screen full of "insufficient permissions". The mobile app does the mirror image of
      // this, refusing an operator or GK2 and pointing them back at this website.
      if (signedIn.role === "app_manager") {
        await logout();
        setError(
          "This login is for the Cargora Manager mobile app. Open the app on your phone to sign in.",
        );
        return;
      }
      // Only the email is ever persisted, and only on an explicit opt-in - never the
      // password, never saved automatically.
      try {
        if (rememberMe) window.localStorage.setItem(REMEMBERED_EMAIL_KEY, email);
        else window.localStorage.removeItem(REMEMBERED_EMAIL_KEY);
      } catch {
        // Private window or blocked storage - the sign-in itself already succeeded, so this
        // is a convenience that just silently doesn't persist, never a reason to fail here.
      }
    } catch (err) {
      if (axios.isAxiosError(err) && err.response?.status === 401) {
        setError(err.response.data?.detail ?? "Invalid email or password");
      } else {
        setError("Something went wrong. Please try again.");
      }
    } finally {
      setIsSubmitting(false);
    }
  }

  return (
    <div className="flex min-h-svh">
      {/* Branding panel */}
      <div className="relative hidden w-1/2 flex-col justify-between gap-5 overflow-x-hidden overflow-y-auto bg-gradient-to-br from-[#3a2fd6] via-[#2d23b8] to-[#2a1a8f] px-14 py-7 [@media(min-height:900px)]:gap-8 [@media(min-height:900px)]:py-10 text-white lg:flex">
        {/* Soft waves, top-right and bottom (decoration only). */}
        <svg className="pointer-events-none absolute -right-10 -top-10 h-72 w-[30rem]" viewBox="0 0 480 290" fill="none" aria-hidden>
          <path d="M120 0c40 70 110 120 200 130 70 8 120 40 160 100V0z" fill="url(#lw1)" opacity=".55" />
          <path d="M210 0c30 50 80 85 150 95 50 7 90 30 120 70V0z" fill="url(#lw1)" opacity=".45" />
          <defs><linearGradient id="lw1" x1="0" y1="0" x2="480" y2="290" gradientUnits="userSpaceOnUse"><stop stopColor="#8b7bff" stopOpacity=".2" /><stop offset="1" stopColor="#c4b5fd" /></linearGradient></defs>
        </svg>
        <svg className="pointer-events-none absolute bottom-0 right-0 h-36 w-[34rem]" viewBox="0 0 540 160" preserveAspectRatio="none" fill="none" aria-hidden>
          <path d="M0 160c90-10 160-40 240-80 90-45 190-60 300-50v130z" fill="url(#lw2)" opacity=".6" />
          <path d="M120 160c80-6 150-30 220-60 70-30 140-40 200-36v96z" fill="url(#lw2)" opacity=".5" />
          <defs><linearGradient id="lw2" x1="0" y1="160" x2="540" y2="0" gradientUnits="userSpaceOnUse"><stop stopColor="#6d5dfc" stopOpacity=".1" /><stop offset="1" stopColor="#a78bfa" /></linearGradient></defs>
        </svg>

        <div className="relative flex items-center gap-3">
          <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-indigo-500 text-base font-bold shadow-lg shadow-indigo-950/40">C</div>
          <span className="text-lg font-semibold tracking-tight">Cargora</span>
          <span className="text-sm text-indigo-50/90">· for Customs &amp; Freight Forwarding</span>
        </div>

        <div className="relative">
          <h1 className="max-w-xl text-[2rem] font-bold leading-[1.15] [@media(min-height:900px)]:text-[2.5rem] tracking-tight">
            Every shipment, from email to ERP.{" "}
            <span className="relative inline-block bg-gradient-to-r from-violet-200 to-fuchsia-200 bg-clip-text text-transparent">
              Automatically.
              <svg className="absolute -bottom-3 left-0 h-3 w-full" viewBox="0 0 300 12" preserveAspectRatio="none" fill="none" aria-hidden>
                <path d="M2 10C70 3 170 1 298 6" stroke="url(#lsw)" strokeWidth="3" strokeLinecap="round" />
                <defs><linearGradient id="lsw" x1="0" y1="0" x2="300" y2="0" gradientUnits="userSpaceOnUse"><stop stopColor="#c4b5fd" stopOpacity="0" /><stop offset=".4" stopColor="#c4b5fd" /><stop offset="1" stopColor="#e9d5ff" stopOpacity=".2" /></linearGradient></defs>
              </svg>
            </span>
          </h1>
          <p className="mt-4 max-w-xl text-[15px] leading-6 [@media(min-height:900px)]:mt-6 [@media(min-height:900px)]:text-[17px] [@media(min-height:900px)]:leading-7 text-indigo-50/95">
            Cargora reads the pre-alert documents, checks every value, and enters the job into your
            ERP. Your team only reviews what needs a decision.
          </p>

          <div className="mt-5 flex flex-col gap-3 [@media(min-height:900px)]:mt-7 [@media(min-height:900px)]:gap-5">
            {FEATURES.map(({ Icon, title, body }) => (
              <div key={title} className="flex items-center gap-4">
                <div className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-white/15 [@media(min-height:900px)]:h-14 [@media(min-height:900px)]:w-14 [@media(min-height:900px)]:rounded-2xl ring-1 ring-white/20 backdrop-blur-sm">
                  <Icon className="h-6 w-6 [@media(min-height:900px)]:h-7 [@media(min-height:900px)]:w-7" />
                </div>
                <div>
                  <p className="text-base font-semibold [@media(min-height:900px)]:text-lg">{title}</p>
                  <p className="text-sm text-indigo-50/90 [@media(min-height:900px)]:text-[15px]">{body}</p>
                </div>
              </div>
            ))}
          </div>

          <div className="mt-6 max-w-3xl rounded-2xl border border-white/20 bg-white/[0.08] px-6 py-4 [@media(min-height:900px)]:mt-8 [@media(min-height:900px)]:px-9 [@media(min-height:900px)]:py-6 backdrop-blur-sm">
            <p className="text-xs font-semibold uppercase tracking-[0.18em] text-indigo-50/90">What your business gains</p>
            <div className="mt-3 grid grid-cols-1 gap-x-6 gap-y-2.5 xl:grid-cols-2 [@media(min-height:900px)]:mt-4 [@media(min-height:900px)]:gap-y-4">
              {BENEFITS.map(({ Icon, tone, title }) => (
                <div key={title} className="flex items-center gap-3">
                  <Icon className={`h-6 w-6 shrink-0 ${tone}`} />
                  <p className="whitespace-nowrap text-[15px] font-semibold [@media(min-height:900px)]:text-[17px]">{title}</p>
                </div>
              ))}
            </div>
          </div>
        </div>

        <p className="relative text-sm text-indigo-50/85">© {new Date().getFullYear() || "2026"} Cargora</p>
      </div>

      {/* Login form */}
      <div className="flex w-full flex-1 items-center justify-center bg-slate-50 p-6 dark:bg-slate-950 lg:w-1/2">
        <div className="w-full max-w-sm">
          <div className="mb-8 flex items-center gap-2.5 lg:hidden">
            <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-gradient-to-br from-indigo-500 to-violet-600 text-sm font-bold text-white">
              C
            </div>
            <span className="text-lg font-semibold tracking-tight text-slate-900 dark:text-slate-50">Cargora</span>
          </div>

          <h2 className="text-2xl font-semibold tracking-tight text-slate-900 dark:text-slate-50">Welcome back</h2>
          <p className="mt-1.5 text-sm text-slate-500 dark:text-slate-400">
            Sign in with the account issued to you by your administrator.
          </p>

          <form className="mt-8 flex flex-col gap-4" onSubmit={handleSubmit}>
            <Input
              label="Email"
              type="email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              autoComplete="username"
              placeholder="you@company.com"
              required
            />
            <Input
              label="Password"
              type={showPassword ? "text" : "password"}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              autoComplete="current-password"
              placeholder="••••••••"
              required
              trailingAdornment={
                <button
                  type="button"
                  onClick={() => setShowPassword((v) => !v)}
                  tabIndex={-1}
                  title={showPassword ? "Hide password" : "Show password"}
                  aria-label={showPassword ? "Hide password" : "Show password"}
                  className="flex items-center rounded p-0.5 text-slate-400 transition-colors hover:text-slate-600 dark:text-slate-500 dark:hover:text-slate-300"
                >
                  {showPassword ? <EyeSlashIcon className="h-5 w-5" /> : <EyeIcon className="h-5 w-5" />}
                </button>
              }
            />
            <label className="flex items-center gap-2 text-sm text-slate-600 dark:text-slate-400">
              <input
                type="checkbox"
                checked={rememberMe}
                onChange={(e) => setRememberMe(e.target.checked)}
                className="h-4 w-4 rounded border-slate-300 text-indigo-600 focus:ring-2 focus:ring-indigo-500/40 dark:border-slate-600 dark:bg-slate-800"
              />
              Remember me
            </label>
            {sessionExpired && (
              <Alert>Your session has expired. Please log in again to continue.</Alert>
            )}
            {error && <Alert>{error}</Alert>}
            <Button type="submit" isLoading={isSubmitting} className="mt-2 w-full">
              {isSubmitting ? "Signing in..." : "Sign in"}
            </Button>
          </form>

          <p className="mt-8 text-center text-xs text-slate-400 dark:text-slate-500">
            Don't have an account? Ask your Super Admin or Tenant Admin to create one for you.
          </p>
        </div>
      </div>
    </div>
  );
}
