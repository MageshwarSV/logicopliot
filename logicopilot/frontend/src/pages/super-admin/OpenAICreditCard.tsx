import { useEffect, useState } from "react";
import axios from "axios";
import { Card } from "../../components/ui/Card";
import { formatDateTime } from "../../utils/dateTime";
import * as api from "../../api/apiCost";
import type { CreditStatus } from "../../api/apiCost";

const BILLING_URL = "https://platform.openai.com/settings/organization/billing/overview";
const FIELD = "w-28 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-sm tabular-nums dark:border-slate-700 dark:bg-slate-900";
const QUIET = "rounded-lg border border-slate-200 px-3 py-1.5 text-sm font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50 dark:border-slate-700 dark:text-slate-200 dark:hover:bg-slate-800";
const MAIN = "rounded-lg bg-brand-600 px-3 py-1.5 text-sm font-semibold text-white hover:bg-brand-700 disabled:opacity-50";
const usd = (v: number) => `$${v.toFixed(2)}`;

type Form = "topup" | "balance" | "alerts" | null;

function errorText(e: unknown) {
  return axios.isAxiosError(e) && typeof e.response?.data?.detail === "string" ? e.response.data.detail : "Could not save. Try again.";
}

/** What is left of the OpenAI credit. OpenAI tells nobody the balance, so it is typed once and the real cost comes off. */
export function OpenAICreditCard() {
  const [s, setS] = useState<CreditStatus | null>(null);
  const [form, setForm] = useState<Form>(null);
  const [amount, setAmount] = useState("");
  const [lowDays, setLowDays] = useState("");
  const [limit, setLimit] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => { api.getCredit().then(setS).catch(() => setError("Could not load the OpenAI credit.")); }, []);

  function show(f: Form) {
    setForm(form === f ? null : f);
    setAmount(""); setError(null);
    if (s) { setLowDays(String(s.low_days)); setLimit(s.day_limit_usd == null ? "" : String(s.day_limit_usd)); }
  }

  async function save() {
    setSaving(true); setError(null);
    try {
      setS(form === "alerts" ? await api.saveCreditAlerts(Number(lowDays), limit.trim() ? Number(limit) : null)
        : await api.addCredit(form as "topup" | "balance", Number(amount)));
      setForm(null);
    } catch (e) { setError(errorText(e)); } finally { setSaving(false); }
  }

  if (!s) return error ? <Card className="mb-4 p-4 text-sm text-rose-600">{error}</Card> : null;
  const known = s.left_usd != null;
  const empty = known && s.left_usd === 0;
  const valid = form === "alerts" ? Number(lowDays) >= 1 && Number(lowDays) <= 60 && Number.isInteger(Number(lowDays)) && (!limit.trim() || Number(limit) > 0)
    : amount.trim() !== "" && Number(amount) >= (form === "topup" ? 0.01 : 0);

  return (
    <Card className="mb-5 p-5">
      <div className="flex flex-wrap items-start gap-x-10 gap-y-4">
        <div>
          <h2 className="text-sm font-medium text-slate-500 dark:text-slate-400">OpenAI credit left</h2>
          {known ? (
            <>
              <p className={`mt-1 text-2xl font-semibold tabular-nums ${s.low || empty ? "text-rose-600 dark:text-rose-400" : "text-slate-900 dark:text-slate-50"}`}>about {usd(s.left_usd!)}</p>
              <p className="mt-0.5 text-sm text-slate-600 dark:text-slate-300">
                {empty ? "Finished or almost finished. Top up now." : s.days_left != null ? `Enough for about ${s.days_left} day${s.days_left === 1 ? "" : "s"}` : "No usual day known yet"}
                {s.low && !empty ? ". Top up soon." : ""}
              </p>
            </>
          ) : <p className="mt-1 max-w-sm text-sm text-slate-600 dark:text-slate-300">Enter the balance OpenAI shows now. From then on the real cost is taken off it.</p>}
        </div>
        <div>
          <h3 className="text-sm font-medium text-slate-500 dark:text-slate-400">Cost today</h3>
          <p className={`mt-1 text-2xl font-semibold tabular-nums ${s.spike ? "text-rose-600 dark:text-rose-400" : "text-slate-900 dark:text-slate-50"}`}>{usd(s.today_usd)}</p>
          <p className="mt-0.5 text-sm text-slate-600 dark:text-slate-300">
            {s.usual_day_usd != null ? `Usual day ${usd(s.usual_day_usd)}` : "No usual day known yet"}{s.spike ? ". Far above usual: check the keys." : ""}
          </p>
        </div>
        <div className="ml-auto flex flex-wrap gap-2">
          <a href={BILLING_URL} target="_blank" rel="noreferrer" className={MAIN}>Top up on OpenAI</a>
          {known && <button type="button" onClick={() => show("topup")} className={QUIET}>I topped up</button>}
          <button type="button" onClick={() => show("balance")} className={QUIET}>{known ? "Correct the balance" : "Enter the balance"}</button>
          <button type="button" onClick={() => show("alerts")} className={QUIET}>Alerts</button>
        </div>
      </div>

      {form && (
        <form onSubmit={(e) => { e.preventDefault(); if (valid && !saving) void save(); }}
          className="mt-4 flex flex-wrap items-end gap-4 border-t border-slate-200 pt-4 dark:border-slate-800">
          {form === "alerts" ? <>
            <label className="grid gap-1 text-sm text-slate-600 dark:text-slate-300">Tell me when the credit lasts less than (days)
              <input id="credit-low-days" type="number" min={1} max={60} value={lowDays} onChange={(e) => setLowDays(e.target.value)} className={FIELD} />
            </label>
            <label className="grid gap-1 text-sm text-slate-600 dark:text-slate-300">Tell me when one day costs more than ($)
              <input id="credit-day-limit" type="number" min={0.01} step="any" value={limit} onChange={(e) => setLimit(e.target.value)}
                placeholder={s.warn_above_usd != null && s.day_limit_usd == null ? s.warn_above_usd.toFixed(2) : ""} className={FIELD} />
            </label>
          </> : (
            <label className="grid gap-1 text-sm text-slate-600 dark:text-slate-300">{form === "topup" ? "How much did you add ($)" : "Balance OpenAI shows now ($)"}
              <input id="credit-amount" type="number" min={0} step="any" autoFocus value={amount} onChange={(e) => setAmount(e.target.value)} className={FIELD} />
            </label>
          )}
          <button type="submit" disabled={!valid || saving} className={MAIN}>{saving ? "Saving…" : "Save"}</button>
          <button type="button" onClick={() => setForm(null)} className={QUIET}>Cancel</button>
          {form === "alerts" && <p className="basis-full text-sm text-slate-500 dark:text-slate-400">Sent to the Production Support phones. Leave the day limit empty to be told at twice the usual day.</p>}
        </form>
      )}
      {error && <p className="mt-3 text-sm text-rose-600 dark:text-rose-400">{error}</p>}
      {(s.entries.length > 0 || s.read_at) && (
        <p className="mt-4 text-xs text-slate-500 dark:text-slate-400">
          An estimate: OpenAI reports a cost some time after the call.{s.read_at ? ` Cost last read ${formatDateTime(s.read_at)}.` : ""}
          {s.entries[0] ? ` Last entry: ${s.entries[0].kind === "topup" ? "top-up of" : "balance"} ${usd(s.entries[0].amount_usd)}, ${s.entries[0].by_name}, ${formatDateTime(s.entries[0].at)}.` : ""}
        </p>
      )}
    </Card>
  );
}
