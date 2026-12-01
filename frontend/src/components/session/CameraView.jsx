import { useEffect, useRef, useState } from "react";
import { PoseLandmarker } from "@mediapipe/tasks-vision";
import { CameraIcon } from "@/components/ui/Icons.jsx";
import { bodyOutline, outlineCentre } from "@/lib/pose/bodyOutline.js";
import { readDisplay, showOutline, showSkeleton } from "@/lib/display.js";

// Body joints only: shoulders, elbows, wrists, hips, knees, ankles (no face, hand or foot detail).
const BODY_POINTS = new Set([11, 12, 13, 14, 15, 16, 23, 24, 25, 26, 27, 28]);
const BODY_LINES = PoseLandmarker.POSE_CONNECTIONS.filter(
  ({ start, end }) => BODY_POINTS.has(start) && BODY_POINTS.has(end),
);
// The theme's colours (index.css), read as each frame is drawn, so the high-contrast setting applies to the
// canvas too, even when it's changed mid-session from Help. These are only used if the page has none.
const FALLBACK = { ink: "#102341", ground: "#f5f1e6", mint: "#055443" };
function themeColours() {
  const style = getComputedStyle(document.documentElement);
  const read = (name) => style.getPropertyValue(`--color-${name}`).trim() || FALLBACK[name];
  return { ink: read("ink"), ground: read("ground"), mint: read("mint") };
}
const VISIBLE = 0.5;
const FOLLOW = 0.2; // how quickly the outline follows the person, per frame

const shown = (point) => (point.visibility ?? 1) >= VISIBLE;

/**
 * Where to stand: a body outline that follows the person left and right. Dashed until they are in place,
 * then solid and filled (never colour alone). Mint on a ground edge, so from across the room it looks
 * different from the person's own skeleton (ground on an ink edge).
 */
function drawOutline(context, centre, good, { ground, mint }) {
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
    context.fillStyle = mint;
    context.fill();
  }
  context.globalAlpha = 0.9;
  context.strokeStyle = ground;
  context.lineWidth = line * 2.4;
  if (!good) context.setLineDash([line * 4, line * 2.5]);
  context.stroke();
  context.globalAlpha = 1;
  context.strokeStyle = mint;
  context.lineWidth = line * 1.2;
  context.stroke();
  context.restore();
}

/** The outline (when there is a guide), then a ground-coloured skeleton with an ink edge, so it reads on
 * light and dark rooms alike. */
function draw(canvas, video, result, guide, skeleton) {
  if (!canvas || !video?.videoWidth) return;
  if (canvas.width !== video.videoWidth || canvas.height !== video.videoHeight) {
    canvas.width = video.videoWidth;
    canvas.height = video.videoHeight;
  }
  const context = canvas.getContext("2d");
  if (!context) return; // no 2D canvas (e.g. tests)
  const { width, height } = canvas;
  context.clearRect(0, 0, width, height);
  const colours = themeColours();
  if (guide) drawOutline(context, guide.centre, guide.good, colours);
  if (!skeleton || result.landmarks.length !== 1) return;

  const points = result.landmarks[0];
  const line = Math.max(4, width / 160);
  context.lineCap = "round";
  context.lineJoin = "round";
  for (const [lineWidth, colour] of [
    [line * 2, colours.ink],
    [line, colours.ground],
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
      [radius + line / 2, colours.ink],
      [radius, colours.ground],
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
 * Either can be hidden in Settings (lib/display.js showSkeleton, showOutline); both show by default.
 * The "Camera on" badge is shown on the picture unless badge is false (the full-screen view shows it in a
 * corner card instead, so something always says the camera is on).
 * fill: fill the box it is given (any shape) and show the whole picture, with dark bars where the shapes
 * differ, so the edges (feet, head) are never cut off. Otherwise the view is 16:9 and fills it.
 */
export default function CameraView({
  camera,
  guide = false,
  good = false,
  fill = false,
  badge = true,
  className = "w-full",
}) {
  const canvasRef = useRef(null);
  const guideRef = useRef({ centre: 0.5 });
  const [shown] = useState(readDisplay); // Settings can't change during a session
  Object.assign(guideRef.current, { on: guide && showOutline(shown), good }); // read on every frame
  const { attach, subscribe, videoRef } = camera;
  const fit = fill ? "object-contain" : "object-cover"; // the skeleton is fitted the same way as the video

  useEffect(
    () =>
      subscribe((result) => {
        const outline = guideRef.current;
        outline.centre += (outlineCentre(result) - outline.centre) * FOLLOW;
        draw(canvasRef.current, videoRef.current, result, outline.on ? outline : null, showSkeleton(shown));
      }),
    [subscribe, videoRef, shown],
  );

  return (
    <figure
      aria-label="Your camera view"
      className={`relative m-0 overflow-hidden rounded-control bg-ink ${fill ? "" : "aspect-video"} ${className}`}
    >
      <video ref={attach} playsInline muted className={`absolute inset-0 size-full -scale-x-100 ${fit}`} />
      <canvas ref={canvasRef} aria-hidden="true" className={`absolute inset-0 size-full -scale-x-100 ${fit}`} />
      {badge && (
        <figcaption className="absolute left-4 top-4 flex items-center gap-2 rounded-control bg-ink px-4 py-2 text-body font-bold text-ground">
          <CameraIcon className="size-7" />
          Camera on
        </figcaption>
      )}
    </figure>
  );
}
