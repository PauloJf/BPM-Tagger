/** Page numbers for a long list: first and last three, two either side of here. */
export default function Pagination({ page, pages, onPage }: { page: number; pages: number; onPage: (p: number) => void }) {
  if (pages <= 1) return null;
  const nums: (number | "gap")[] = [];
  for (let p = 1; p <= pages; p++) {
    if (p <= 3 || p > pages - 3 || (p >= page - 2 && p <= page + 2)) nums.push(p);
    else if (nums[nums.length - 1] !== "gap") nums.push("gap");
  }
  return (
    <nav className="pagination" aria-label="Pages">
      {page > 1 && <button type="button" onClick={() => onPage(page - 1)}>Previous</button>}
      {nums.map((p, i) =>
        p === "gap" ? <span key={`gap${i}`}>…</span>
          : p === page ? <span key={p} className="current" aria-current="page">{p}</span>
          : <button type="button" key={p} onClick={() => onPage(p)} aria-label={`Page ${p}`}>{p}</button>)}
      {page < pages && <button type="button" onClick={() => onPage(page + 1)}>Next</button>}
    </nav>
  );
}
