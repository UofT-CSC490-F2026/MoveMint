// Placeholder ads in the rest between sets: free accounts only, never on their first session, labelled, and
// never in the way of "I'm ready", Stop or "I feel unwell".
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

const auth = vi.hoisted(() => ({ free: true }));
vi.mock("@/auth/AuthContext.jsx", async (original) => ({
  ...(await original()),
  useHasCareTeam: () => !auth.free,
}));

async function rest({ free = true, sessionBefore = true } = {}) {
  auth.free = free;
  if (sessionBefore) localStorage.setItem("movemint.sessionSaved", "1");
  const { getExercise } = await import("@/data/exercises.js");
  const { default: RestBetweenSets } = await import("@/components/session/RestBetweenSets.jsx");
  const handlers = { onReady: vi.fn(), onStop: vi.fn(), onUnwell: vi.fn() };
  render(
    <RestBetweenSets
      exercise={getExercise("sit_to_stand")}
      seconds={30}
      nextLabel="Set 2 of 2"
      subtitle="Rest before set 2"
      camera={null}
      {...handlers}
    />,
  );
  return handlers;
}

const ad = () => screen.queryByRole("complementary", { name: "Advertisement" });

describe("ads during rests", () => {
  it("show for a free account after its first session, labelled, and leave every button working", async () => {
    const user = userEvent.setup();
    const { onReady, onStop, onUnwell } = await rest();
    expect(ad()).toHaveTextContent("Advertisement");
    await user.click(screen.getByRole("button", { name: /I feel unwell/ }));
    expect(onUnwell).toHaveBeenCalled();
    await user.click(screen.getByRole("button", { name: /I’m ready/ }));
    expect(onReady).toHaveBeenCalled();
    await user.click(screen.getByRole("button", { name: /^Stop/ }));
    await user.click(await screen.findByRole("button", { name: "Yes, stop" }));
    expect(onStop).toHaveBeenCalled();
  });

  it("never for a care team's patient", async () => {
    await rest({ free: false });
    expect(ad()).toBeNull();
  });

  it("not on the first session", async () => {
    await rest({ sessionBefore: false });
    expect(ad()).toBeNull();
  });
});
