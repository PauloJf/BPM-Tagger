import { useEffect, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../../lib/api";
import { Toggle } from "../Toggle";
import { SaveButton, fieldLabel, readers, useSaveSection, useSettings, type Saved } from "./shared";

/** Settings → Library & scanning → Scheduled jobs: run the lyrics and ISRC bulk
 *  fills by themselves (integrations/job_schedule.py), with each one's last and
 *  next run. */

export type Job = {
  name: string; label: string; running: boolean; schedule: string; next_run: string | null;
  progress: { total: number; done: number };
  last_run: {
    started_at: string; finished_at: string | null; started_by: string; status: string;
    result: { total: number; filled: number; not_found: number; ambiguous: number; failed: number } | null;
  } | null;
};

const SCHEDULES = [["off", "Off"], ["daily", "Every day"], ["weekly", "Every week"], ["monthly", "Every month"]];
const RETRY_DAYS = [[0, "Never"], [7, "After a week"], [30, "After a month"], [90, "After 3 months"], [180, "After 6 months"]] as const;
const ENDED: Record<string, string> = {
  cancelled: "cancelled", stopped: "stopped, the service wasn't answering",
  error: "failed", interrupted: "cut short by a restart",
};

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
      : [`${r.filled} filled`, `${r.not_found} not found`, r.ambiguous ? `${r.ambiguous} to review` : "",
         r.failed ? `${r.failed} failed` : ""].filter(Boolean).join(", ");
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
  const [form, setForm] = useState({ lyrics: "off", isrc: "off", retryDays: 30, notify: false });
  const [saved, setSaved] = useState<Saved>("");
  useEffect(() => {
    if (!cfg) return;
    const { s, n, b } = readers(cfg);
    setForm({ lyrics: s("lyrics_fill_schedule", "off"), isrc: s("isrc_fill_schedule", "off"),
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
      lyrics_fill_schedule: form.lyrics, isrc_fill_schedule: form.isrc,
      fill_retry_days: form.retryDays, fill_notify: form.notify,
    }, setSaved);
    qc.invalidateQueries({ queryKey: ["jobs"] });
  }

  const row = (name: string, label: string, hint: string, value: string, set: (v: string) => void) => {
    const j = job(name);
    return (
      <div className="field-row">
        {fieldLabel(label, hint)}
        <div>
          <select aria-label={label} value={value} onChange={(e) => set(e.target.value)}>
            {SCHEDULES.map(([v, text]) => <option key={v} value={v}>{text}</option>)}
          </select>
          {j && <p data-testid={`job-${name}`} style={{ fontSize: 12, color: "var(--muted)", margin: "6px 0 0", lineHeight: 1.5 }}>{jobSummary(j)}</p>}
        </div>
      </div>
    );
  };
  const scheduled = form.lyrics !== "off" || form.isrc !== "off";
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
          {row("lyrics-fill", "Fetch missing lyrics", "From LRCLIB, stored the way Lyrics is set.", form.lyrics, (v) => setForm({ ...form, lyrics: v }))}
          {row("isrc-fill", "Fill missing ISRCs", "From Deezer and MusicBrainz. Only sure matches are written; unclear ones wait for you under ISRC.", form.isrc, (v) => setForm({ ...form, isrc: v }))}
          {scheduled && (
            <>
              <div className="field-row">
                {fieldLabel("Look again for misses", "When a scheduled run tries again for tracks nothing was found for.")}
                <select aria-label="Look again for misses" value={form.retryDays} onChange={(e) => setForm({ ...form, retryDays: Number(e.target.value) })}>
                  {days.map(([d, text]) => <option key={d} value={d}>{text}</option>)}
                </select>
              </div>
              <div className="field-row">
                {fieldLabel("Send a summary", ntfyReady ? "An ntfy notification after each scheduled run that had something to do." : "Needs ntfy set up under Integrations → Notifications.")}
                <Toggle on={form.notify} onChange={(v) => setForm({ ...form, notify: v })} label="Send a summary" />
              </div>
            </>
          )}
          <div>
            <SaveButton state={saved} label="Save Schedules" />
          </div>
        </div>
      </form>
    </div>
  );
}
