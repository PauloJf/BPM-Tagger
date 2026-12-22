import { useCallback } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../lib/api";
import type { Progress } from "../lib/types";

/** "watching" = watch mode is analysing new files: shown like a scan, but read-only. */
export type ScanState = "idle" | "analysing" | "paused" | "stopping" | "watching";

export function deriveState(d: Progress): ScanState {
  if (d.is_stopping) return "stopping";
  if (!d.is_scanning) return d.watching ? "watching" : "idle";
  if (d.is_paused) return "paused";
  return "analysing";
}

const BUSY_MS = 2000;
const IDLE_MS = 5000;
// A scan takes a moment to show up after its button is pressed, so keep the
// quick pace for a little while.
const AFTER_ACTION_MS = 10_000;
let quickUntil = 0;

/** How soon to ask again: quickly while something runs or was just started. */
export function pollInterval(d: Progress | undefined, now = Date.now()): number {
  return (d && deriveState(d) !== "idle") || now < quickUntil ? BUSY_MS : IDLE_MS;
}

/** The live scan state. The sidebar, Home and the library all show it, so they
 *  share this one poll; it stops while the tab is hidden and catches up when the
 *  tab is shown again. */
export function useProgress() {
  return useQuery({
    queryKey: ["progress"],
    queryFn: () => api.get<Progress>("/api/progress"),
    refetchInterval: (q) => pollInterval(q.state.data),
    refetchOnWindowFocus: "always",
  });
}

/** The scan state plus its controls. */
export function useScan() {
  const qc = useQueryClient();
  const progress = useProgress().data ?? null;   // a failed poll keeps the last state

  const act = useCallback(
    async (action: "start" | "pause" | "resume" | "stop") => {
      quickUntil = Date.now() + AFTER_ACTION_MS;
      try {
        await api.post(`/api/scan/${action}`, {});
      } catch {
        /* ignore */
      }
      qc.invalidateQueries({ queryKey: ["progress"] });
    },
    [qc],
  );

  return { state: progress ? deriveState(progress) : "idle" as ScanState, act, progress };
}
