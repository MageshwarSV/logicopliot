import { useEffect, useState, type FormEvent } from "react";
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

const FEATURES = [
  { title: "Reads every document", body: "Invoices, packing lists, B/L, AWB, even zips and Excel" },
  { title: "Checks before the ERP does", body: "Mandatory fields, codes and ICEGATE tariff validation" },
  { title: "Enters it for you", body: "Straight into your existing ERP, with every step tracked" },
];

const BENEFITS = [
  { icon: "⚡", title: "Faster clearance", body: "Jobs are ready minutes after the email arrives, not hours later" },
  { icon: "🎯", title: "Fewer errors and rejections", body: "Wrong codes are caught before filing, not after" },
  { icon: "📈", title: "Handle more shipments", body: "" },
  { icon: "👀", title: "Full visibility", body: "See every job's status, and why one failed, in one place" },
  { icon: "🔒", title: "Compliance built in", body: "Only valid ICEGATE tariff codes go out, with a full audit trail" },
  { icon: "🧑‍💼", title: "Your people on real work", body: "Checking and deciding, not typing" },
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
      <div className="relative hidden w-1/2 flex-col justify-between gap-8 overflow-y-auto bg-gradient-to-br from-indigo-700 via-indigo-800 to-violet-950 p-12 text-white lg:flex">
        <div
          className="pointer-events-none absolute inset-0 opacity-20"
          style={{
            backgroundImage:
              "radial-gradient(circle at 20% 20%, white 0, transparent 40%), radial-gradient(circle at 80% 70%, white 0, transparent 35%)",
          }}
        />
        <div className="relative flex items-center gap-2.5">
          <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-white/15 text-sm font-bold backdrop-blur-sm">C</div>
          <span className="text-lg font-semibold tracking-tight">Cargora</span>
          <span className="text-sm font-normal text-indigo-100/85">· for Customs &amp; Freight Forwarding</span>
        </div>

        <div className="relative">
          <h1 className="max-w-lg text-4xl font-semibold leading-tight tracking-tight">
            Every shipment, from email to ERP. Automatically.
          </h1>
          <p className="mt-4 max-w-lg text-indigo-50/90">
            Cargora reads the pre-alert documents, checks every value, and enters the job into your
            ERP. Your team only reviews what needs a decision.
          </p>

          <div className="mt-8 flex flex-col gap-4">
            {FEATURES.map((f) => (
              <div key={f.title} className="flex gap-3">
                <div className="mt-0.5 flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-white/20">
                  <svg className="h-3.5 w-3.5" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={3}>
                    <path strokeLinecap="round" strokeLinejoin="round" d="M5 13l4 4L19 7" />
                  </svg>
                </div>
                <div>
                  <p className="font-medium">{f.title}</p>
                  <p className="text-sm text-indigo-50/85">{f.body}</p>
                </div>
              </div>
            ))}
          </div>

          <div className="mt-10 rounded-2xl border border-white/15 bg-white/[0.07] p-5 backdrop-blur-sm">
            <p className="text-xs font-semibold uppercase tracking-wider text-indigo-100/90">What your business gains</p>
            <div className="mt-4 grid gap-x-6 gap-y-4 xl:grid-cols-2">
              {BENEFITS.map((b) => (
                <div key={b.title} className="flex gap-3">
                  <span aria-hidden className="text-lg leading-6">{b.icon}</span>
                  <div>
                    <p className="text-sm font-semibold">{b.title}</p>
                    {b.body && <p className="text-xs leading-5 text-indigo-50/80">{b.body}</p>}
                  </div>
                </div>
              ))}
            </div>
          </div>
        </div>

        <p className="relative text-sm text-indigo-100/70">© {new Date().getFullYear() || "2026"} Cargora</p>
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
