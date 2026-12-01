// The patient list's week-on-week trend, in words.
import { screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { renderApp } from "./renderApp.jsx";

const T = { timeout: 5000 };

async function show(path, account) {
  return renderApp(path, { account: account });
}
const h1 = (name) => screen.findByRole("heading", { level: 1, name }, T);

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
