import { beforeEach, expect, it, vi } from "vitest";
import { canSpeak, isSoundOn, setSoundOn, speak, stopSpeaking } from "../src/lib/speech.js";

let synth;
beforeEach(() => {
  synth = { cancel: vi.fn(), speak: vi.fn(), getVoices: vi.fn(() => []) };
  vi.stubGlobal("SpeechSynthesisUtterance", class { constructor(text) { this.text = text; } });
  Object.defineProperty(window, "speechSynthesis", { configurable: true, value: synth });
});

it("persists sound choice and stops current speech when muted", () => {
  expect(isSoundOn()).toBe(true);
  setSoundOn(false); expect(isSoundOn()).toBe(false);
  expect(synth.cancel).toHaveBeenCalledOnce();
  setSoundOn(true); expect(isSoundOn()).toBe(true);
});
it("unsupported speech and muted coaching complete callbacks without talking", () => {
  setSoundOn(false);
  const ended = vi.fn(); speak("hello", { onEnd: ended });
  expect(ended).toHaveBeenCalledOnce(); expect(synth.speak).not.toHaveBeenCalled();
  delete window.speechSynthesis;
  expect(canSpeak()).toBe(false); speak("hello", { onEnd: ended }); stopSpeaking();
  expect(ended).toHaveBeenCalledTimes(2);
});
it.each([
  [[{ lang: "fr-CA" }, { lang: "en-CA" }], "en-CA"],
  [[{ lang: "en-US", localService: true }, { lang: "en-GB" }], "en-US"],
  [[{ lang: "fr-CA" }, { lang: "en-GB" }], "en-GB"],
  [[], "en-CA"],
])("chooses an appropriate English voice", (voices, language) => {
  synth.getVoices.mockReturnValue(voices);
  const ended = vi.fn(); speak("Stand tall", { onEnd: ended });
  const utterance = synth.speak.mock.calls[0][0];
  expect(utterance.lang).toBe(language); expect(utterance.rate).toBe(.9);
  expect(utterance.text).toBe("Stand tall");
  utterance.onend(); utterance.onerror(); expect(ended).toHaveBeenCalledTimes(2);
});
it("forced reading works when muted and denied storage does not crash", () => {
  setSoundOn(false); speak("Read aloud", { force: true });
  expect(synth.speak).toHaveBeenCalledOnce();
  vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => { throw new Error("denied"); });
  vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => { throw new Error("denied"); });
  expect(isSoundOn()).toBe(true); expect(() => setSoundOn(true)).not.toThrow();
});
