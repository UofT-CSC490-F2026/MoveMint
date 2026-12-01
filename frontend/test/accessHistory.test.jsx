// Access history: who looked at or changed a patient's record, for clinicians and for the patient.
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { renderApp } from "./renderApp.jsx";

const T = { timeout: 5000 };
const MARGARET = "00000000-0000-4000-8000-000000000011";

async function show(path, account) {
  return renderApp(path, { account: account });
}
const h1 = (name) => screen.findByRole("heading", { level: 1, name }, T);

describe("access history", () => {
  it("clinicians open it on demand; opening it shows up in it", async () => {
    const user = userEvent.setup();
    await show(`/clinician/patients/${MARGARET}`, "mock-lee");
    await h1("Margaret");
    await user.click(screen.getByRole("button", { name: "Show access history" }));
    const table = await screen.findByRole("table", { name: /Access history/ }, T);
    const rows = within(table).getAllByRole("row");
    expect(rows[1]).toHaveTextContent("Lee (clinician)Looked at the access history");
    expect(within(table).getByText("Margaret (patient)")).toBeInTheDocument();
  });

  it("patients see who looked, in their own words", async () => {
    const user = userEvent.setup();
    await show("/settings", "mock-margaret");
    await user.click(await screen.findByRole("link", { name: "Who has seen your information" }, T));
    await h1("Who has seen your information");
    expect(await screen.findByText(/looked at your exercises and progress/, {}, T)).toBeInTheDocument();
    expect(screen.getAllByText("Lee, your clinician,")[0]).toBeInTheDocument();
    expect(screen.getByText("You")).toBeInTheDocument();
    expect(screen.getByText(/changed your emergency contact/)).toBeInTheDocument();
  });
});
