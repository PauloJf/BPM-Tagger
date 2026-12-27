import { useEffect, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../../lib/api";
import { Toggle } from "../Toggle";
import { SaveButton, fieldLabel, readers, useSaveSection, useSettings, type Saved } from "./shared";

/** Settings → Library & scanning → Scheduled jobs: run the bulk fills (lyrics,
 *  ISRCs, loudness, waveforms, covers) by themselves (integrations/job_schedule.py), each
 *  optionally at a set time, with its last and next run. */

export type Job = {
  name: string; label: string; running: boolean; schedule: string; next_run: string | null;
  progress: { total: number; done: number };
  /** What one track can end as, with the words a summary uses: [["filled", "filled"], …]. */
  outcomes?: [string, string][];
  last_run: {
    started_at: string; finished_at: string | null; started_by: string; status: string;
    result: Record<string, number> | null;
  } | null;
};

const LOOKUP_OUTCOMES: [string, string][] = [["filled", "filled"], ["not_found", "not found"], ["ambiguous", "to review"], ["failed", "failed"]];
const EVERY = [["off", "Off"], ["daily", "Every day"], ["weekly", "Every week"], ["monthly", "Every month"]];
const WEEKDAYS = [["mon", "Monday"], ["tue", "Tuesday"], ["wed", "Wednesday"], ["thu", "Thursday"], ["fri", "Friday"], ["sat", "Saturday"], ["sun", "Sunday"]];
const RETRY_DAYS = [[0, "Never"], [7, "After a week"], [30, "After a month"], [90, "After 3 months"], [180, "After 6 months"]] as const;
const ENDED: Record<string, string> = {
  cancelled: "cancelled", stopped: "stopped, the service wasn't answering",
  error: "failed", interrupted: "cut short by a restart",
};
/** The jobs that look things up online and remember what they didn't find. */
const LOOKUPS = new Set(["lyrics-fill", "isrc-fill", "cover-fill"]);
const ROWS: [string, string, string][] = [
  ["lyrics-fill", "Fetch missing lyrics", "From LRCLIB, stored the way Lyrics is set."],
  ["isrc-fill", "Fill missing ISRCs", "From Deezer and MusicBrainz. Only sure matches are written; unclear ones wait for you under ISRC."],
  ["loudness-fill", "Measure missing loudness", "Decodes each track here, so it is heavy on the CPU: a night-time slot suits it."],
  ["waveform-fill", "Fill missing waveforms", "Decodes each track here, like loudness."],
  ["cover-fill", "Find missing covers", "Uses the album's folder image when there is one, else searches Deezer. Only clear matches are embedded; unclear ones wait for you under Covers."],
];

const when = (iso: string) => new Date(iso).toLocaleString([], { dateStyle: "medium", timeStyle: "short" });

/** A schedule as the form holds it. `at` "" = counted from the last run. */
export type Plan = { every: string; at: string; weekday: string; day: number };

/** "weekly mon 03:00" → { every: "weekly", at: "03:00", weekday: "mon", day: 1 } (the backend normalizes). */
export function parsePlan(value: string | undefined): Plan {
  const [every = "off", ...rest] = (value || "off").trim().toLowerCase().split(/\s+/);
  const plan: Plan = { every: EVERY.some(([v]) => v === every) ? every : "off", at: "", weekday: "mon", day: 1 };
  const at = rest.find((p) => /^\d{1,2}:\d{2}$/.test(p));
  if (at) plan.at = at.padStart(5, "0");
  if (every === "weekly" && rest[0] && WEEKDAYS.some(([d]) => d === rest[0])) plan.weekday = rest[0];
  if (every === "monthly" && /^\d+$/.test(rest[0] ?? "")) plan.day = Number(rest[0]);
  return plan;
}

export function planString(p: Plan): string {
  if (p.every === "off" || !p.at) return p.every;
  if (p.every === "weekly") return `weekly ${p.weekday} ${p.at}`;
  if (p.every === "monthly") return `monthly ${p.day} ${p.at}`;
  return `daily ${p.at}`;
}

/** "Last run 12 Dec, 03:00: 12 filled, 3 not found. Next: 19 Dec, 03:00." */
export function jobSummary(job: Job, now = Date.now()): string {
  const parts: string[] = [];
  const last = job.last_run;
  if (job.running) {
    parts.push(`Running now: ${job.progress.done} of ${job.progress.total}.`);
  } else if (last) {
    const r = last.result;
    const counts = !r ? "" : r.total === 0 ? "nothing to do"
      : (job.outcomes ?? LOOKUP_OUTCOMES).filter(([k], i) => i < 2 || r[k]).map(([k, words]) => `${r[k] ?? 0} ${words}`).join(", ");
    const ended = ENDED[last.status];
    const detail = [ended, counts].filter(Boolean).join("; ");
    parts.push(`Last run ${when(last.started_at)}${detail ? `: ${detail}` : ""}.`);
  } else {
    parts.push("Never run.");
  }
  if (job.next_run && !job.running) {
    parts.push(Date.parse(job.next_run) <= now ? "Next: within a minute or so." : `Next: ${when(job.next_run)}.`);
  }
  return parts.join(" ");
}

const keyOf = (name: string) => `${name.replace("-", "_")}_schedule`;
const OFF: Plan = { every: "off", at: "", weekday: "mon", day: 1 };

export function JobsCard() {
  const qc = useQueryClient();
  const { cfg } = useSettings();
  const saveSection = useSaveSection();
  const [plans, setPlans] = useState<Record<string, Plan>>(() => Object.fromEntries(ROWS.map(([n]) => [n, OFF])));
  const [extra, setExtra] = useState({ retryDays: 30, notify: false });
  const [saved, setSaved] = useState<Saved>("");
  useEffect(() => {
    if (!cfg) return;
    const { s, n, b } = readers(cfg);
    setPlans(Object.fromEntries(ROWS.map(([name]) => [name, parsePlan(s(keyOf(name), "off"))])));
    setExtra({ retryDays: n("fill_retry_days", 30), notify: b("fill_notify", false) });
  }, [cfg]);
  const jobsQ = useQuery({
    queryKey: ["jobs"],
    queryFn: () => api.get<{ jobs?: Job[]; time_zone?: string }>("/api/jobs"),
    refetchInterval: (q) => (q.state.data?.jobs?.some((j) => j.running) ? 3000 : 60_000),
  });
  const job = (name: string) => jobsQ.data?.jobs?.find((j) => j.name === name);
  const zone = jobsQ.data?.time_zone;

  async function save() {
    await saveSection("/api/settings/jobs", {
      ...Object.fromEntries(ROWS.map(([name]) => [keyOf(name), planString(plans[name])])),
      fill_retry_days: extra.retryDays, fill_notify: extra.notify,
    }, setSaved);
    qc.invalidateQueries({ queryKey: ["jobs"] });
  }

  const row = ([name, label, hint]: [string, string, string]) => {
    const j = job(name);
    const p = plans[name];
    const set = (change: Partial<Plan>) => setPlans({ ...plans, [name]: { ...p, ...change } });
    return (
      <div className="field-row" key={name}>
        {fieldLabel(label, hint)}
        <div>
          <div style={{ display: "flex", flexWrap: "wrap", gap: 8, alignItems: "center" }}>
            <select aria-label={label} value={p.every} onChange={(e) => set({ every: e.target.value })}>
              {EVERY.map(([v, text]) => <option key={v} value={v}>{text}</option>)}
            </select>
            {p.every !== "off" && (
              <>
                {p.at && p.every === "weekly" && (
                  <select style={{ width: "auto" }} aria-label={`${label}: day of the week`} value={p.weekday} onChange={(e) => set({ weekday: e.target.value })}>
                    {WEEKDAYS.map(([v, text]) => <option key={v} value={v}>on {text}</option>)}
                  </select>
                )}
                {p.at && p.every === "monthly" && (
                  <select style={{ width: "auto" }} aria-label={`${label}: day of the month`} value={p.day} onChange={(e) => set({ day: Number(e.target.value) })}>
                    {Array.from({ length: 28 }, (_, i) => i + 1).map((d) => <option key={d} value={d}>on day {d}</option>)}
                  </select>
                )}
                <select style={{ width: "auto" }} aria-label={`${label}: when`} value={p.at ? "at" : "any"}
                        onChange={(e) => set({ at: e.target.value === "at" ? (p.at || "03:00") : "" })}>
                  <option value="any">counted from the last run</option>
                  <option value="at">at a set time</option>
                </select>
                {p.at && (
                  <input type="time" aria-label={`${label}: time`} value={p.at} required
                         onChange={(e) => set({ at: e.target.value || "03:00" })} style={{ width: "auto" }} />
                )}
              </>
            )}
          </div>
          {j && <p data-testid={`job-${name}`} style={{ fontSize: "var(--fs-xs)", color: "var(--muted)", margin: "6px 0 0", lineHeight: 1.5 }}>{jobSummary(j)}</p>}
        </div>
      </div>
    );
  };
  const scheduled = ROWS.some(([n]) => plans[n].every !== "off");
  const lookupScheduled = ROWS.some(([n]) => LOOKUPS.has(n) && plans[n].every !== "off");
  const timed = ROWS.some(([n]) => plans[n].every !== "off" && plans[n].at);
  const ntfyReady = Boolean(cfg?.ntfy_url && cfg?.ntfy_topic);
  // An env var can hold any number of days: keep it selectable.
  const days: (readonly [number, string])[] = RETRY_DAYS.some(([d]) => d === extra.retryDays)
    ? [...RETRY_DAYS] : [...RETRY_DAYS, [extra.retryDays, `After ${extra.retryDays} days`] as const];

  return (
    <div id="sec-jobs" className="settings-card card">
      <div className="settings-card-header">
        <h2>Scheduled jobs</h2>
        <p>
          Fill in what new tracks are missing without pressing the buttons. A job runs either at a set time, so the long
          runs happen at night, or counted from its last run, however it was started. A time missed while the app was down
          is caught up when it starts. To start jobs from your own scripts instead, create an API key with
          the <code>jobs</code> scope under Integrations.
        </p>
      </div>
      <form onSubmit={(e) => { e.preventDefault(); void save(); }}>
        <div className="settings-fields">
          {ROWS.map(row)}
          {timed && zone && (
            <p data-testid="jobs-zone" style={{ fontSize: "var(--fs-xs)", color: "var(--muted)", margin: 0 }}>
              Times are in the server's time zone, {zone} (set with <code>TZ</code>).
            </p>
          )}
          {lookupScheduled && (
            <div className="field-row">
              {fieldLabel("Look again for misses", "When a scheduled lyrics or ISRC run tries again for tracks nothing was found for.")}
              <select aria-label="Look again for misses" value={extra.retryDays} onChange={(e) => setExtra({ ...extra, retryDays: Number(e.target.value) })}>
                {days.map(([d, text]) => <option key={d} value={d}>{text}</option>)}
              </select>
            </div>
          )}
          {scheduled && (
            <div className="field-row">
              {fieldLabel("Send a summary", ntfyReady ? "An ntfy notification after each scheduled run that had something to do." : "Needs ntfy set up under Integrations → Notifications.")}
              <Toggle on={extra.notify} onChange={(v) => setExtra({ ...extra, notify: v })} label="Send a summary" />
            </div>
          )}
          <div>
            <SaveButton state={saved} label="Save Schedules" />
          </div>
        </div>
      </form>
    </div>
  );
}
