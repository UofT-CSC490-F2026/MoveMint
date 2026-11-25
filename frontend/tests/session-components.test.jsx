import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { expect, it, vi } from "vitest";
vi.mock("../src/lib/speech.js", () => ({ speak: vi.fn(), stopSpeaking: vi.fn(), canSpeak: () => true,
  isSoundOn: () => true, setSoundOn: vi.fn() }));
import { speak } from "../src/lib/speech.js";
import { EXERCISES, describeTarget, getExercise } from "../src/data/exercises.js";
import SafetyCheck from "../src/components/session/SafetyCheck.jsx";
import Summary, { didAny } from "../src/components/session/Summary.jsx";
import TapToCount from "../src/components/session/TapToCount.jsx";
import ReadAloudButton from "../src/components/session/ReadAloudButton.jsx";

const mount = (component) => render(<MemoryRouter>{component}</MemoryRouter>);

it("safety gate focuses the first missing check and proceeds only with all four", () => {
  const ready = vi.fn(); mount(<SafetyCheck exercise={EXERCISES.calf_raise} stepLabel="Step 1" onReady={ready} />);
  fireEvent.click(screen.getByRole("button", { name: /ready/ }));
  const boxes = screen.getAllByRole("checkbox"); expect(boxes[0]).toHaveFocus();
  expect(screen.getByText(/Please tick/)).toHaveTextContent("clear space, sturdy chair, proper shoes and phone nearby");
  fireEvent.click(boxes[0]); fireEvent.click(boxes[1]);
  expect(ready).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: /ready/ }));
  expect(screen.getByText(/Please tick/)).toHaveTextContent("proper shoes and phone nearby");
  fireEvent.click(boxes[2]); fireEvent.click(boxes[3]);
  fireEvent.click(screen.getByRole("button", { name: /ready/ })); expect(ready).toHaveBeenCalledOnce();
});
it("manual reps support keyboard, correction, pause, stop-cancel, and finish", () => {
  const finish = vi.fn(); mount(<TapToCount exercise={EXERCISES.calf_raise} target={{ reps: 2 }} onFinish={finish} />);
  fireEvent.click(screen.getByRole("button", { name: "I did one" }));
  fireEvent.click(screen.getByRole("button", { name: /Take one off/ }));
  fireEvent.keyDown(window, { code: "Space", repeat: true });
  fireEvent.keyDown(window, { code: "Enter" });
  fireEvent.keyDown(window, { code: "Space" });
  fireEvent.click(screen.getByRole("button", { name: /Pause/ }));
  expect(screen.getByText("Paused")).toBeInTheDocument();
  fireEvent.click(screen.getAllByRole("button", { name: /Carry on/ })[0]);
  fireEvent.click(screen.getByRole("button", { name: "Stop" }));
  fireEvent.click(screen.getByRole("button", { name: /Keep going/ }));
  fireEvent.click(screen.getByRole("button", { name: "I did one" }));
  fireEvent.click(screen.getByRole("button", { name: "Finish" }));
  expect(finish).toHaveBeenCalledWith(expect.objectContaining({ stoppedEarly: false, sides: [{ side: null, reps: 2, seconds: 0 }] }));
});
it("stopping early preserves the count and unwell passes current progress", () => {
  const finish = vi.fn(), unwell = vi.fn();
  mount(<TapToCount exercise={EXERCISES.calf_raise} target={{ reps: 10 }} onFinish={finish} onUnwell={unwell} />);
  fireEvent.click(screen.getByRole("button", { name: "I did one" }));
  fireEvent.click(screen.getByRole("button", { name: /I feel unwell/ }));
  expect(unwell.mock.calls[0][0].sides[0].reps).toBe(1);
  fireEvent.click(screen.getByRole("button", { name: "Stop" }));
  fireEvent.click(screen.getByRole("button", { name: /Yes, stop/ }));
  expect(finish.mock.calls[0][0]).toMatchObject({ stoppedEarly: true, sides: [{ reps: 1 }] });
});
it("timed holds count in, complete both sides, and permit putting a foot down", async () => {
  vi.useFakeTimers({ toFake: ["setInterval", "clearInterval", "performance"] });
  const finish = vi.fn();
  mount(<TapToCount exercise={EXERCISES.one_leg_stand} target={{ seconds: 2 }} onFinish={finish} />);
  fireEvent.click(screen.getByRole("button", { name: "Start" }));
  await act(async () => { await vi.advanceTimersByTimeAsync(3000); });
  expect(screen.getByText("seconds to go")).toBeInTheDocument();
  await act(async () => { await vi.advanceTimersByTimeAsync(2000); });
  fireEvent.click(screen.getByRole("button", { name: /Next: right side/ }));
  fireEvent.click(screen.getByRole("button", { name: "Start" }));
  fireEvent.click(screen.getByRole("button", { name: /I put my foot down/ }));
  fireEvent.click(screen.getByRole("button", { name: "Finish" }));
  expect(finish.mock.calls[0][0].sides).toEqual([{ side: "left", reps: 0, seconds: 2 }, { side: "right", reps: 0, seconds: 0 }]);
});

