import { useEffect, useRef, type ReactNode } from "react";
import { createPortal } from "react-dom";
import Icon from "./Icon";

/** A surface that slides up over the page on a phone and sits centred on a wide
 *  screen. Escape, the scrim and the close button all dismiss it; focus moves in
 *  when it opens and returns where it was when it closes. */
export default function Sheet({ title, onClose, wide, testId, children }: {
  title: string;
  /** Leave out for a question that has to be answered with one of its buttons. */
  onClose?: () => void;
  /** For grids of pictures and side-by-side details. */
  wide?: boolean;
  testId?: string;
  children: ReactNode;
}) {
  const panel = useRef<HTMLDivElement>(null);
  const close = useRef(onClose);
  close.current = onClose;
  useEffect(() => {
    const before = document.activeElement as HTMLElement | null;
    panel.current?.focus();
    const onKey = (e: globalThis.KeyboardEvent) => {
      if (e.key === "Escape") { e.stopPropagation(); close.current?.(); return; }
      if (e.key !== "Tab" || !panel.current) return;
      const all = [...panel.current.querySelectorAll<HTMLElement>("a[href], button:not(:disabled), input, select")];
      if (!all.length) return;
      const first = all[0], last = all[all.length - 1];
      if (e.shiftKey && (document.activeElement === first || document.activeElement === panel.current)) { e.preventDefault(); last.focus(); }
      else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
    };
    document.addEventListener("keydown", onKey);
    return () => { document.removeEventListener("keydown", onKey); before?.focus?.(); };
  }, []);
  return createPortal(
    <div className="sheet-scrim" onClick={(e) => { if (e.target === e.currentTarget) onClose?.(); }}>
      <div className={"sheet" + (wide ? " sheet--wide" : "")} data-testid={testId} role="dialog" aria-modal="true" aria-label={title} tabIndex={-1} ref={panel}>
        <div className="sheet-head">
          <h2>{title}</h2>
          {onClose && <button type="button" className="icon-btn" onClick={onClose} aria-label="Close"><Icon name="close" /></button>}
        </div>
        {children}
      </div>
    </div>,
    document.body,
  );
}
