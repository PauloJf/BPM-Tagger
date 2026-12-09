/** Per-device overrides (step 11 of docs/plans/users-and-libraries.md, D8): the
 *  look-ahead and offline-cache sizes depend on this phone's storage and network,
 *  not the person, so they stay in the browser. Unset = the server's default. */

export const DEVICE_KEYS = ["preload_ahead", "preload_cache_mb", "run_preload_tracks"] as const;
export type DeviceKey = (typeof DEVICE_KEYS)[number];

const PREFIX = "bpm.device.";

export const DEVICE_LIMITS: Record<DeviceKey, [number, number]> = {
  preload_ahead: [0, 20],
  preload_cache_mb: [50, 5000],
  run_preload_tracks: [1, 50],
};

export function devicePref(key: DeviceKey): number | null {
  try {
    const raw = localStorage.getItem(PREFIX + key);
    if (raw == null || raw === "") return null;
    const n = Number(raw);
    return Number.isFinite(n) ? n : null;
  } catch { return null; }
}

export function setDevicePref(key: DeviceKey, value: number | null) {
  try {
    if (value == null) localStorage.removeItem(PREFIX + key);
    else {
      const [lo, hi] = DEVICE_LIMITS[key];
      localStorage.setItem(PREFIX + key, String(Math.max(lo, Math.min(hi, Math.round(value)))));
    }
  } catch { /* no storage */ }
}

/** This device's value if it has one, else the server's. */
export function deviceOr(key: DeviceKey, server: number | null | undefined): number | null | undefined {
  const own = devicePref(key);
  return own ?? server;
}
