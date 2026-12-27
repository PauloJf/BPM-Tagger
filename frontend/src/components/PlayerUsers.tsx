import { useState } from "react";
import AccountPrefs from "./AccountPrefs";
import LibraryRules, { ChoiceSelect, RuleChecks, type LibraryChoice, type LibraryRule } from "./LibraryRules";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, ApiError } from "../lib/api";
import type { ListenMode, PlayerUser, Playlist } from "../lib/types";
import { Toggle, ToggleRow } from "./Toggle";

/** Human labels for the four kiosk Listen modes, matching the wording of the
 *  global picker just above this section. */
const LISTEN_MODE_LABELS: Record<ListenMode, string> = {
  off: "Run only (no music player)",
  on: "Run and Listen, opens on Run",
  default: "Run and Listen, opens on Listen",
  only: "Listen only (pure jukebox, no Run)",
};

function isListenMode(v: string): v is ListenMode {
  return v === "off" || v === "on" || v === "default" || v === "only";
}

/** Settings → Player Access → Player users (Phase 5). Admin-only CRUD for the local
 *  player accounts that log into Run mode: create/delete, reset password, enable/disable,
 *  per-user playlist scoping or whole-library access, the player/member kind, and a
 *  per-user Listen-mode override.
 *
 *  `globalListenMode` is the section's live global setting, shown as the "inherit"
 *  option's current value so an admin can see what a user without an override gets. */
export default function PlayerUsers({ globalListenMode = "off" }: { globalListenMode?: string }) {
  const qc = useQueryClient();
  const usersQ = useQuery({ queryKey: ["players"], queryFn: () => api.get<{ players: PlayerUser[] }>("/api/players") });
  const playlistsQ = useQuery({ queryKey: ["playlists"], queryFn: () => api.get<{ playlists: Playlist[] }>("/api/playlists") });
  const users = usersQ.data?.players ?? [];
  const playlists = playlistsQ.data?.playlists ?? [];

  const invalidate = () => qc.invalidateQueries({ queryKey: ["players"] });

  // ── create form ──
  const [nu, setNu] = useState("");
  const [np, setNp] = useState("");
  const [nIds, setNIds] = useState<number[]>([]);
  const [nRole, setNRole] = useState<"player" | "member">("player");
  const [nFull, setNFull] = useState(false);
  // A member's library (step 5, D2): the admin picks, no silent default.
  const [nLib, setNLib] = useState<LibraryChoice>("");
  const [nRules, setNRules] = useState<LibraryRule[]>([]);
  const [createErr, setCreateErr] = useState("");

  const createMut = useMutation({
    mutationFn: () => api.post("/api/players", {
      username: nu, password: np, playlist_ids: nIds, role: nRole, full_access: nFull,
      ...(nRole === "member" ? { library: nLib, library_rules: nRules } : {}),
    }),
    onSuccess: () => {
      setNu(""); setNp(""); setNIds([]); setNRole("player"); setNFull(false); setCreateErr("");
      setNLib(""); setNRules([]);
      invalidate();
    },
    onError: (e) => setCreateErr(e instanceof ApiError ? e.message : "Failed to create user"),
  });

  function toggleId(list: number[], id: number): number[] {
    return list.includes(id) ? list.filter((x) => x !== id) : [...list, id];
  }

  return (
    <div style={{ marginTop: 18, borderTop: "1px solid var(--border)", paddingTop: 16 }}>
      <h3 style={{ fontSize: "var(--fs-md)", margin: "0 0 4px" }}>People</h3>
      <p style={{ fontSize: "var(--fs-xs)", color: "var(--muted)", margin: "0 0 12px", lineHeight: 1.5 }}>
        Named accounts, each with its own ratings, stars, plays and runs.{" "}
        <b>Player</b>: the Run/Listen kiosk, limited to the playlists you check unless you give it
        the whole library. <b>Member</b>: the regular app without admin tools: browse all the music,
        keep their own library (everything, chosen folders or playlists, or only what they add),
        play, rate, and request missing songs from Music Grabber (when connected), but no scanning,
        tag editing, review, duplicates or settings.
      </p>

      {/* existing users */}
      {users.length > 0 && (
        <div style={{ display: "flex", flexDirection: "column", gap: 10, marginBottom: 16 }}>
          {users.map((u) => (
            <UserRow key={u.id} user={u} playlists={playlists} globalListenMode={globalListenMode} onChanged={invalidate} />
          ))}
        </div>
      )}

      {/* create */}
      <form
        onSubmit={(e) => {
          e.preventDefault();
          if (nRole === "member" && !nLib) { setCreateErr("Choose what's in their library."); return; }
          createMut.mutate();
        }}
        style={{ border: "1px solid var(--border)", borderRadius: "var(--radius-control)", padding: 12, background: "var(--surface)" }}
      >
        <div style={{ fontSize: "var(--fs-xs)", fontWeight: 600, marginBottom: 10 }}>Add a person</div>
        <div style={{ display: "flex", gap: 8, flexWrap: "wrap", marginBottom: 10 }}>
          <input
            type="text" value={nu} onChange={(e) => setNu(e.target.value)} placeholder="username"
            autoComplete="off" aria-label="New user username"
            style={{ flex: "1 1 160px", minWidth: 140, fontSize: "var(--fs-sm)" }}
          />
          <input
            type="password" value={np} onChange={(e) => setNp(e.target.value)} placeholder="password (min 8)"
            autoComplete="new-password" aria-label="New user password"
            style={{ flex: "1 1 160px", minWidth: 140, fontSize: "var(--fs-sm)" }}
          />
        </div>
        <div className="field-row" style={{ marginBottom: 10 }}>
          <span style={{ fontSize: "var(--fs-sm)" }}>Kind</span>
          <RolePicker value={nRole} onChange={setNRole} label="New user kind" />
        </div>
        {nRole === "player" && (
          <>
            <div className="field-row" style={{ marginBottom: 10 }}>
              <span style={{ fontSize: "var(--fs-sm)" }}>Whole library</span>
              <Toggle on={nFull} onChange={setNFull} label="Whole library" />
            </div>
            {!nFull && <PlaylistChecks playlists={playlists} selected={nIds} onToggle={(id) => setNIds((s) => toggleId(s, id))} />}
          </>
        )}
        {nRole === "member" && (
          <>
            <div className="field-row" style={{ marginBottom: 10 }}>
              <span style={{ fontSize: "var(--fs-sm)" }}>Library</span>
              <ChoiceSelect value={nLib} onChange={setNLib} label="New user library" />
            </div>
            {nLib === "custom" && <RuleChecks rules={nRules} onChange={setNRules} />}
          </>
        )}
        {createErr && <div style={{ color: "var(--err-fg)", fontSize: "var(--fs-xs)", marginTop: 8 }}>{createErr}</div>}
        <div style={{ marginTop: 12 }}>
          <button type="submit" className="btn btn-sm btn-primary" disabled={createMut.isPending}>
            {createMut.isPending ? "Adding…" : "Add user"}
          </button>
        </div>
      </form>
    </div>
  );
}

