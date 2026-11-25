import { useEffect, useRef } from "react";
import { PoseLandmarker } from "@mediapipe/tasks-vision";
import { CameraIcon } from "../Icons.jsx";

// Body joints only: shoulders, elbows, wrists, hips, knees, ankles (no face, hand or foot detail).
const BODY_POINTS = new Set([11, 12, 13, 14, 15, 16, 23, 24, 25, 26, 27, 28]);
const BODY_LINES = PoseLandmarker.POSE_CONNECTIONS.filter(({ start, end }) => BODY_POINTS.has(start) && BODY_POINTS.has(end));
const INK = "#102341"; // --color-ink
const GROUND = "#f5f1e6"; // --color-ground
const VISIBLE = 0.5;

const shown = (point) => (point.visibility ?? 1) >= VISIBLE;

/** Ground-coloured skeleton with an ink edge, so it reads on light and dark rooms alike. */
function drawSkeleton(canvas, video, result) {
  if (!canvas || !video?.videoWidth) return;
  if (canvas.width !== video.videoWidth || canvas.height !== video.videoHeight) {
    canvas.width = video.videoWidth;
    canvas.height = video.videoHeight;
  }
  const context = canvas.getContext("2d");
  if (!context) return; // no 2D canvas (e.g. tests)
  const { width, height } = canvas;
  context.clearRect(0, 0, width, height);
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

/** Where to stand: a tall frame in the middle of the view. Solid when the body is in place. */
function StandHere({ good }) {
  return (
    <svg
      viewBox="0 0 160 90"
      preserveAspectRatio="xMidYMid meet"
      className="pointer-events-none absolute inset-0 size-full"
      aria-hidden="true"
    >
      <rect x="56" y="4" width="48" height="82" rx="10" fill="none" stroke={INK} strokeOpacity="0.6" strokeWidth="2.6" />
      <rect
        x="56"
        y="4"
        width="48"
        height="82"
        rx="10"
        fill="none"
        stroke={GROUND}
        strokeWidth="1.3"
        strokeDasharray={good ? undefined : "5 3.5"}
      />
    </svg>
  );
}

/**
 * The live camera, mirrored like a mirror, with the skeleton drawn over it.
 * The "Camera on" badge is always shown while the view is on screen.
 */
export default function CameraView({ camera, guide = false, good = false, className = "w-full" }) {
  const canvasRef = useRef(null);
  const { attach, subscribe, videoRef } = camera;

  useEffect(
    () => subscribe((result) => drawSkeleton(canvasRef.current, videoRef.current, result)),
    [subscribe, videoRef],
  );

  return (
    <figure
      aria-label="Your camera view"
      className={`relative m-0 aspect-video overflow-hidden rounded-control bg-ink ${className}`}
    >
      <video ref={attach} playsInline muted className="absolute inset-0 size-full -scale-x-100 object-cover" />
      <canvas ref={canvasRef} aria-hidden="true" className="absolute inset-0 size-full -scale-x-100 object-cover" />
      {guide && <StandHere good={good} />}
      <figcaption className="absolute left-4 top-4 flex items-center gap-2 rounded-control bg-ink px-4 py-2 text-body font-bold text-ground">
        <CameraIcon className="size-7" />
        Camera on
      </figcaption>
    </figure>
  );
}
