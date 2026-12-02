// Runs before every test file (see vitest.config.js).
import "@testing-library/jest-dom/vitest";
import { afterEach, vi } from "vitest";
import { cleanup } from "@testing-library/react";

// jsdom has no speech synthesis; the session screens speak, so give them a silent stand-in.
window.speechSynthesis = {
  speak() {},
  cancel() {},
  pause() {},
  resume() {},
  getVoices: () => [],
  speaking: false,
  addEventListener() {},
  removeEventListener() {},
};
window.SpeechSynthesisUtterance = class {
  constructor(text) {
    this.text = text;
  }
};

// Each test starts signed out, in mock mode, with fresh modules (the auth provider is picked at import),
// and with nothing kept on the device (sound, display settings, seen notices), so tests don't depend on order.
afterEach(() => {
  cleanup();
  sessionStorage.clear();
  localStorage.clear();
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
  vi.useRealTimers();
  vi.restoreAllMocks(); // e.g. a faked browser time zone
  vi.resetModules();
});
