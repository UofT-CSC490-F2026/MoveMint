import { useEffect, useRef } from "react";
import { PoseLandmarker } from "@mediapipe/tasks-vision";
import { CameraIcon } from "@/components/ui/Icons.jsx";
import { bodyOutline, outlineCentre } from "@/lib/pose/bodyOutline.js";

// Body joints only: shoulders, elbows, wrists, hips, knees, ankles (no face, hand or foot detail).
const BODY_POINTS = new Set([11, 12, 13, 14, 15, 16, 23, 24, 25, 26, 27, 28]);
const BODY_LINES = PoseLandmarker.POSE_CONNECTIONS.filter(({ start, end }) => BODY_POINTS.has(start) && BODY_POINTS.has(end));
const INK = "#102341"; // --color-ink
const GROUND = "#f5f1e6"; // --color-ground
const MINT = "#055443"; // --color-mint
const VISIBLE = 0.5;
const FOLLOW = 0.2; // how quickly the outline follows the person, per frame

const shown = (point) => (point.visibility ?? 1) >= VISIBLE;

/**
 * Where to stand: a body outline that follows the person left and right. Dashed until they are in place,
 * then solid and filled (never colour alone). Mint on a ground edge, so from across the room it looks
 * different from the person's own skeleton (ground on an ink edge).
 */
function drawOutline(context, centre, good) {
  const { width, height } = context.canvas;
  const { head, body } = bodyOutline(centre, width, height);
  const line = Math.max(4, height / 110);
  context.save();
  context.lineJoin = "round";
  context.beginPath();
  body.forEach(([x, y], index) => (index === 0 ? context.moveTo(x, y) : context.lineTo(x, y)));
  context.closePath();
  context.moveTo(head.x + head.radius, head.y);
  context.arc(head.x, head.y, head.radius, 0, Math.PI * 2);
  if (good) {
    context.globalAlpha = 0.3;
    context.fillStyle = MINT;
    context.fill();
  }
  context.globalAlpha = 0.9;
  context.strokeStyle = GROUND;
  context.lineWidth = line * 2.4;
  if (!good) context.setLineDash([line * 4, line * 2.5]);
  context.stroke();
  context.globalAlpha = 1;
  context.strokeStyle = MINT;
  context.lineWidth = line * 1.2;
  context.stroke();
  context.restore();
}

/** The outline (when there is a guide), then a ground-coloured skeleton with an ink edge, so it reads on
 * light and dark rooms alike. */
function draw(canvas, video, result, guide) {
  if (!canvas || !video?.videoWidth) return;
  if (canvas.width !== video.videoWidth || canvas.height !== video.videoHeight) {
    canvas.width = video.videoWidth;
    canvas.height = video.videoHeight;
  }
  const context = canvas.getContext("2d");
  if (!context) return; // no 2D canvas (e.g. tests)
  const { width, height } = canvas;
  context.clearRect(0, 0, width, height);
  if (guide) drawOutline(context, guide.centre, guide.good);
  if (result.landmarks.length !== 1) return;

  const points = result.landmarks[0];
  const line = Math.max(4, width / 160);
  context.lineCap = "round";
  context.lineJoin = "round";
  for (const [lineWidth, colour] of [
    [line * 2, INK],
    [line, GROUND],
  ]) {
    context.strokeStyle = colour;
    context.lineWidth = lineWidth;
    context.beginPath();
    for (const { start, end } of BODY_LINES) {
      const a = points[start];
      const b = points[end];
      if (!shown(a) || !shown(b)) continue;
      context.moveTo(a.x * width, a.y * height);
      context.lineTo(b.x * width, b.y * height);
    }
    context.stroke();
  }
  const nose = points[0];
  if (shown(nose)) {
    const radius = line * 2.5;
    for (const [r, colour] of [
      [radius + line / 2, INK],
      [radius, GROUND],
    ]) {
      context.fillStyle = colour;
      context.beginPath();
      context.arc(nose.x * width, nose.y * height, r, 0, Math.PI * 2);
      context.fill();
    }
  }
}

/**
 * The live camera, mirrored like a mirror, with the skeleton (and, with guide, the outline) drawn over it.
 * The "Camera on" badge is shown on the picture unless badge is false (the full-screen view shows it in a
 * corner card instead, so something always says the camera is on).
 * fill: fill the box it is given (any shape) and show the whole picture, with dark bars where the shapes
 * differ, so the edges (feet, head) are never cut off. Otherwise the view is 16:9 and fills it.
 */
export default function CameraView({ camera, guide = false, good = false, fill = false, badge = true, className = "w-full" }) {
  const canvasRef = useRef(null);
  const guideRef = useRef({ centre: 0.5 });
  Object.assign(guideRef.current, { on: guide, good }); // read on every frame
  const { attach, subscribe, videoRef } = camera;
  const fit = fill ? "object-contain" : "object-cover"; // the skeleton is fitted the same way as the video

  useEffect(
    () =>
      subscribe((result) => {
        const outline = guideRef.current;
        outline.centre += (outlineCentre(result) - outline.centre) * FOLLOW;
        draw(canvasRef.current, videoRef.current, result, outline.on ? outline : null);
      }),
    [subscribe, videoRef],
  );

  return (
    <figure
      aria-label="Your camera view"
      className={`relative m-0 overflow-hidden rounded-control bg-ink ${fill ? "" : "aspect-video"} ${className}`}
    >
      <video ref={attach} playsInline muted className={`absolute inset-0 size-full -scale-x-100 ${fit}`} />
      <canvas ref={canvasRef} aria-hidden="true" className={`absolute inset-0 size-full -scale-x-100 ${fit}`} />
      {badge && <figcaption className="absolute left-4 top-4 flex items-center gap-2 rounded-control bg-ink px-4 py-2 text-body font-bold text-ground">
        <CameraIcon className="size-7" />
        Camera on
      </figcaption>}
    </figure>
  );
}
