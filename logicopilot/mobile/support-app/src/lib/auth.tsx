import * as SecureStore from "expo-secure-store";
import { ReactNode, createContext, useCallback, useContext, useEffect, useState } from "react";

import * as Api from "./api";
import { registerForPush } from "./push";

/** Which side of the app shows: a sales login only Sales, a support login only Support, the Super Admin
 *  either (a switch on both home screens; the last choice is remembered). */
export type Mode = "support" | "sales";
const K_MODE = "cargora.mode";
const modeFor = (role: string, saved: string | null): Mode =>
  role === "sales" ? "sales" : role === "super_admin" && saved === "sales" ? "sales" : "support";

type AuthState = {
  role: string;
  mode: Mode;
  /** Super Admin only: show the other side. */
  switchMode: (m: Mode) => void;
  ready: boolean;
  signedIn: boolean;
  email: string;
  server: string;
  pushProblem: string | null;
  remember: boolean;
  signIn: (server: string, email: string, password: string, remember: boolean) => Promise<void>;
  signOut: () => Promise<void>;
};

const Ctx = createContext<AuthState | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [ready, setReady] = useState(false);
  const [signedIn, setSignedIn] = useState(false);
  const [email, setEmail] = useState("");
  const [server, setServer] = useState(Api.DEFAULT_SERVER);
  const [pushToken, setPushToken] = useState<string | null>(null);
  const [pushProblem, setPushProblem] = useState<string | null>(null);
  const [remember, setRemember] = useState(true);
  const [role, setRole] = useState("");
  const [mode, setMode] = useState<Mode>("support");

  const takeRole = useCallback(async (r: string) => {
    setRole(r);
    setMode(modeFor(r, await SecureStore.getItemAsync(K_MODE)));
  }, []);
  const switchMode = useCallback((m: Mode) => {
    if (role !== "super_admin") return;
    setMode(m);
    SecureStore.setItemAsync(K_MODE, m).catch(() => undefined);
  }, [role]);

  const startPush = useCallback(async () => {
    const r = await registerForPush();
    setPushToken(r.token);
    setPushProblem(r.problem);
  }, []);

  useEffect(() => {
    Api.setSignedOutHandler(() => setSignedIn(false));
    Api.loadSession().then(async (s) => {
      setServer(s.server);
      setEmail(s.email);
      setRemember(s.remember);
      // Remember me: an ended session is renewed by signing in again, without the login screen.
      const ok = s.signedIn ? await Api.ensureSession() : false;
      let r = s.role;
      if (ok && !r) r = await Api.fetchRole().catch(() => "");
      await takeRole(r);
      setSignedIn(ok);
      setReady(true);
      if (ok) startPush();
    });
    return () => Api.setSignedOutHandler(null);
  }, [startPush, takeRole]);

  const signIn = useCallback(async (srv: string, em: string, pw: string, rem: boolean) => {
    const me = await Api.login(srv, em, pw, rem);
    await takeRole(me.role);
    setRemember(rem);
    setServer(Api.getServer());
    setEmail(em.trim());
    setSignedIn(true);
    startPush();
  }, [startPush, takeRole]);

  const signOut = useCallback(async () => {
    await Api.logout(pushToken);
    setPushToken(null);
    setSignedIn(false);
  }, [pushToken]);

  return (
    <Ctx.Provider value={{ ready, signedIn, email, server, pushProblem, remember, signIn, signOut, role, mode, switchMode }}>{children}</Ctx.Provider>
  );
}

export function useAuth(): AuthState {
  const v = useContext(Ctx);
  if (!v) throw new Error("useAuth outside AuthProvider");
  return v;
}