function UserRow({ user, playlists, globalListenMode, onChanged }: {
  user: PlayerUser; playlists: Playlist[]; globalListenMode: string; onChanged: () => void;
}) {
  const [expand, setExpand] = useState(false);
  const [resetPw, setResetPw] = useState("");
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);

  const patch = useMutation({
    mutationFn: (body: Record<string, unknown>) => api.patch(`/api/players/${user.id}`, body),
    onSuccess: onChanged,
  });
  const resetMut = useMutation({
    mutationFn: () => api.post(`/api/players/${user.id}/password`, { new_password: resetPw }),
    onSuccess: () => { setResetPw(""); setMsg({ ok: true, text: "Password reset. The user is logged out everywhere." }); },
    onError: (e) => setMsg({ ok: false, text: e instanceof ApiError ? e.message : "Reset failed" }),
  });
  const delMut = useMutation({
    mutationFn: () => api.del(`/api/players/${user.id}`),
    onSuccess: onChanged,
  });

  return (
    <div style={{ border: "1px solid var(--border)", borderRadius: "var(--radius-control)", padding: "10px 12px", background: "var(--surface)" }}>
      <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
        <span style={{ fontWeight: 600, fontSize: "var(--fs-md)" }}>{user.username}</span>
        <span
          className="badge"
          style={{ fontSize: "var(--fs-2xs)", padding: "1px 7px", background: "var(--bg)", color: "var(--muted)" }}
        >
          {user.role === "member" ? "member"
            : user.full_access ? "player, whole library"
            : `player, ${user.playlist_ids.length} playlist${user.playlist_ids.length === 1 ? "" : "s"}`}
        </span>
        {user.listen_mode && (
          <span
            className="badge"
            style={{ fontSize: "var(--fs-2xs)", padding: "1px 7px", background: "var(--bg)", color: "var(--muted)" }}
          >
            {`Listen: ${user.listen_mode}`}
          </span>
        )}
        {!user.enabled && <span className="badge" style={{ fontSize: "var(--fs-2xs)", padding: "1px 7px", color: "var(--err-fg)" }}>disabled</span>}
        <span style={{ marginLeft: "auto", display: "flex", gap: 8 }}>
          <button className="btn btn-bare btn-sm" style={{ fontSize: "var(--fs-xs)", color: "var(--accent-2)" }} onClick={() => setExpand((x) => !x)}>
            {expand ? "Close" : "Edit"}
          </button>
          <button
            className="btn btn-bare btn-sm" style={{ fontSize: "var(--fs-xs)", color: "var(--err-fg)" }}
            onClick={() => { if (confirm(`Delete user "${user.username}"?`)) delMut.mutate(); }}
          >Delete</button>
        </span>
      </div>

      {expand && (
        <div style={{ marginTop: 12, display: "flex", flexDirection: "column", gap: 12 }}>
          <div className="field-row">
            <span style={{ fontSize: "var(--fs-sm)" }}>Enabled</span>
            <Toggle on={user.enabled} onChange={(v) => patch.mutate({ enabled: v })} label="Enabled" />
          </div>
          <div className="field-row">
            <span style={{ fontSize: "var(--fs-sm)" }}>Kind <span style={{ color: "var(--muted)", fontSize: "var(--fs-xs)" }}>(changing it signs them out)</span></span>
            <RolePicker value={user.role} onChange={(v) => patch.mutate({ role: v })} label={`Kind for ${user.username}`} />
          </div>
          {user.role === "player" && (
            <div className="field-row">
              <span style={{ fontSize: "var(--fs-sm)" }}>Whole library</span>
              <Toggle on={user.full_access} onChange={(v) => patch.mutate({ full_access: v })} label="Whole library" />
            </div>
          )}
          {user.role === "player" && !user.full_access && <PlaylistChecks
            playlists={playlists}
            selected={user.playlist_ids}
            onToggle={(id) => patch.mutate({
              playlist_ids: user.playlist_ids.includes(id)
                ? user.playlist_ids.filter((x) => x !== id)
                : [...user.playlist_ids, id],
            })}
          />}
          {user.role === "member" && <LibraryRules owner={`player:${user.id}`} />}
          {/* Step 11: this account's own preferences over the defaults (a kiosk
              player has no settings page; a member's own edits land here too). */}
          <details>
            <summary style={{ fontSize: "var(--fs-sm)", cursor: "pointer" }}>Preferences{user.role === "member" ? " and permissions" : ""}</summary>
            <div style={{ marginTop: 10 }}>
              <AccountPrefs owner={`player:${user.id}`} admin member={user.role === "member"} />
            </div>
          </details>
          {/* Per-user Listen mode. Unset (inherit) is the default — the global
              picker above then decides what this user gets. */}
          <div className="field-row">
            <span style={{ fontSize: "var(--fs-sm)" }}>Music player (Listen)</span>
            <select
              value={user.listen_mode ?? ""}
              onChange={(e) => {
                const v = e.target.value;
                patch.mutate({ listen_mode: isListenMode(v) ? v : null });
              }}
              aria-label={`Listen mode for ${user.username}`}
              style={{ fontSize: "var(--fs-sm)", padding: "6px 10px", borderRadius: "var(--radius-control)", background: "var(--surface)", border: "1px solid var(--border)", color: "var(--text)", maxWidth: 340 }}
            >
              <option value="">
                {`Inherit global (currently: ${isListenMode(globalListenMode) ? LISTEN_MODE_LABELS[globalListenMode] : LISTEN_MODE_LABELS.off})`}
              </option>
              <option value="off">{LISTEN_MODE_LABELS.off}</option>
              <option value="on">{LISTEN_MODE_LABELS.on}</option>
              <option value="default">{LISTEN_MODE_LABELS.default}</option>
              <option value="only">{LISTEN_MODE_LABELS.only}</option>
            </select>
          </div>
          <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap", borderTop: "1px solid var(--border)", paddingTop: 12 }}>
            <input
              type="password" value={resetPw} onChange={(e) => setResetPw(e.target.value)}
              placeholder="new password (min 8)" autoComplete="new-password" aria-label="Reset password"
              style={{ flex: "1 1 180px", minWidth: 150, fontSize: "var(--fs-sm)" }}
            />
            <button
              className="btn btn-sm btn-ghost" disabled={resetPw.length < 8 || resetMut.isPending}
              onClick={() => resetMut.mutate()}
            >Reset password</button>
          </div>
          {msg && <div style={{ fontSize: "var(--fs-xs)", color: msg.ok ? "var(--ok-fg)" : "var(--err-fg)" }}>{msg.text}</div>}
        </div>
      )}
    </div>
  );
}

