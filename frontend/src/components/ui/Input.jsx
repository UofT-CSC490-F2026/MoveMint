import { forwardRef } from "react";
import { cn } from "@/lib/cn.js";

/**
 * A compact field on the clinician screens (44px tall), for <input> or `as="select"`. The large patient
 * field, with its label and message, is TextField.
 */
const Input = forwardRef(function Input({ as: Element = "input", className, ...props }, ref) {
  return (
    <Element
      ref={ref}
      className={cn("min-h-11 rounded-control border-2 border-ink bg-ground px-3 font-normal", className)}
      {...props}
    />
  );
});
export default Input;
