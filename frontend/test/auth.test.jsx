// Sign-in, joining with a referral code, the idle timeout, and the real-API sign-in paths.
import { act, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { renderApp } from "./renderApp.jsx";

async function start(path = "/") {
  return renderApp(path);
}
const heading = (name) => screen.findByRole("heading", { level: 1, name }, { timeout: 5000 });

/** Email, then the code from the email (mock mode: any 6 digits). */
async function signIn(user, email) {
  await user.click(await screen.findByRole("link", { name: /^sign in/i }));
  await user.type(screen.getByLabelText("Email"), email);
  await user.click(screen.getByRole("button", { name: "Email me a code" }));
  await user.type(await screen.findByLabelText("Code from the email", {}, { timeout: 5000 }), "123456");
  await user.click(screen.getByRole("button", { name: "Sign in" }));
}

describe("mock mode", () => {
  it("starts signed out on Welcome, with no main nav", async () => {
    await start("/progress");
    await heading("Welcome to MoveMint");
    expect(screen.queryByRole("navigation", { name: "Main" })).toBeNull();
    expect(screen.getByRole("link", { name: /help/i })).toBeInTheDocument();
  });

  it("signs Margaret in and greets her on Today", async () => {
    const user = userEvent.setup();
    await start();
    await heading("Welcome to MoveMint");
    await signIn(user, "margaret@example.com");
    expect(await heading(/Margaret/)).toBeInTheDocument();
    expect(screen.getAllByRole("navigation", { name: "Main" }).length).toBeGreaterThan(0);
  });

  it("explains an empty email next to it and focuses it; there is no password", async () => {
    const user = userEvent.setup();
    await start("/sign-in");
    await user.click(await screen.findByRole("button", { name: "Email me a code" }));
    const email = screen.getByLabelText("Email");
    expect(email).toHaveFocus();
    expect(email).toHaveAttribute("aria-invalid", "true");
    expect(email).toHaveAccessibleDescription("Type your email.");
    expect(screen.queryByLabelText("Password")).toBeNull();
    expect(screen.queryByRole("link", { name: /forgot/i })).toBeNull();
  });

  it("an email without an account isn't revealed: the code just doesn't match", async () => {
    const user = userEvent.setup();
    await start("/sign-in");
    await user.type(await screen.findByLabelText("Email", {}, { timeout: 5000 }), "nobody@example.com");
    await user.click(screen.getByRole("button", { name: "Email me a code" }));
    expect(await heading("Check your email")).toHaveFocus();
    expect(screen.getByText("nobody@example.com")).toBeInTheDocument();
    const code = screen.getByLabelText("Code from the email");
    await user.click(screen.getByRole("button", { name: "Sign in" }));
    expect(code).toHaveAccessibleDescription(/8 numbers/);
    await user.type(code, "123456");
    await user.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByText(/didn't match/, {}, { timeout: 5000 })).toBeInTheDocument();
    expect(code).toHaveFocus();
  });

  it("the code step can send a new code or go back to change the email", async () => {
    const user = userEvent.setup();
    await start("/sign-in");
    await user.type(await screen.findByLabelText("Email", {}, { timeout: 5000 }), "margaret@example.com");
    await user.click(screen.getByRole("button", { name: "Email me a code" }));
    await heading("Check your email");
    await user.click(screen.getByRole("button", { name: "Send a new code" }));
    expect(
      await screen.findByText(/We sent a new code to margaret@example.com/, {}, { timeout: 5000 }),
    ).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Use a different email" }));
    expect(await heading("Welcome back")).toBeInTheDocument();
    expect(screen.getByLabelText("Email")).toHaveValue("margaret@example.com");
  });

  it("the old forgot-password address goes to Sign in", async () => {
    await start("/forgot-password");
    expect(await heading("Welcome back")).toBeInTheDocument();
  });

  it("new patient joins in 5 steps, with no password, and lands on Today", async () => {
    const user = userEvent.setup();
    await start();
    await user.click(await screen.findByRole("link", { name: "I have a code from my care team" }));
    expect(await heading("Enter your code")).toHaveFocus();
    expect(screen.getByText(/Step 1 of 5/)).toBeInTheDocument();
    await user.type(screen.getByLabelText("Code from your care team"), "abc");
    await user.click(screen.getByRole("button", { name: /continue/i }));
    expect(screen.getByLabelText("Code from your care team")).toHaveAccessibleDescription(/8 letters and numbers/);
    await user.clear(screen.getByLabelText("Code from your care team"));
    await user.type(screen.getByLabelText("Code from your care team"), "demo-2026");
    await user.click(screen.getByRole("button", { name: /continue/i }));
    await heading("What should we call you?");
    expect(screen.getByText(/Step 2 of 5/)).toBeInTheDocument();
    await user.type(screen.getByLabelText("Your first name"), "Grace");
    await user.click(screen.getByRole("button", { name: /continue/i }));
    expect(await heading("What year were you born?")).toHaveFocus();
    const born = screen.getByLabelText("Year you were born");
    expect(born).toHaveAttribute("inputmode", "numeric");
    await user.type(born, "48");
    await user.click(screen.getByRole("button", { name: /continue/i }));
    expect(born).toHaveAccessibleDescription(/4 numbers, like 1948/);
    await user.clear(born);
    await user.type(born, String(new Date().getFullYear() - 10));
    await user.click(screen.getByRole("button", { name: /continue/i }));
    expect(born).toHaveAccessibleDescription(/MoveMint is for adults/);
    await user.clear(born);
    await user.type(born, "1948");
    await user.click(screen.getByRole("button", { name: /continue/i }));
    await heading("What is your email?");
    await user.type(screen.getByLabelText("Email"), "grace@example.com");
    await user.click(screen.getByRole("button", { name: /email me a code/i }));
    await heading("Check your email");
    expect(screen.getByText(/Step 5 of 5/)).toBeInTheDocument();
    expect(screen.queryByLabelText("Password")).toBeNull();
    await user.type(screen.getByLabelText("Code from the email"), "123456");
    await user.click(screen.getByRole("button", { name: /make my account/i }));
    // One code: it makes the account and signs them in.
    expect(await heading(/Grace/)).toBeInTheDocument();
  });

  it("browser Back goes to the previous step and keeps what was typed", async () => {
    const user = userEvent.setup();
    await start("/join");
    await user.type(await screen.findByLabelText("Code from your care team", {}, { timeout: 5000 }), "DEMO2026");
    await user.click(screen.getByRole("button", { name: /continue/i }));
    await heading("What should we call you?");
    await user.click(screen.getByRole("button", { name: "Back" }));
    await heading("Enter your code");
    expect(screen.getByLabelText("Code from your care team")).toHaveValue("DEMO2026");
  });

  it("a used code sends them back to the code step, then skips the account steps", async () => {
    const user = userEvent.setup();
    await start("/join");
    await user.type(await screen.findByLabelText("Code from your care team", {}, { timeout: 5000 }), "USED2026");
    await user.click(screen.getByRole("button", { name: /continue/i }));
    await user.type(await screen.findByLabelText("Your first name", {}, { timeout: 5000 }), "Bo");
    await user.click(screen.getByRole("button", { name: /continue/i }));
    await user.type(await screen.findByLabelText("Year you were born", {}, { timeout: 5000 }), "1950");
    await user.click(screen.getByRole("button", { name: /continue/i }));
    await user.type(await screen.findByLabelText("Email", {}, { timeout: 5000 }), "bo@example.com");
    await user.click(screen.getByRole("button", { name: /email me a code/i }));
    await user.type(await screen.findByLabelText("Code from the email", {}, { timeout: 5000 }), "000000");
    await user.click(screen.getByRole("button", { name: /make my account/i }));
    await heading("Enter your code");
    expect(screen.getByLabelText("Code from your care team")).toHaveAccessibleDescription(/already been used/);
    await user.clear(screen.getByLabelText("Code from your care team"));
    await user.type(screen.getByLabelText("Code from your care team"), "DEMO2026");
    await user.click(screen.getByRole("button", { name: /continue/i }));
    expect(await screen.findByLabelText("Your first name", {}, { timeout: 5000 })).toHaveValue("Bo");
    await user.click(screen.getByRole("button", { name: /continue/i }));
    expect(await screen.findByLabelText("Year you were born", {}, { timeout: 5000 })).toHaveValue("1950");
    await user.click(screen.getByRole("button", { name: /continue/i }));
    expect(await heading(/Bo/)).toBeInTheDocument();
  });

  it("clinicians sign in the same way and land on their Patients list", async () => {
    const user = userEvent.setup();
    await start();
    await signIn(user, "lee@example.com");
    expect(await heading("Your Patients")).toBeInTheDocument();
    const nav = screen.getAllByRole("navigation", { name: "Main" })[0];
    expect(within(nav).getByRole("link", { name: /Referral codes/ })).toBeInTheDocument();
    expect(within(nav).queryByRole("link", { name: /Today/ })).toBeNull();
  });

  it("someone who never typed the joining code is sent one and carries on joining", async () => {
    sessionStorage.setItem(
      "movemint.mock.accounts",
      JSON.stringify({
        accounts: { "new@example.com": { sub: "mock-new", confirmed: false } },
        profiles: {},
      }),
    );
    const user = userEvent.setup();
    await start("/sign-in");
    await user.type(await screen.findByLabelText("Email", {}, { timeout: 5000 }), "new@example.com");
    await user.click(screen.getByRole("button", { name: "Email me a code" }));
    await heading("Check your email");
    await user.type(screen.getByLabelText("Code from the email"), "123456");
    await user.click(screen.getByRole("button", { name: /make my account/i }));
    expect(await heading("Enter your code")).toBeInTheDocument();
  });

  it("Settings can sign out", async () => {
    const user = userEvent.setup();
    await start();
    await signIn(user, "margaret@example.com");
    await heading(/Margaret/);
    await user.click(screen.getAllByRole("link", { name: /settings/i })[0]);
    await heading("Settings");
    await user.click(within(screen.getByRole("main")).getByRole("button", { name: "Sign out" }));
    // Older adults are asked first, and staying signed in is the default.
    const dialog = screen.getByRole("alertdialog", { name: "Do you want to sign out?" });
    expect(within(dialog).getByRole("button", { name: "No, stay signed in" })).toHaveFocus();
    await user.click(within(dialog).getByRole("button", { name: "Yes, sign me out" }));
    await heading("Welcome to MoveMint");
    expect(screen.getByRole("status")).toHaveTextContent("You are signed out.");
  });

  it("signing out leaves nothing about the person on a shared device", async () => {
    const user = userEvent.setup();
    localStorage.setItem("movemint.sound", "off"); // set with no one signed in
    localStorage.setItem("movemint.planChangeSeen", "7");
    localStorage.setItem("movemint.display", JSON.stringify({ textSize: "large" }));
    await start();
    await signIn(user, "margaret@example.com");
    await heading(/Margaret/);
    await user.click(screen.getAllByRole("link", { name: /settings/i })[0]);
    await user.click(within(screen.getByRole("main")).getByRole("button", { name: "Sign out" }));
    await user.click(screen.getByRole("button", { name: "Yes, sign me out" }));
    await heading("Welcome to MoveMint");
    expect(localStorage.getItem("movemint.sound")).toBeNull();
    expect(localStorage.getItem("movemint.planChangeSeen")).toBeNull();
    expect(sessionStorage.getItem("movemint.auth")).toBeNull();
    expect(localStorage.getItem("movemint.display")).not.toBeNull(); // the text size stays (lib/storage.js)
  });
});

describe("idle timeout", () => {
  it("warns after 13 minutes, can be extended, and signs out after 15", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    await start();
    await signIn(user, "margaret@example.com");
    await heading(/Margaret/);
    await act(() => vi.advanceTimersByTimeAsync(12 * 60_000));
    expect(screen.queryByRole("alertdialog")).toBeNull();
    await act(() => vi.advanceTimersByTimeAsync(61_000 + 1000));
    const dialog = screen.getByRole("alertdialog", { name: "Are you still there?" });
    const keep = within(dialog).getByRole("button", { name: "Keep me signed in" });
    expect(keep).toHaveFocus();
    await user.click(keep);
    expect(screen.queryByRole("alertdialog")).toBeNull();
    await act(() => vi.advanceTimersByTimeAsync(15 * 60_000 + 2000));
    await heading("Welcome to MoveMint");
    expect(screen.getByRole("status")).toHaveTextContent("not used for a while");
  });

  it("Escape keeps them signed in; Tab stays inside the dialog", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    await start();
    await signIn(user, "margaret@example.com");
    await heading(/Margaret/);
    await act(() => vi.advanceTimersByTimeAsync(13 * 60_000 + 2000));
    const dialog = screen.getByRole("alertdialog");
    await user.tab();
    expect(within(dialog).getByRole("button", { name: "Sign out" })).toHaveFocus();
    await user.tab();
    expect(within(dialog).getByRole("button", { name: "Keep me signed in" })).toHaveFocus();
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("alertdialog")).toBeNull();
  });
});

