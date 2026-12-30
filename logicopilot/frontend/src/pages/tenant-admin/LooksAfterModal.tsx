import { useEffect, useState } from "react";
import axios from "axios";
import { Button } from "../../components/ui/Button";
import { Modal } from "../../components/ui/Modal";
import * as usersApi from "../../api/users";
import type { User } from "../../types/auth";

const BOX = "h-4 w-4 rounded border-slate-300 text-brand-600 focus:ring-brand-500";

function Tick({ label, checked, onChange }: { label: string; checked: boolean; onChange: () => void }) {
  return (
    <label className="flex cursor-pointer items-center gap-2.5 rounded-lg border border-slate-200 px-3 py-2.5 text-sm text-slate-700 hover:bg-slate-50 dark:border-slate-700 dark:text-slate-200 dark:hover:bg-slate-800">
      <input type="checkbox" className={BOX} checked={checked} onChange={onChange} />
      {label}
    </label>
  );
}

const flip = (list: string[], x: string) => (list.includes(x) ? list.filter((y) => y !== x) : [...list, x]);
const detail = (err: unknown, other: string) => (axios.isAxiosError(err) && typeof err.response?.data?.detail === "string" ? err.response.data.detail : other);

/** Which shipment types and branches a manager (or a Tenant Admin who is also a manager) looks after.
 *  The Cargora AI phone app shows them only that; the website stays as it is. */
export function LooksAfterModal({ user, onClose, onSaved }: { user: User; onClose: () => void; onSaved: () => void }) {
  const [data, setData] = useState<usersApi.LooksAfter | null>(null);
  const [streams, setStreams] = useState<string[]>([]);
  const [branches, setBranches] = useState<string[]>([]);
  const [every, setEvery] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const admin = user.role === "tenant_admin";

  useEffect(() => {
    let alive = true;
    usersApi.getLooksAfter(user.id).then((d) => {
      if (!alive) return;
      setData(d); setStreams(d.streams); setBranches(d.branches); setEvery(d.branches.length === 0);
    }).catch((e) => { if (alive) setError(detail(e, "Could not load this. Try again.")); });
    return () => { alive = false; };
  }, [user.id]);

  const missing = streams.length > 0 && !every && branches.length === 0;

  async function save(st: string[], br: string[]) {
    setBusy(true);
    setError(null);
    try {
      await usersApi.saveLooksAfter(user.id, st, br);
      onSaved();
    } catch (e) {
      setError(detail(e, "Could not save this. Try again."));
      setBusy(false);
    }
  }

  return (
    <Modal open onClose={onClose} title={`What ${user.full_name} looks after`} maxWidth="max-w-lg">
      <p className="mb-5 text-sm text-slate-600 dark:text-slate-400">
        The Cargora AI phone app shows {user.full_name} only these jobs.
        {admin ? " Pick nothing and the app shows the whole company. The website access of a Tenant Admin does not change." : " The website access does not change."}
      </p>
      {error && <p role="alert" className="mb-4 rounded-lg bg-rose-50 px-3 py-2 text-sm text-rose-700 dark:bg-rose-500/10 dark:text-rose-300">{error}</p>}
      {!data && !error && <p className="text-sm text-slate-500">Loading...</p>}
      {data && (
        <>
          <h3 className="mb-2 text-sm font-semibold text-slate-900 dark:text-slate-100">Shipment types</h3>
          <div className="mb-5 grid grid-cols-2 gap-2">
            {data.options.streams.map((s) => <Tick key={s} label={s} checked={streams.includes(s)} onChange={() => setStreams(flip(streams, s))} />)}
          </div>
          {streams.length > 0 && (
            <>
              <h3 className="mb-2 text-sm font-semibold text-slate-900 dark:text-slate-100">Branches</h3>
              <div className="mb-2 grid grid-cols-2 gap-2">
                <Tick label="Every branch" checked={every} onChange={() => setEvery(!every)} />
                {!every && data.options.branches.map((b) => (
                  <Tick key={b.code} label={b.name === b.code ? b.code : `${b.name} (${b.code})`} checked={branches.includes(b.code)} onChange={() => setBranches(flip(branches, b.code))} />
                ))}
              </div>
              {missing && <p className="text-sm text-amber-700 dark:text-amber-300">Pick at least one branch.</p>}
            </>
          )}
          <div className="mt-6 flex justify-end gap-2">
            <Button variant="ghost" onClick={onClose}>Cancel</Button>
            <Button disabled={busy || missing} onClick={() => save(streams, streams.length && !every ? branches : [])}>
              {busy ? "Saving..." : "Save"}
            </Button>
          </div>
        </>
      )}
    </Modal>
  );
}
