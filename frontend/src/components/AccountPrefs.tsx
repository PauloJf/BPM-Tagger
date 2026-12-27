import { useEffect, useState } from "react";
import { api } from "../lib/api";
import { DEVICE_KEYS, devicePref, setDevicePref, type DeviceKey } from "../lib/devicePrefs";
import { setCacheCapMb } from "../lib/offline";
import { PRESET_DEFAULTS, type RunPreset } from "../lib/runSettings";
import { Toggle } from "./Toggle";
import { fieldLabel } from "./settings/shared";

/** An account's own preferences over the install-wide defaults (step 11 of
 *  docs/plans/users-and-libraries.md, D8). A value equal to the default is saved
 *  as "inherit", so a later change to the default reaches this account too.
 *  Without `owner` it is the signed-in member's; the admin passes a player's.
 *  `admin` shows the admin-only Can request music flag (members only). */

type Values = {
  run_presets: RunPreset[]; run_stretch_limit_pct: number; run_octave_fold: boolean;
  pick_use_ratings: boolean; normalize_playback: boolean; loudness_target_lufs: number;
  can_request?: boolean;
};
type View = { owner: string; values: Partial<Values>; defaults: Values; effective: Values;
              device_defaults: Record<string, number | null> };

const KEYS = ["run_presets", "run_stretch_limit_pct", "run_octave_fold", "pick_use_ratings",
              "normalize_playback", "loudness_target_lufs"] as const;

function presets(v: unknown): RunPreset[] {
  const list = Array.isArray(v) ? (v as RunPreset[]) : [];
  return [0, 1, 2, 3].map((i) => list[i] ? { name: String(list[i].name), bpm: Number(list[i].bpm) } : PRESET_DEFAULTS[i]);
}

const same = (a: unknown, b: unknown) => JSON.stringify(a) === JSON.stringify(b);

export default function AccountPrefs({ owner, admin, member }: { owner?: string; admin?: boolean; member?: boolean }) {
  const [view, setView] = useState<View | null>(null);
  const [form, setForm] = useState<Values | null>(null);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [busy, setBusy] = useState(false);

  function adopt(v: View) {
    setView(v);
    setForm({ ...v.effective, run_presets: presets(v.effective.run_presets) });
  }
  useEffect(() => {
    const q = owner ? `?owner=${encodeURIComponent(owner)}` : "";
    api.get<View>(`/api/account/prefs${q}`).then(adopt).catch(() => setMsg({ ok: false, text: "Couldn't load preferences." }));
  }, [owner]);

  if (!view || !form) return msg ? <p style={{ fontSize: "var(--fs-xs)", color: "var(--err-fg)" }}>{msg.text}</p> : null;
  const d = view.defaults;
  const set = <K extends keyof Values>(k: K, v: Values[K]) => setForm({ ...form, [k]: v });

  async function save() {
    if (!view || !form) return;
    const values: Record<string, unknown> = {};
    for (const k of KEYS) {
      const dflt = k === "run_presets" ? presets(d.run_presets) : d[k];
      values[k] = same(form[k], dflt) ? null : form[k];
    }
    if (admin && member) values.can_request = form.can_request === d.can_request ? null : form.can_request;
    setBusy(true); setMsg(null);
    try {
      adopt(await api.post<View>("/api/account/prefs", { owner, values }));
      setMsg({ ok: true, text: "Saved." });
    } catch (e) {
      setMsg({ ok: false, text: e instanceof Error ? e.message : "Failed" });
    } finally { setBusy(false); }
  }

  const dflt = (text: string, changed: boolean, reset: () => void) => (
    <span style={{ fontSize: "var(--fs-xs)", color: "var(--muted)" }}>
      {changed ? <>Default: {text}, <button type="button" className="btn btn-bare btn-sm" style={{ fontSize: "var(--fs-xs)", padding: 0 }} onClick={reset}>use default</button></> : "Default"}
    </span>
  );

  const dPresets = presets(d.run_presets);
  return (
    <div className="settings-fields">
      <div className="field-row" style={{ alignItems: "flex-start" }}>
        {fieldLabel("Run presets", "The four cadences on the Run page and your Subsonic Run playlists.")}
        <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
          {form.run_presets.map((p, i) => (
            <div key={i} style={{ display: "flex", gap: 6 }}>
              <input type="text" aria-label={`Preset ${i + 1} name`} value={p.name} maxLength={20} style={{ width: 110, fontSize: "var(--fs-sm)" }}
                     onChange={(e) => set("run_presets", form.run_presets.map((x, j) => j === i ? { ...x, name: e.target.value } : x))} />
              <input type="number" aria-label={`Preset ${i + 1} BPM`} value={p.bpm} min={30} max={300} style={{ width: 70, fontSize: "var(--fs-sm)" }}
                     onChange={(e) => set("run_presets", form.run_presets.map((x, j) => j === i ? { ...x, bpm: Number(e.target.value) } : x))} />
            </div>
          ))}
          {dflt(dPresets.map((p) => `${p.name} ${p.bpm}`).join(", "), !same(form.run_presets, dPresets), () => set("run_presets", dPresets))}
        </div>
      </div>
      <div className="field-row">
        {fieldLabel("Max stretch", "How far a track's tempo may move to land on the cadence, in %.")}
        <div style={{ display: "flex", flexDirection: "column", gap: 2 }}>
          <input type="number" aria-label="Max stretch" min={1} max={50} value={form.run_stretch_limit_pct} style={{ width: 80, fontSize: "var(--fs-sm)" }}
                 onChange={(e) => set("run_stretch_limit_pct", Number(e.target.value))} />
          {dflt(`${d.run_stretch_limit_pct}%`, form.run_stretch_limit_pct !== d.run_stretch_limit_pct, () => set("run_stretch_limit_pct", d.run_stretch_limit_pct))}
        </div>
      </div>
      {([
        ["run_octave_fold", "Half and double time", "Count a track at half or double its tempo as runnable."],
        ["pick_use_ratings", "Use my ratings", "Higher-rated songs come up more often in Run, radio and shuffles."],
        ["normalize_playback", "Volume levelling", "Play every track at about the same loudness."],
      ] as const).map(([k, label, hint]) => (
        <div className="field-row" key={k}>
          {fieldLabel(label, hint)}
          <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
            <Toggle on={Boolean(form[k])} onChange={(v) => set(k, v)} label={label} />
            {dflt(d[k] ? "on" : "off", form[k] !== d[k], () => set(k, d[k]))}
          </div>
        </div>
      ))}
      <div className="field-row">
        {fieldLabel("Target loudness", "LUFS; −14 is what streaming services use.")}
        <div style={{ display: "flex", flexDirection: "column", gap: 2 }}>
          <input type="number" aria-label="Target loudness" min={-30} max={-5} value={form.loudness_target_lufs} style={{ width: 80, fontSize: "var(--fs-sm)" }}
                 onChange={(e) => set("loudness_target_lufs", Number(e.target.value))} />
          {dflt(`${d.loudness_target_lufs} LUFS`, form.loudness_target_lufs !== d.loudness_target_lufs, () => set("loudness_target_lufs", d.loudness_target_lufs))}
        </div>
      </div>
      {admin && member && (
        <div className="field-row">
          {fieldLabel("Can request music", "Ask Music Grabber for missing songs.")}
          <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
            <Toggle on={Boolean(form.can_request)} onChange={(v) => set("can_request", v)} label="Can request music" />
            {dflt(d.can_request ? "on" : "off", form.can_request !== d.can_request, () => set("can_request", d.can_request))}
          </div>
        </div>
      )}
      <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
        <button type="button" className="btn btn-primary btn-sm" disabled={busy} onClick={() => void save()}>
          {busy ? "Saving…" : "Save preferences"}
        </button>
        {msg && <span style={{ fontSize: "var(--fs-xs)", color: msg.ok ? "var(--ok-fg)" : "var(--err-fg)" }}>{msg.text}</span>}
      </div>
      {!owner && <DevicePrefs defaults={view.device_defaults} />}
    </div>
  );
}

