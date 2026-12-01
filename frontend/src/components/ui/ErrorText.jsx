import { cn } from "@/lib/cn.js";

/** What went wrong, on the clinician screens: announced as soon as it appears (role="alert"). */
export default function ErrorText({ className, ...props }) {
  return <p role="alert" className={cn("font-bold text-vermilion", className)} {...props} />;
}