describe("real API with a dev token", () => {
  function api(routes) {
    const calls = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url, init = {}) => {
        calls.push({ url, init });
        const [status, body] = routes[`${init.method ?? "GET"} ${url}`] ?? [404, { error: "nope" }];
        return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
      }),
    );
    return calls;
  }

  it("an expired token shows Welcome with a plain message", async () => {
    vi.stubEnv("VITE_USE_MOCKS", "false");
    vi.stubEnv("VITE_DEV_TOKEN", "tok");
    api({ "GET /api/me": [401, { error: "Your session has ended.", code: "expired" }] });
    await start();
    await heading("Welcome to MoveMint");
    expect(screen.getByRole("status")).toHaveTextContent("signed out to keep your information safe");
  });

  it("a revoked token at startup signs out once, with no message: they didn't sign out", async () => {
    vi.stubEnv("VITE_USE_MOCKS", "false");
    vi.stubEnv("VITE_DEV_TOKEN", "tok");
    api({ "GET /api/me": [401, { error: "Not signed in.", code: "invalid_token" }] });
    const { provider } = await import("@/auth/providers.js");
    const signOut = vi.spyOn(provider, "signOut");
    await start();
    await heading("Welcome to MoveMint");
    expect(screen.queryByRole("status")).toBeNull();
    expect(signOut).toHaveBeenCalledTimes(1);
  });

  it("signing in with a token the API rejects clears it and says why, not 'couldn't reach'", async () => {
    vi.stubEnv("VITE_USE_MOCKS", "false");
    vi.stubEnv("VITE_DEV_TOKEN", "tok");
    sessionStorage.setItem("movemint.devSignedOut", "1"); // start signed out, so this is a sign-in
    api({ "GET /api/me": [401, { error: "Not signed in.", code: "invalid_token" }] });
    const user = userEvent.setup();
    await start();
    await heading("Welcome to MoveMint");
    await user.click(await screen.findByRole("link", { name: /^sign in/i }));
    await heading("Welcome back");
    await user.click(screen.getByRole("button", { name: "Sign in" }));
    await heading("Welcome to MoveMint");
    expect(screen.getByRole("status")).toHaveTextContent("signed out to keep your information safe");
    expect(sessionStorage.getItem("movemint.auth")).toBeNull();
    expect(screen.queryByText(/couldn.t reach MoveMint/)).toBeNull();
  });

  it("a cancelled request is passed on as a cancel, not a network error", async () => {
    vi.stubEnv("VITE_USE_MOCKS", "false");
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => {
        throw new DOMException("The operation was aborted.", "AbortError");
      }),
    );
    const { getSpeechAudio, getToday } = await import("@/api/index.js");
    await expect(getSpeechAudio("Hello")).rejects.toMatchObject({ name: "AbortError" });
    await expect(getToday()).rejects.toMatchObject({ name: "AbortError" });
  });

  it("not_registered goes to the 2-step code flow and redeems with the token", async () => {
    vi.stubEnv("VITE_USE_MOCKS", "false");
    vi.stubEnv("VITE_DEV_TOKEN", "tok-new");
    const calls = api({
      "GET /api/me": [403, { error: "not set up", code: "not_registered" }],
      "POST /api/patients": [201, { id: "u1", role: "patient", first_name: "Grace" }],
    });
    const user = userEvent.setup();
    await start("/");
    await heading("Enter your code");
    expect(screen.getByText(/Step 1 of 3/)).toBeInTheDocument();
    await user.type(screen.getByLabelText("Code from your care team"), "demo 2026");
    await user.click(screen.getByRole("button", { name: /continue/i }));
    await user.type(await screen.findByLabelText("Your first name", {}, { timeout: 5000 }), " Grace ");
    await user.click(screen.getByRole("button", { name: /continue/i }));
    await user.type(await screen.findByLabelText("Year you were born", {}, { timeout: 5000 }), "1946");
    await user.click(screen.getByRole("button", { name: /continue/i }));
    expect(await heading(/Grace/)).toBeInTheDocument();
    // /api/me once at startup, not again on every page change.
    expect(calls.filter((c) => c.url === "/api/me")).toHaveLength(1);
    const post = calls.find((c) => c.init.method === "POST");
    expect(post.init.headers.Authorization).toBe("Bearer tok-new");
    // The browser's zone goes with it (the tests run in America/Toronto: see vitest.config.js).
    expect(JSON.parse(post.init.body)).toEqual({
      referral_code: "DEMO2026",
      first_name: "Grace",
      birth_year: 1946,
      timezone: "America/Toronto",
    });
  });

  it("a code error from the backend is shown on the code step", async () => {
    vi.stubEnv("VITE_USE_MOCKS", "false");
    vi.stubEnv("VITE_DEV_TOKEN", "tok-new");
    api({
      "GET /api/me": [403, { code: "not_registered" }],
      "POST /api/patients": [
        400,
        { error: "This code has expired. Ask your care team for a new one.", code: "code_expired" },
      ],
    });
    const user = userEvent.setup();
    await start("/");
    await user.type(await screen.findByLabelText("Code from your care team", {}, { timeout: 5000 }), "OLD23456");
    await user.click(screen.getByRole("button", { name: /continue/i }));
    await user.type(await screen.findByLabelText("Your first name", {}, { timeout: 5000 }), "Grace");
    await user.click(screen.getByRole("button", { name: /continue/i }));
    await user.type(await screen.findByLabelText("Year you were born", {}, { timeout: 5000 }), "1946");
    await user.click(screen.getByRole("button", { name: /continue/i }));
    await heading("Enter your code");
    expect(screen.getByLabelText("Code from your care team")).toHaveAccessibleDescription(/has expired/);
  });

  it("a 401 from any later call signs out", async () => {
    vi.stubEnv("VITE_USE_MOCKS", "false");
    vi.stubEnv("VITE_DEV_TOKEN", "tok");
    api({
      "GET /api/me": [200, { id: "u1", role: "patient", first_name: "Margaret" }],
      "POST /api/sessions": [401, { error: "ended", code: "expired" }],
    });
    await start();
    await heading(/Margaret/);
    const { uploadSession } = await import("@/api/index.js");
    await act(async () => {
      await uploadSession({ session_id: "s" }).catch(() => {});
    });
    await heading("Welcome to MoveMint");
  });
});

