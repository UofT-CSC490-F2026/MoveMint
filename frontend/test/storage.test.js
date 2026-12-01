// lib/storage.js: what stays on the device, and that a broken or missing storage never breaks a screen.
import { afterEach, describe, expect, it, vi } from "vitest";
import { KEYS, clearPersonalData, getItem, getJSON, setItem, setJSON, setStorageUser } from "@/lib/storage.js";

describe("storage", () => {
  afterEach(() => {
    vi.restoreAllMocks();
    setStorageUser(null);
  });

  it("keeps each key in its own area", () => {
    setItem(KEYS.sound, "off");
    setJSON(KEYS.auth, { accessToken: "t" });
    expect(localStorage.getItem("movemint.sound")).toBe("off");
    expect(JSON.parse(sessionStorage.getItem("movemint.auth"))).toEqual({ accessToken: "t" });
    expect(getItem(KEYS.sound)).toBe("off");
    expect(getJSON(KEYS.auth)).toEqual({ accessToken: "t" });
  });

  it("falls back when a value is missing or not valid JSON", () => {
    expect(getJSON(KEYS.display, { textSize: "standard" })).toEqual({ textSize: "standard" });
    localStorage.setItem("movemint.display", "{not json");
    expect(getJSON(KEYS.display, {})).toEqual({});
  });

  it("never throws when storage is blocked (private windows)", () => {
    vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
      throw new Error("SecurityError");
    });
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new Error("QuotaExceededError");
    });
    expect(getItem(KEYS.sound)).toBeNull();
    expect(() => setItem(KEYS.sound, "off")).not.toThrow();
  });

  it("clearPersonalData removes everything personal and keeps the rest", () => {
    for (const key of Object.values(KEYS)) setItem(key, "x");
    clearPersonalData();
    for (const key of Object.values(KEYS)) {
      expect(getItem(key), key.name).toBe(key.personal ? null : "x");
    }
  });

  it("perUser keys survive sign-out for the same person, and the next person doesn't see them", () => {
    setStorageUser("u1");
    setItem(KEYS.sound, "off");
    setItem(KEYS.planChangeSeen, "7");
    clearPersonalData(); // sign-out
    setStorageUser("u2");
    expect(getItem(KEYS.sound)).toBeNull();
    expect(getItem(KEYS.planChangeSeen)).toBeNull();
    setStorageUser("u1");
    expect(getItem(KEYS.sound)).toBe("off");
    expect(getItem(KEYS.planChangeSeen)).toBe("7");
  });
});
