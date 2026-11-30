// The privacy and programme screens: access history, reminders, trends, pause / discharge / move,
// download and delete, and display settings that follow the account.
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";

const T = { timeout: 5000 };
const MARGARET = "00000000-0000-4000-8000-000000000011";

async function show(path, account) {
  if (account) sessionStorage.setItem("movemint.auth", JSON.stringify({ accessToken: `mock:${account}` }));
  const { default: App } = await import("../src/App.jsx");
  const { AuthProvider } = await import("../src/auth/AuthContext.jsx");
  return render(<MemoryRouter initialEntries={[path]}><AuthProvider><App /></AuthProvider></MemoryRouter>);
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

describe("daily reminder", () => {
  it("off at first; on with a time and an email; says what it will do; no text option while texts are off", async () => {
    const user = userEvent.setup();
    await show("/settings", "mock-margaret");
    const section = await screen.findByRole("region", { name: "Daily reminder" }, T);
    await within(section).findByText(/one message a day/, {}, T);
    await user.click(within(section).getByRole("checkbox", { name: "Send me a daily reminder" }));
    expect(within(section).queryByRole("radio", { name: "By text message" })).not.toBeInTheDocument();
    await user.selectOptions(within(section).getByLabelText("At what time?"), "09:30");
    await user.type(within(section).getByLabelText("Your email"), "margaret@example");
    await user.click(within(section).getByRole("button", { name: "Save reminder" }));
    expect(within(section).getByText("Type an email address, like name@example.com.")).toBeInTheDocument();
    await user.type(within(section).getByLabelText("Your email"), ".com");
    await user.click(within(section).getByRole("button", { name: "Save reminder" }));
    expect(await within(section).findByText("We remind you at 9:30 a.m. by email to margaret@example.com.", {}, T)).toBeInTheDocument();
    expect(within(section).getByText("Saved. Your reminder is on.")).toBeInTheDocument();
  });

  it("a text reminder saved before texts were turned off asks for an email", async () => {
    sessionStorage.setItem("movemint.mock.reminder", JSON.stringify(
      { enabled: true, time: "09:00", channel: "sms", destination: "+14165550142" }));
    await show("/settings", "mock-margaret");
    const section = await screen.findByRole("region", { name: "Daily reminder" }, T);
    expect(await within(section).findByText(/we can’t send texts now/, {}, T)).toBeInTheDocument();
    expect(within(section).getByLabelText("Your email")).toHaveValue("");
  });
});

describe("trends", () => {
  it("each patient's week compared with the week before, in words", async () => {
    await show("/clinician/patients", "mock-lee");
    await h1("Your Patients");
    await screen.findByRole("table", {}, T);
    expect(screen.getByRole("row", { name: /Margaret/ })).toHaveTextContent("Up from 62%");
    expect(screen.getByRole("row", { name: /Harold/ })).toHaveTextContent("Down from 71%");
    expect(screen.getByRole("row", { name: /Joan/ })).toHaveTextContent("Same as last week");
    expect(screen.getByRole("row", { name: /Walter/ })).not.toHaveTextContent(/from|Same as/);
  });
});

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
    vi.stubGlobal("fetch", vi.fn(async (url) => {
      const body = url === "/api/me" ? { id: "u1", role: "patient", first_name: "Ada", display: { textSize: null, contrast: null } }
        : { date: "2026-11-25", timezone: "America/Toronto", patient: { firstName: "Ada" }, plan: [],
          programme: { status: "paused", message: "Your programme is paused. Your care team will let you know when to start again." } };
      return new Response(JSON.stringify(body), { status: 200 });
    }));
    await show("/");
    expect(await screen.findByRole("heading", { name: "Your programme is paused" }, T)).toBeInTheDocument();
    expect(screen.getByText(/Your care team will let you know when to start again/)).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /Start:/ })).toBeNull();
    expect(screen.queryByText(/No exercises today/)).toBeNull();
  });
});