describe("year of birth", () => {
  it("the backend's refusal goes back to the year step, and the clinician sees the age", async () => {
    vi.stubEnv("VITE_USE_MOCKS", "false");
    vi.stubEnv("VITE_DEV_TOKEN", "tok-new");
    const calls = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url, init = {}) => {
        calls.push({ url, init });
        if (url === "/api/me") return new Response(JSON.stringify({ code: "not_registered" }), { status: 403 });
        return new Response(
          JSON.stringify({ error: "Check the year you were born. It looks like 1948.", code: "invalid_birth_year" }),
          { status: 400 },
        );
      }),
    );
    const user = userEvent.setup();
    await start("/");
    await user.type(await screen.findByLabelText("Code from your care team", {}, { timeout: 5000 }), "DEMO2026");
    await user.click(screen.getByRole("button", { name: /continue/i }));
    await user.type(await screen.findByLabelText("Your first name", {}, { timeout: 5000 }), "Ida");
    await user.click(screen.getByRole("button", { name: /continue/i }));
    await user.type(await screen.findByLabelText("Year you were born", {}, { timeout: 5000 }), "1950");
    await user.click(screen.getByRole("button", { name: /continue/i }));
    expect(await heading("What year were you born?")).toBeInTheDocument();
    expect(screen.getByLabelText("Year you were born")).toHaveAccessibleDescription(/It looks like 1948/);
  });

  it("the patient page shows the age to within a year", async () => {
    sessionStorage.setItem("movemint.auth", JSON.stringify({ accessToken: "mock:mock-lee" }));
    await start("/clinician/patients/00000000-0000-4000-8000-000000000011");
    expect(
      await screen.findByText(`About ${new Date().getFullYear() - 1948}`, {}, { timeout: 5000 }),
    ).toBeInTheDocument();
    expect(screen.getByText(/born 1948/)).toBeInTheDocument();
  });
});

