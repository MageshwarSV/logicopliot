import { useEffect, useState, type FormEvent } from "react";
import { Check, Mail, Sparkles, UserCheck } from "lucide-react";
import { Navigate, useLocation, useNavigate } from "react-router-dom";
import axios from "axios";
import { useAuth } from "../auth/useAuth";
import { ROLE_HOME } from "../auth/roleHome";
import { Button } from "../components/ui/Button";
import { Input } from "../components/ui/Input";
import { Alert } from "../components/ui/Alert";
import { EyeIcon, EyeSlashIcon } from "../components/ui/icons";
import { BrandLogo } from "../components/BrandLogo";
import { BRAND } from "../brand";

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

// The login panel says only what a user needs: the promise, and the three steps of their day.
// Copy follows the public home page (pre-alert to client checklist in 10 minutes).
const STEPS = [
  { Icon: Mail, title: "Pre-alert arrives", body: "Cargora AI receives the mail and its documents" },
  { Icon: Sparkles, title: "AI prepares the checklist", body: "Reads, validates and fills every value" },
  { Icon: UserCheck, title: "You review and send", body: "Approve and send the checklist to the client" },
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
      <div className="relative hidden w-1/2 flex-col justify-between gap-5 overflow-x-hidden overflow-y-auto bg-gradient-to-br from-brand-600 via-brand-800 to-ink px-14 py-7 [@media(min-height:900px)]:gap-8 [@media(min-height:900px)]:py-10 text-white lg:flex">
        {/* Soft waves, top-right and bottom (decoration only). */}
        <svg className="pointer-events-none absolute -right-10 -top-10 h-72 w-[30rem]" viewBox="0 0 480 290" fill="none" aria-hidden>
          <path d="M120 0c40 70 110 120 200 130 70 8 120 40 160 100V0z" fill="url(#lw1)" opacity=".55" />
          <path d="M210 0c30 50 80 85 150 95 50 7 90 30 120 70V0z" fill="url(#lw1)" opacity=".45" />
          <defs><linearGradient id="lw1" x1="0" y1="0" x2="480" y2="290" gradientUnits="userSpaceOnUse"><stop stopColor="#ffffff" stopOpacity=".05" /><stop offset="1" stopColor="#57d0fc" stopOpacity=".55" /></linearGradient></defs>
        </svg>
        <svg className="pointer-events-none absolute bottom-0 right-0 h-36 w-[34rem]" viewBox="0 0 540 160" preserveAspectRatio="none" fill="none" aria-hidden>
          <path d="M0 160c90-10 160-40 240-80 90-45 190-60 300-50v130z" fill="url(#lw2)" opacity=".6" />
          <path d="M120 160c80-6 150-30 220-60 70-30 140-40 200-36v96z" fill="url(#lw2)" opacity=".5" />
          <defs><linearGradient id="lw2" x1="0" y1="160" x2="540" y2="0" gradientUnits="userSpaceOnUse"><stop stopColor="#ffffff" stopOpacity=".04" /><stop offset="1" stopColor="#ffffff" stopOpacity=".35" /></linearGradient></defs>
        </svg>

        {/* Logo, centred: the mark with "Cargora AI" and the tagline, larger than the sidebar's. */}
        <div className="relative flex items-center justify-center gap-4">
          <img src={BRAND.mark} alt="" className="h-16 w-auto select-none drop-shadow-lg" draggable={false} />
          <span className="leading-tight">
            <span className="block text-4xl font-extrabold tracking-tight text-white">{BRAND.name} <span className="text-cyan-200">AI</span></span>
            <span className="mt-1 block text-base font-medium text-white/85">{BRAND.tagline}</span>
          </span>
        </div>

        <div className="relative mx-auto w-full max-w-xl text-center">
          <h1 className="text-[2.25rem] font-extrabold leading-[1.1] tracking-tight [@media(min-height:900px)]:text-[3rem]">
            From pre-alert to client checklist in{" "}
            <span className="bg-gradient-to-r from-cyan-200 to-accent-200 bg-clip-text text-transparent">just 10 minutes.</span>
          </h1>
          <p className="mt-5 text-[16px] leading-7 text-white/90 [@media(min-height:900px)]:text-[18px]">
            AI does the heavy lifting.{" "}
            <span className="font-semibold text-white">Your team reviews, approves and sends the checklist to the client.</span>
          </p>

          <ol className="mt-8 flex flex-col gap-3 text-left [@media(min-height:900px)]:mt-10 [@media(min-height:900px)]:gap-4">
            {STEPS.map(({ Icon, title, body }, i) => (
              <li key={title} className="flex items-center gap-4 rounded-2xl bg-white/[0.08] px-4 py-3 ring-1 ring-white/15 backdrop-blur-sm">
                <span className={`flex h-11 w-11 shrink-0 items-center justify-center rounded-xl ${i === STEPS.length - 1 ? "bg-accent-500" : "bg-white/15"}`}>
                  <Icon className="h-5 w-5" />
                </span>
                <div>
                  <p className="text-base font-semibold [@media(min-height:900px)]:text-lg">{title}</p>
                  <p className="text-sm text-white/80">{body}</p>
                </div>
              </li>
            ))}
          </ol>

          <p className="mt-6 flex items-center justify-center gap-1.5 text-sm text-white/85">
            <Check className="h-4 w-4 text-cyan-200" /> Works with your existing ERP
          </p>
        </div>

        <p className="relative text-center text-sm text-white/85">© {new Date().getFullYear() || "2026"} Cargora AI</p>
      </div>

      {/* Login form */}
      <div className="flex w-full flex-1 items-center justify-center bg-slate-50 p-6 dark:bg-slate-950 lg:w-1/2">
        <div className="w-full max-w-sm">
          <div className="mb-8 flex items-center gap-2.5 lg:hidden">
            <BrandLogo size={56} />
          </div>

          <h2 className="text-2xl font-bold tracking-tight text-ink">Welcome back</h2>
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
                className="h-4 w-4 rounded border-slate-300 text-brand-600 focus:ring-2 focus:ring-brand-500/30 dark:border-slate-600 dark:bg-slate-800"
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
