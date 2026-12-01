// Settings: name and email for everyone, time zone for clinicians too. Mock mode, then the real calls
// (the backend for name and time zone, Cognito for email).
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { renderApp } from "./renderApp.jsx";

const T = { timeout: 5000 };
async function show(path, account) {
  return renderApp(path, { account: account });
}
const region = (name) => screen.findByRole("region", { name }, T);

describe("name", () => {
  it("changes everywhere at once", async () => {
    const user = userEvent.setup();
    await show("/settings", "mock-margaret");
    const section = await region("Your name");
    expect(within(section).getByText("Margaret")).toBeInTheDocument();
    await user.click(within(section).getByRole("button", { name: "Change name" }));
    const field = within(section).getByLabelText("Your first name");
    expect(field).toHaveFocus();
    await user.clear(field);
    await user.click(within(section).getByRole("button", { name: "Save name" }));
    expect(within(section).getByText("Type your first name.")).toBeInTheDocument();
    await user.type(field, "  Maggie ");
    await user.click(within(section).getByRole("button", { name: "Save name" }));
    expect(await within(section).findByText("Saved. We’ll call you Maggie.", {}, T)).toBeInTheDocument();
    expect(screen.getByText(/You are signed in as Maggie/)).toBeInTheDocument();
  });
});

describe("email", () => {
  it("asks for the new email, then the code sent to it; nothing changes before", async () => {
    const user = userEvent.setup();
    await show("/settings", "mock-margaret");
    const section = await region("Your email");
    await user.click(within(section).getByRole("button", { name: "Change email" }));
    const field = within(section).getByLabelText("New email");
    expect(field).toHaveFocus();
    await user.type(field, "maggie@example");
    await user.click(within(section).getByRole("button", { name: "Send me a code" }));
    expect(within(section).getByText("Type a full email address, like name@example.com.")).toBeInTheDocument();
    await user.clear(field);
    await user.type(field, "lee@example.com"); // the clinician's
    await user.click(within(section).getByRole("button", { name: "Send me a code" }));
    expect(await within(section).findByText(/Another account already uses this email/, {}, T)).toBeInTheDocument();
    await user.clear(field);
    await user.type(field, "maggie@example.com");
    await user.click(within(section).getByRole("button", { name: "Send me a code" }));
    expect(await within(section).findByText(/Step 2 of 2/, {}, T)).toBeInTheDocument();
    expect(within(section).getByText(/you still sign in with your old email/)).toBeInTheDocument();
    const { loadMockAccounts } = await import("@/mocks/accountStore.js");
    expect(loadMockAccounts().accounts["margaret@example.com"]).toBeDefined(); // not yet
    await user.type(within(section).getByLabelText("Code from the email"), "12");
    await user.click(within(section).getByRole("button", { name: "Change my email" }));
    expect(within(section).getByText("The code in the email has 6 numbers.")).toBeInTheDocument();
    await user.type(within(section).getByLabelText("Code from the email"), "3456");
    await user.click(within(section).getByRole("button", { name: "Change my email" }));
    expect(
      await within(section).findByText(
        "Done. Sign in with maggie@example.com from now on. Your sign-in codes will go there.",
        {},
        T,
      ),
    ).toBeInTheDocument();
    expect(within(section).getByText("maggie@example.com")).toBeInTheDocument();
    expect(loadMockAccounts().accounts["maggie@example.com"]).toBeDefined();
    expect(loadMockAccounts().accounts["margaret@example.com"]).toBeUndefined();
  });

  it("clinicians are told it isn't where alerts go", async () => {
    await show("/settings", "mock-lee");
    expect(
      await within(await region("Your email")).findByText(/isn’t where unwell alerts go/, {}, T),
    ).toBeInTheDocument();
  });

  it("Cognito: UpdateUserAttributes, then VerifyUserAttribute; resend; a taken email said plainly", async () => {
    vi.stubEnv("VITE_USE_MOCKS", "false");
    vi.stubEnv("VITE_COGNITO_REGION", "ca-central-1");
    vi.stubEnv("VITE_COGNITO_CLIENT_ID", "client-1");
    sessionStorage.setItem(
      "movemint.auth",
      JSON.stringify({
        accessToken: "at",
        refreshToken: "rt",
        expiresAt: Date.now() + 3600_000,
        email: "ada@example.com",
      }),
    );
    const calls = [];
    const replies = {
      UpdateUserAttributes: [
        [400, { __type: "AliasExistsException" }],
        [200, {}],
      ],
      VerifyUserAttribute: [
        [400, { __type: "CodeMismatchException" }],
        [200, {}],
      ],
      GetUserAttributeVerificationCode: [[200, {}]],
    };
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url, init = {}) => {
        if (url === "/api/me")
          return new Response(JSON.stringify({ id: "u1", role: "patient", first_name: "Ada" }), { status: 200 });
        if (url.startsWith("/api/")) return new Response("{}", { status: 200 });
        const action = init.headers["X-Amz-Target"].split(".").pop();
        calls.push({ action, body: JSON.parse(init.body) });
        const [status, body] = replies[action].shift();
        return new Response(JSON.stringify(body), { status });
      }),
    );
    const user = userEvent.setup();
    await show("/settings");
    const section = await region("Your email");
    expect(within(section).getByText("ada@example.com")).toBeInTheDocument();
    await user.click(within(section).getByRole("button", { name: "Change email" }));
    await user.type(within(section).getByLabelText("New email"), "Ada.New@Example.com");
    await user.click(within(section).getByRole("button", { name: "Send me a code" }));
    expect(await within(section).findByText(/Another account already uses this email/, {}, T)).toBeInTheDocument();
    await user.click(within(section).getByRole("button", { name: "Send me a code" }));
    await within(section).findByText(/Step 2 of 2/, {}, T);
    await user.click(within(section).getByRole("button", { name: "Send the code again" }));
    await user.type(within(section).getByLabelText("Code from the email"), "111111");
    await user.click(within(section).getByRole("button", { name: "Change my email" }));
    expect(await within(section).findByText(/That code didn't match/, {}, T)).toBeInTheDocument();
    await user.click(within(section).getByRole("button", { name: "Change my email" }));
    expect(
      await within(section).findByText(
        "Done. Sign in with ada.new@example.com from now on. Your sign-in codes will go there.",
        {},
        T,
      ),
    ).toBeInTheDocument();
    expect(calls.map((c) => c.action)).toEqual([
      "UpdateUserAttributes",
      "UpdateUserAttributes",
      "GetUserAttributeVerificationCode",
      "VerifyUserAttribute",
      "VerifyUserAttribute",
    ]);
    expect(calls[1].body).toEqual({
      AccessToken: "at",
      UserAttributes: [{ Name: "email", Value: "ada.new@example.com" }],
    });
    expect(calls[4].body).toEqual({ AccessToken: "at", AttributeName: "email", Code: "111111" });
    expect(JSON.parse(sessionStorage.getItem("movemint.auth")).email).toBe("ada.new@example.com");
  });
});

