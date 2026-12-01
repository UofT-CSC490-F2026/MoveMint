// routes.jsx: who may see each screen, and each screen's title.
import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it } from "vitest";
import { ROUTES, mayView } from "@/routes.jsx";

const signedOut = { status: "signedOut", patient: false, clinician: false, head: false, invite: false };
const patient = { status: "signedIn", patient: true, clinician: false, head: false, invite: false };
const clinician = { status: "signedIn", patient: false, clinician: true, head: false, invite: false };
const head = { ...clinician, head: true };

describe("who may see what", () => {
  it("patients and clinicians each see only their own screens", () => {
    expect(mayView("patient", patient)).toBe(true);
    expect(mayView("patient", clinician)).toBe(false);
    expect(mayView("clinician", patient)).toBe(false);
    expect(mayView("signedIn", signedOut)).toBe(false);
    expect(mayView("signedIn", clinician)).toBe(true);
    expect(mayView("anyone", signedOut)).toBe(true);
  });

  it("only the head of a clinic manages its team", () => {
    expect(mayView("head", clinician)).toBe(false);
    expect(mayView("head", head)).toBe(true);
  });

  it("joining: signed out, without a care team yet, or a patient with an emailed invite", () => {
    expect(mayView("join", signedOut)).toBe(true);
    expect(mayView("join", { ...signedOut, status: "needsCode" })).toBe(true);
    expect(mayView("join", patient)).toBe(false);
    expect(mayView("join", { ...patient, invite: true })).toBe(true);
    expect(mayView("join", { ...clinician, invite: true })).toBe(false);
  });

  it("every screen has a rule and a title, and every address is listed once", () => {
    for (const route of ROUTES) {
      if (route.redirect) continue;
      expect(() => mayView(route.access, signedOut), route.path).not.toThrow();
      expect(route.title, route.path).toBeTruthy();
    }
    const paths = ROUTES.map((r) => r.path);
    expect(new Set(paths).size).toBe(paths.length);
  });
});

describe("page titles", () => {
  async function start(path) {
    const { default: App } = await import("@/App.jsx");
    const { AuthProvider } = await import("@/auth/AuthContext.jsx");
    render(<MemoryRouter initialEntries={[path]}><AuthProvider><App /></AuthProvider></MemoryRouter>);
  }

  it("names the screen in the browser tab", async () => {
    await start("/help");
    await screen.findByRole("heading", { level: 1, name: "Help" }, { timeout: 5000 });
    expect(document.title).toBe("Help · MoveMint");
  });

  it("follows a redirect to the screen it lands on", async () => {
    await start("/progress"); // signed out: sent to Welcome
    await screen.findByRole("heading", { level: 1, name: "Welcome to MoveMint" }, { timeout: 5000 });
    expect(document.title).toBe("Welcome · MoveMint");
  });
});
