/**
 * Over-the-air updates: pick up a published `eas update` the next time the app is opened
 * or brought back to the front, instead of waiting for a second cold start.
 *
 * It reloads only at those two moments - never in the middle of something - and never in
 * development, where there are no updates to fetch. A failed check is silent: the app keeps
 * running the version it already has, and the next open tries again.
 */
import * as Updates from "expo-updates";
import { useEffect } from "react";
import { AppState } from "react-native";

let checking = false;

async function applyPendingUpdate() {
  if (__DEV__ || !Updates.isEnabled || checking) return;
  checking = true;
  try {
    const found = await Updates.checkForUpdateAsync();
    if (!found.isAvailable) return;
    const fetched = await Updates.fetchUpdateAsync();
    if (fetched.isNew) await Updates.reloadAsync();
  } catch {
    /* offline, or the update server is unreachable - try again next time */
  } finally {
    checking = false;
  }
}

export function useOtaUpdates() {
  useEffect(() => {
    void applyPendingUpdate();
    const sub = AppState.addEventListener("change", (state) => {
      if (state === "active") void applyPendingUpdate();
    });
    return () => sub.remove();
  }, []);
}
