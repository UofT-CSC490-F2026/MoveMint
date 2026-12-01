// Clinician screens: patient list, patient detail, the plan editor, referral codes.
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { renderApp } from "./renderApp.jsx";

const T = { timeout: 5000 };
async function start(path) {
  return renderApp(path, { account: "mock-lee" });
}
const h1 = (name) => screen.findByRole("heading", { level: 1, name }, T);
const rowNames = () => screen.getAllByRole("rowheader").map((c) => c.textContent);

describe("patient list", () => {
  it("most urgent first, flags in words, search and sort", async () => {
    const user = userEvent.setup();
    await start("/");
    await h1("Your Patients");
    await screen.findByRole("table", {}, T);
    expect(rowNames()).toEqual(["Margaret", "Ruth", "Harold", "Priya", "Walter", "Joan"]);
    expect(screen.getByRole("row", { name: /Ruth/ })).toHaveTextContent("Needs first session");
    const margaret = screen.getByRole("row", { name: /Margaret/ });
    expect(margaret).toHaveTextContent("Felt unwell");
    expect(screen.getByRole("row", { name: /Harold/ })).toHaveTextContent("No activity");
    expect(screen.getByRole("row", { name: /Joan/ })).toHaveTextContent("On track");
    expect(screen.getByRole("row", { name: /Priya/ })).toHaveTextContent("5 of 14");
    await user.click(screen.getByRole("button", { name: /^Patient/ }));
    expect(rowNames()).toEqual(["Harold", "Joan", "Margaret", "Priya", "Ruth", "Walter"]);
    await user.type(screen.getByLabelText("Find a patient"), "pri");
    expect(rowNames()).toEqual(["Priya"]);
    expect(screen.getByText("1 of 6 patients")).toBeInTheDocument();
  });

  it("patients can't open clinician pages", async () => {
    await renderApp("/clinician/patients", { account: "mock-margaret" });
    expect(await h1(/Margaret/)).toBeInTheDocument();
  });
});

