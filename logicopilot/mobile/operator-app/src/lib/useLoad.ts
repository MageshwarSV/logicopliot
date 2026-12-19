// Load data for a screen: show the last saved copy at once (lib/cache.ts), then fetch fresh data
// behind it; reload when the screen comes back into view, on pull-to-refresh, and every 60 s while
// it is open. `updatedAt` is when the shown data last came from the server.
import { useFocusEffect } from "expo-router";
import { useCallback, useEffect, useRef, useState } from "react";

import { api, getServer } from "./api";
import { cachedNow, readCache, writeCache } from "./cache";

export function useLoad<T>(path: string) {
  const key = `${getServer()}|${path}`;
  const [data, setData] = useState<T | null>(() => cachedNow<T>(key) ?? null);
  const [error, setError] = useState<string | null>(null);
  const [refreshing, setRefreshing] = useState(false);
  const [updatedAt, setUpdatedAt] = useState<number | null>(null);
  const alive = useRef(true);
  const fresh = useRef(false);        // fresh data already came for this key

  // A new path (another tab / filter): show its saved copy straight away, if there is one.
  useEffect(() => {
    fresh.current = false;
    setData(cachedNow<T>(key) ?? null);
    readCache<T>(key).then((d) => { if (d !== undefined && !fresh.current) setData(d); });
  }, [key]);

  const load = useCallback(async (pull = false) => {
    if (pull) setRefreshing(true);
    try {
      const d = await api<T>(path);
      writeCache(key, d);
      if (alive.current) {
        fresh.current = true;
        setData(d);
        setError(null);
        setUpdatedAt(Date.now());
      }
    } catch (e) {
      if (alive.current) setError((e as Error).message);
    } finally {
      if (alive.current) setRefreshing(false);
    }
  }, [path, key]);

  useFocusEffect(
    useCallback(() => {
      alive.current = true;
      load();
      const t = setInterval(() => load(), 60000);
      return () => {
        alive.current = false;
        clearInterval(t);
      };
    }, [load]),
  );

  return { data, error, refreshing, updatedAt, reload: () => load(true) };
}