describe("adding or fixing the year of birth later", () => {
  it("Today invites a patient without one, and Settings saves it", async () => {
    sessionStorage.setItem("movemint.auth", JSON.stringify({ accessToken: "mock:mock-margaret" }));
    sessionStorage.setItem("movemint.mock.birthYear", "null");
    const user = userEvent.setup();
    await start("/");
    await user.click(await screen.findByRole("link", { name: "Add my year of birth" }, { timeout: 5000 }));
    const section = await screen.findByRole("region", { name: "Your year of birth" }, { timeout: 5000 });
    expect(await within(section).findByText(/You haven’t added it yet/, {}, { timeout: 5000 })).toBeInTheDocument();
    await user.click(within(section).getByRole("button", { name: "Add year of birth" }));
    const field = within(section).getByLabelText("Year you were born");
    expect(field).toHaveFocus();
    await user.type(field, String(new Date().getFullYear() - 5));
    await user.click(within(section).getByRole("button", { name: "Save year of birth" }));
    expect(await within(section).findByText(/MoveMint is for adults/, {}, { timeout: 5000 })).toBeInTheDocument();
    await user.clear(field);
    await user.type(field, "1949");
    await user.click(within(section).getByRole("button", { name: "Save year of birth" }));
    expect(
      await within(section).findByText(
        "Saved. Your care team will see that you were born in 1949.",
        {},
        { timeout: 5000 },
      ),
    ).toBeInTheDocument();
    expect(within(section).getByRole("button", { name: "Change year of birth" })).toHaveFocus();
  });

  it("no invitation once it's known", async () => {
    sessionStorage.setItem("movemint.auth", JSON.stringify({ accessToken: "mock:mock-margaret" }));
    await start("/");
    await screen.findByText(/Start:/, {}, { timeout: 5000 });
    await new Promise((resolve) => setTimeout(resolve, 400));
    expect(screen.queryByRole("link", { name: "Add my year of birth" })).toBeNull();
  });

  it("the clinician can change it on the patient page", async () => {
    sessionStorage.setItem("movemint.auth", JSON.stringify({ accessToken: "mock:mock-lee" }));
    const user = userEvent.setup();
    await start("/clinician/patients/00000000-0000-4000-8000-000000000011");
    await user.click(await screen.findByRole("button", { name: "Change Margaret’s year of birth" }, { timeout: 5000 }));
    const field = screen.getByLabelText("Year of birth");
    await user.clear(field);
    await user.type(field, "19");
    await user.click(screen.getByRole("button", { name: "Save" }));
    expect(screen.getByText("Enter a year with 4 numbers, like 1948.")).toBeInTheDocument();
    await user.clear(field);
    await user.type(field, "1950");
    await user.click(screen.getByRole("button", { name: "Save" }));
    expect(
      await screen.findByText(`About ${new Date().getFullYear() - 1950}`, {}, { timeout: 5000 }),
    ).toBeInTheDocument();
    expect(screen.getByText(/born 1950/)).toBeInTheDocument();
  });

  it("real: PUT /api/me/birth-year and PUT /api/patients/{id}/birth-year", async () => {
    vi.stubEnv("VITE_USE_MOCKS", "false");
    vi.stubEnv("VITE_DEV_TOKEN", "tok");
    const calls = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url, init = {}) => {
        calls.push({ key: `${init.method ?? "GET"} ${url}`, body: init.body && JSON.parse(init.body) });
        return new Response(JSON.stringify({ birthYear: 1950, age: 76 }), { status: 200 });
      }),
    );
    const { setMyBirthYear, setPatientBirthYear } = await import("@/api/index.js");
    await setMyBirthYear(1950);
    await setPatientBirthYear("p1", 1950);
    expect(calls).toEqual([
      { key: "PUT /api/me/birth-year", body: { birthYear: 1950 } },
      { key: "PUT /api/patients/p1/birth-year", body: { birthYear: 1950 } },
    ]);
  });
});

