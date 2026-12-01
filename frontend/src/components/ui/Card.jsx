import { cn } from "@/lib/cn.js";

/** A panel on the clinician screens. `as`: the element ("section" with aria-labelledby, "details"…). */
export default function Card({ as: Element = "div", className, ...props }) {
  return <Element className={cn("rounded-xl border border-ink/15 bg-white/70 p-5", className)} {...props} />;
}
