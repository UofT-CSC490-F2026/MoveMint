// The session upload is a contract with the pipeline (data_pipeline/adapters/frontend.py, validate_payload),
// which the backend runs on every upload. This writes what the app really sends to test/__contract__/; the
// backend test test_frontend_upload_contract.py checks those files with validate_payload.
//
// If this fails, the upload's shape changed. Make sure that's on purpose and the pipeline accepts it, then
// update the files with: npx vitest run -u test/uploadContract.test.js
import { describe, expect, it } from "vitest";
import { CALIBRATION_MS, createLiveSession } from "@/lib/session/liveSession.js";
import { pose } from "./poses.js";

const FRAME = 1000 / 30;
const KEEP_FRAMES = 3; // the shape is the contract, so a few frames are enough and keep the files small

function record({ exerciseId, side = null, reps = 0 }) {
  const session = createLiveSession({
    exerciseId,
    target: 3,
    side,
    clock: () => new Date("2026-11-25T15:00:00Z"),
  });
  session.startCalibration();
  let t = 0;
  const run = (ms, make) => {
    for (const end = t + ms; t < end; t += FRAME) session.frame(make(), t, {});
  };
  run(CALIBRATION_MS + 100, () => pose());
  for (let i = 0; i < reps; i += 1) {
    run(400, () => pose({ knee: 90 }));
    run(400, () => pose({ knee: 170 }));
  }
  const payload = session.payload({ videoWidth: 1280, videoHeight: 720 }, "GPU");
  // Values that change between runs or machines, not part of the shape.
  return {
    ...payload,
    session_id: "contract-session",
    client: { ...payload.client, user_agent: "contract-test" },
    frames: payload.frames.slice(0, KEEP_FRAMES),
  };
}

describe("the session upload the pipeline receives", () => {
  it("sit-to-stand, with calibration and a live rep estimate", async () => {
    const payload = record({ exerciseId: "sit_to_stand", reps: 1 });
    expect(payload.calibration).not.toBeNull();
    await expect(JSON.stringify(payload, null, 1) + "\n").toMatchFileSnapshot(
      "./__contract__/upload-sit_to_stand.json",
    );
  });

  it("a one-sided exercise sends its side", async () => {
    const payload = record({ exerciseId: "side_leg_raise", side: "left" });
    expect(payload.side).toBe("left");
    await expect(JSON.stringify(payload, null, 1) + "\n").toMatchFileSnapshot(
      "./__contract__/upload-side_leg_raise-left.json",
    );
  });
});
