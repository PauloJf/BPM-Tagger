import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "../lib/api";
import LibraryRules, { choiceOf, type LibraryRule } from "./LibraryRules";

/** "All music" (the pool) vs "My library" on the Library page. Members and the
 *  admin both have a library of their own; the pool is what the admin's tools
 *  and a member's browsing work on. */
export function LibraryScopeSwitch({ value, onChange }: { value: string; onChange: (v: string) => void }) {
  const opts: [string, string][] = [["", "All music"], ["mine", "My library"]];
  return (
    <div className="segmented" role="radiogroup" aria-label="Which music">
      {opts.map(([v, label]) => (
        <button key={v || "all"} type="button" role="radio" aria-checked={value === v}
          className={"segmented-btn" + (value === v ? " active" : "")} onClick={() => onChange(v)}>
          {label}
        </button>
      ))}
    </div>
  );
}

type Summary = { rules?: LibraryRule[]; tracks?: number; added?: number; removed?: number; whole_pool?: boolean };

const CHOICE_TEXT = { all: "everything", empty: "only the songs you add", custom: "chosen folders and playlists", "": "" };

/** Shown above "My library": what it holds, and (admin) how to change it. */
export function MyLibraryBar({ canEditRules }: { canEditRules: boolean }) {
  const [open, setOpen] = useState(false);
  const q = useQuery({ queryKey: ["library", "me"], queryFn: () => api.get<Summary>("/api/library") });
  const s = q.data;
  if (!s) return null;
  const choice = choiceOf(s.rules ?? []);
  return (
    <div className="lib-mine-bar">
      <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
        <span style={{ fontSize: 13 }}>
          Your library holds <b>{CHOICE_TEXT[choice]}</b>
          {(s.added || s.removed) ? (
            <span style={{ color: "var(--muted)" }}>
              {s.added ? ` · ${s.added} added` : ""}{s.removed ? ` · ${s.removed} removed` : ""}
            </span>
          ) : null}
          <span style={{ color: "var(--muted)" }}>. Use + / − on a track to add or remove it.</span>
        </span>
        <div style={{ flex: 1 }} />
        {canEditRules && (
          <button type="button" className="btn btn-ghost btn-sm" aria-expanded={open} onClick={() => setOpen((o) => !o)}>
            {open ? "Close" : "Change what it holds"}
          </button>
        )}
      </div>
      {canEditRules && open && (
        <div style={{ marginTop: 12 }}>
          <LibraryRules owner="admin" onSaved={() => void q.refetch()} />
        </div>
      )}
    </div>
  );
}
