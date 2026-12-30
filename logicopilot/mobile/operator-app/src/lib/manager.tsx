// The managers' screens (Clearance, Pending, Track): whether this login gets them - the server decides,
// per customer (GET /operator/app/manager; an older server answers 404 = no) - and the shipment type and
// branch picked, shared by the screens and remembered on the phone.
import { ReactNode, createContext, useCallback, useContext, useEffect, useState } from "react";
import { AppState } from "react-native";

import { ApiError, api, getServer } from "./api";
import { useAuth } from "./auth";
import { cachedNow, readCache, writeCache } from "./cache";

export type Pick = { stream: string; branch: string };
type State = { on: boolean | null; pick: Pick; setPick: (p: Pick) => void };

const NONE: Pick = { stream: "", branch: "" };
const Ctx = createContext<State>({ on: null, pick: NONE, setPick: () => undefined });

export function ManagerProvider({ children }: { children: ReactNode }) {
  const { email } = useAuth();
  const key = `${getServer()}|${email.toLowerCase()}|manager`;
  const [on, setOn] = useState<boolean | null>(() => cachedNow<boolean>(key) ?? null);
  const [pick, setPickState] = useState<Pick>(() => cachedNow<Pick>(`${key}|pick`) ?? NONE);

  useEffect(() => {
    let alive = true;
    const ask = async () => {
      try {
        const r = await api<{ on: boolean }>("/operator/app/manager");
        writeCache(key, r.on);
        if (alive) setOn(r.on);
      } catch (e) {
        // No signal: stay with what the phone knows. The server does not know these screens: off.
        if (!alive) return;
        if (e instanceof ApiError && e.status === 404) setOn(false);
        else setOn((v) => v ?? false);
      }
    };
    (async () => {
      const [known, saved] = [await readCache<boolean>(key), await readCache<Pick>(`${key}|pick`)];
      if (!alive) return;
      if (known !== undefined) setOn(known);
      if (saved) setPickState(saved);
      ask();
    })();
    const sub = AppState.addEventListener("change", (s) => { if (s === "active") ask(); });
    // A very slow network must not keep anyone on a blank screen: the usual menu after a few seconds,
    // and the managers' one as soon as the answer comes.
    const slow = setTimeout(() => { if (alive) setOn((v) => v ?? false); }, 5000);
    return () => { alive = false; clearTimeout(slow); sub.remove(); };
  }, [key]);

  const setPick = useCallback((p: Pick) => {
    setPickState(p);
    writeCache(`${key}|pick`, p);
  }, [key]);

  return <Ctx.Provider value={{ on, pick, setPick }}>{children}</Ctx.Provider>;
}

export const useManager = () => useContext(Ctx);

export type StageRow = { key: string; label: string; open: number; late: number; limit: number; oldest: number };
export type GroupRow = { key: string; open: number; late: number };
export type Clearance = {
  streams: string[]; branches: string[]; branch_names: Record<string, string>; stream: string; branch: string;
  open: number; late: number; earlier: number; month: number; today: number; stages: StageRow[];
  not_set: boolean; by_stream: GroupRow[]; by_branch: GroupRow[];
  month_done: { label: string; count: number }[]; clients: { name: string; late: number }[]; read_at: string | null;
};
export type PendingJob = {
  erp_job_no: string; client: string; branch: string; number: string; days: number; late: boolean;
  job_date: string | null; eta: string | null;
};
export type PendingList = { stage: string; label: string; stream: string; branch: string; total: number; items: PendingJob[] };
export type TrackStep = { label: string; state: "done" | "now" | "next"; date: string | null };
export type TrackItem = {
  erp_job_no: string; client: string; stream: string; branch: string; number: string; hbl_no: string; mbl_no: string;
  invoice_no: string; status: string; finished: boolean; owner: string; read_at: string | null; steps: TrackStep[];
};

export const clearancePath = (p: Pick) =>
  `/operator/app/manager/clearance?stream=${encodeURIComponent(p.stream)}&branch=${encodeURIComponent(p.branch)}`;
