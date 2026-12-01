// Puts MediaPipe's WebAssembly and the pose model in public/mediapipe/ (git-ignored), so the app serves them
// itself: a session never contacts a CDN (privacy, a strict Content-Security-Policy, and it works where
// those sites are blocked). Runs before `npm run dev` and `npm run build`.
//   - the WebAssembly comes from the installed @mediapipe/tasks-vision, so it always matches its JS;
//   - the model is downloaded once, checked against MODEL_SHA256, and kept in node_modules/.cache.
import { createHash } from "node:crypto";
import { copyFileSync, existsSync, mkdirSync, readFileSync, readdirSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const frontend = join(dirname(fileURLToPath(import.meta.url)), "..");
const out = join(frontend, "public", "mediapipe");
const wasmFrom = join(frontend, "node_modules", "@mediapipe", "tasks-vision", "wasm");

const MODEL_FILE = "pose_landmarker_full.task";
const MODEL_URL =
  "https://storage.googleapis.com/mediapipe-models/pose_landmarker/pose_landmarker_full/float16/1/pose_landmarker_full.task";
// The model the pipeline was built against (data/models/pose_landmarker_full.task). A different file fails.
const MODEL_SHA256 = "5134a3aad27a58b93da0088d431f366da362b44e3ccfbe3462b3827a839011b1";
const cache = join(frontend, "node_modules", ".cache", "movemint", MODEL_FILE);

const sha256 = (bytes) => createHash("sha256").update(bytes).digest("hex");

mkdirSync(join(out, "wasm"), { recursive: true });
for (const file of readdirSync(wasmFrom)) copyFileSync(join(wasmFrom, file), join(out, "wasm", file));

if (!existsSync(cache) || sha256(readFileSync(cache)) !== MODEL_SHA256) {
  console.log(`mediapipe-assets: downloading ${MODEL_FILE} (once)`);
  const response = await fetch(MODEL_URL);
  if (!response.ok) throw new Error(`mediapipe-assets: ${MODEL_URL} answered ${response.status}`);
  const bytes = Buffer.from(await response.arrayBuffer());
  if (sha256(bytes) !== MODEL_SHA256) {
    throw new Error(`mediapipe-assets: ${MODEL_FILE} doesn't match MODEL_SHA256; check the model before changing it`);
  }
  mkdirSync(dirname(cache), { recursive: true });
  writeFileSync(cache, bytes);
}
copyFileSync(cache, join(out, MODEL_FILE));
console.log("mediapipe-assets: public/mediapipe ready");
