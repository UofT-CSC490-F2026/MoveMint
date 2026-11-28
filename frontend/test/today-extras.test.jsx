// Today: "Your plan has changed" and days of the week (mock mode as well as the real API), and the
// Age column on the clinician's patient list.
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

const T = { timeout: 5000 };
async function show(path, account) {
  if (account) sessionStorage.setItem("movemint.auth", JSON.stringify({ accessToken: `mock:${account}` }));
  const { default: App } = await import("../src/App.jsx");
  const { AuthProvider } = await import("../src/auth/AuthContext.jsx");
  return render(<MemoryRouter initialEntries={[path]}><AuthProvider><App /></AuthProvider></MemoryRouter>);
}

afterEach(() => {
  localStorage.removeItem("movemint.planChangeSeen");
  window.history.replaceState({}, "", "/");
});

describe("your plan has changed", () => {
  it("says who changed it and when, above the plan, until Got it", async () => {
    window.history.replaceState({}, "", "/?state=planChanged");
    const user = userEvent.setup();
    const { unmount } = await show("/", "mock-margaret");
    const notice = await screen.findByRole("region", { name: "Your plan has changed" }, T);
    expect(notice).toHaveTextContent("Lee, your clinician, updated your exercises. The new plan started today.");
    // Calf raises are on another day now: not in today's list.
    const route = screen.getByRole("list", { name: "Today's exercises" });
    expect(within(route).getAllByRole("listitem").map((li) => li.textContent)).toEqual([
      expect.stringContaining("Sit to stand"), expect.stringContaining("One leg stand")]);
    await user.click(within(notice).getByRole("button", { name: "Got it" }));
    expect(screen.queryByRole("region", { name: "Your plan has changed" })).toBeNull();
    unmount();
    window.history.replaceState({}, "", "/");
    await show("/");
    await screen.findByText(/Start:/, {}, T);
    expect(screen.queryByRole("region", { name: "Your plan has changed" })).toBeNull(); // remembered
  });

  it("a first plan from the care team, from the real API", async () => {
    vi.stubEnv("VITE_USE_MOCKS", "false");
    vi.stubEnv("VITE_DEV_TOKEN", "tok");
    const today = { date: "2026-11-26", timezone: "America/Toronto", patient: { firstName: "Ada" }, plan: [],
      planChange: { id: 3, startDate: "2026-11-24", changedAt: "2026-11-24T15:00:00Z", by: null, first: true } };
    vi.stubGlobal("fetch", vi.fn(async (url) => {
      const body = url === "/api/me" ? { id: "u1", role: "patient", first_name: "Ada" } : url === "/api/today" ? today : {};
      return new Response(JSON.stringify(body), { status: url === "/api/me" || url === "/api/today" ? 200 : 404 });
    }));
    await show("/");
    const notice = await screen.findByRole("region", { name: "Your exercises are ready" }, T);
    expect(notice).toHaveTextContent("Your care team set up your exercises. They started on Tuesday, November 24.");
  });
});

describe("mock Today follows days of the week", () => {
  it("lets a completed exercise start again after the whole plan is done", async () => {
    window.history.replaceState({}, "", "/?state=allDone");
    const user = userEvent.setup();
    await show("/", "mock-margaret");
    const repeat = await screen.findByRole("link", { name: "Do again: Sit to stand" }, T);
    expect(repeat).toHaveAttribute("href", "/session/sit_to_stand");
    expect(screen.getByRole("list", { name: "Today's exercises" })).toHaveTextContent("Done");
    await user.click(repeat);
    expect(await screen.findByRole("heading", { name: "Record baseline reps now?" }, T)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Continue without recording" }));
    expect(await screen.findByRole("heading", { name: /Before you start/ }, T)).toBeInTheDocument();
  });

  it("only today's exercises, and saving by place in today's list marks the right one", async () => {
    window.history.replaceState({}, "", "/?state=planChanged");
    const { getToday, saveExerciseResult } = await import("../src/api/index.js");
    const today = await getToday();
    expect(today.plan.map((item) => [item.exerciseId, item.status])).toEqual([["sit_to_stand", "next"], ["one_leg_stand", "later"]]);
    window.history.replaceState({}, "", "/");
    const after = await saveExerciseResult({ exerciseId: "sit_to_stand", planIndex: 0, kind: "reps", mode: "manual",
      sides: [{ side: null, reps: 10, seconds: 0 }] });
    expect(after.plan.map((item) => [item.exerciseId, item.status])).toEqual([["sit_to_stand", "done"], ["one_leg_stand", "next"]]);
  });
});

describe("patient list", () => {
  it("has an Age column, saying when it isn't given", async () => {
    await show("/clinician/patients", "mock-lee");
    const table = await screen.findByRole("table", {}, T);
    expect(within(table).getByRole("columnheader", { name: "Age" })).toBeInTheDocument();
    const margaret = within(table).getByRole("row", { name: /Margaret/ });
    expect(margaret).toHaveTextContent(`about ${new Date().getFullYear() - 1948}`);
    expect(within(table).getByRole("row", { name: /Harold/ })).toHaveTextContent("Not given");
  });
});

describe("accessibility", () => {
  const problems = async (node) => {
    const { default: axe } = await import("axe-core");
    if (!document.getElementById("narrow-nav")) {
      const style = document.createElement("style");
      style.id = "narrow-nav";
      style.textContent = ".hidden { display: none; }"; // as in a11y.test.jsx: one nav, like a phone
      document.head.append(style);
    }
    return (await axe.run(node, { rules: { "color-contrast": { enabled: false } }, resultTypes: ["violations"] }))
      .violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(" ")).join(", ")}`);
  };

  it("Today with the notice has no axe problems", async () => {
    window.history.replaceState({}, "", "/?state=planChanged");
    const { container } = await show("/", "mock-margaret");
    await screen.findByRole("region", { name: "Your plan has changed" }, T);
    expect(await problems(container)).toEqual([]);
  });

  it("the patient list with ages has no axe problems", async () => {
    const { container } = await show("/clinician/patients", "mock-lee");
    await screen.findByRole("table", {}, T);
    expect(await problems(container)).toEqual([]);
  });
});
