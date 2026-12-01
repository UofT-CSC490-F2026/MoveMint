// The camera view's skeleton and body outline: both shown until hidden, each its own choice, saved like the
// other display settings (this device, and the account).
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { adoptAccountDisplay, readDisplay, showOutline, showSkeleton } from "@/lib/display.js";
import { renderApp } from "./renderApp.jsx";

describe("skeleton and outline", () => {
  it("both show until they are hidden", () => {
    const settings = readDisplay();
    expect([showSkeleton(settings), showOutline(settings)]).toEqual([true, true]);
  });

  it("each follows the account on its own", () => {
    adoptAccountDisplay({ textSize: null, contrast: null, captions: null, skeleton: false, outline: null });
    expect([showSkeleton(readDisplay()), showOutline(readDisplay())]).toEqual([false, true]);
    adoptAccountDisplay({ textSize: "large", contrast: null, captions: null, skeleton: null, outline: false });
    expect([showSkeleton(readDisplay()), showOutline(readDisplay())]).toEqual([false, false]); // device kept
  });

  it("Settings hides one without the other", async () => {
    const user = userEvent.setup();
    await renderApp("/settings", { account: "mock-margaret" });
    const skeleton = await screen.findByRole("radiogroup", { name: "Skeleton" }, { timeout: 5000 });
    const outline = screen.getByRole("radiogroup", { name: "Body outline" });
    expect(within(skeleton).getByRole("radio", { name: /Show/ })).toBeChecked();
    expect(within(outline).getByRole("radio", { name: /Show/ })).toBeChecked();
    await user.click(within(skeleton).getByRole("radio", { name: /Hide/ }));
    expect(screen.getByText("Skeleton: Hide.")).toBeInTheDocument();
    expect([showSkeleton(readDisplay()), showOutline(readDisplay())]).toEqual([false, true]);
  });
});