const DEVICE_LABELS: Record<DeviceKey, [string, string]> = {
  preload_ahead: ["Look-ahead", "Tracks downloaded ahead of the one playing (0 = off)."],
  preload_cache_mb: ["Offline cache", "How much audio this device keeps, in MB."],
  run_preload_tracks: ["Save for offline", "Tracks per preset that Save for offline downloads."],
};

/** This browser's own sizes: stored on the device, never on the server. */
export function DevicePrefs({ defaults }: { defaults: Record<string, number | null> }) {
  const [vals, setVals] = useState<Record<DeviceKey, string>>(() =>
    Object.fromEntries(DEVICE_KEYS.map((k) => [k, devicePref(k)?.toString() ?? ""])) as Record<DeviceKey, string>);
  const [saved, setSaved] = useState(false);

  function save() {
    for (const k of DEVICE_KEYS) setDevicePref(k, vals[k] === "" ? null : Number(vals[k]));
    const cap = devicePref("preload_cache_mb") ?? defaults.preload_cache_mb;
    if (cap != null) setCacheCapMb(cap);
    setSaved(true);
  }

  return (
    <div style={{ borderTop: "1px solid var(--border)", paddingTop: 12, display: "flex", flexDirection: "column", gap: 10 }}>
      <div className="section-label"><span>This device</span></div>
      <p style={{ fontSize: "var(--fs-xs)", color: "var(--muted)", margin: 0 }}>These depend on this phone's storage and network, so they're kept in this browser only. Leave one empty to use the server's value.</p>
      {DEVICE_KEYS.map((k) => (
        <div className="field-row" key={k}>
          {fieldLabel(DEVICE_LABELS[k][0], DEVICE_LABELS[k][1])}
          <input type="number" aria-label={DEVICE_LABELS[k][0]} value={vals[k]} placeholder={String(defaults[k] ?? "")}
                 style={{ width: 90, fontSize: "var(--fs-sm)" }} onChange={(e) => { setVals({ ...vals, [k]: e.target.value }); setSaved(false); }} />
        </div>
      ))}
      <div style={{ display: "flex", gap: 10, alignItems: "center" }}>
        <button type="button" className="btn btn-soft btn-sm" onClick={save}>Save for this device</button>
        {saved && <span style={{ fontSize: "var(--fs-xs)", color: "var(--ok-fg)" }}>Saved on this device.</span>}
      </div>
    </div>
  );
}
