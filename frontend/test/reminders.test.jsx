// The daily reminder in Settings: off at first, a time and an email, and what happens when texts are off.
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { renderApp } from "./renderApp.jsx";

const T = { timeout: 5000 };

async function show(path, account) {
  return renderApp(path, { account: account });
}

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
    expect(
      await within(section).findByText("We remind you at 9:30 a.m. by email to margaret@example.com.", {}, T),
    ).toBeInTheDocument();
    expect(within(section).getByText("Saved. Your reminder is on.")).toBeInTheDocument();
  });

  it("a text reminder saved before texts were turned off asks for an email", async () => {
    sessionStorage.setItem(
      "movemint.mock.reminder",
      JSON.stringify({ enabled: true, time: "09:00", channel: "sms", destination: "+14165550142" }),
    );
    await show("/settings", "mock-margaret");
    const section = await screen.findByRole("region", { name: "Daily reminder" }, T);
    expect(await within(section).findByText(/we can’t send texts now/, {}, T)).toBeInTheDocument();
    expect(within(section).getByLabelText("Your email")).toHaveValue("");
  });
});
