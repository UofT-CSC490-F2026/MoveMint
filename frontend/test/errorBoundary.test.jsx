// A crash in one page shows a calm message with the safety line, not a blank app, and is logged.
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import ErrorBoundary from "@/components/layout/ErrorBoundary.jsx";
import Button from "@/components/ui/Button.jsx";
import { URGENT_HELP } from "@/copy/safety.js";

function Broken() {
  throw new Error("pose model failed");
}

function Pages() {
  const { pathname } = useLocation();
  return (
    <ErrorBoundary resetKey={pathname} home="/">
      <Routes>
        <Route path="/" element={<h1>Today</h1>} />
        <Route path="/session" element={<Broken />} />
      </Routes>
    </ErrorBoundary>
  );
}

describe("ErrorBoundary", () => {
  it("shows what to do, logs the crash, and clears when going back to Today", async () => {
    const log = vi.spyOn(console, "error").mockImplementation(() => {});
    const user = userEvent.setup();
    render(<MemoryRouter initialEntries={["/session"]}><Pages /></MemoryRouter>);

    expect(screen.getByRole("heading", { name: "Something went wrong" })).toBeInTheDocument();
    expect(screen.getByText(new RegExp(URGENT_HELP.replace(".", "\\.")))).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Load the page again" })).toBeInTheDocument();
    expect(log).toHaveBeenCalledWith("movemint.crash", expect.objectContaining({ message: "pose model failed", path: expect.any(String) }));

    await user.click(screen.getByRole("link", { name: "Back to Today" }));
    expect(screen.getByRole("heading", { name: "Today" })).toBeInTheDocument();
  });

  it("shows the page as usual when nothing breaks", () => {
    render(<MemoryRouter><ErrorBoundary resetKey="/" home="/"><Button>Fine</Button></ErrorBoundary></MemoryRouter>);
    expect(screen.getByRole("button", { name: "Fine" })).toBeInTheDocument();
  });
});