describe("patient detail and plan", () => {
  it("is laid out for triage: contact and flags at the top, the numbers at a glance, records folded away", async () => {
    const user = userEvent.setup();
    await start("/clinician/patients");
    // The whole row opens the patient, not only the name.
    const row = await screen.findByRole("row", { name: /Margaret/ }, T);
    await user.click(row.querySelectorAll("td")[1]);
    await h1("Margaret");
    const contact = screen.getByRole("region", { name: "Emergency contact" });
    const glance = screen.getByRole("region", { name: "At a glance" });
    const unwell = screen.getByRole("region", { name: /Felt unwell/ });
    // In page order: the contact (header), what needs acting on, then the numbers.
    expect(contact.compareDocumentPosition(unwell) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(unwell.compareDocumentPosition(glance) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    for (const label of ["This week", "Last 28 days", "Last exercise", "How it felt"]) {
      expect(within(glance).getByText(label)).toBeInTheDocument();
    }
    expect(screen.getByRole("complementary", { name: "Plan and notes" })).toBeInTheDocument();
    const records = screen.getByText(/^Records:/).closest("details");
    expect(records).not.toHaveAttribute("open");
  });

  it("detail shows unwell reports, plan, chart with a table, results, contact", async () => {
    const user = userEvent.setup();
    await start("/clinician/patients");
    await user.click(await screen.findByRole("link", { name: "Margaret" }, T));
    await h1("Margaret");
    expect(screen.getByRole("heading", { name: /Felt unwell \(1\)/ })).toBeInTheDocument();
    const unwell = screen.getByRole("region", { name: /Felt unwell/ });
    expect(unwell).toHaveTextContent("Email to you: sent");
    expect(unwell).toHaveTextContent("Email to their emergency contact: sent");
    expect(screen.getByRole("img", { name: /planned and done each day/ })).toBeInTheDocument();
    await user.click(screen.getByText("Show as table"));
    const dayTable = within(screen.getByText("Show as table").closest("details")).getByRole("table");
    expect(within(dayTable).getAllByRole("row")).toHaveLength(29);
    expect(screen.getAllByText("Patient tapped")).toHaveLength(2);
    expect(screen.getByText(/left 10, right 6 reps/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "416-555-0142" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "daniel@example.com" })).toHaveAttribute(
      "href",
      "mailto:daniel@example.com",
    );
  });

  it("change the plan: edit, reorder, remove, validate, save, see it", async () => {
    const user = userEvent.setup();
    await start("/clinician/patients/00000000-0000-4000-8000-000000000011");
    await h1("Margaret");
    await user.click(screen.getByRole("link", { name: "Change plan" }));
    await h1("Change Margaret’s plan");
    const targets = screen.getAllByLabelText(/^Target/);
    expect(targets).toHaveLength(3);
    await user.clear(targets[0]);
    await user.type(targets[0], "15");
    await user.click(screen.getByRole("button", { name: "Move Side leg raises up" }));
    await user.click(screen.getByRole("button", { name: "Remove Sit to stand" }));
    await user.click(screen.getByRole("button", { name: "Add an exercise" }));
    await user.selectOptions(screen.getAllByLabelText("Exercise").at(-1), "sit_to_stand");
    await user.click(screen.getByRole("button", { name: "Save plan" }));
    const alert = await screen.findByRole("alert", {}, T);
    expect(alert).toHaveTextContent("Fix 1 thing below");
    expect(alert).toHaveFocus();
    const added = screen.getAllByLabelText(/^Target/).at(-1);
    expect(added).toHaveAttribute("aria-invalid", "true");
    await user.type(added, "8");
    const preview = screen.getByRole("region", { name: /What Margaret will see/ });
    expect(
      within(preview)
        .getAllByRole("listitem")
        .map((li) => li.textContent),
    ).toEqual([
      "Arm raises to the side · 15 times each side · Sitting down · about 2 minutes",
      "Side leg raises · 10 times each side · Standing, holding a support · about 2 minutes",
      "Sit to stand · 8 times · about 2 minutes",
    ]);
    await user.click(screen.getByRole("button", { name: "Save plan" }));
    await h1("Margaret");
    expect(screen.getByRole("status")).toHaveTextContent("Plan saved. It starts today.");
    const plan = within(screen.getByRole("region", { name: /Plan for today/ })).getAllByRole("table")[0];
    expect(
      within(plan)
        .getAllByRole("row")
        .slice(1)
        .map((r) => r.cells[1].textContent),
    ).toEqual(["Arm raises to the side", "Side leg raises", "Sit to stand"]);
    expect(plan).toHaveTextContent("15 times each side");
  });

  it("unknown patient says so", async () => {
    await start("/clinician/patients/00000000-0000-4000-8000-000000000099");
    expect(await h1("Patient not found")).toBeInTheDocument();
  });
});

describe("referral codes", () => {
  it("create shows a handout; copy; expire asks first", async () => {
    const user = userEvent.setup();
    const writeText = vi.fn(async () => {});
    Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
    window.print = vi.fn();
    await start("/clinician/codes");
    await h1("Referral codes");
    await screen.findByRole("table", {}, T);
    expect(screen.getByRole("row", { name: /KQ7M TRZ4/ })).toHaveTextContent("Margaret");
    await user.selectOptions(screen.getByLabelText("Code works for"), "30");
    await user.click(screen.getByRole("button", { name: "Create a code" }));
    const handout = await screen.findByRole("region", { name: "Your MoveMint code" }, T);
    const code = within(handout).getByText(/^[A-Z0-9]{4} [A-Z0-9]{4}$/).textContent;
    expect(handout).toHaveFocus();
    await user.click(within(handout).getByRole("button", { name: "Copy code" }));
    expect(writeText).toHaveBeenCalledWith(code.replace(" ", ""));
    await user.click(within(handout).getByRole("button", { name: "Print handout" }));
    expect(window.print).toHaveBeenCalled();
    const row = screen.getByRole("row", { name: new RegExp(code) });
    expect(row).toHaveTextContent("Unused");
    await user.click(within(row).getByRole("button", { name: `Expire ${code}` }));
    await user.click(within(row).getByRole("button", { name: "Yes, expire" }));
    expect(await screen.findByText(`${code} no longer works.`, {}, T)).toBeInTheDocument();
    expect(screen.getByRole("row", { name: new RegExp(code) })).toHaveTextContent("Expired");
  });
});

describe("real endpoints", () => {
  it("list, plan and codes call the API with the right shapes", async () => {
    vi.stubEnv("VITE_USE_MOCKS", "false");
    vi.stubEnv("VITE_DEV_TOKEN", "tok");
    const calls = [];
    const detail = {
      patient: { id: "p1", firstName: "Ada", timezone: "America/Toronto", joinedAt: "2026-11-01T00:00:00+00:00" },
      reasons: [],
      emergencyContact: null,
      plan: {
        today: "2026-11-23",
        current: [
          {
            id: 5,
            exerciseId: "arm_abduction",
            target: { reps: 10 },
            minutes: 2,
            order: 0,
            startDate: "2026-11-01",
            endDate: null,
          },
        ],
        upcoming: [],
      },
      progress: {
        from: "2026-11-17",
        to: "2026-11-23",
        timezone: "America/Toronto",
        days: [],
        totals: { planned: 0, done: 0, adherence: null, activeDays: 0, unwellReports: 0 },
        byExercise: [],
        lastActivityAt: null,
      },
      recentResults: [],
      unwellReports: [],
    };
    const routes = {
      "GET /api/me": { id: "c1", role: "clinician", first_name: "Lee" },
      "GET /api/patients": {
        asOf: "2026-11-23T15:00:00+00:00",
        windowDays: 7,
        patients: [
          {
            id: "p1",
            firstName: "Ada",
            reasons: ["no_plan"],
            lastActivityAt: null,
            lastUnwellAt: null,
            last7Days: { planned: 0, done: 0, adherence: null, activeDays: 0, unwellReports: 0 },
            joinedAt: "2026-11-01T00:00:00+00:00",
            timezone: "America/Toronto",
          },
        ],
      },
      "GET /api/patients/p1?days=7": detail,
      "GET /api/patients/p1?days=28": detail,
      "PUT /api/patients/p1/plan": { startDate: "2026-11-23", items: [] },
    };
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url, init = {}) => {
        const key = `${init.method ?? "GET"} ${url}`;
        calls.push({ key, body: init.body && JSON.parse(init.body), auth: init.headers?.Authorization });
        return new Response(JSON.stringify(routes[key] ?? {}), {
          status: routes[key] ? 200 : 404,
          headers: { "Content-Type": "application/json" },
        });
      }),
    );
    const user = userEvent.setup();
    await renderApp("/clinician/patients/p1/plan");
    await h1("Change Ada’s plan");
    await user.clear(screen.getByLabelText(/^Target/));
    await user.type(screen.getByLabelText(/^Target/), "12");
    await user.click(screen.getByRole("button", { name: "Save plan" }));
    await h1("Ada");
    const put = calls.find((c) => c.key === "PUT /api/patients/p1/plan");
    expect(put.auth).toBe("Bearer tok");
    expect(put.body).toEqual({
      startDate: "2026-11-23",
      items: [
        {
          exerciseId: "arm_abduction",
          target: { reps: 12 },
          minutes: 2,
          sets: 1,
          side: null,
          position: null,
          load: null,
          restSeconds: null,
          daysOfWeek: null,
        },
      ],
    });
  });
});

