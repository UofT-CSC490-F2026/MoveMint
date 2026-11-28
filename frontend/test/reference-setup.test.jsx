import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import ReferenceSetup from "../src/components/session/ReferenceSetup.jsx";
import { uploadReferenceSession } from "../src/api/index.js";

vi.mock("../src/api/index.js", () => ({ uploadReferenceSession: vi.fn() }));
vi.mock("../src/components/session/CameraSetup.jsx", () => ({ default: ({ onReady }) => <button onClick={onReady}>Camera ready</button> }));
vi.mock("../src/components/session/LiveSession.jsx", () => ({ default: ({ target, coaching, onFinish }) => (
  <button onClick={() => {
    expect(coaching).not.toBe(true);
    expect(target.reps).toBe(3);
    onFinish({ recording: { payload: { session_id: "own-reference", frames: [] } } });
  }}>Finish reference recording</button>
) }));

const exercise = { id: "sit_to_stand", name: "Sit to stand" };
function show() {
  const onDone = vi.fn();
  render(<MemoryRouter><ReferenceSetup exercise={exercise} camera={{ stop: vi.fn() }} onDone={onDone} onUnwell={() => {}} /></MemoryRouter>);
  return onDone;
}
async function record(user) {
  await user.click(screen.getByRole("button", { name: "Record 3 baseline reps" }));
  for (const checkbox of screen.getAllByRole("checkbox")) await user.click(checkbox);
  await user.click(screen.getAllByRole("button").find((button) => /ready/i.test(button.textContent)));
  await user.click(screen.getByRole("button", { name: "Camera ready" }));
  await user.click(screen.getByRole("button", { name: "Finish reference recording" }));
}

describe("optional patient baseline capture", () => {
  it("continues without recording", async () => {
    const user = userEvent.setup();
    const onDone = show();
    await user.click(screen.getByRole("button", { name: "Continue without recording" }));
    expect(onDone).toHaveBeenCalledWith(null);
    expect(uploadReferenceSession).not.toHaveBeenCalled();
  });

  it("records three reps separately and hands the verified recording to the exercise", async () => {
    uploadReferenceSession.mockResolvedValue({ session_id: "own-reference", baselineCheck: { ok: true, usableReps: 3 } });
    const user = userEvent.setup();
    const onDone = show();
    await record(user);
    expect(await screen.findByRole("heading", { name: "Your baseline is ready" })).toBeInTheDocument();
    expect(onDone).not.toHaveBeenCalled();
    await user.click(screen.getByRole("button", { name: "Start my exercise" }));
    expect(onDone).toHaveBeenCalledWith("own-reference");
    expect(uploadReferenceSession).toHaveBeenCalledWith({ session_id: "own-reference", frames: [] });
  });

  it("does not use an incomplete reference set and permits continuing without it", async () => {
    uploadReferenceSession.mockResolvedValue({ session_id: "short", baselineCheck: { ok: false, usableReps: 2 } });
    const user = userEvent.setup();
    const onDone = show();
    await record(user);
    expect(await screen.findByText(/2 usable reference repetitions/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Start my exercise" })).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Continue without recording" }));
    expect(onDone).toHaveBeenCalledWith(null);
  });

  it("retries the same payload after an upload failure", async () => {
    uploadReferenceSession.mockRejectedValueOnce(new Error("Connection lost"))
      .mockResolvedValueOnce({ session_id: "own-reference", baselineCheck: { ok: true, usableReps: 3 } });
    const user = userEvent.setup();
    show();
    await record(user);
    expect(await screen.findByRole("alert")).toHaveTextContent("Connection lost");
    await user.click(screen.getByRole("button", { name: "Try upload again" }));
    expect(await screen.findByRole("heading", { name: "Your baseline is ready" })).toBeInTheDocument();
  });
});