describe("clinician time zone", () => {
  it("says what it's for and saves it", async () => {
    const user = userEvent.setup();
    await show("/settings", "mock-lee");
    const section = await region("Your time zone");
    expect(await within(section).findByText(/Times in your alert emails are in/, {}, T)).toBeInTheDocument();
    await user.click(within(section).getByRole("button", { name: "Change time zone" }));
    await user.selectOptions(within(section).getByLabelText("Choose your time zone"), "America/Halifax");
    await user.click(within(section).getByRole("button", { name: "Save" }));
    expect(
      await within(section).findByText("Saved. Your alert emails now use Atlantic time.", {}, T),
    ).toBeInTheDocument();
  });

  it("real: GET and PUT /api/me/timezone, and PUT /api/me/name", async () => {
    vi.stubEnv("VITE_USE_MOCKS", "false");
    vi.stubEnv("VITE_DEV_TOKEN", "tok");
    const calls = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url, init = {}) => {
        calls.push({ key: `${init.method ?? "GET"} ${url}`, body: init.body && JSON.parse(init.body) });
        const reply =
          url === "/api/me/name"
            ? { id: "c1", role: "clinician", first_name: "Leigh" }
            : { timezone: "America/Regina" };
        return new Response(JSON.stringify(reply), { status: 200 });
      }),
    );
    const { getTimeZone, setMyName, setTimeZone } = await import("@/api/index.js");
    expect(await getTimeZone()).toBe("America/Regina");
    await setTimeZone("America/Regina");
    await setMyName("Leigh");
    expect(calls).toEqual([
      { key: "GET /api/me/timezone", body: undefined },
      { key: "PUT /api/me/timezone", body: { timezone: "America/Regina" } },
      { key: "PUT /api/me/name", body: { firstName: "Leigh" } },
    ]);
  });
});
