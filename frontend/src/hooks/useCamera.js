// @ts-check
// One camera and one pose model for the whole session. The session page owns this hook, so the
// camera stays on from camera setup through the count-in and the exercise, and each step's
// <CameraView> just attaches to it. Steps listen to pose results with subscribe().
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { createLandmarker } from "@/lib/pose/pose.js";

const TIMING_FRAMES = 120; // about 4 s at 30 frames a second

/** Plain categories for the problem screens. */
function classify(error) {
  switch (error?.name) {
    case "NotAllowedError":
    case "SecurityError":
      return "denied";
    case "NotFoundError":
    case "OverconstrainedError":
      return "notfound";
    case "NotReadableError":
    case "AbortError":
      return "inuse";
    default:
      return "unknown";
  }
}

/**
 * status:  "idle" | "starting" | "ready" | "error"
 * problem: null | "denied" | "notfound" | "inuse" | "lost" | "model" | "graphics" | "tracking" | "unsupported" | "unknown"
 */
export function useCamera() {
  const [status, setStatus] = useState("idle");
  const [problem, setProblem] = useState(null);
  const videoRef = useRef(null);
  const streamRef = useRef(null);
  const modelPromise = useRef(null); // Promise<{ landmarker, delegate }>
  const model = useRef(null); // the resolved value, read on every frame
  const listeners = useRef(new Set());
  const lastTimestamp = useRef(-1);
  // How long pose detection takes per frame (the last TIMING_FRAMES), for the ?debugFall=1 overlay: it runs on
  // the main thread, so on an older tablet a slow frame delays buttons and speech too (plan 9.4).
  const detectMs = useRef([]);

  const stopTracks = useCallback(() => {
    streamRef.current?.getTracks().forEach((track) => {
      track.onended = null;
      track.stop();
    });
    streamRef.current = null;
    if (videoRef.current) videoRef.current.srcObject = null;
  }, []);

  /** Start downloading the pose model early (it is several MB), so it is ready when the camera is. */
  const preload = useCallback(() => {
    if (!modelPromise.current) {
      const promise = createLandmarker();
      modelPromise.current = promise;
      promise.then(
        (value) => {
          if (modelPromise.current === promise) model.current = value;
          else value.landmarker.close(); // the session ended while it loaded
        },
        () => {
          if (modelPromise.current === promise) modelPromise.current = null; // allow a retry
        },
      );
    }
    return modelPromise.current;
  }, []);

  const fail = useCallback(
    (kind) => {
      stopTracks();
      const failed = model.current;
      model.current = null;
      modelPromise.current = null;
      if (failed) {
        try {
          failed.landmarker.close();
        } catch (error) {
          console.warn("Pose model cleanup failed", error);
        }
      }
      setProblem(kind);
      setStatus("error");
    },
    [stopTracks],
  );

  const start = useCallback(async () => {
    if (!navigator.mediaDevices?.getUserMedia) {
      fail("unsupported");
      return;
    }
    setProblem(null);
    setStatus("starting");
    let stream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({
        video: { width: { ideal: 1280 }, height: { ideal: 720 }, frameRate: { ideal: 30 } },
        audio: false,
      });
    } catch (error) {
      console.warn("Camera did not start", error);
      fail(classify(error));
      return;
    }
    streamRef.current = stream;
    stream.getVideoTracks().forEach((track) => {
      track.onended = () => fail("lost"); // unplugged, or turned off by the system
    });
    try {
      await preload();
    } catch (error) {
      console.warn("Pose model did not load", error);
      fail(error?.name === "WebGLUnavailableError" ? "graphics" : "model");
      return;
    }
    if (streamRef.current === stream) setStatus("ready");
  }, [fail, preload]);

  const stop = useCallback(() => {
    stopTracks();
    setProblem(null);
    setStatus("idle");
  }, [stopTracks]);

  /** Callback ref for a <video>: shows the stream and runs pose detection on each new frame. */
  const attach = useCallback(
    (video) => {
      videoRef.current = video;
      if (!video || !streamRef.current) return;
      video.srcObject = streamRef.current;
      video.muted = true;
      video.play().catch(() => {});

      const schedule = () =>
        video.requestVideoFrameCallback ? video.requestVideoFrameCallback(step) : requestAnimationFrame((t) => step(t));
      function step(now, meta = {}) {
        if (videoRef.current !== video || !streamRef.current) return; // detached or stopped
        const landmarker = model.current?.landmarker;
        if (landmarker && video.readyState >= 2 && now > lastTimestamp.current) {
          lastTimestamp.current = now; // MediaPipe needs strictly increasing timestamps
          let result;
          try {
            const started = performance.now();
            result = landmarker.detectForVideo(video, now);
            detectMs.current.push(performance.now() - started);
            if (detectMs.current.length > TIMING_FRAMES) detectMs.current.shift();
          } catch (error) {
            console.warn("Pose detection failed on a frame", error);
            // A failed graph can keep allocating work on every frame until WASM
            // runs out of memory. Stop it and let Try again build a fresh model.
            fail("tracking");
            return;
          }
          if (result) for (const listener of listeners.current) listener(result, now, meta);
        }
        schedule();
      }
      schedule();
    },
    [fail],
  );

  /** Listen to every pose result: (result, now, frameMetadata). Returns an unsubscribe function. */
  const subscribe = useCallback((listener) => {
    listeners.current.add(listener);
    return () => {
      listeners.current.delete(listener);
    };
  }, []);

  // Leaving the session turns the camera off and frees the model.
  // Leaving the page turns the camera off and frees the pose model: pages using the camera needn't.
  useEffect(
    () => () => {
      stopTracks();
      model.current?.landmarker.close();
      model.current = null;
      modelPromise.current = null;
    },
    [stopTracks],
  );

  // Reads a ref, so it never changes; effects can depend on it without restarting.
  const delegate = useCallback(() => model.current?.delegate ?? null, []);
  /** Pose detection time over the last frames: { frames, averageMs, slowMs (the slowest 5%) }, or null. */
  const detectTiming = useCallback(() => {
    const times = detectMs.current;
    if (!times.length) return null;
    const sorted = [...times].sort((a, b) => a - b);
    return {
      frames: times.length,
      averageMs: times.reduce((sum, ms) => sum + ms, 0) / times.length,
      slowMs: sorted[Math.min(sorted.length - 1, Math.floor(sorted.length * 0.95))],
    };
  }, []);

  return useMemo(
    () => ({
      status,
      problem,
      start,
      stop,
      preload,
      attach,
      subscribe,
      videoRef,
      delegate,
      detectTiming,
    }),
    [status, problem, start, stop, preload, attach, subscribe, delegate, detectTiming],
  );
}
