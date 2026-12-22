/** Shown in place of a list that failed to load, so a dropped connection or a
 *  server error never reads as "you have nothing here". */
export default function LoadError({ what, onRetry, retrying }: {
  what: string; onRetry: () => void; retrying?: boolean;
}) {
  return (
    <div role="alert" className="load-error">
      <span>Couldn't load {what}. Check your connection, or that the server is running.</span>
      <button type="button" className="btn btn-ghost btn-sm" onClick={onRetry} disabled={retrying}>
        {retrying ? "Trying…" : "Try again"}
      </button>
    </div>
  );
}
