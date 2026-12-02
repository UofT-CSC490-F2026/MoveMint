// @ts-check
import { clsx } from "clsx";
import { extendTailwindMerge } from "tailwind-merge";

// tailwind-merge has to know the app's own scales (index.css @theme). Without them it reads "text-lead" as a
// colour, so "text-lead text-ink-soft" would lose the size. Keep these lists in step with index.css.
const twMerge = extendTailwindMerge({
  extend: {
    theme: {
      text: ["body", "lead", "title", "display", "signage", "heading"],
      color: ["ground", "ground-deep", "ink", "ink-soft", "mint", "mint-deep", "mint-pale", "vermilion"],
      radius: ["control", "marker"],
    },
  },
});

/**
 * Class names for a shared component: its own, then the caller's, where the caller's win a conflict
 * (`cn("p-5", "p-3")` is "p-3"). Takes anything clsx does: strings, conditions, arrays.
 * @param {import("clsx").ClassValue[]} classes
 */
export function cn(...classes) {
  return twMerge(clsx(classes));
}
