// lib/cn.js: a caller's classes win a conflict, and the app's own sizes and colours are told apart.
import { expect, it } from "vitest";
import { cn } from "@/lib/cn.js";

it("keeps a text size next to a text colour", () => {
  expect(cn("text-lead", "text-ink-soft")).toBe("text-lead text-ink-soft");
  expect(cn("text-heading font-bold", "text-vermilion")).toBe("text-heading font-bold text-vermilion");
});

it("lets the caller's class win a conflict", () => {
  expect(cn("px-3 py-2", "px-2")).toBe("py-2 px-2");
  expect(cn("text-display", "text-title")).toBe("text-title");
  expect(cn("bg-ground", "bg-mint")).toBe("bg-mint");
  expect(cn("rounded-control", "rounded-marker")).toBe("rounded-marker");
});

it("skips empty and false values", () => {
  const off = false;
  expect(cn("a", off && "b", null, undefined, "", ["c"])).toBe("a c");
});
