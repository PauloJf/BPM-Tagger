import { useEffect, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../../lib/api";
import { Toggle } from "../Toggle";
import { SaveButton, fieldLabel, readers, useSaveSection, useSettings, type Saved } from "./shared";

/** Settings → Library & scanning → Scheduled jobs: run the bulk fills
 *  by themselves (integrations/job_schedule.py), with each one's last and
 *  next run. */

export type Job = {
  name: string; label: string; running: boolean; schedule: string; next_run: string | null;
  progress: { total: number; done: number };
  last_run: {
    started_at: string; finished_at: string | null; started_by: string; status: string;
    result: ({ total: number } & Partial<Record<string, number>>) | null;
  } | null;
};

const SCHEDULES = [["off", "Off"], ["daily", "Every day"], ["weekly", "Every week"], ["monthly", "Every month"]];
const RETRY_DAYS = [[0, "Never"], [7, "After a week"], [30, "After a month"], [90, "After 3 months"], [180, "After 6 months"]] as const;
const ENDED: Record<string, string> = {
  cancelled: "cancelled", stopped: "stopped, the service wasn't answering",
  error: "failed", interrupted: "cut short by a restart",
};

// What a job counts, in the order it is told; the ones marked are worth a zero.
const OUTCOMES: [key: string, text: string, always?: boolean][] = [
  ["filled", "filled", true], ["measured", "measured", true], ["tagged", "read from tags"],
  ["not_found", "not found", true], ["ambiguous", "to review"], ["failed", "failed"],
];

/** The jobs, in order. ``lookup``: it asks a service, so it can miss. */
const ROWS = [
  { name: "lyrics-fill", key: "lyrics_fill_schedule", lookup: true, label: "Fetch missing lyrics", hint: "From LRCLIB, stored the way Lyrics is set." },
  { name: "isrc-fill", key: "isrc_fill_schedule", lookup: true, label: "Fill missing ISRCs", hint: "From Deezer and MusicBrainz. Only sure matches are written; unclear ones wait for you under ISRC." },
  { name: "loudness-fill", key: "loudness_fill_schedule", lookup: false, label: "Measure missing loudness", hint: "For songs scanned while Measure loudness was off." },
  { name: "waveform-fill", key: "waveform_fill_schedule", lookup: false, label: "Build missing waveforms", hint: "For songs scanned without them." },
];

const when = (iso: string) => new Date(iso).toLocaleString([], { dateStyle: "medium", timeStyle: "short" });

/** "Last run 12 Dec, 03:00: 12 filled, 3 not found. Next: 19 Dec, 03:00." */
export function jobSummary(job: Job, now = Date.now()): string {
  const parts: string[] = [];
  const last = job.last_run;
  if (job.running) {
    parts.push(`Running now: ${job.progress.done} of ${job.progress.total}.`);
  } else if (last) {
    const r = last.result;
    const counts = !r ? "" : r.total === 0 ? "nothing to do"
      : OUTCOMES.filter(([k, , always]) => r[k] !== undefined && (always || r[k])).map(([k, text]) => `${r[k]} ${text}`).join(", ");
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

export function JobsCard() {
  const qc = useQueryClient();
  const { cfg } = useSettings();
  const saveSection = useSaveSection();
  const [form, setForm] = useState({ schedules: {} as Record<string, string>, retryDays: 30, notify: false });
  const [saved, setSaved] = useState<Saved>("");
  useEffect(() => {
    if (!cfg) return;
    const { s, n, b } = readers(cfg);
    setForm({ schedules: Object.fromEntries(ROWS.map((r) => [r.key, s(r.key, "off")])),
              retryDays: n("fill_retry_days", 30), notify: b("fill_notify", false) });
  }, [cfg]);
  const jobsQ = useQuery({
    queryKey: ["jobs"],
    queryFn: () => api.get<{ jobs?: Job[] }>("/api/jobs"),
    refetchInterval: (q) => (q.state.data?.jobs?.some((j) => j.running) ? 3000 : 60_000),
  });
  const job = (name: string) => jobsQ.data?.jobs?.find((j) => j.name === name);

  async function save() {
    await saveSection("/api/settings/jobs", {
      ...form.schedules,
      fill_retry_days: form.retryDays, fill_notify: form.notify,
    }, setSaved);
    qc.invalidateQueries({ queryKey: ["jobs"] });
  }

  const row = ({ name, key, label, hint }: (typeof ROWS)[number]) => {
    const j = job(name);
    return (
      <div className="field-row" key={name}>
        {fieldLabel(label, hint)}
        <div>
          <select aria-label={label} value={form.schedules[key] ?? "off"}
            onChange={(e) => setForm({ ...form, schedules: { ...form.schedules, [key]: e.target.value } })}>
            {SCHEDULES.map(([v, text]) => <option key={v} value={v}>{text}</option>)}
          </select>
          {j && <p data-testid={`job-${name}`} style={{ fontSize: 12, color: "var(--muted)", margin: "6px 0 0", lineHeight: 1.5 }}>{jobSummary(j)}</p>}
        </div>
      </div>
    );
  };
  const isOn = (r: (typeof ROWS)[number]) => (form.schedules[r.key] ?? "off") !== "off";
  const scheduled = ROWS.some(isOn);
  const ntfyReady = Boolean(cfg?.ntfy_url && cfg?.ntfy_topic);
  // An env var can hold any number of days: keep it selectable.
  const days: (readonly [number, string])[] = RETRY_DAYS.some(([d]) => d === form.retryDays)
    ? [...RETRY_DAYS] : [...RETRY_DAYS, [form.retryDays, `After ${form.retryDays} days`] as const];

  return (
    <div id="sec-jobs" className="settings-card card">
      <div className="settings-card-header">
        <h2>Scheduled jobs</h2>
        <p>
          Fill in what new tracks are missing without pressing the buttons. Times count from a job's last run, however it
          was started, and survive restarts. To start jobs from your own scripts instead, create an API key with
          the <code>jobs</code> scope under Integrations.
        </p>
      </div>
      <form onSubmit={(e) => { e.preventDefault(); void save(); }}>
        <div className="settings-fields">
          {ROWS.map(row)}
          {ROWS.some((r) => r.lookup && isOn(r)) && (
            <div className="field-row">
              {fieldLabel("Look again for misses", "When a scheduled run tries again for tracks nothing was found for.")}
              <select aria-label="Look again for misses" value={form.retryDays} onChange={(e) => setForm({ ...form, retryDays: Number(e.target.value) })}>
                {days.map(([d, text]) => <option key={d} value={d}>{text}</option>)}
              </select>
            </div>
          )}
          {scheduled && (
            <div className="field-row">
              {fieldLabel("Send a summary", ntfyReady ? "An ntfy notification after each scheduled run that had something to do." : "Needs ntfy set up under Integrations → Notifications.")}
              <Toggle on={form.notify} onChange={(v) => setForm({ ...form, notify: v })} label="Send a summary" />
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
