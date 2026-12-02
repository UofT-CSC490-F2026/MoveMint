// Bulk reminders from the patient list: select, see who's skipped and why, confirm, see what happened.
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { renderApp } from "./renderApp.jsx";

const T = { timeout: 5000 };
async function start() {
  await renderApp("/clinician/patients", { account: "mock-lee" });
  await screen.findByRole("table", {}, T);
}

describe("bulk reminders", () => {
  it("select all, check who is skipped and why, send, and the same patients are skipped the second time", async () => {
    const user = userEvent.setup();
    await start();
    expect(screen.queryByRole("button", { name: "Send reminder…" })).not.toBeInTheDocument();
    await user.click(screen.getByRole("checkbox", { name: "Select all patients" }));
    expect(screen.getByText("6 patients selected")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Send reminder…" }));

    const check = await screen.findByRole("group", { name: "Send a reminder to 3 patients now?" }, T);
    expect(check).toHaveFocus();
    const will = within(check).getByRole("heading", { name: "Will get one (3)" }).nextElementSibling;
    expect(
      within(will)
        .getAllByRole("listitem")
        .map((li) => li.textContent),
    ).toEqual(["Margaret, by email", "Harold, by email", "Priya, by email"]);
    const wont = within(check).getByRole("heading", { name: "Won’t get one (3)" }).nextElementSibling;
    expect(
      within(wont)
        .getAllByRole("listitem")
        .map((li) => li.textContent),
    ).toEqual([
      "Ruth: hasn’t set up a daily reminder",
      "Walter: hasn’t set up a daily reminder",
      "Joan: nothing left to do today (a rest day, all done, or waiting for a first session)",
    ]);

    await user.click(within(check).getByRole("button", { name: "Yes, send 3 reminders" }));
    const done = await screen.findByRole("status", {}, T);
    expect(done).toHaveTextContent("Sent 3 reminders.");
    expect(done).toHaveTextContent("Each reminder is in that patient’s access history.");
    await user.click(within(done).getByRole("button", { name: "Done" }));
    expect(screen.queryByText(/selected$/)).not.toBeInTheDocument(); // selection cleared

    await user.click(screen.getByRole("checkbox", { name: "Select Margaret" }));
    await user.click(screen.getByRole("button", { name: "Send reminder…" }));
    const again = await screen.findByRole("group", { name: "None of these patients can get a reminder now." }, T);
    expect(again).toHaveTextContent("Margaret: already had a reminder today");
    expect(within(again).queryByRole("button", { name: /Yes, send/ })).not.toBeInTheDocument();
    await user.click(within(again).getByRole("button", { name: "Close" }));
    expect(screen.getByText("1 patient selected")).toBeInTheDocument();
  });

  it("select all only takes the patients shown; cancel sends nothing", async () => {
    const user = userEvent.setup();
    await start();
    await user.type(screen.getByLabelText("Find a patient"), "pri");
    await user.click(screen.getByRole("checkbox", { name: "Select all patients shown" }));
    expect(screen.getByText("1 patient selected")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Send reminder…" }));
    const check = await screen.findByRole("group", { name: "Send a reminder to 1 patient now?" }, T);
    await user.click(within(check).getByRole("button", { name: "Cancel" }));
    await user.clear(screen.getByLabelText("Find a patient"));
    expect(screen.getByRole("checkbox", { name: "Select all patients" })).toHaveProperty("indeterminate", true);
    await user.click(screen.getByRole("button", { name: "Clear selection" }));
    expect(screen.getByRole("checkbox", { name: "Select Priya" })).not.toBeChecked();
  });

  it("calls the API, says when sending is off, and keeps failures selected to try again", async () => {
    vi.stubEnv("VITE_USE_MOCKS", "false");
    vi.stubEnv("VITE_DEV_TOKEN", "tok");
    const ada = {
      id: "p1",
      firstName: "Ada",
      reasons: [],
      lastActivityAt: null,
      lastUnwellAt: null,
      status: "active",
      last7Days: { planned: 0, done: 0, adherence: null, activeDays: 0, unwellReports: 0 },
      joinedAt: "2026-11-01T00:00:00+00:00",
      timezone: "America/Toronto",
    };
    const routes = {
      "GET /api/me": { id: "c1", role: "clinician", first_name: "Lee" },
      "GET /api/patients": {
        asOf: "2026-11-23T15:00:00+00:00",
        windowDays: 7,
        patients: [ada, { ...ada, id: "p2", firstName: "Bo" }],
      },
      "POST /api/reminders/bulk/preview": {
        notifyMode: "off",
        skipped: [],
        willSend: [
          { id: "p1", firstName: "Ada", channel: "sms", exercises: 2, minutes: 5 },
          { id: "p2", firstName: "Bo", channel: "email", exercises: 2, minutes: 5 },
        ],
      },
      "POST /api/reminders/bulk": {
        notifyMode: "aws",
        skipped: [],
        counts: { sent: 1, failed: 1, not_sent: 0, skipped: 0 },
        results: [
          { id: "p1", firstName: "Ada", channel: "sms", outcome: "sent" },
          { id: "p2", firstName: "Bo", channel: "email", outcome: "failed" },
        ],
      },
    };
    const calls = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url, init = {}) => {
        const key = `${init.method ?? "GET"} ${url}`;
        calls.push({ key, body: init.body && JSON.parse(init.body) });
        return new Response(JSON.stringify(routes[key] ?? {}), {
          status: routes[key] ? 200 : 404,
          headers: { "Content-Type": "application/json" },
        });
      }),
    );
    const user = userEvent.setup();
    await start();
    await user.click(screen.getByRole("checkbox", { name: "Select all patients" }));
    await user.click(screen.getByRole("button", { name: "Send reminder…" }));
    const check = await screen.findByRole("group", { name: "Send a reminder to 2 patients now?" }, T);
    expect(check).toHaveTextContent("Sending is turned off on this server");
    await user.click(within(check).getByRole("button", { name: "Yes, send 2 reminders" }));
    const done = await screen.findByRole("status", {}, T);
    expect(done).toHaveTextContent("Sent 1 reminder. Couldn’t send 1 reminder.");
    expect(done).toHaveTextContent("Not delivered: Bo.");
    expect(calls.filter((c) => c.key.startsWith("POST")).map((c) => [c.key, c.body])).toEqual([
      ["POST /api/reminders/bulk/preview", { patientIds: ["p1", "p2"] }],
      ["POST /api/reminders/bulk", { patientIds: ["p1", "p2"] }],
    ]);
    await user.click(within(done).getByRole("button", { name: "Done" }));
    expect(screen.getByText("1 patient selected")).toBeInTheDocument();
    expect(screen.getByRole("checkbox", { name: "Select Bo" })).toBeChecked();
  });
});
