import type { ReactNode } from "react";

/**
 * The top of every page: its name, an optional line under it, an optional switch
 * between views (tabs) and its main actions, always on the right.
 *
 * Search, filters and paging go in a toolbar row below, not in here.
 */
export default function PageHeader({ title, subtitle, tabs, actions }: {
  title: ReactNode;
  subtitle?: ReactNode;
  tabs?: ReactNode;
  actions?: ReactNode;
}) {
  return (
    <header className="page-head">
      <div style={{ minWidth: 0 }}>
        <h1>{title}</h1>
        {subtitle != null && <p>{subtitle}</p>}
      </div>
      {tabs != null && <div className="page-head-tabs">{tabs}</div>}
      {actions != null && <div className="page-head-actions">{actions}</div>}
    </header>
  );
}
