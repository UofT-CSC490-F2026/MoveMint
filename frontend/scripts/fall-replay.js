#!/usr/bin/env node
// Replays recorded camera sessions through the fall detector, frame by frame, as the live session would:
// from the end of calibration, with the recording's own timestamps and picture size.
//
//   node scripts/fall-replay.js ../data/frontend/landing            every recording under a folder
//   node scripts/fall-replay.js a.json b.json --json                 machine-readable output
//
// Input: the session payloads the browser uploads (data/frontend/landing/<participant>/<id>.json):
// { exercise_id, calibration: {end_ms}, client: {video_width, video_height}, frames: [{t_ms, n_poses,
// image: [[x, y, z, visibility, presence] x 33] | null}] }. Other pose sources (public fall datasets)
// can be converted to this shape and replayed the same way.
//
// For each recording: any fall it would have flagged (trigger and time), and how close it came
// (longest lying hold, fast-drop hold, longest time unseen after going down), to show the margin.
import { readFileSync, readdirSync, statSync } from "node:fs";
import { join, relative } from "node:path";
import { fileURLToPath } from "node:url";
import { createFallDetector, FALL_LIMITS } from "../src/lib/fallDetection.js";

const point = ([x, y, z, visibility, presence]) => ({ x, y, z, visibility, presence });

/** One recorded frame as a MediaPipe result: one person's landmarks, or n_poses placeholders. */
export function frameResult(frame) {
  if (frame.n_poses === 1 && Array.isArray(frame.image)) return { landmarks: [frame.image.map(point)] };
  return { landmarks: Array.from({ length: frame.n_poses ?? 0 }, () => []) };
}

/** Replay one recording. Returns { frames, seconds, falls: [{trigger, atMs}], closest }. */
export function replay(recording) {
  const detector = createFallDetector();
  const aspect = (recording.client?.video_width / recording.client?.video_height) || 16 / 9;
  const start = recording.calibration?.end_ms ?? 0;
  const frames = recording.frames.filter((f) => f.t_ms >= start);
  const falls = [];
  const closest = { lyingMs: 0, heldMs: 0, unseenAfterDownMs: 0 };
  for (const frame of frames) {
    const event = detector.update(frameResult(frame), frame.t_ms, aspect);
    const info = detector.inspect();
    closest.lyingMs = Math.max(closest.lyingMs, info.lyingMs ?? 0);
    closest.heldMs = Math.max(closest.heldMs, info.heldMs ?? 0);
    if (info.wentDown) closest.unseenAfterDownMs = Math.max(closest.unseenAfterDownMs, info.unseenMs ?? 0);
    if (event) {
      falls.push({ trigger: event.trigger, atMs: Math.round(frame.t_ms) });
      detector.reset(); // carry on, to find every one
    }
  }
  const seconds = frames.length ? (frames.at(-1).t_ms - frames[0].t_ms) / 1000 : 0;
  return { frames: frames.length, seconds, falls, closest };
}

function recordingFiles(paths) {
  const out = [];
  for (const path of paths) {
    if (statSync(path).isDirectory()) {
      out.push(...recordingFiles(readdirSync(path).filter((n) => !n.startsWith(".")).map((n) => join(path, n))));
    } else if (path.endsWith(".json")) out.push(path);
  }
  return out.sort();
}

function main(args) {
  const asJson = args.includes("--json");
  const paths = args.filter((a) => !a.startsWith("--"));
  if (!paths.length) {
    console.error("Usage: node scripts/fall-replay.js <recording.json | folder>... [--json]");
    process.exit(2);
  }
  const results = recordingFiles(paths).map((file) => {
    const recording = JSON.parse(readFileSync(file, "utf8"));
    return { file: relative(process.cwd(), file), exercise: recording.exercise_id, view: recording.camera_view,
             ...replay(recording) };
  });
  if (asJson) {
    console.log(JSON.stringify(results, null, 2));
  } else {
    const s = (ms) => (ms / 1000).toFixed(1);
    for (const r of results) {
      const near = `closest: lying ${s(r.closest.lyingMs)}/${s(FALL_LIMITS.lyingHoldMs)}s, ` +
        `fast drop ${s(r.closest.heldMs)}/${s(FALL_LIMITS.holdMs)}s, unseen after down ${s(r.closest.unseenAfterDownMs)}/${s(FALL_LIMITS.lostMs)}s`;
      const flagged = r.falls.length ? `FLAGGED ${r.falls.map((f) => `${f.trigger}@${s(f.atMs)}s`).join(", ")}` : "ok";
      console.log(`${flagged.padEnd(9)} ${r.file} (${r.exercise}, ${r.view}, ${r.seconds.toFixed(0)} s) ${near}`);
    }
    const flagged = results.filter((r) => r.falls.length);
    const minutes = results.reduce((sum, r) => sum + r.seconds, 0) / 60;
    console.log(`\n${results.length} recordings, ${minutes.toFixed(1)} min after calibration: ` +
      `${flagged.length} flagged, ${results.reduce((n, r) => n + r.falls.length, 0)} falls in total`);
  }
  process.exitCode = results.some((r) => r.falls.length) ? 1 : 0;
}

if (process.argv[1] && fileURLToPath(import.meta.url) === process.argv[1]) main(process.argv.slice(2));
