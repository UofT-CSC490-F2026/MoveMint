import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import Summary from "@/components/session/Summary.jsx";
import { getExercise } from "@/data/exercises.js";

vi.mock("@/lib/speech/speech.js", () => ({ speak: vi.fn(), stopSpeaking: vi.fn() }));

const empty = {
  kind: "reps",
  sides: [{ side: null, reps: 0, seconds: 0 }],
  stoppedEarly: true,
  startedAt: "2026-11-29T10:00:00Z",
  endedAt: "2026-11-29T10:00:00Z",
};

describe("Summary when nothing was counted", () => {
  it("reassures, and offers Back to Today, Try again and I feel unwell", async () => {
    const onLeave = vi.fn();
    const onTryAgain = vi.fn();
    const onUnwell = vi.fn();
    render(
      <Summary
        exercise={getExercise("sit_to_stand")}
        result={empty}
        stepLabel="Step 3 of 3"
        onSave={vi.fn()}
        onLeave={onLeave}
        onTryAgain={onTryAgain}
        onUnwell={onUnwell}
      />,
    );

    expect(screen.getByRole("heading", { name: "That’s OK" })).toHaveFocus();
    expect(screen.getByText("Nothing was counted, so nothing is saved.")).toBeInTheDocument();
    expect(screen.queryByText("How did that feel?")).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "Back to Today" }));
    await userEvent.click(screen.getByRole("button", { name: "Try again now" }));
    await userEvent.click(screen.getByRole("button", { name: "I feel unwell" }));
    expect(onLeave).toHaveBeenCalledOnce();
    expect(onTryAgain).toHaveBeenCalledOnce();
    expect(onUnwell).toHaveBeenCalledOnce();
  });
});
