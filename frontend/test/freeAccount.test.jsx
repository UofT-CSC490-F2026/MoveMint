// Free accounts (mock mode): signing up without a code, the self-check and its doctor screen, and what a
// free account sees: no care team to tell, adding a clinician, and the training consent setting.
import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { renderApp } from "./renderApp.jsx";
import { startExercise } from "./sessionSteps.js";

const T = { timeout: 5000 };
const heading = (name) => screen.findByRole("heading", { level: 1, name }, T);
const press = async (user, name) => user.click(await screen.findByRole("button", { name }, T));

describe("signing up without a code", () => {
  it("asks the self-check first, one Yes/No per screen, then makes the account and lands on Today", async () => {
    const user = userEvent.setup();
    await renderApp("/");
    await user.click(await screen.findByRole("link", { name: "Create a free account" }, T));
    expect(await heading("Before you start: do any of these apply to you?")).toHaveFocus();
    expect(screen.getByText(/Step 1 of 9/)).toBeInTheDocument();
    await press(user, "No, none of these");
    await heading("Have you fallen in the last year?");
    await press(user, "No");
    await heading("Do you use a walker or a cane?");
    await press(user, "Yes");
    await heading("Can you stand up from a chair without using your hands?");
    expect(screen.getByText(/Don’t try it now/)).toBeInTheDocument();
    await press(user, "Yes");
    await heading("What should we call you?");
    await user.type(screen.getByLabelText("Your first name"), "June");
    await press(user, /continue/i);
    await heading("What year were you born?");
    expect(screen.queryByText(/care team/)).toBeNull();
    await user.type(screen.getByLabelText("Year you were born"), "1950");
    await press(user, /continue/i);
    await heading("Can MoveMint use your exercise recordings to get better?");
    await press(user, "No, thank you");
    await heading("What is your email?");
    await user.type(screen.getByLabelText("Email"), "june.new@example.com");
    await press(user, /email me a code/i);
    await heading("Check your email");
    await user.type(screen.getByLabelText("Code from the email"), "123456");
    await press(user, /make my account/i);
    expect(await heading(/June/)).toBeInTheDocument();
    // A walker: the starter plan has arm raises sitting down.
    expect(await screen.findByText(/Sitting down/, {}, T)).toBeInTheDocument();
  });

  it("a red flag stops there: see your doctor, or use a care team's code instead", async () => {
    const user = userEvent.setup();
    await renderApp("/join?flow=free");
    await heading("Before you start: do any of these apply to you?");
    await press(user, "Yes, one or more");
    expect(await heading("Please talk to your doctor first")).toHaveFocus();
    await press(user, "Change my answer");
    await heading("Before you start: do any of these apply to you?");
    expect(screen.getByRole("button", { name: "Yes, one or more" })).toHaveAttribute("aria-pressed", "true");
    await press(user, "Yes, one or more");
    await press(user, "I have a code from my care team");
    expect(await heading("Enter your code")).toBeInTheDocument();
  });

  it("from the code screen, “I don’t have a code” starts a free account", async () => {
    const user = userEvent.setup();
    await renderApp("/join");
    await heading("Enter your code");
    await press(user, "I don’t have a code");
    expect(await heading("Before you start: do any of these apply to you?")).toBeInTheDocument();
  });
});

describe("a free account", () => {
  it("Settings: no care team, a way to add a clinician, and the training consent", async () => {
    const user = userEvent.setup();
    await renderApp("/settings", { account: "mock-june" });
    expect(await screen.findByText(/You don’t have a care team/, {}, T)).toBeInTheDocument();
    expect(screen.getByText(/Only you can see your information/)).toBeInTheDocument();
    const consent = screen.getByRole("checkbox", { name: /use my exercise recordings/ });
    expect(consent).not.toBeChecked();
    await user.click(consent);
    expect(await screen.findByText(/Thank you for helping/, {}, T)).toBeInTheDocument();
    expect(consent).toBeChecked();
    await user.click(screen.getByRole("link", { name: "Add my clinician" }));
    expect(await heading("Add your clinician")).toBeInTheDocument();
    await user.type(screen.getByLabelText("Code from your clinician"), "DEMO2026");
    await press(user, /join/i);
    expect(await screen.findByText("Choose whether to share your exercises so far.")).toBeInTheDocument();
    await user.click(screen.getByRole("radio", { name: /Start fresh from today/ }));
    await press(user, /join/i);
    expect(await heading(/June/)).toBeInTheDocument();
  });

  it("a care team's patient sees no training consent setting", async () => {
    await renderApp("/settings", { account: "mock-margaret" });
    await screen.findByText(/looks after your exercises/, {}, T);
    expect(screen.queryByRole("checkbox", { name: /use my exercise recordings/ })).toBeNull();
  });

  it("feeling unwell never says a care team was told", async () => {
    const user = userEvent.setup();
    await renderApp("/session/arm_abduction", { account: "mock-june" });
    await startExercise(user);
    await press(user, "I feel unwell");
    await heading("Stop and sit down");
    await screen.findByText(/We saved that you stopped/, {}, T);
    expect(screen.queryByText(/care team|clinician/i)).toBeNull();
  });
});
