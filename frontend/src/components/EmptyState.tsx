import type { ReactNode } from "react";

/** The one panel for "there is nothing here": what that means, and what to do next. */
export default function EmptyState({ message, action }: { message: ReactNode; action?: ReactNode }) {
  return (
    <div className="empty-state">
      <p>{message}</p>
      {action}
    </div>
  );
}
