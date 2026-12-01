// After a camera session: the landmarks upload in the background, and the result is saved with the
// session summary and linked to the upload. Camera steps are stand-ins (they have their own tests).
import { gunzipSync } from "node:zlib";
import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { renderApp } from "./renderApp.jsx";

const T = { timeout: 5000 };
const camera = { start: vi.fn(), stop: vi.fn(), status: "ready", preload: () => Promise.resolve() };
vi.mock("@/hooks/useCamera.js", () => ({ useCamera: () => camera }));
vi.mock("@/components/session/CameraSetup.jsx", () => ({
  default: ({ onReady }) => <button onClick={onReady}>Camera ready</button>,
}));
const SUMMARY = {
  version: 1,
  recordingId: "rec-1",
  calibrationMs: 3000,
  liveReps: 2,
  reps: [
    { rep: 1, atMs: 5200, durationMs: 2200 },
    { rep: 2, atMs: 7900, durationMs: 2700 },
  ],
  feedback: [
    { atMs: 3000, text: "Now begin", tone: "good" },
    { atMs: 5200, text: "1", tone: "good" },
  ],
};
vi.mock("@/components/session/LiveSession.jsx", () => ({
  default: ({ onFinish }) => (
    <button
      onClick={() =>
        onFinish({
          exerciseId: "sit_to_stand",
          kind: "reps",
          mode: "live",
          target: { reps: 10 },
          sides: [{ side: null, reps: 2, seconds: 0 }],
          stoppedEarly: true,
          startedAt: "2026-11-25T15:00:00Z",
          endedAt: "2026-11-25T15:01:00Z",
          recording: {
            liveReps: 2,
            summary: SUMMARY,
            payload: { payload_version: "1", session_id: "rec-1", frames: [] },
          },
        })
      }
    >
      Finish exercise
    </button>
  ),
}));

const PLAN = {
  date: "2026-11-25",
  timezone: "America/Toronto",
  patient: { firstName: "Ada" },
  plan: [{ id: 42, exerciseId: "sit_to_stand", target: { reps: 10 }, minutes: 3, status: "next" }],
};

/** sessions: the answers to successive POST /api/sessions, e.g. [[500, {...}], [200, {...}]]. */
function realBackend(sessions) {
  vi.stubEnv("VITE_USE_MOCKS", "false");
  vi.stubEnv("VITE_DEV_TOKEN", "tok");
  const calls = [];
  const answers = [...sessions];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url, init = {}) => {
      const method = init.method ?? "GET";
      const gzipped = init.headers?.["Content-Encoding"] === "gzip";
      const text = gzipped ? gunzipSync(Buffer.from(init.body)).toString() : init.body;
      calls.push({ url, method, gzipped, body: text && JSON.parse(text) });
      let reply = [404, { error: "nope" }];
      if (url === "/api/me") reply = [200, { id: "u1", role: "patient", first_name: "Ada" }];
      if (url === "/api/today") reply = [200, PLAN];
      if (url === "/api/results") reply = [201, PLAN];
      if (url === "/api/sessions" && method === "POST") reply = answers.shift() ?? [200, { session_id: "rec-1" }];
      return new Response(JSON.stringify(reply[1]), {
        status: reply[0],
        headers: { "Content-Type": "application/json" },
      });
    }),
  );
  return calls;
}

async function doSession(user) {
  await renderApp("/session/sit_to_stand");
  await screen.findAllByRole("checkbox", {}, T);
  for (const box of screen.getAllByRole("checkbox")) await user.click(box);
  await user.click(screen.getAllByRole("button").find((b) => /ready|start|begin/i.test(b.textContent)));
  await user.click(await screen.findByRole("button", { name: "Camera ready" }, T));
  await user.click(await screen.findByRole("button", { name: "Finish exercise" }, T));
  await user.click(await screen.findByRole("button", { name: "Save and go to Today" }, T));
  await screen.findByRole("heading", { level: 1, name: /Ada/ }, T);
}
// (Modules are fresh in every test, so the queue of waiting uploads starts empty.)
const posts = (calls, url) => calls.filter((c) => c.url === url && c.method === "POST");

describe("after a camera session", () => {
  it("uploads the landmarks, then saves the result with the summary, linked to the session", async () => {
    const calls = realBackend([[200, { session_id: "rec-1", reps: [] }]]);
    await doSession(userEvent.setup());
    expect(posts(calls, "/api/sessions")).toHaveLength(1);
    expect(posts(calls, "/api/sessions")[0].body.session_id).toBe("rec-1");
    expect(posts(calls, "/api/sessions")[0].gzipped).toBe(true); // compressed: recordings are ~5 MB a minute
    const [saved] = posts(calls, "/api/results");
    expect(saved.body).toMatchObject({
      exerciseId: "sit_to_stand",
      mode: "live",
      planItemId: 42,
      sessionId: "rec-1",
      recordingId: "rec-1",
      liveSummary: SUMMARY,
    });
    expect(saved.body.recording).toBeUndefined(); // the landmarks never go inside the result
  });

  it("if the upload fails, the result is still saved, and the upload is tried again later", async () => {
    const calls = realBackend([
      [500, { error: "busy" }],
      [200, { session_id: "rec-1" }],
    ]);
    await doSession(userEvent.setup());
    const [saved] = posts(calls, "/api/results");
    expect(saved.body).toMatchObject({ recordingId: "rec-1", liveSummary: SUMMARY });
    expect(saved.body.sessionId).toBeUndefined();
    // Today tries the waiting upload again.
    await vi.waitFor(() => expect(posts(calls, "/api/sessions")).toHaveLength(2), T);
    const { pendingCount } = await import("@/lib/session/pendingUploads.js");
    await vi.waitFor(() => expect(pendingCount()).toBe(0), T);
  });

  it("an upload the server refuses isn't retried", async () => {
    const calls = realBackend([[422, { error: "bad payload", stage: "land" }]]);
    await doSession(userEvent.setup());
    expect(posts(calls, "/api/results")[0].body.sessionId).toBeUndefined();
    const { pendingCount } = await import("@/lib/session/pendingUploads.js");
    expect(pendingCount()).toBe(0);
    expect(posts(calls, "/api/sessions")).toHaveLength(1);
  });
});

describe("recording bodies", () => {
  it("gzipped JSON that unpacks to the payload; plain JSON where the browser can't compress", async () => {
    const { recordingBody } = await import("@/api/index.js");
    const payload = {
      payload_version: "1",
      session_id: "rec-9",
      frames: Array.from({ length: 300 }, (_, i) => ({ t_ms: i })),
    };
    const packed = await recordingBody(payload);
    expect(packed.headers).toEqual({ "Content-Encoding": "gzip" });
    expect(JSON.parse(gunzipSync(Buffer.from(packed.body)).toString())).toEqual(payload);
    expect(packed.body.length).toBeLessThan(JSON.stringify(payload).length / 3);
    vi.stubGlobal("CompressionStream", undefined);
    expect(await recordingBody(payload)).toEqual({ body: JSON.stringify(payload), headers: {} });
  });
});
