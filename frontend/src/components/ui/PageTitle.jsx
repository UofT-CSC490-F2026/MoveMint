import { forwardRef } from "react";
import { cn } from "@/lib/cn.js";

const SIZES = {
  // Patients: large and calm, the biggest words on the screen.
  patient: "text-display font-bold tracking-[-0.02em]",
  // Clinicians: their denser scale. text-heading is fixed, so it doesn't shrink in .clinician-compact.
  clinician: "text-heading font-bold tracking-[-0.01em]",
};

/**
 * A page's <h1>. Forwards its ref and tabIndex, so a page can move focus to its title when it opens
 * (outline-none: the focus is for screen readers, not a visible ring on a heading).
 */
const PageTitle = forwardRef(function PageTitle({ audience = "patient", className, children, ...props }, ref) {
  return (
    <h1 ref={ref} className={cn(SIZES[audience], "outline-none", className)} {...props}>
      {children}
    </h1>
  );
});
export default PageTitle;