function RolePicker({ value, onChange, label }: {
  value: "player" | "member"; onChange: (v: "player" | "member") => void; label: string;
}) {
  return (
    <select value={value} aria-label={label}
      onChange={(e) => onChange(e.target.value === "member" ? "member" : "player")}
      style={{ fontSize: "var(--fs-sm)", padding: "6px 10px", borderRadius: "var(--radius-control)", background: "var(--surface)", border: "1px solid var(--border)", color: "var(--text)" }}>
      <option value="player">Player (Run/Listen kiosk)</option>
      <option value="member">Member (browse, play, rate, request)</option>
    </select>
  );
}

function PlaylistChecks({ playlists, selected, onToggle }: {
  playlists: Playlist[]; selected: number[]; onToggle: (id: number) => void;
}) {
  if (playlists.length === 0) {
    return <div style={{ fontSize: "var(--fs-xs)", color: "var(--muted)" }}>No playlists yet. Create one on the Playlists page.</div>;
  }
  return (
    <div>
      <div style={{ fontSize: "var(--fs-xs)", color: "var(--muted)", marginBottom: 6 }}>Playlists</div>
      <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
        {playlists.map((p) => (
          <ToggleRow key={p.id} on={selected.includes(p.id)} onChange={() => onToggle(p.id)} label={p.name}>
            {p.name} <span style={{ fontSize: "var(--fs-xs)", color: "var(--muted)" }}>{p.source}</span>
          </ToggleRow>
        ))}
      </div>
    </div>
  );
}
