import { beforeEach, expect, it, vi } from "vitest";

beforeEach(() => { vi.resetModules(); vi.useFakeTimers(); });
async function resolveDelay(promise) { await vi.runAllTimersAsync(); return promise; }

it("isolates returned plans, persists completion, and promotes the next stop", async () => {
  const api = await import("../src/api/index.js");
  const first = await resolveDelay(api.getToday());
  first.patient.firstName = "changed by caller";
  expect((await resolveDelay(api.getToday())).patient.firstName).toBe("Margaret");
  const after = await resolveDelay(api.saveExerciseResult({ planIndex: 1, exerciseId: "sit_to_stand", sides: [] }));
  expect(after.plan.map((p) => p.status)).toEqual(["done", "done", "next"]);
  expect(JSON.parse(sessionStorage.getItem("movemint.mock.today")).plan[1].status).toBe("done");
});
it("rejects identity mismatches and records an unwell report with a timestamp", async () => {
  const api = await import("../src/api/index.js");
  const before = await resolveDelay(api.getToday());
  const after = await resolveDelay(api.saveExerciseResult({ planIndex: 1, exerciseId: "wrong" }));
  expect(after.plan).toEqual(before.plan);
  await resolveDelay(api.reportUnwell({ exerciseId: "sit_to_stand" }));
  expect((await resolveDelay(api.getToday())).unwellReports[0]).toMatchObject({ exerciseId: "sit_to_stand", reportedAt: expect.any(String) });
});
it("supports preset states and simulated network failures", async () => {
  const api = await import("../src/api/index.js");
  window.history.replaceState(null, "", "/?state=restDay");
  expect((await resolveDelay(api.getToday())).plan).toEqual([]);
  window.history.replaceState(null, "", "/?state=error");
  const failure = expect(api.getToday()).rejects.toThrow("Mock network error");
  await vi.runAllTimersAsync(); await failure;
});
it("restores valid storage and gracefully handles corrupt or unavailable storage", async () => {
  sessionStorage.setItem("movemint.mock.today", JSON.stringify({ patient: { firstName: "Saved" }, plan: [] }));
  let api = await import("../src/api/index.js");
  expect((await resolveDelay(api.getToday())).patient.firstName).toBe("Saved");
  vi.resetModules(); sessionStorage.setItem("movemint.mock.today", "{");
  api = await import("../src/api/index.js");
  expect((await resolveDelay(api.getToday())).patient.firstName).toBe("Margaret");
  vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => { throw new Error("denied"); });
  await resolveDelay(api.saveExerciseResult({ planIndex: 99 }));
  expect((await resolveDelay(api.getToday())).plan).toHaveLength(3);
});
it("mock upload returns the session identity without network access", async () => {
  const api = await import("../src/api/index.js");
  expect(await resolveDelay(api.uploadSession({ session_id: "s1" }))).toMatchObject({ session_id: "s1", reps: [] });
});
it("real upload uses JSON and propagates server messages and HTTP fallback errors", async () => {
  vi.stubEnv("VITE_USE_MOCKS", "false");
  const fetch = vi.fn(); vi.stubGlobal("fetch", fetch);
  const api = await import("../src/api/index.js");
  fetch.mockResolvedValueOnce({ ok: true, json: async () => ({ reps: [1] }) });
  expect(await api.uploadSession({ session_id: "s" })).toEqual({ reps: [1] });
  expect(fetch).toHaveBeenCalledWith("/api/sessions", expect.objectContaining({ method: "POST", body: '{"session_id":"s"}' }));
  fetch.mockResolvedValueOnce({ ok: false, status: 400, json: async () => ({ error: "invalid pose" }) });
  await expect(api.uploadSession({})).rejects.toThrow("invalid pose");
  fetch.mockResolvedValueOnce({ ok: false, status: 503, json: async () => ({}) });
  await expect(api.uploadSession({})).rejects.toThrow("Upload failed (503)");
});
