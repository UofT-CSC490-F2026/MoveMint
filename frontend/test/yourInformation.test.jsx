// Settings > Your information: downloading everything, and deleting the account and the login.
import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { renderApp } from "./renderApp.jsx";

const T = { timeout: 5000 };

async function show(path, account) {
  return renderApp(path, { account: account });
}
const h1 = (name) => screen.findByRole("heading", { level: 1, name }, T);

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
    expect(
      await screen.findByText("Your account and information were deleted. Thank you for using MoveMint.", {}, T),
    ).toBeInTheDocument();
    const { loadMockAccounts } = await import("@/mocks/accountStore.js");
    expect(loadMockAccounts().accounts["margaret@example.com"]).toBeUndefined();
  });

  it("real: DELETE /api/me first, then Cognito DeleteUser with their token; nothing more if the first fails", async () => {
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
    let deleteFails = true;
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url, init = {}) => {
        calls.push({
          url,
          method: init.method ?? "GET",
          target: init.headers?.["X-Amz-Target"],
          body: init.body && JSON.parse(init.body),
        });
        if (url === "/api/me" && init.method === "DELETE") {
          return deleteFails
            ? new Response("{}", { status: 500 })
            : new Response(JSON.stringify({ deleted: true }), { status: 200 });
        }
        if (url === "/api/me")
          return new Response(JSON.stringify({ id: "u1", role: "patient", first_name: "Ada" }), { status: 200 });
        return new Response("{}", { status: 200 });
      }),
    );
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
