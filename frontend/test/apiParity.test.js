// The real API (api/http.js) and mock mode (mocks/api.js) must offer the same calls: api/index.js picks
// one when the app is built, so a call missing from either breaks only that mode, and late.
import { describe, expect, it } from "vitest";
import * as http from "@/api/http.js";
import * as api from "@/api/index.js";
import * as mock from "@/mocks/api.js";

const functions = (module) =>
  Object.keys(module)
    .filter((name) => typeof module[name] === "function")
    .sort();
// The same in both modes, so only the real file has them.
const SHARED = ["recordingBody"];

describe("the real and mock APIs", () => {
  it("export the same functions", () => {
    expect(functions(mock)).toEqual(functions(http).filter((name) => !SHARED.includes(name)));
  });

  it("api/index.js exposes every one of them", () => {
    for (const name of functions(http)) expect(typeof api[name], name).toBe("function");
  });

  it("each mock takes no more arguments than the real call", () => {
    // A mock that expects an argument the screens don't send would fail in mock mode only.
    for (const name of functions(mock)) expect(mock[name].length, name).toBeLessThanOrEqual(http[name].length);
  });
});
