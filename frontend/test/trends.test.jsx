// "Each exercise, last 12 weeks" on the patient page: a chart per exercise and every number in a table.
import { fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import axe from "axe-core";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { renderApp } from "./renderApp.jsx";

const T = { timeout: 5000 };
const MARGARET = "00000000-0000-4000-8000-000000000011";
const RUTH = "00000000-0000-4000-8000-000000000016";

async function show(path) {
  return renderApp(path, { account: "mock-lee" });
}
const region = () => screen.findByRole("region", { name: "Each exercise, last 12 weeks" }, T);

describe("each exercise over time", () => {
  it("a chart per exercise, a summary in words, and a table with gaps left as gaps", async () => {
    const user = userEvent.setup();
    await show(`/clinician/patients/${MARGARET}`);
    const section = await region();
    const charts = await within(section).findAllByRole("img", {}, T);
    expect(charts.map((c) => c.getAttribute("aria-label"))).toEqual([
      "Arm raises to the side: most in one set each week, in times",
      "Sit to stand: most in one set each week, in times",
      "Side leg raises: most in one set each week, in times",
    ]);
    const leg = within(section).getByRole("figure", { name: /Side leg raises/ });
    expect(within(leg).getByText(/Most in one set: \d+ times \(week of/)).toBeInTheDocument();
    await user.click(within(leg).getByText("Show as table"));
    const table = within(leg).getByRole("table", { name: "Side leg raises, week by week" });
    expect(
      within(table)
        .getAllByRole("columnheader")
        .map((h) => h.textContent),
    ).toEqual(["Week of", "Sessions", "Sets", "Total (times)", "Per set", "Most in one set", "Left", "Right"]);
    expect(within(table).getAllByRole("row")).toHaveLength(13);
    expect(within(table).getByText("Nothing saved")).toBeInTheDocument(); // the missed week
    // Every bar says its week in words on hover, and a missed week says so.
    expect(leg.querySelectorAll("svg title")).toHaveLength(12);
    expect([...leg.querySelectorAll("svg title")].some((t) => /nothing saved/.test(t.textContent))).toBe(true);
    const lastWeek = [...leg.querySelectorAll("svg title")].at(-1);
    fireEvent.mouseEnter(lastWeek.closest("g"));
    expect(within(leg).getAllByText(lastWeek.textContent)).toHaveLength(2); // the bar's title, and the tooltip shown
  });

  it("someone who hasn't started says so instead of drawing zeros", async () => {
    await show(`/clinician/patients/${RUTH}`);
    const section = await region();
    expect((await within(section).findAllByText("Nothing saved in these weeks.", {}, T)).length).toBeGreaterThan(0);
    expect(within(section).queryAllByRole("img")).toHaveLength(0);
  });

  it("has no axe problems", async () => {
    const style = document.createElement("style");
    style.textContent = ".hidden { display: none; }";
    document.head.append(style);
    const { container } = await show(`/clinician/patients/${MARGARET}`);
    const section = await region();
    await within(section).findAllByRole("img", {}, T);
    const results = await axe.run(container, {
      rules: { "color-contrast": { enabled: false } },
      resultTypes: ["violations"],
    });
    expect(results.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(" ")).join(", ")}`)).toEqual([]);
  });

  it("real: GET /api/patients/{id}/exercise-trends?weeks=12, with load in kg when given", async () => {
    vi.stubEnv("VITE_USE_MOCKS", "false");
    vi.stubEnv("VITE_DEV_TOKEN", "tok");
    const week = (weekStart, extra = {}) => ({
      weekStart,
      sessions: 0,
      sets: 0,
      total: 0,
      perSet: null,
      bestSet: null,
      sides: null,
      loadKg: null,
      ...extra,
    });
    const trends = {
      from: "2026-11-16",
      to: "2026-11-25",
      timezone: "America/Toronto",
      weeks: 2,
      exercises: [
        {
          exerciseId: "arm_abduction",
          unit: "reps",
          perSide: false,
          weeks: [
            week("2026-11-16"),
            week("2026-11-23", { sessions: 2, sets: 4, total: 40, perSet: 10, bestSet: 12, loadKg: 1.5 }),
          ],
        },
      ],
    };
    const urls = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url) => {
        urls.push(url);
        let body = { error: "nope" };
        let status = 404;
        if (url === "/api/me") [status, body] = [200, { id: "c1", role: "clinician", first_name: "Lee" }];
        if (url.startsWith("/api/patients/p1/exercise-trends")) [status, body] = [200, trends];
        return new Response(JSON.stringify(body), { status });
      }),
    );
    const { default: ExerciseTrends } = await import("@/components/clinician/ExerciseTrends.jsx");
    const user = userEvent.setup();
    render(
      <MemoryRouter>
        <ExerciseTrends patientId="p1" />
      </MemoryRouter>,
    );
    expect(
      await screen.findByText(/Most in one set: 12 times \(week of Nov 23\)\. 1 of 2 weeks/, {}, T),
    ).toBeInTheDocument();
    expect(urls).toContain("/api/patients/p1/exercise-trends?weeks=12");
    await user.click(screen.getByText("Show as table"));
    expect(screen.getByRole("columnheader", { name: "Load (kg)" })).toBeInTheDocument();
    expect(screen.getByRole("cell", { name: "1.5" })).toBeInTheDocument();
  });
});
