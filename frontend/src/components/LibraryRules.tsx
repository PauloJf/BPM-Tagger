import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "../lib/api";
import { ToggleRow } from "./Toggle";

/** An account's library (docs/plans/users-and-libraries.md, step 5): rules plus
 *  the member's own additions and removals. The rules are the admin's to set. */

export type LibraryRule = { kind: "all" | "folder" | "playlist"; ref?: number };
export type LibraryChoice = "" | "all" | "empty" | "custom";

type Summary = { rules?: LibraryRule[]; tracks?: number; added?: number; removed?: number; whole_pool?: boolean };
type Named = { id: number; name: string };

export function choiceOf(rules: LibraryRule[]): LibraryChoice {
  if (rules.some((r) => r.kind === "all")) return "all";
  return rules.length ? "custom" : "empty";
}

/** Folder and playlist checkboxes for a custom library. */
export function RuleChecks({ rules, onChange }: { rules: LibraryRule[]; onChange: (r: LibraryRule[]) => void }) {
  const foldersQ = useQuery({ queryKey: ["folders"], queryFn: () => api.get<{ folders?: Named[] }>("/api/folders") });
  const playlistsQ = useQuery({ queryKey: ["playlists"], queryFn: () => api.get<{ playlists?: Named[] }>("/api/playlists") });
  const has = (kind: string, id: number) => rules.some((r) => r.kind === kind && r.ref === id);
  const toggle = (kind: "folder" | "playlist", id: number) =>
    onChange(has(kind, id) ? rules.filter((r) => !(r.kind === kind && r.ref === id)) : [...rules, { kind, ref: id }]);
  const group = (title: string, kind: "folder" | "playlist", items: Named[]) => (
    <div>
      <div style={{ fontSize: "var(--fs-xs)", color: "var(--muted)", marginBottom: 6 }}>{title}</div>
      {items.length === 0 ? <div style={{ fontSize: "var(--fs-xs)", color: "var(--muted)" }}>None yet.</div> : (
        <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
          {items.map((it) => (
            <ToggleRow key={it.id} on={has(kind, it.id)} onChange={() => toggle(kind, it.id)} label={it.name}>
              {it.name}
            </ToggleRow>
          ))}
        </div>
      )}
    </div>
  );
  return (
    <div style={{ display: "flex", gap: 24, flexWrap: "wrap" }}>
      {group("Folders", "folder", foldersQ.data?.folders ?? [])}
      {group("Playlists", "playlist", playlistsQ.data?.playlists ?? [])}
    </div>
  );
}

export function ChoiceSelect({ value, onChange, label }: { value: LibraryChoice; onChange: (v: LibraryChoice) => void; label: string }) {
  return (
    <select value={value} aria-label={label}
      onChange={(e) => onChange(e.target.value as LibraryChoice)}
      style={{ fontSize: "var(--fs-sm)", padding: "6px 10px", borderRadius: "var(--radius-control)", background: "var(--surface)", border: "1px solid var(--border)", color: "var(--text)" }}>
      <option value="" disabled>Choose…</option>
      <option value="all">Everything</option>
      <option value="empty">Empty (songs added one by one)</option>
      <option value="custom">Specific folders or playlists</option>
    </select>
  );
}

/** The admin's editor for one account's library rules. */
export default function LibraryRules({ owner, onSaved }: { owner: string; onSaved?: () => void }) {
  const [summary, setSummary] = useState<Summary>({});
  const [choice, setChoice] = useState<LibraryChoice>("");
  const [rules, setRules] = useState<LibraryRule[]>([]);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const who = owner === "admin" ? "you" : "them";

  function adopt(s: Summary | undefined) {
    if (!s) return;
    setSummary(s);
    const r = s.rules ?? [];
    setRules(r.filter((x) => x.kind !== "all"));
    setChoice(choiceOf(r));
  }

  useEffect(() => {
    api.get<Summary>(`/api/library?owner=${encodeURIComponent(owner)}`).then(adopt).catch(() => { /* keep */ });
  }, [owner]);

  async function save() {
    setBusy(true);
    setMsg(null);
    try {
      const body = choice === "all" ? [{ kind: "all" }] : choice === "custom" ? rules : [];
      adopt(await api.post<Summary>("/api/library/rules", { owner, rules: body }));
      setMsg({ ok: true, text: "Saved" });
      onSaved?.();
    } catch (e) {
      setMsg({ ok: false, text: e instanceof Error ? e.message : "Failed" });
    } finally {
      setBusy(false);
    }
  }

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
      <div className="field-row">
        <span style={{ fontSize: "var(--fs-sm)" }}>
          Library{" "}
          <span style={{ color: "var(--muted)", fontSize: "var(--fs-xs)" }}>
            ({summary.tracks ?? 0} songs{summary.added ? `, ${summary.added} added by ${who}` : ""}
            {summary.removed ? `, ${summary.removed} removed by ${who}` : ""})
          </span>
        </span>
        <ChoiceSelect value={choice} onChange={setChoice} label={`Library for ${owner}`} />
      </div>
      {choice === "custom" && <RuleChecks rules={rules} onChange={setRules} />}
      <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
        <button className="btn btn-sm btn-ghost" disabled={busy || !choice} onClick={() => void save()}>Save library</button>
        {msg && <span style={{ fontSize: "var(--fs-xs)", color: msg.ok ? "var(--ok-fg)" : "var(--err-fg)" }}>{msg.text}</span>}
      </div>
    </div>
  );
}