describe("Cognito: email codes, no passwords", () => {
  /** Stubs Cognito's API (by X-Amz-Target) and /api/me. Returns the Cognito calls made. */
  function cognito(answers, me = [200, { id: "u1", role: "patient", first_name: "Margaret" }]) {
    vi.stubEnv("VITE_USE_MOCKS", "false");
    vi.stubEnv("VITE_COGNITO_REGION", "us-east-2");
    vi.stubEnv("VITE_COGNITO_CLIENT_ID", "client1");
    const calls = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url, init = {}) => {
        if (url === "/api/me") return new Response(JSON.stringify(me[1]), { status: me[0] });
        if (String(url).startsWith("/api/")) {
          return new Response(JSON.stringify({ id: "u2", role: "patient", first_name: "Grace" }), { status: 201 });
        }
        const action = init.headers["X-Amz-Target"].split(".").pop();
        const body = JSON.parse(init.body);
        calls.push({ action, body });
        const queue = answers[action];
        const [status, answer] = Array.isArray(queue[0]) ? queue.shift() : queue;
        return new Response(JSON.stringify(answer), { status });
      }),
    );
    return calls;
  }
  const tokens = { AuthenticationResult: { AccessToken: "a1", RefreshToken: "r1", ExpiresIn: 3600 } };

  it("signs in with USER_AUTH and the email code; a wrong code can be tried again", async () => {
    const calls = cognito({
      InitiateAuth: [200, { ChallengeName: "EMAIL_OTP", Session: "s1" }],
      RespondToAuthChallenge: [
        [400, { __type: "CodeMismatchException" }],
        [200, tokens],
      ],
    });
    const user = userEvent.setup();
    await start("/sign-in");
    await user.type(await screen.findByLabelText("Email", {}, { timeout: 5000 }), " Margaret@Example.com ");
    await user.click(screen.getByRole("button", { name: "Email me a code" }));
    await heading("Check your email");
    await user.type(screen.getByLabelText("Code from the email"), "111111");
    await user.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByText(/didn't match/, {}, { timeout: 5000 })).toBeInTheDocument();
    await user.clear(screen.getByLabelText("Code from the email"));
    await user.type(screen.getByLabelText("Code from the email"), "222222");
    await user.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await heading(/Margaret/)).toBeInTheDocument();
    expect(calls[0].body).toEqual({
      ClientId: "client1",
      AuthFlow: "USER_AUTH",
      AuthParameters: { USERNAME: "margaret@example.com", PREFERRED_CHALLENGE: "EMAIL_OTP" },
    });
    expect(calls[2].body).toEqual({
      ClientId: "client1",
      ChallengeName: "EMAIL_OTP",
      Session: "s1",
      ChallengeResponses: { USERNAME: "margaret@example.com", EMAIL_OTP_CODE: "222222" },
    });
    expect(calls.some((c) => JSON.stringify(c.body).includes("PASSWORD"))).toBe(false);
  });

  it("a code that stopped working says to send a new one", async () => {
    cognito({
      InitiateAuth: [200, { ChallengeName: "EMAIL_OTP", Session: "s1" }],
      RespondToAuthChallenge: [400, { __type: "NotAuthorizedException" }],
    });
    const user = userEvent.setup();
    await start("/sign-in");
    await user.type(await screen.findByLabelText("Email", {}, { timeout: 5000 }), "margaret@example.com");
    await user.click(screen.getByRole("button", { name: "Email me a code" }));
    await user.type(await screen.findByLabelText("Code from the email", {}, { timeout: 5000 }), "111111");
    await user.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByText(/doesn't work any more/, {}, { timeout: 5000 })).toBeInTheDocument();
  });

  it("any other sign-in step is refused plainly", async () => {
    cognito({ InitiateAuth: [200, { ChallengeName: "SOFTWARE_TOKEN_MFA", Session: "s1" }] });
    const user = userEvent.setup();
    await start("/sign-in");
    await user.type(await screen.findByLabelText("Email", {}, { timeout: 5000 }), "lee@example.com");
    await user.click(screen.getByRole("button", { name: "Email me a code" }));
    expect(
      await screen.findByText(/needs a sign-in step this app doesn't have/, {}, { timeout: 5000 }),
    ).toBeInTheDocument();
  });

  it("free accounts aren't offered while sign-up is invite-only", async () => {
    cognito({});
    await start("/welcome");
    await heading("Welcome to MoveMint");
    expect(screen.queryByRole("link", { name: /create a free account/i })).toBeNull();
    expect(screen.getByRole("link", { name: "I have a code from my care team" })).toBeInTheDocument();
  });

  it("free accounts are offered when sign-up is open (VITE_OPEN_SIGN_UP=true)", async () => {
    cognito({});
    vi.stubEnv("VITE_OPEN_SIGN_UP", "true");
    await start("/welcome");
    await heading("Welcome to MoveMint");
    expect(screen.getByRole("link", { name: /create a free account/i })).toBeInTheDocument();
  });

  it("a sign-up the invite-only allowlist refuses says so plainly", async () => {
    cognito({ SignUp: [400, { __type: "UserLambdaValidationException" }] });
    const { provider } = await import("@/auth/providers.js");
    await expect(provider.signUp({ email: "new@example.com" })).rejects.toMatchObject({
      code: "sign_up_closed",
      message: "MoveMint isn't open for new accounts yet. Ask your care team for a code.",
    });
  });

  it("a Lambda trigger failing on sign-in doesn't say sign-up is closed", async () => {
    // e.g. the custom email sender failing to send an existing patient's code
    cognito({ InitiateAuth: [400, { __type: "UserLambdaValidationException" }] });
    const { provider } = await import("@/auth/providers.js");
    const failure = await provider.sendSignInCode({ email: "grace@example.com" }).catch((error) => error);
    expect(failure.code).not.toBe("sign_up_closed");
    expect(failure.message).not.toMatch(/isn't open for new accounts/);
  });

  it("joining: SignUp with no password, then the ConfirmSignUp session signs in without a second code", async () => {
    const calls = cognito(
      {
        SignUp: [200, { UserConfirmed: false }],
        ConfirmSignUp: [200, { Session: "signup-session" }],
        InitiateAuth: [200, tokens],
      },
      [403, { code: "not_registered" }],
    );
    const user = userEvent.setup();
    await start("/join");
    await user.type(await screen.findByLabelText("Code from your care team", {}, { timeout: 5000 }), "DEMO2026");
    await user.click(screen.getByRole("button", { name: /continue/i }));
    await user.type(await screen.findByLabelText("Your first name", {}, { timeout: 5000 }), "Grace");
    await user.click(screen.getByRole("button", { name: /continue/i }));
    await user.type(await screen.findByLabelText("Year you were born", {}, { timeout: 5000 }), "1948");
    await user.click(screen.getByRole("button", { name: /continue/i }));
    await user.type(await screen.findByLabelText("Email", {}, { timeout: 5000 }), "grace@example.com");
    await user.click(screen.getByRole("button", { name: /email me a code/i }));
    await user.type(await screen.findByLabelText("Code from the email", {}, { timeout: 5000 }), "123456");
    await user.click(screen.getByRole("button", { name: /make my account/i }));
    expect(await heading(/Grace/)).toBeInTheDocument();
    expect(calls.map((c) => c.action)).toEqual(["SignUp", "ConfirmSignUp", "InitiateAuth"]);
    expect(calls[0].body).toEqual({
      ClientId: "client1",
      Username: "grace@example.com",
      UserAttributes: [{ Name: "email", Value: "grace@example.com" }],
    });
    expect(calls[2].body).toEqual({
      ClientId: "client1",
      AuthFlow: "USER_AUTH",
      Session: "signup-session",
      AuthParameters: { USERNAME: "grace@example.com", PREFERRED_CHALLENGE: "EMAIL_OTP" },
    });
  });

  it("if signing in after joining fails, it says the account is ready and offers Sign in", async () => {
    cognito(
      {
        SignUp: [200, { UserConfirmed: false }],
        ConfirmSignUp: [200, { Session: "signup-session" }],
        InitiateAuth: [400, { __type: "NotAuthorizedException" }],
      },
      [403, { code: "not_registered" }],
    );
    const user = userEvent.setup();
    await start("/join");
    await user.type(await screen.findByLabelText("Code from your care team", {}, { timeout: 5000 }), "DEMO2026");
    await user.click(screen.getByRole("button", { name: /continue/i }));
    await user.type(await screen.findByLabelText("Your first name", {}, { timeout: 5000 }), "Grace");
    await user.click(screen.getByRole("button", { name: /continue/i }));
    await user.type(await screen.findByLabelText("Year you were born", {}, { timeout: 5000 }), "1948");
    await user.click(screen.getByRole("button", { name: /continue/i }));
    await user.type(await screen.findByLabelText("Email", {}, { timeout: 5000 }), "grace@example.com");
    await user.click(screen.getByRole("button", { name: /email me a code/i }));
    await user.type(await screen.findByLabelText("Code from the email", {}, { timeout: 5000 }), "123456");
    await user.click(screen.getByRole("button", { name: /make my account/i }));
    expect(await screen.findByText(/Your account is ready/, {}, { timeout: 5000 })).toBeInTheDocument();
    expect(screen.getAllByRole("link", { name: "Sign in" }).length).toBeGreaterThan(0);
  });
});