describe("acknowledging unwell reports", () => {
  it("flag counts what's left; acknowledging clears it on the page and the list", async () => {
    const user = userEvent.setup();
    await start("/clinician/patients");
    await screen.findByRole("table", {}, T);
    expect(screen.getByRole("row", { name: /Margaret/ })).toHaveTextContent("Felt unwell · 1 to acknowledge");
    await user.click(screen.getByRole("link", { name: "Margaret" }));
    await h1("Margaret");
    const box = screen.getByRole("region", { name: /Felt unwell \(1\) · 1 to acknowledge/ });
    await user.click(within(box).getByRole("button", { name: /^Acknowledge the report from/ }));
    expect(await within(box).findByText(/^Acknowledged by Lee,/, {}, T)).toBeInTheDocument();
    expect(within(box).getByText(/None left to acknowledge/)).toBeInTheDocument();
    expect(within(box).queryByRole("button", { name: /Acknowledge/ })).toBeNull();
    expect(screen.getByRole("region", { name: "Felt unwell (1)" })).toBeInTheDocument();
    await user.click(screen.getByRole("link", { name: "← All patients" }));
    await screen.findByRole("table", {}, T);
    const row = screen.getByRole("row", { name: /Margaret/ });
    expect(row).not.toHaveTextContent("Felt unwell");
    expect(row).toHaveTextContent("On track");
  });

  it.each(["unwell", "possible_fall"])("real: acknowledges %s and clears its flag", async (reason) => {
    vi.stubEnv("VITE_USE_MOCKS", "false");
    vi.stubEnv("VITE_DEV_TOKEN", "tok");
    const calls = [];
    const report = {
      id: 9,
      reportedAt: "2026-11-23T14:00:00+00:00",
      exerciseId: null,
      planItemId: null,
      details: null,
      acknowledgedAt: null,
      acknowledgedBy: null,
    };
    if (reason === "possible_fall") report.details = { kind: "suspected_fall", resolution: "unanswered" };
    const detail = {
      patient: { id: "p1", firstName: "Ada", timezone: "America/Toronto", joinedAt: "2026-11-01T00:00:00+00:00" },
      reasons: [reason],
      unacknowledgedUnwell: 1,
      emergencyContact: null,
      plan: { today: "2026-11-23", current: [], upcoming: [] },
      progress: {
        from: "2026-10-27",
        to: "2026-11-23",
        timezone: "America/Toronto",
        days: [],
        totals: { planned: 0, done: 0, adherence: null, activeDays: 0, unwellReports: 1 },
        byExercise: [],
        lastActivityAt: null,
      },
      recentResults: [],
      unwellReports: [report],
    };
    const routes = {
      "GET /api/me": { id: "c1", role: "clinician", first_name: "Lee" },
      "GET /api/patients/p1?days=28": detail,
      "POST /api/patients/p1/unwell-reports/9/acknowledge": {
        report: {
          ...report,
          acknowledgedAt: "2026-11-23T15:00:00+00:00",
          acknowledgedBy: { id: "c1", firstName: "Lee" },
        },
        unacknowledgedUnwell: 0,
      },
    };
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url, init = {}) => {
        const key = `${init.method ?? "GET"} ${url}`;
        calls.push({ key, auth: init.headers?.Authorization });
        return new Response(JSON.stringify(routes[key] ?? {}), {
          status: routes[key] ? 200 : 404,
          headers: { "Content-Type": "application/json" },
        });
      }),
    );
    const user = userEvent.setup();
    await renderApp("/clinician/patients/p1");
    await h1("Ada");
    await user.click(screen.getByRole("button", { name: /^Acknowledge the report from/ }));
    expect(await screen.findByText(/^Acknowledged by Lee,/, {}, T)).toBeInTheDocument();
    expect(calls.find((c) => c.key.startsWith("POST"))).toEqual({
      key: "POST /api/patients/p1/unwell-reports/9/acknowledge",
      auth: "Bearer tok",
    });
    expect(screen.queryByText("Felt unwell", { selector: "li" })).toBeNull();
    expect(screen.queryByText("Possible fall", { selector: "li" })).toBeNull();
  });
});

