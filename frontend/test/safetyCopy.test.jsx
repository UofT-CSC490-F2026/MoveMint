// The safety and emergency wording (copy/safety.js). The exact sentences are pinned here on purpose: a
// change to them must be a deliberate, reviewed edit of both files, never a side effect. Every other test
// imports the wording, so it doesn't break when the team agrees a change.
import { render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import * as safety from "@/copy/safety.js";
import Call911 from "@/components/ui/Call911.jsx";

describe("safety wording", () => {
  it("is exactly what the team agreed", () => {
    expect(safety.CALL_911_NOW_IF).toBe("Call 911 now if you have:");
    expect(safety.CALL_911_SIGNS).toEqual([
      "chest pain or pressure",
      "trouble breathing",
      "a sudden bad headache, or you feel faint",
      "a fall where you are hurt",
    ]);
    expect(safety.UNWELL_ADVICE).toBe("Stop exercising and sit down on a nearby seat. Rest until you feel better.");
    expect(safety.URGENT_HELP).toBe("If you are hurt or need urgent help, call 911.");
    expect(safety.NO_EMERGENCY_SERVICES).toBe("MoveMint does not call emergency services.");
  });

  it("is spoken with 911 as separate digits, so every voice says nine one one", () => {
    for (const line of [safety.SPOKEN_UNWELL, safety.SPOKEN_FALL_STOPPED, safety.SPOKEN_UNWELL_HELP]) {
      expect(line).toContain("9 1 1");
      expect(line).not.toMatch(/911/);
    }
  });

  it("says the same things aloud as on screen", () => {
    expect(safety.SPOKEN_FALL_STOPPED).toContain(safety.NO_EMERGENCY_SERVICES);
    for (const sign of safety.CALL_911_SIGNS) expect(safety.SPOKEN_UNWELL_HELP).toContain(sign);
  });

  it("can't be changed by accident at run time", () => {
    expect(Object.isFrozen(safety.CALL_911_SIGNS)).toBe(true);
  });
});

describe("<Call911>", () => {
  it("lists every sign under the heading", () => {
    render(<Call911 />);
    expect(screen.getByText(safety.CALL_911_NOW_IF)).toBeInTheDocument();
    const items = within(screen.getByRole("list"))
      .getAllByRole("listitem")
      .map((li) => li.textContent);
    expect(items).toEqual([...safety.CALL_911_SIGNS]);
  });

  it("is announced straight away on the 'I feel unwell' screen", () => {
    render(<Call911 alert />);
    expect(screen.getByRole("alert")).toHaveTextContent(safety.CALL_911_NOW_IF);
  });
});

it("the unwell screen says the agreed line aloud", async () => {
  const spoken = [];
  vi.doMock("@/lib/speech/speech.js", () => ({ speak: (text) => spoken.push(text), stopSpeaking: () => {} }));
  const { default: Unwell } = await import("@/components/session/Unwell.jsx");
  render(
    <MemoryRouter>
      <Unwell answer={null} />
    </MemoryRouter>,
  );
  expect(spoken).toContain(safety.SPOKEN_UNWELL);
  expect(screen.getByRole("alert")).toHaveTextContent(safety.CALL_911_SIGNS[0]);
});
