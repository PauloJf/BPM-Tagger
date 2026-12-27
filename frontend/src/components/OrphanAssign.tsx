import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "../lib/api";

/** Shown on the Library page's "No owner" filter (admin): songs that are in no
 *  account's library — typically music another app (Music Grabber) dropped in
 *  without saying who it is for. Adds every song the filter shows to one
 *  account's library. */

type Account = { owner: string; username: string; role?: string; whole_pool?: boolean };

export default function OrphanAssign({ total, fetchPaths, onDone }: {
  total: number;
  fetchPaths: () => Promise<string[]>;
  onDone: () => void;
}) {
  const accountsQ = useQuery({
    queryKey: ["library-accounts"],
    queryFn: () => api.get<{ accounts?: Account[] }>("/api/library/accounts"),
    staleTime: 30_000,
  });
  const accounts = accountsQ.data?.accounts ?? [];
  const [owner, setOwner] = useState("");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);

  async function assign() {
    if (!owner) return;
    setBusy(true);
    setMsg(null);
    try {
      const paths = await fetchPaths();
      if (!paths.length) { setMsg({ ok: true, text: "Nothing to add" }); return; }
      const r = await api.post<{ changed?: number }>("/api/library/items", { paths, action: "add", owner });
      const who = accounts.find((a) => a.owner === owner)?.username ?? owner;
      setMsg({ ok: true, text: `Added ${r.changed ?? paths.length} to ${who}'s library` });
      onDone();
    } catch (e) {
      setMsg({ ok: false, text: e instanceof Error ? e.message : "Failed" });
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="card" role="region" aria-label="Songs with no owner"
      style={{ display: "flex", flexWrap: "wrap", gap: 10, alignItems: "center", padding: "10px 14px", margin: "8px 0", fontSize: "var(--fs-sm)" }}>
      <span style={{ flex: "1 1 260px", color: "var(--muted)" }}>
        {total === 1 ? "This song is" : `These ${total} songs are`} in no account's library.
        {accounts.length === 0 && " Create an account under Settings → People to give them to someone."}
      </span>
      {accounts.length > 0 && <>
        <select aria-label="Account" value={owner} onChange={(e) => setOwner(e.target.value)} style={{ fontSize: "var(--fs-xs)" }}>
          <option value="">Choose an account…</option>
          {accounts.map((a) => <option key={a.owner} value={a.owner}>{a.username}</option>)}
        </select>
        <button className="btn btn-sm" disabled={busy || !owner || total === 0} onClick={() => void assign()}>
          {total > 5000 ? "Add the first 5000" : "Add all to their library"}
        </button>
      </>}
      {msg && <span style={{ fontSize: "var(--fs-xs)", color: msg.ok ? "var(--ok-fg)" : "var(--err-fg)" }}>{msg.text}</span>}
    </div>
  );
}
