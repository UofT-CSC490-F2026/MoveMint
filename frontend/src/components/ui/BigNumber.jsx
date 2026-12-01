import { cn } from "@/lib/cn.js";

/** The count or seconds left during an exercise: the largest thing on the screen, readable from the chair. */
export default function BigNumber({ className, ...props }) {
  return (
    <span
      className={cn("tabular text-[clamp(4.5rem,18vh,10rem)] font-bold leading-none tracking-[-0.03em]", className)}
      {...props}
    />
  );
}
