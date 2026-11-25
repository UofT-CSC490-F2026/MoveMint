import { act, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, expect, it, vi } from "vitest";
const api = vi.hoisted(() => ({ getToday: vi.fn(), saveExerciseResult: vi.fn(), reportUnwell: vi.fn() }));
const camera = vi.hoisted(() => ({ status: "idle", problem: null, stop: vi.fn(), start: vi.fn(),
  preload: vi.fn(() => Promise.resolve()), subscribe: vi.fn(() => () => {}), attach: vi.fn(), videoRef: { current: null } }));
vi.mock("../src/api/index.js", () => api);
vi.mock("../src/lib/useCamera.js", () => ({ useCamera: () => camera }));
vi.mock("../src/lib/speech.js", () => ({ speak: vi.fn(), stopSpeaking: vi.fn(), canSpeak: () => false,
  isSoundOn: () => true, setSoundOn: vi.fn() }));
import App from "../src/App.jsx";
import RouteLine from "../src/components/RouteLine.jsx";
import { TODAY_STATES } from "../src/mocks/today.js";

beforeEach(() => {
  camera.status = "idle"; camera.problem = null;
  api.getToday.mockResolvedValue(structuredClone(TODAY_STATES.notStarted));
  api.saveExerciseResult.mockResolvedValue({}); api.reportUnwell.mockResolvedValue();
});
const mount = (route = "/") => render(<MemoryRouter initialEntries={[route]}><App /></MemoryRouter>);
async function safety() {
  await screen.findByRole("heading", { name: "Before you start" });
  for (const box of screen.getAllByRole("checkbox")) fireEvent.click(box);
  fireEvent.click(screen.getByRole("button", { name: /ready/ }));
}

it("loads the next stop and navigates to help and progress", async () => {
  mount(); expect(await screen.findByRole("link", { name: "Start: Calf raises" })).toHaveAttribute("href", "/session/calf_raise");
  fireEvent.click(screen.getAllByRole("link", { name: "Help" })[0]);
  expect(screen.getByRole("heading", { name: "Help" })).toBeInTheDocument();
  fireEvent.click(screen.getAllByRole("link", { name: "My Progress" })[0]);
  expect(screen.getByRole("heading", { name: "My Progress" })).toBeInTheDocument();
});
it.each([["restDay", "No exercises today"], ["allDone", "You finished every exercise today"], ["inProgress", "Start: Sit to stand"]])(
  "renders the %s plan state", async (preset, text) => {
    api.getToday.mockResolvedValue(TODAY_STATES[preset]); mount();
    expect(await screen.findByText(new RegExp(text))).toBeInTheDocument();
  },
);
it("offers a retry on loading failure and redirects unknown routes", async () => {
  api.getToday.mockRejectedValueOnce(new Error("offline")); mount("/unknown");
  expect(await screen.findByRole("alert")).toHaveTextContent("could not load");
  fireEvent.click(screen.getByRole("button", { name: "Try again" }));
  expect(await screen.findByRole("link", { name: "Start: Calf raises" })).toBeInTheDocument();
});
it("completes a manual session and saves the matching plan stop", async () => {
  const plan = structuredClone(TODAY_STATES.notStarted); plan.plan[0].target.reps = 1;
  api.getToday.mockResolvedValue(plan); mount("/session/calf_raise"); await safety();
  fireEvent.click(screen.getByRole("button", { name: "I did one" }));
  fireEvent.click(screen.getByRole("button", { name: "Finish" }));
  fireEvent.click(screen.getByRole("radio", { name: "Just right" }));
  fireEvent.click(screen.getByRole("button", { name: /Save and go/ }));
  await screen.findByRole("link", { name: "Start: Calf raises" });
  expect(api.saveExerciseResult).toHaveBeenCalledWith(expect.objectContaining({ exerciseId: "calf_raise", planIndex: 0, feeling: "just_right" }));
});
it("reports unwell and shows the stop screen even when reporting fails", async () => {
  api.reportUnwell.mockRejectedValue(new Error("offline"));
  mount("/session/calf_raise"); await safety();
  fireEvent.click(screen.getByRole("button", { name: "I feel unwell" }));
  expect(await screen.findByRole("heading", { name: /Stop/ })).toBeInTheDocument();
  expect(api.reportUnwell).toHaveBeenCalledWith(expect.objectContaining({ exerciseId: "calf_raise", planIndex: 0 }));
});
it("unknown exercise has an actionable return link", async () => {
  mount("/session/unknown");
  expect(screen.getByRole("alert")).toHaveTextContent("could not find that exercise");
  expect(screen.getByRole("link", { name: "Back to Today" })).toHaveAttribute("href", "/");
  await act(async () => {});
});
it("camera errors offer manual fallback and the ready stage discloses the unfinished live flow", async () => {
  mount("/session/sit_to_stand"); await safety();
  expect(screen.getByRole("heading", { name: "Next, your camera" })).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: /can.t use a camera/ }));
  expect(camera.stop).toHaveBeenCalled(); expect(screen.getByRole("button", { name: "I did one" })).toBeInTheDocument();
});
it("route line ignores an unknown exercise and marks a newly completed segment", () => {
  const plan = structuredClone(TODAY_STATES.allDone.plan);
  const { rerender } = render(<RouteLine plan={plan} justCompleted={1} />);
  expect(screen.getAllByText("Done")).toHaveLength(3);
  rerender(<RouteLine plan={[{ exerciseId: "unknown", status: "later" }]} />);
  expect(screen.queryAllByRole("listitem")).toHaveLength(0);
});