describe("your information", () => {
  it("downloads a file with everything", async () => {
    const user = userEvent.setup();
    URL.createObjectURL = vi.fn(() => "blob:x");
    URL.revokeObjectURL = vi.fn();
    const clicked = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
    await show("/settings", "mock-margaret");
    await user.click(await screen.findByRole("button", { name: "Download my information" }, T));
    expect(await screen.findByText(/Downloaded. Look in your Downloads folder/, {}, T)).toBeInTheDocument();
    expect(clicked).toHaveBeenCalled();
    const blob = URL.createObjectURL.mock.calls[0][0];
    expect(JSON.parse(await blob.text())).toMatchObject({ account: { firstName: "Margaret" } });
  });

  it("deleting asks for a tick, then deletes the account and the login", async () => {
    const user = userEvent.setup();
    await show("/settings", "mock-margaret");
    await user.click(await screen.findByRole("link", { name: "Delete my account" }, T));
    await h1("Delete your account");
    await user.click(screen.getByRole("button", { name: "Delete my account" }));
    expect(screen.getByText("Tick the box first, to show you understand.")).toBeInTheDocument();
    await user.click(screen.getByRole("checkbox", { name: /I understand/ }));
    await user.click(screen.getByRole("button", { name: "Delete my account" }));
    expect(await screen.findByText("Your account and information were deleted. Thank you for using MoveMint.", {}, T))
      .toBeInTheDocument();
    const { loadMockAccounts } = await import("../src/mocks/accountStore.js");
    expect(loadMockAccounts().accounts["margaret@example.com"]).toBeUndefined();
  });

  it("real: DELETE /api/me first, then Cognito DeleteUser with their token; nothing more if the first fails", async () => {
    vi.stubEnv("VITE_USE_MOCKS", "false");
    vi.stubEnv("VITE_COGNITO_REGION", "ca-central-1");
    vi.stubEnv("VITE_COGNITO_CLIENT_ID", "client-1");
    sessionStorage.setItem("movemint.auth", JSON.stringify({ accessToken: "at", refreshToken: "rt",
      expiresAt: Date.now() + 3600_000, email: "ada@example.com" }));
    const calls = [];
    let deleteFails = true;
    vi.stubGlobal("fetch", vi.fn(async (url, init = {}) => {
      calls.push({ url, method: init.method ?? "GET", target: init.headers?.["X-Amz-Target"], body: init.body && JSON.parse(init.body) });
      if (url === "/api/me" && init.method === "DELETE") {
        return deleteFails ? new Response("{}", { status: 500 }) : new Response(JSON.stringify({ deleted: true }), { status: 200 });
      }
      if (url === "/api/me") return new Response(JSON.stringify({ id: "u1", role: "patient", first_name: "Ada" }), { status: 200 });
      return new Response("{}", { status: 200 });
    }));
    const user = userEvent.setup();
    await show("/settings/delete");
    await h1("Delete your account");
    await user.click(screen.getByRole("checkbox", { name: /I understand/ }));
    await user.click(screen.getByRole("button", { name: "Delete my account" }));
    expect(await screen.findByText(/Nothing was deleted/, {}, T)).toBeInTheDocument();
    expect(calls.some((c) => c.target?.endsWith("DeleteUser"))).toBe(false);
    deleteFails = false;
    await user.click(screen.getByRole("button", { name: "Delete my account" }));
    await screen.findByText(/Your account and information were deleted/, {}, T);
    const removal = calls.find((c) => c.target?.endsWith("DeleteUser"));
    expect(removal.body).toEqual({ AccessToken: "at" });
    expect(calls.find((c) => c.method === "DELETE").body).toEqual({ confirm: "DELETE" });
  });
});

describe("display settings follow the account", () => {
  it("the account's choices apply at sign-in, and changes are saved to it", async () => {
    vi.stubEnv("VITE_USE_MOCKS", "false");
    vi.stubEnv("VITE_DEV_TOKEN", "tok");
    localStorage.clear();
    const puts = [];
    vi.stubGlobal("fetch", vi.fn(async (url, init = {}) => {
      if (url === "/api/me/display") {
        puts.push(JSON.parse(init.body));
        return new Response(init.body, { status: 200 });
      }
      if (url === "/api/me") {
        return new Response(JSON.stringify({ id: "u1", role: "patient", first_name: "Ada",
          display: { textSize: "largest", contrast: "high", captions: false } }), { status: 200 });
      }
      return new Response(JSON.stringify(url === "/api/me/emergency-contact" ? null : {}), { status: 200 });
    }));
    const user = userEvent.setup();
    await show("/settings");
    await h1("Settings");
    expect(document.documentElement.dataset.textSize).toBe("largest");
    expect(document.documentElement.dataset.contrast).toBe("high");
    expect(screen.getByRole("radio", { name: /^Hide/ })).toBeChecked(); // words on screen follow them too
    expect(screen.getByText(/saved to your account, so they follow you/)).toBeInTheDocument();
    await user.click(screen.getByRole("radio", { name: /^Large$/ }));
    expect(puts.at(-1)).toEqual({ textSize: "large", contrast: "high", captions: false });
    await user.click(screen.getByRole("radio", { name: /^Show/ }));
    expect(puts.at(-1)).toEqual({ textSize: "large", contrast: "high", captions: true });
    expect(screen.getByText("Words on screen: Show.")).toBeInTheDocument();
    localStorage.clear();
    delete document.documentElement.dataset.textSize;
    delete document.documentElement.dataset.contrast;
  });
});
