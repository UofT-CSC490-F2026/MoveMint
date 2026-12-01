// A patient's programme: pause, discharge and move to another clinician, and what the patient sees.
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { renderApp } from "./renderApp.jsx";

const T = { timeout: 5000 };
const MARGARET = "00000000-0000-4000-8000-000000000011";

async function show(path, account) {
  return renderApp(path, { account: account });
}
const h1 = (name) => screen.findByRole("heading", { level: 1, name }, T);

describe("programme", () => {
  it("pause with a reason, shown in the list; then resume", async () => {
    const user = userEvent.setup();
    await show(`/clinician/patients/${MARGARET}`, "mock-lee");
    await h1("Margaret");
    const section = screen.getByRole("region", { name: "Programme" });
    expect(section).toHaveTextContent("Active: doing their exercises at home.");
    await user.click(within(section).getByRole("button", { name: "Pause programme" }));
    await user.type(within(section).getByLabelText(/Reason/), "Hospital stay");
    await user.click(within(section).getByRole("button", { name: "Yes, pause" }));
    expect(await within(section).findByText(/Paused: no exercises or reminders/, {}, T)).toBeInTheDocument();
    expect(section).toHaveTextContent("Reason: “Hospital stay”");
    await user.click(within(section).getByRole("button", { name: "Resume programme" }));
    await user.click(within(section).getByRole("button", { name: "Yes, resume" }));
    expect(await within(section).findByText(/Active:/, {}, T)).toBeInTheDocument();
  });

  it("discharged patients are marked in the list", async () => {
    const user = userEvent.setup();
    await show(`/clinician/patients/${MARGARET}`, "mock-lee");
    await h1("Margaret");
    const section = screen.getByRole("region", { name: "Programme" });
    await user.click(within(section).getByRole("button", { name: "Discharge" }));
    await user.click(within(section).getByRole("button", { name: "Yes, discharge" }));
    await within(section).findByText(/Discharged: finished/, {}, T);
    await user.click(screen.getByRole("link", { name: /All patients/ }));
    await screen.findByRole("table", {}, T);
    const row = screen.getByRole("row", { name: /Margaret/ });
    expect(row).toHaveTextContent("Discharged");
  });

  it("moving a patient to another clinician takes them off the list", async () => {
    const user = userEvent.setup();
    await show(`/clinician/patients/${MARGARET}`, "mock-lee");
    await h1("Margaret");
    const section = screen.getByRole("region", { name: "Programme" });
    await user.click(within(section).getByRole("button", { name: "Move to another clinician" }));
    expect(await within(section).findByRole("option", { name: "Priya" }, T)).toBeInTheDocument();
    await user.click(within(section).getByRole("button", { name: "Yes, move" }));
    expect(await screen.findByText("Margaret is now Priya’s patient.", {}, T)).toBeInTheDocument();
    await screen.findByRole("table", {}, T);
    expect(screen.queryByRole("row", { name: /Margaret/ })).toBeNull();
  });

  it("a paused patient's Today says why and offers nothing to start", async () => {
    vi.stubEnv("VITE_USE_MOCKS", "false");
    vi.stubEnv("VITE_DEV_TOKEN", "tok");
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url) => {
        const body =
          url === "/api/me"
            ? { id: "u1", role: "patient", first_name: "Ada", display: { textSize: null, contrast: null } }
            : {
                date: "2026-11-25",
                timezone: "America/Toronto",
                patient: { firstName: "Ada" },
                plan: [],
                programme: {
                  status: "paused",
                  message: "Your programme is paused. Your care team will let you know when to start again.",
                },
              };
        return new Response(JSON.stringify(body), { status: 200 });
      }),
    );
    await show("/");
    expect(await screen.findByRole("heading", { name: "Your programme is paused" }, T)).toBeInTheDocument();
    expect(screen.getByText(/Your care team will let you know when to start again/)).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /Start:/ })).toBeNull();
    expect(screen.queryByText(/No exercises today/)).toBeNull();
  });
});
