import { cn } from "@/lib/cn.js";

/** A column heading in a clinician table. */
export function Th({ className, scope = "col", ...props }) {
  return <th scope={scope} className={cn("px-3 py-2 text-sm font-bold text-ink-soft", className)} {...props} />;
}

/** A cell in a clinician table. `as="th"` with scope="row" for the cell that names the row. */
export function Td({ as: Element = "td", className, ...props }) {
  return <Element className={cn("px-3 py-2 align-middle", className)} {...props} />;
}
