// Text size and colours are saved to the account and apply at every sign-in.
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { renderApp } from "./renderApp.jsx";

const T = { timeout: 5000 };

async function show(path, account) {
  return renderApp(path, { account: account });
}
const h1 = (name) => screen.findByRole("heading", { level: 1, name }, T);

describe("display settings follow the account", () => {
  it("the account's choices apply at sign-in, and changes are saved to it", async () => {
    vi.stubEnv("VITE_USE_MOCKS", "false");
    vi.stubEnv("VITE_DEV_TOKEN", "tok");
    const puts = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url, init = {}) => {
        if (url === "/api/me/display") {
          puts.push(JSON.parse(init.body));
          return new Response(init.body, { status: 200 });
        }
        if (url === "/api/me") {
          return new Response(
            JSON.stringify({
              id: "u1",
              role: "patient",
              first_name: "Ada",
              display: { textSize: "largest", contrast: "high", captions: false },
            }),
            { status: 200 },
          );
        }
        return new Response(JSON.stringify(url === "/api/me/emergency-contact" ? null : {}), { status: 200 });
      }),
    );
    const user = userEvent.setup();
    await show("/settings");
    await h1("Settings");
    expect(document.documentElement.dataset.textSize).toBe("largest");
    expect(document.documentElement.dataset.contrast).toBe("high");
    expect(
      within(screen.getByRole("radiogroup", { name: "Words on screen" })).getByRole("radio", { name: /^Hide/ }),
    ).toBeChecked(); // words on screen follow them too
    expect(screen.getByText(/saved to your account, so they follow you/)).toBeInTheDocument();
    await user.click(screen.getByRole("radio", { name: /^Large$/ }));
    expect(puts.at(-1)).toEqual({
      textSize: "large",
      contrast: "high",
      captions: false,
      skeleton: null,
      outline: null,
    });
    await user.click(
      within(screen.getByRole("radiogroup", { name: "Words on screen" })).getByRole("radio", { name: /^Show/ }),
    );
    expect(puts.at(-1)).toEqual({ textSize: "large", contrast: "high", captions: true, skeleton: null, outline: null });
    expect(screen.getByText("Words on screen: Show.")).toBeInTheDocument();
    delete document.documentElement.dataset.textSize;
    delete document.documentElement.dataset.contrast;
  });
});
