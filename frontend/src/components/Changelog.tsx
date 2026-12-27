import { Sheet } from "../ui";
import { useMemo, type ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "../lib/api";

// ── Parsing (pure, exported for tests) ──────────────────────────────────────
export interface ChangeSection { version: string; date: string; body: string }

/** Split CHANGELOG.md into per-version sections (newest first, as authored). */
export function parseChangelog(md: string): ChangeSection[] {
  const out: ChangeSection[] = [];
  let cur: ChangeSection | null = null;
  for (const line of (md || "").split("\n")) {
    const m = line.match(/^##\s+v?(\d+\.\d+\.\d+)\s*(?:—|-)?\s*(.*)$/);
    if (m) {
      if (cur) out.push(cur);
      cur = { version: m[1], date: m[2].trim(), body: "" };
    } else if (cur) {
      cur.body += line + "\n";
    }
  }
  if (cur) out.push(cur);
  return out;
}

/** Numeric semver-ish compare on "X.Y.Z". */
export function cmpVersion(a: string, b: string): number {
  const pa = a.split(".").map(Number);
  const pb = b.split(".").map(Number);
  for (let i = 0; i < 3; i++) {
    if ((pa[i] || 0) !== (pb[i] || 0)) return (pa[i] || 0) - (pb[i] || 0);
  }
  return 0;
}

/** Sections strictly newer than `since` (all of them when `since` is unset). */
export function sectionsSince(sections: ChangeSection[], since?: string): ChangeSection[] {
  if (!since) return sections;
  return sections.filter((s) => cmpVersion(s.version, since) > 0);
}

// ── Safe inline rendering (no dangerouslySetInnerHTML) ──────────────────────
const codeStyle: React.CSSProperties = {
  fontSize: "0.9em", padding: "1px 5px",
  borderRadius: "var(--radius-mark)", background: "var(--chip-bg)", border: "1px solid var(--border)",
};

/** Render the CHANGELOG's inline subset — **bold**, *italic*, `code`,
 *  [text](url) — into React nodes. `**bold**` is matched before `*italic*`, so
 *  a doubled marker never reads as an empty emphasis. Emphasis recurses, since
 *  the changelog freely nests code and links inside bold; recursion terminates
 *  because neither emphasis body can contain another `*`. Links are restricted
 *  to http(s) so no `javascript:` sneaks in. */
function renderInline(text: string, key: string): ReactNode[] {
  const nodes: ReactNode[] = [];
  const re = /(\*\*([^*]+)\*\*|\*([^*\s][^*]*)\*|`([^`]+)`|\[([^\]]+)\]\(([^)]+)\))/g;
  let last = 0;
  let i = 0;
  let m: RegExpExecArray | null;
  while ((m = re.exec(text)) !== null) {
    if (m.index > last) nodes.push(text.slice(last, m.index));
    if (m[2] !== undefined) nodes.push(<strong key={`${key}-${i}`}>{renderInline(m[2], `${key}-${i}b`)}</strong>);
    else if (m[3] !== undefined) nodes.push(<em key={`${key}-${i}`}>{renderInline(m[3], `${key}-${i}e`)}</em>);
    else if (m[4] !== undefined) nodes.push(<code key={`${key}-${i}`} style={codeStyle}>{m[4]}</code>);
    else if (m[5] !== undefined) {
      const safe = /^https?:\/\//i.test(m[6]) ? m[6] : "#";
      nodes.push(
        <a key={`${key}-${i}`} href={safe} target="_blank" rel="noopener noreferrer"
           style={{ color: "var(--accent-2)" }}>{m[5]}</a>,
      );
    }
    last = re.lastIndex;
    i++;
  }
  if (last < text.length) nodes.push(text.slice(last));
  return nodes;
}

// ── Block parsing (pure, exported for tests) ────────────────────────────────
export interface ListItem { text: string; depth: number }
export type Block =
  | { kind: "heading"; text: string }
  | { kind: "para"; text: string }
  | { kind: "list"; items: ListItem[] };

/** Split a version section's body into blocks. `### Sub-heading` lines become
 *  headings rather than paragraphs (they used to render with the `###` intact),
 *  `- ` lines become list items keeping their indent depth, and anything else
 *  non-empty is a paragraph. */
export function parseBody(body: string): Block[] {
  const out: Block[] = [];
  for (const line of (body || "").split("\n")) {
    const bullet = line.match(/^(\s*)-\s+(.*)$/);
    if (bullet) {
      const depth = Math.floor(bullet[1].replace(/\t/g, "  ").length / 2);
      const last = out[out.length - 1];
      if (last && last.kind === "list") last.items.push({ text: bullet[2], depth });
      else out.push({ kind: "list", items: [{ text: bullet[2], depth }] });
      continue;
    }
    const t = line.trim();
    if (!t) continue;
    const heading = t.match(/^#{1,6}\s+(.*)$/);
    if (heading) out.push({ kind: "heading", text: heading[1].trim() });
    else out.push({ kind: "para", text: t });
  }
  return out;
}

// ── Block rendering ─────────────────────────────────────────────────────────
/** Render one run of list items, nesting anything indented deeper than the run's
 *  own base depth inside the item it belongs to. */
function renderItems(items: ListItem[], key: string): ReactNode {
  const base = Math.min(...items.map((it) => it.depth));
  const lis: ReactNode[] = [];
  let i = 0;
  while (i < items.length) {
    const item = items[i];
    let j = i + 1;
    while (j < items.length && items[j].depth > base) j++;
    const children = items.slice(i + 1, j);
    lis.push(
      <li key={`${key}-li-${i}`} style={{ marginBottom: 6, lineHeight: 1.5 }}>
        {renderInline(item.text, `${key}-i${i}`)}
        {children.length > 0 && renderItems(children, `${key}-n${i}`)}
      </li>,
    );
    i = j;
  }
  return <ul key={`${key}-ul`} style={{ margin: "4px 0", paddingLeft: 18 }}>{lis}</ul>;
}

function renderBody(body: string, key: string): ReactNode {
  return parseBody(body).map((b, idx) => {
    if (b.kind === "heading") {
      return (
        <div key={`${key}-h-${idx}`} style={{
          marginTop: 14, marginBottom: 2, fontSize: "var(--fs-xs)", fontWeight: 600,
          color: "var(--muted)",
        }}>
          {renderInline(b.text, `${key}-h${idx}`)}
        </div>
      );
    }
    if (b.kind === "list") return <div key={`${key}-l-${idx}`}>{renderItems(b.items, `${key}-l${idx}`)}</div>;
    return (
      <p key={`${key}-p-${idx}`} style={{ margin: "8px 0", lineHeight: 1.5 }}>
        {renderInline(b.text, `${key}-p${idx}`)}
      </p>
    );
  });
}

// ── Modal ───────────────────────────────────────────────────────────────────
export function ChangelogModal({ since, onClose }: { since?: string; onClose: () => void }) {
  const { data, isLoading } = useQuery({
    queryKey: ["changelog"],
    queryFn: () => api.get<{ changelog: string }>("/api/changelog"),
    staleTime: Infinity,
  });
  const sections = useMemo(
    () => sectionsSince(parseChangelog(data?.changelog || ""), since).slice(0, 15),
    [data, since],
  );


  return (
    <Sheet title={since ? "What's new" : "Changelog"} onClose={onClose}>
        <div style={{ overflowY: "auto", padding: "8px 20px 16px", fontSize: "var(--fs-sm)", color: "var(--text)" }}>
        {isLoading && <p style={{ color: "var(--muted)" }}>Loading…</p>}
        {!isLoading && sections.length === 0 && (
          <p style={{ color: "var(--muted)" }}>You're up to date.</p>
        )}
        {sections.map((s) => (
          <section key={s.version} style={{ marginTop: 12 }}>
            <div style={{ display: "flex", alignItems: "baseline", gap: 8, marginBottom: 2 }}>
              <span style={{ fontWeight: 600, color: "var(--accent-2)" }}>v{s.version}</span>
              {s.date && <span style={{ fontSize: "var(--fs-xs)", color: "var(--muted)" }}>{s.date}</span>}
            </div>
            {renderBody(s.body, s.version)}
          </section>
        ))}
      </div>
      <div style={{ display: "flex", alignItems: "center", gap: 12, padding: "10px 18px", borderTop: "1px solid var(--border)", flexShrink: 0 }}>
        <a href="https://github.com/paulojf/bpm-tagger/blob/main/CHANGELOG.md" target="_blank" rel="noopener noreferrer" style={{ fontSize: "var(--fs-xs)", color: "var(--accent-2)" }}>Full changelog ↗</a>
        <button className="btn btn-primary btn-sm" style={{ marginLeft: "auto" }} onClick={onClose}>Done</button>
      </div>
    </Sheet>
  );
}
