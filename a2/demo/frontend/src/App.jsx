import { useEffect, useRef, useState } from "react";
import { DrawingUtils, PoseLandmarker } from "@mediapipe/tasks-vision";
import { buildPayload, createLandmarker, createRepCounter, kneeAngle, landmarkRows } from "./pose.js";

const COUNTDOWN_S = 5;
const CALIBRATION_MS = 3000;
const PHASE_TEXT = {
  off: "Camera off",
  loading: "Loading camera and pose model…",
  ready: "Ready. Press Start session.",
  countdown: "Get ready: stand facing the camera, whole body in view",
  calibrating: "Calibrating: stand still",
  exercising: "Do your sit-to-stands, then press Stop & upload",
  uploading: "Uploading and processing…",
  done: "Processed. See results below.",
  error: "Error",
};

const fmt = (value, digits = 1) =>
  value === null || value === undefined ? "–" : typeof value === "number" ? value.toFixed(digits) : String(value);

/** Capture timestamp in ms for one video frame, from the clock chosen at the start of recording. */
function frameTime(source, now, meta) {
  if (source === "captureTime") return meta.captureTime;
  if (source === "mediaTime") return meta.mediaTime * 1000;
  return now;
}

export default function App() {
  const videoRef = useRef(null);
  const canvasRef = useRef(null);
  const landmarkerRef = useRef(null);
  const delegateRef = useRef(null);
  const phaseRef = useRef("off");
  const sessionRef = useRef(null); // {frames, t0, timeSource, counter, capturedAt}
  const statsRef = useRef({ fps: 0, poses: 0, knee: NaN, frames: 0, reps: 0, lastUi: 0, lastNow: 0 });

  const [phase, setPhaseState] = useState("off");
  const [stats, setStats] = useState(statsRef.current);
  const [countdown, setCountdown] = useState(0);
  const [participantId, setParticipantId] = useState("demo-user");
  const [cameraView, setCameraView] = useState("oblique");
  const [result, setResult] = useState(null);
  const [error, setError] = useState(null);
  const [lastPayload, setLastPayload] = useState(null);
  const [history, setHistory] = useState([]);

  const setPhase = (next) => {
    phaseRef.current = next;
    setPhaseState(next);
  };

  useEffect(() => {
    fetch("/api/sessions").then((r) => (r.ok ? r.json() : [])).then(setHistory).catch(() => {});
  }, [result]);

  async function startCamera() {
    setError(null);
    setPhase("loading");
    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        video: { width: { ideal: 1280 }, height: { ideal: 720 }, frameRate: { ideal: 30 } },
        audio: false,
      });
      const video = videoRef.current;
      video.srcObject = stream;
      await video.play();
      const { landmarker, delegate } = await createLandmarker();
      landmarkerRef.current = landmarker;
      delegateRef.current = delegate;
      setPhase("ready");
      scheduleFrame();
    } catch (err) {
      console.error(err);
      setError(`Could not start camera or model: ${err.message}`);
      setPhase("error");
    }
  }

  function scheduleFrame() {
    const video = videoRef.current;
    if (video.requestVideoFrameCallback) video.requestVideoFrameCallback(onFrame);
    else requestAnimationFrame((now) => onFrame(now, {}));
  }

  function onFrame(now, meta) {
    const video = videoRef.current;
    const landmarker = landmarkerRef.current;
    if (!landmarker || !video.srcObject) return;
    const result = landmarker.detectForVideo(video, now);
    draw(result);

    const world = result.worldLandmarks.length === 1 ? result.worldLandmarks[0] : null;
    const knee = kneeAngle(world);
    const s = statsRef.current;
    s.fps = s.lastNow ? 0.9 * s.fps + 0.1 * (1000 / (now - s.lastNow)) : 0;
    s.lastNow = now;
    s.poses = result.landmarks.length;
    s.knee = knee;

    const session = sessionRef.current;
    if (session && (phaseRef.current === "calibrating" || phaseRef.current === "exercising")) {
      if (!session.timeSource) {
        session.timeSource = Number.isFinite(meta.captureTime) ? "captureTime"
          : Number.isFinite(meta.mediaTime) ? "mediaTime" : "performance.now";
      }
      const t = frameTime(session.timeSource, now, meta);
      if (session.t0 === null) session.t0 = t;
      const tMs = t - session.t0;
      const single = result.landmarks.length === 1;
      session.frames.push({
        t_ms: Math.round(tMs * 1000) / 1000,
        n_poses: result.landmarks.length,
        image: single ? landmarkRows(result.landmarks[0]) : null,
        world: single ? landmarkRows(result.worldLandmarks[0]) : null,
      });
      s.frames = session.frames.length;
      if (tMs >= CALIBRATION_MS) {
        if (phaseRef.current === "calibrating") setPhase("exercising");
        s.reps = session.counter.update(knee, tMs);
      }
    }
    if (now - s.lastUi > 200) {
      s.lastUi = now;
      setStats({ ...s });
    }
    scheduleFrame();
  }

  function draw(result) {
    const video = videoRef.current;
    const canvas = canvasRef.current;
    if (canvas.width !== video.videoWidth) {
      canvas.width = video.videoWidth;
      canvas.height = video.videoHeight;
    }
    const ctx = canvas.getContext("2d");
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    const utils = new DrawingUtils(ctx);
    const color = result.landmarks.length === 1 ? "#22c55e" : "#ef4444";
    for (const points of result.landmarks) {
      utils.drawConnectors(points, PoseLandmarker.POSE_CONNECTIONS, { color, lineWidth: 3 });
      utils.drawLandmarks(points, { color: "#ffffff", fillColor: color, radius: 3 });
    }
  }

  function startSession() {
    setResult(null);
    setError(null);
    sessionRef.current = null;
    statsRef.current.reps = 0;
    statsRef.current.frames = 0;
    setPhase("countdown");
    let remaining = COUNTDOWN_S;
    setCountdown(remaining);
    const timer = setInterval(() => {
      remaining -= 1;
      setCountdown(remaining);
      if (phaseRef.current !== "countdown") return clearInterval(timer);
      if (remaining <= 0) {
        clearInterval(timer);
        sessionRef.current = {
          frames: [], t0: null, timeSource: null, counter: createRepCounter(),
          capturedAt: new Date().toISOString(), sessionId: crypto.randomUUID(),
        };
        setPhase("calibrating");
      }
    }, 1000);
  }

  async function stopAndUpload() {
    const session = sessionRef.current;
    sessionRef.current = null;
    if (!session || session.frames.length === 0) {
      setPhase("ready");
      return;
    }
    setPhase("uploading");
    const payload = buildPayload({
      sessionId: session.sessionId, participantId, cameraView, capturedAt: session.capturedAt,
      calibrationMs: CALIBRATION_MS, frames: session.frames, video: videoRef.current,
      delegate: delegateRef.current, timeSource: session.timeSource,
    });
    payload.client.live_rep_estimate = session.counter.update(NaN, 0);
    setLastPayload(payload);
    try {
      const response = await fetch("/api/sessions", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const body = await response.json();
      if (!response.ok) throw new Error(`${response.status} at ${body.stage ?? "?"}: ${body.error}`);
      setResult({ ...body, live_rep_estimate: payload.client.live_rep_estimate });
      setPhase("done");
    } catch (err) {
      console.error(err);
      setError(`Upload failed: ${err.message}`);
      setPhase("error");
    }
  }

  function cancelSession() {
    sessionRef.current = null;
    setPhase("ready");
  }

  function downloadPayload() {
    const blob = new Blob([JSON.stringify(lastPayload)], { type: "application/json" });
    const link = document.createElement("a");
    link.href = URL.createObjectURL(blob);
    link.download = `${lastPayload.session_id}.json`;
    link.click();
    URL.revokeObjectURL(link.href);
  }

  const cameraOn = !["off", "loading"].includes(phase) && landmarkerRef.current;
  const recording = phase === "calibrating" || phase === "exercising";

  return (
    <main>
      <header>
        <h1>MoveMint capture demo</h1>
        <p className="muted">Browser MediaPipe → landmarks JSON → Python backend → silver → inference gold</p>
      </header>

      <section className="controls">
        <label>
          Participant ID
          <input value={participantId} onChange={(e) => setParticipantId(e.target.value)} disabled={recording} />
        </label>
        <label>
          Camera view
          <select value={cameraView} onChange={(e) => setCameraView(e.target.value)} disabled={recording}>
            <option value="front">front</option>
            <option value="oblique">oblique (recommended)</option>
            <option value="side">side</option>
          </select>
        </label>
        {!cameraOn && <button onClick={startCamera} disabled={phase === "loading"}>Start camera</button>}
        {cameraOn && !recording && phase !== "countdown" && phase !== "uploading" && (
          <button onClick={startSession}>Start session</button>
        )}
        {(recording || phase === "countdown") && <button className="danger" onClick={cancelSession}>Cancel</button>}
        {phase === "exercising" && <button className="primary" onClick={stopAndUpload}>Stop &amp; upload</button>}
        {lastPayload && !recording && <button onClick={downloadPayload}>Download last payload</button>}
      </section>

      <div className={`banner phase-${phase}`}>
        {phase === "countdown" ? `${PHASE_TEXT.countdown} (${countdown})` : PHASE_TEXT[phase]}
      </div>
      {error && <div className="error">{error}</div>}

      <section className="stage">
        <div className="mirror">
          <video ref={videoRef} playsInline muted />
          <canvas ref={canvasRef} />
        </div>
        <aside className="live">
          <h2>Live</h2>
          <dl>
            <dt>FPS</dt><dd>{fmt(stats.fps)}</dd>
            <dt>Poses in frame</dt><dd className={stats.poses === 1 ? "ok" : "bad"}>{stats.poses}</dd>
            <dt>Knee angle</dt><dd>{fmt(stats.knee)}°</dd>
            <dt>Frames recorded</dt><dd>{stats.frames}</dd>
            <dt>Live rep estimate</dt><dd>{stats.reps}</dd>
          </dl>
          <p className="muted small">
            Green skeleton = exactly one person (frame is used). Red = zero or several people (frame is dropped).
          </p>
        </aside>
      </section>

      {result && <Results result={result} />}

      {history.length > 0 && (
        <section>
          <h2>Sessions processed by this server</h2>
          <table>
            <thead><tr><th>Session</th><th>Participant</th><th>Calibration</th><th>Reps</th><th>Detected</th></tr></thead>
            <tbody>
              {history.map((h) => (
                <tr key={h.session_id}>
                  <td className="mono">{h.session_id.slice(0, 8)}</td>
                  <td>{h.participant_id}</td>
                  <td>{h.calibration.calibration_status}</td>
                  <td>{h.reps.length}</td>
                  <td>{fmt(h.silver.detection_rate * 100, 0)}%</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      )}
    </main>
  );
}

function Results({ result }) {
  const { silver, calibration, reps, baseline } = result;
  const calOk = calibration.calibration_status === "ok";
  return (
    <section className="results">
      <h2>Results</h2>
      <div className="cards">
        <div className="card">
          <h3>Silver</h3>
          <dl>
            <dt>Frames kept / received</dt><dd>{silver.frames_kept} / {silver.frames_received}</dd>
            <dt>Detected</dt><dd>{silver.frames_detected} ({fmt(silver.detection_rate * 100, 0)}%)</dd>
            <dt>Zero/multi pose</dt><dd>{silver.frames_multi_or_no_pose}</dd>
            <dt>Duplicate timestamps</dt><dd>{silver.frames_dropped_duplicate_time}</dd>
            <dt>Median FPS</dt><dd>{fmt(silver.median_fps)}</dd>
            <dt>Largest gap</dt><dd>{silver.max_frame_gap_ms} ms</dd>
          </dl>
        </div>
        <div className="card">
          <h3>Calibration <span className={calOk ? "ok" : "bad"}>{calibration.calibration_status}</span></h3>
          <dl>
            <dt>Camera tilt</dt><dd>{fmt(calibration.camera_tilt_deg)}°</dd>
            <dt>Joints visible</dt><dd>{fmt((calibration.visible_frac ?? 0) * 100, 0)}%</dd>
            <dt>Body in frame</dt><dd>{calibration.in_frame_frac === null ? "–" : `${fmt(calibration.in_frame_frac * 100, 0)}%`}</dd>
            <dt>Motion (std)</dt><dd>{fmt((calibration.motion_std_m ?? NaN) * 100)} cm</dd>
            <dt>Flipped frames rejected</dt><dd>{calibration.frames_rejected_implausible}</dd>
            <dt>Standing knee</dt><dd>{fmt(calibration.knee_stand_ref_deg)}°</dd>
            <dt>Thigh / shank</dt><dd>{fmt(calibration.thigh_length_m, 2)} / {fmt(calibration.shank_length_m, 2)} m</dd>
          </dl>
        </div>
        <div className="card">
          <h3>Reps</h3>
          <dl>
            <dt>Backend (auto-segmented)</dt><dd>{reps.length}</dd>
            <dt>Live estimate</dt><dd>{result.live_rep_estimate}</dd>
            <dt>Baseline reps used</dt><dd>{baseline ? baseline.n_reps_used : "–"}</dd>
            <dt>Baseline knee ROM</dt><dd>{baseline ? `${fmt(baseline.knee_rom_ref_deg)}°` : "–"}</dd>
          </dl>
        </div>
      </div>
      {reps.length > 0 ? (
        <table>
          <thead>
            <tr>
              <th>#</th><th>Start–end (s)</th><th>Duration</th><th>Rise</th><th>Knee min/max</th><th>Knee ROM</th>
              <th>Trunk lean</th><th>Asym.</th><th>Leg</th><th>Usable</th><th>ROM vs baseline</th>
            </tr>
          </thead>
          <tbody>
            {reps.map((r) => (
              <tr key={r.rep_index}>
                <td>{r.rep_index}</td>
                <td>{fmt(r.start_ms / 1000)}–{fmt(r.end_ms / 1000)}</td>
                <td>{fmt(r.rep_duration_ms / 1000)} s</td>
                <td>{r.rise_duration_ms === null ? "–" : `${fmt(r.rise_duration_ms / 1000)} s`}</td>
                <td>{fmt(r.knee_angle_min_deg, 0)}° / {fmt(r.knee_angle_max_deg, 0)}°</td>
                <td>{fmt(r.knee_rom_deg)}°</td>
                <td>{fmt(r.trunk_lean_max_deg)}°</td>
                <td>{fmt(r.knee_asymmetry_max_deg)}°</td>
                <td>{r.signal_leg}</td>
                <td className={r.is_usable ? "ok" : "bad"}>{r.is_usable ? "yes" : r.exclusion_reason}</td>
                <td>{r.knee_rom_ratio_to_baseline === null ? "–" : `${fmt(r.knee_rom_ratio_to_baseline * 100, 0)}%`}</td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : (
        <p className="error">No reps were detected. Sit fully down (knee below 120°) and stand fully up (above 150°).</p>
      )}
      <details>
        <summary>Raw response</summary>
        <pre>{JSON.stringify(result, null, 2)}</pre>
      </details>
    </section>
  );
}