describe("notes and plan history", () => {
  it("add a note: empty is refused, saved notes go on top with the author", async () => {
    const user = userEvent.setup();
    await start("/clinician/patients/00000000-0000-4000-8000-000000000011");
    await h1("Margaret");
    const notes = screen.getByRole("region", { name: "Notes" });
    expect(within(notes).getByText(/Started the Otago programme/)).toBeInTheDocument();
    await user.click(within(notes).getByRole("button", { name: "Save note" }));
    expect(within(notes).getByRole("alert")).toHaveTextContent("Write something first.");
    const box = within(notes).getByLabelText("Add a note about Margaret");
    expect(box).toHaveAccessibleDescription(/can’t be edited or deleted/);
    const text = "Phoned Margaret.\nDizzy spell passed; keep balance work short.";
    await user.type(box, text);
    expect(within(notes).getByText(`${text.length} of 2000 characters`)).toBeInTheDocument();
    await user.click(within(notes).getByRole("button", { name: "Save note" }));
    expect(await within(notes).findByText("Note saved.", {}, T)).toBeInTheDocument();
    expect(box).toHaveValue("");
    const items = within(within(notes).getByRole("list", { name: "Notes, newest first" })).getAllByRole("listitem");
    expect(items).toHaveLength(2);
    expect(items[0]).toHaveTextContent(/Lee ·.*Phoned Margaret\./);
    expect(items[1]).toHaveTextContent(/Started the Otago programme/);
  });

  it("saving a plan adds an entry to the plan history", async () => {
    const user = userEvent.setup();
    await start("/clinician/patients/00000000-0000-4000-8000-000000000011");
    await h1("Margaret");
    expect(screen.getByText("No plan changes recorded yet.")).toBeInTheDocument();
    await user.click(screen.getByRole("link", { name: "Change plan" }));
    await h1("Change Margaret’s plan");
    await user.click(screen.getByRole("button", { name: "Remove Sit to stand" }));
    await user.click(screen.getByRole("button", { name: "Save plan" }));
    await h1("Margaret");
    await user.click(screen.getByText("Plan history (1)"));
    const entry = screen.getByText(
      "Arm raises to the side: 10 times each side · Sitting down · Every day, 2 min · Side leg raises: 10 times each side · Standing, holding a support · Every day, 2 min",
    );
    expect(entry.closest("li")).toHaveTextContent(/Lee · from/);
  });

  it("real: a note is posted with the token, and a failed save keeps the text", async () => {
    vi.stubEnv("VITE_USE_MOCKS", "false");
    vi.stubEnv("VITE_DEV_TOKEN", "tok");
    const calls = [];
    const detail = {
      patient: { id: "p1", firstName: "Ada", timezone: "America/Toronto", joinedAt: "2026-11-01T00:00:00+00:00" },
      reasons: [],
      unacknowledgedUnwell: 0,
      emergencyContact: null,
      plan: { today: "2026-11-23", current: [], upcoming: [] },
      progress: {
        from: "2026-10-27",
        to: "2026-11-23",
        timezone: "America/Toronto",
        days: [],
        totals: { planned: 0, done: 0, adherence: null, activeDays: 0, unwellReports: 0 },
        byExercise: [],
        lastActivityAt: null,
      },
      recentResults: [],
      unwellReports: [],
      notes: [],
      planHistory: [],
    };
    let fail = true;
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url, init = {}) => {
        const key = `${init.method ?? "GET"} ${url}`;
        calls.push({ key, body: init.body && JSON.parse(init.body), auth: init.headers?.Authorization });
        const answer = {
          "GET /api/me": [200, { id: "c1", role: "clinician", first_name: "Lee" }],
          "GET /api/patients/p1?days=28": [200, detail],
          "POST /api/patients/p1/notes": fail
            ? [500, { error: "boom" }]
            : [
                201,
                {
                  id: 4,
                  body: "Check in Friday.",
                  createdAt: "2026-11-23T15:00:00+00:00",
                  author: { id: "c1", firstName: "Lee" },
                },
              ],
        }[key] ?? [404, {}];
        return new Response(JSON.stringify(answer[1]), {
          status: answer[0],
          headers: { "Content-Type": "application/json" },
        });
      }),
    );
    const user = userEvent.setup();
    await renderApp("/clinician/patients/p1");
    await h1("Ada");
    const box = screen.getByLabelText("Add a note about Ada");
    await user.type(box, "Check in Friday.");
    await user.click(screen.getByRole("button", { name: "Save note" }));
    expect(await screen.findByText(/Couldn’t save the note. Your text is still here/, {}, T)).toBeInTheDocument();
    expect(box).toHaveValue("Check in Friday.");
    fail = false;
    await user.click(screen.getByRole("button", { name: "Save note" }));
    expect(await screen.findByText("Note saved.", {}, T)).toBeInTheDocument();
    const post = calls.filter((c) => c.key === "POST /api/patients/p1/notes").at(-1);
    expect(post).toEqual({
      key: "POST /api/patients/p1/notes",
      body: { body: "Check in Friday." },
      auth: "Bearer tok",
    });
  });
});

describe("camera session summaries", () => {
  it("a camera result opens what was counted and what the patient was told", async () => {
    const user = userEvent.setup();
    await start("/clinician/patients/00000000-0000-4000-8000-000000000011");
    await h1("Margaret");
    const toggle = await screen.findByRole("button", { name: "Show session" }, T);
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    await user.click(toggle);
    expect(toggle).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByText(/4 reps · about 3.8 s each \(fastest 2.6 s, slowest 6.4 s\)/)).toBeInTheDocument();
    expect(screen.getByText("Lost sight of them once; counting paused until they were back.")).toBeInTheDocument();
    const told = screen.getByRole("heading", { name: "What the patient was told" }).nextElementSibling
      .nextElementSibling;
    expect(within(told).getAllByRole("listitem")[0]).toHaveTextContent("0:00GoodNow begin");
    expect(within(told).getAllByRole("listitem")[3]).toHaveTextContent(
      "0:07AdjustI can’t see you. Step back into view.",
    );
    expect(screen.getByText(/Joint positions were uploaded for measuring/)).toBeInTheDocument();
    await user.click(toggle);
    expect(screen.queryByText("What the patient was told")).not.toBeInTheDocument();
  });
});