function result(overrides = {}) {
  return { kind: "reps", sides: [{ side: null, reps: 3 }], target: { reps: 10 },
    startedAt: "2026-11-25T12:00:00Z", endedAt: "2026-11-25T12:00:30Z", stoppedEarly: true, ...overrides };
}
it("summary records feeling and offers retry when saving fails", async () => {
  const save = vi.fn().mockRejectedValueOnce(new Error("offline")).mockResolvedValueOnce();
  mount(<Summary exercise={EXERCISES.calf_raise} result={result()} onSave={save} />);
  expect(screen.getByRole("heading", { name: "Good effort" })).toHaveFocus();
  fireEvent.click(screen.getByRole("radio", { name: "Hard" }));
  fireEvent.click(screen.getByRole("button", { name: /Save and go/ }));
  expect(await screen.findByRole("alert")).toHaveTextContent("could not save");
  fireEvent.click(screen.getByRole("button", { name: "Try again" }));
  await act(async () => {}); expect(save).toHaveBeenLastCalledWith("hard");
});
it("empty summary leaves without saving and complete hold summary names each side", () => {
  const leave = vi.fn(); const { unmount } = mount(<Summary exercise={EXERCISES.calf_raise} result={result({ sides: [] })} onLeave={leave} />);
  expect(didAny(result({ sides: [] }))).toBe(false);
  fireEvent.click(screen.getByRole("button", { name: "Back to Today" })); expect(leave).toHaveBeenCalledOnce(); unmount();
  mount(<Summary exercise={EXERCISES.one_leg_stand} result={result({ kind: "hold", target: { seconds: 10 },
    stoppedEarly: false, sides: [{ side: "left", seconds: 10 }, { side: "right", seconds: 0 }], endedAt: "2026-11-25T12:02:00Z" })} />);
  expect(screen.getByRole("heading", { name: "Well done" })).toBeInTheDocument();
  expect(screen.getByText("Not done this time")).toBeInTheDocument();
});
it("reading can be stopped or finished through speech callback", () => {
  mount(<ReadAloudButton text="Before you start" />);
  fireEvent.click(screen.getByRole("button", { name: /Read this/ }));
  expect(speak).toHaveBeenCalledWith("Before you start", expect.objectContaining({ force: true }));
  fireEvent.click(screen.getByRole("button", { name: "Stop reading" }));
  fireEvent.click(screen.getByRole("button", { name: /Read this/ }));
  act(() => speak.mock.calls.at(-1)[1].onEnd());
  expect(screen.getByRole("button", { name: /Read this/ })).toBeInTheDocument();
});
it("registry describes supported targets and unknown exercises safely", () => {
  expect(getExercise("unknown")).toBeNull(); expect(describeTarget(null, null)).toBe("");
  expect(describeTarget(EXERCISES.calf_raise, { reps: 10 })).toBe("10 times");
  expect(describeTarget(EXERCISES.one_leg_stand, { seconds: 5 })).toBe("5 seconds each side");
  expect(describeTarget({ kind: "walk" }, { steps: 20 })).toBe("20 steps");
});
