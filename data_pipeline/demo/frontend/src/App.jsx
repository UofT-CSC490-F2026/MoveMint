import { useEffect, useRef, useState } from "react";
import { DrawingUtils, PoseLandmarker } from "@mediapipe/tasks-vision";
import { buildPayload, createLandmarker, createRepCounter, kneeAngle, landmarkRows } from "./pose.js";
import { readFeedbackStream } from "./feedback.js";

const COUNTDOWN_S = 5;
const CALIBRATION_MS = 3000;
const PHASE_TEXT = {
  off: "Camera off",
  loading: "Loading camera and pose model…",
  ready: "Ready. Press Start session.",
  countdown: "Get ready: stand facing the camera, whole body in view",
  calibrating: "Calibrating: stand still",
  exercising: "Standing capture finished; calibration will be checked after upload. Do your sit-to-stands, then press Stop & upload.",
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
  const feedbackSessionRef = useRef(null);
  const feedbackAbortRef = useRef(null);

  useEffect(() => () => feedbackAbortRef.current?.abort(), []);

  const [phase, setPhaseState] = useState("off");
  const [stats, setStats] = useState(statsRef.current);
  const [countdown, setCountdown] = useState(0);
  const [participantId, setParticipantId] = useState("demo-user");
  const [cameraView, setCameraView] = useState("oblique");
  const [result, setResult] = useState(null);
  const [error, setError] = useState(null);
  const [lastPayload, setLastPayload] = useState(null);
  const [history, setHistory] = useState([]);
  const [jointThreshold, setJointThreshold] = useState("0.5");
  const [useAiFeedback, setUseAiFeedback] = useState(true);
  const [feedbackLoading, setFeedbackLoading] = useState(false);
  const [feedbackError, setFeedbackError] = useState(null);
  const [analysisSettings, setAnalysisSettings] = useState(null);
  const [resettingReferences, setResettingReferences] = useState(false);
  const [resetMessage, setResetMessage] = useState(null);
  const [cameraLogs, setCameraLogs] = useState([]);
  const [logsError, setLogsError] = useState(null);
  const [replaying, setReplaying] = useState(null);

  const setPhase = (next) => {
    phaseRef.current = next;
    setPhaseState(next);
  };

  useEffect(() => {
    fetch("/api/sessions").then((r) => (r.ok ? r.json() : [])).then(setHistory).catch(() => {});
  }, [result?.session_id, feedbackLoading]);

  useEffect(() => {
    fetch("/api/health").then((r) => r.ok ? r.json() : null)
      .then((body) => setAnalysisSettings(body?.form_analysis ?? null)).catch(() => {});
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    setLogsError(null);
    setCameraLogs([]);
    fetch(`/api/camera-logs?${new URLSearchParams({ participant_id: participantId })}`, { signal: controller.signal })
      .then(async (response) => {
        const body = await response.json();
        if (!response.ok) throw new Error(body.error ?? "Camera log could not be loaded");
        setCameraLogs(body);
      }).catch((err) => { if (err.name !== "AbortError") setLogsError(err.message); });
    return () => controller.abort();
  }, [participantId, result?.session_id]);

  async function replayLog(log) {
    const actionStarted = performance.now();
    setReplaying(log.session_id);
    setError(null);
    setResult(null);
    feedbackSessionRef.current = null;
    feedbackAbortRef.current?.abort();
    setFeedbackLoading(false);
    setFeedbackError(null);
    try {
      const options = new URLSearchParams({ joint_flag_threshold: jointThreshold, llm: String(useAiFeedback) });
      const response = await fetch(`/api/replays?${options}`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ participant_id: log.participant_id, session_id: log.session_id }),
      });
      const body = await response.json();
      if (!response.ok) throw new Error(body.error ?? "Replay failed");
      setResult(body);
      if (body.reps.some((rep) => rep.assessment?.llm_feedback?.status === "pending")) {
        loadFeedback(body.session_id, actionStarted);
      }
    } catch (err) {
      setError(`Replay failed: ${err.message}`);
    } finally {
      setReplaying(null);
    }
  }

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
    feedbackSessionRef.current = null;
    feedbackAbortRef.current?.abort();
    setFeedbackLoading(false);
    setFeedbackError(null);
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
    const actionStarted = performance.now();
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
      const options = new URLSearchParams({ joint_flag_threshold: jointThreshold, llm: String(useAiFeedback) });
      const response = await fetch(`/api/sessions?${options}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const body = await response.json();
      if (!response.ok) throw new Error(`${response.status} at ${body.stage ?? "?"}: ${body.error}`);
      setResult({ ...body, live_rep_estimate: payload.client.live_rep_estimate });
      setPhase("done");
      if (body.reps.some((rep) => rep.assessment?.llm_feedback?.status === "pending")) {
        loadFeedback(body.session_id, actionStarted);
      }
    } catch (err) {
      console.error(err);
      setError(`Upload failed: ${err.message}`);
      setPhase("error");
    }
  }

  async function loadFeedback(sessionId, actionStarted = performance.now()) {
    feedbackAbortRef.current?.abort();
    const controller = new AbortController();
    feedbackAbortRef.current = controller;
    const requested = performance.now();
    let firstResult;
    feedbackSessionRef.current = sessionId;
    const isCurrent = () => feedbackSessionRef.current === sessionId
      && feedbackAbortRef.current === controller && !controller.signal.aborted;
    setFeedbackLoading(true);
    setFeedbackError(null);
    try {
      const response = await fetch("/api/feedback?stream=true", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ session_id: sessionId }),
        signal: controller.signal,
      });
      if (!response.ok) {
        const body = await response.json();
        throw new Error(body.error ?? "AI feedback request failed");
      }
      await readFeedbackStream(response, (event) => {
        if (!isCurrent()) return;
        const now = performance.now();
        if (event.type === "rep_feedback") firstResult ??= now;
        setResult((previous) => {
          if (previous?.session_id !== sessionId) return previous;
          const clientTimings = {
            ...previous.client_timings_s,
            ...(firstResult === undefined ? {} : {
              feedback_request_to_first_result: (firstResult - requested) / 1000,
              action_to_first_feedback: (firstResult - actionStarted) / 1000,
            }),
          };
          if (event.type === "snapshot" || event.type === "complete") {
            if (event.type === "complete") Object.assign(clientTimings, {
              feedback_request_total: (now - requested) / 1000,
              action_to_feedback_complete: (now - actionStarted) / 1000,
            });
            return { ...event.summary, live_rep_estimate: previous.live_rep_estimate, client_timings_s: clientTimings };
          }
          if (event.type !== "rep_feedback") return previous;
          return { ...previous, client_timings_s: clientTimings, reps: previous.reps.map((rep) =>
            rep.rep_index === event.rep_index
              ? { ...rep, assessment: { ...rep.assessment, llm_feedback: event.feedback } } : rep) };
        });
      });
    } catch {
      if (isCurrent()) {
        setFeedbackError("AI feedback could not be loaded. Your movement assessments and measured differences are available below.");
      }
    } finally {
      if (isCurrent()) setFeedbackLoading(false);
    }
  }

  async function resetReferences() {
    setResettingReferences(true);
    setResetMessage(null);
    setError(null);
    const participant = participantId;
    try {
      const response = await fetch("/api/references/reset", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ participant_id: participant }),
      });
      const body = await response.json();
      if (!response.ok) throw new Error(body.error ?? "Reference reset failed");
      feedbackSessionRef.current = null;
      feedbackAbortRef.current?.abort();
      setFeedbackLoading(false);
      setFeedbackError(null);
      setResult(null);
      if (landmarkerRef.current) setPhase("ready");
      setResetMessage(`References reset for ${participant} across all camera views. The next three usable movement reps will form new references. Session history is preserved.`);
    } catch (err) {
      setError(err.message);
    } finally {
      setResettingReferences(false);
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
  const thresholdValid = jointThreshold.trim() !== "" && Number.isFinite(Number(jointThreshold)) && Number(jointThreshold) >= 0;
  const controlsLocked = recording || phase === "countdown" || phase === "uploading" || resettingReferences || Boolean(replaying);

  return (
    <main>
      <header>
        <h1>MoveMint capture demo</h1>
        <p className="muted">Browser MediaPipe → landmarks JSON → Python backend → silver → inference gold</p>
      </header>

      <section className="controls">
        <label>
          Participant ID
          <input value={participantId} onChange={(e) => { setParticipantId(e.target.value); setResetMessage(null); }} disabled={controlsLocked} />
        </label>
        <button onClick={resetReferences} disabled={controlsLocked || !participantId.trim()}>
          {resettingReferences ? "Resetting references…" : "Reset participant references"}
        </button>
        <label>
          Camera view
          <select value={cameraView} onChange={(e) => setCameraView(e.target.value)} disabled={controlsLocked}>
            <option value="front">front</option>
            <option value="oblique">oblique (recommended)</option>
            <option value="side">side</option>
          </select>
        </label>
        <label>
          Joint flag threshold
          <input type="number" min="0" step="0.1" value={jointThreshold}
            onChange={(e) => setJointThreshold(e.target.value)} disabled={controlsLocked} aria-invalid={!thresholdValid} />
        </label>
        <label className="checkbox-label">
          <input type="checkbox" checked={useAiFeedback} onChange={(e) => setUseAiFeedback(e.target.checked)} disabled={controlsLocked} />
          Generate AI feedback
        </label>
        {!cameraOn && <button onClick={startCamera} disabled={phase === "loading" || controlsLocked}>Start camera</button>}
        {cameraOn && !recording && phase !== "countdown" && phase !== "uploading" && (
          <button onClick={startSession} disabled={!thresholdValid || controlsLocked}>Start session</button>
        )}
        {(recording || phase === "countdown") && <button className="danger" onClick={cancelSession}>Cancel</button>}
        {phase === "exercising" && <button className="primary" onClick={stopAndUpload} disabled={!thresholdValid}>Stop &amp; upload</button>}
        {lastPayload && !recording && <button onClick={downloadPayload}>Download last payload</button>}
      </section>

      <p className="muted">The first three usable movement reps establish references, which are reused across sessions until reset. Later reps receive assessments. A higher joint threshold shows fewer flags.</p>
      {resetMessage && <p className="notice" role="status">{resetMessage}</p>}
      {!thresholdValid && <p className="error" role="alert">Enter a finite, nonnegative joint flag threshold.</p>}
      {analysisSettings?.status === "unavailable" && <p className="notice">{analysisSettings.error ?? "Form assessment is unavailable on this backend. Capture and movement measurements remain available."}</p>}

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

      <section aria-labelledby="camera-log-title">
        <h2 id="camera-log-title">Camera log</h2>
        <p className="muted">Replay a saved capture for {participantId} with the default sit-to-stand model (kinecal-v4). Leave Generate AI feedback checked to test GPT without recording again.</p>
        <p className="muted small">References come from earlier saved captures in the same camera view. Live reference resets do not apply to replay.</p>
        <p className="muted small">For replay testing, GPT also reviews available reference comparisons when no findings pass the threshold. Those observations do not explain the classifier decision or establish form errors.</p>
        {logsError && <p role="alert" className="notice">{logsError}</p>}
        {replaying && <p role="status">Reprocessing the saved camera log…</p>}
        {!cameraLogs.length && !logsError && <p className="muted">No saved captures for this participant.</p>}
        {cameraLogs.length > 0 && <table>
          <thead><tr><th>Captured</th><th>Session</th><th>View</th><th>Frames</th><th>Replay</th></tr></thead>
          <tbody>{cameraLogs.map((log) => <tr key={log.session_id}>
            <td>{new Date(log.captured_at).toLocaleString()}</td>
            <td className="mono">{log.session_id.slice(0, 8)}</td>
            <td>{log.camera_view}</td><td>{log.frames}</td>
            <td><button onClick={() => replayLog(log)} disabled={controlsLocked || phase === "loading" || !thresholdValid}>
              {replaying === log.session_id ? "Replaying…" : useAiFeedback ? "Replay & get feedback" : "Replay"}
            </button></td>
          </tr>)}</tbody>
        </table>}
      </section>

      {result && <Results result={result} feedbackLoading={feedbackLoading} feedbackError={feedbackError} />}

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

function Results({ result, feedbackLoading, feedbackError }) {
  const { silver, calibration, reps, baseline } = result;
  const calOk = calibration.calibration_status === "ok";
  return (
    <section className="results">
      <h2>Results</h2>
      {result.replay_source_session_id && <p className="notice">Replay of {result.replay_source_session_id.slice(0, 8)} using the default sit-to-stand model. {result.replay_reference_policy}</p>}
      {!calOk && <p className="error" role="alert">
        Camera calibration did not pass ({calibration.calibration_status.replaceAll("_", " ")}).
        Movement tracking may still be usable, but these reps cannot become references or receive form assessments.
        {calibration.calibration_status === "not_still" && " On your next session, remain standing still throughout the three-second standing capture. Tracking noise can also cause this check to fail."}
      </p>}
      <RepAssessments reps={reps} analysis={result.form_analysis} feedbackLoading={feedbackLoading} feedbackError={feedbackError} />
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
              <th>Trunk lean</th><th>Asym.</th><th>Leg</th><th>Tracking usable</th><th>ROM vs baseline</th>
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

function RepAssessments({ reps, analysis, feedbackLoading, feedbackError }) {
  if (!analysis) return null;
  const jointName = (name) => name.replaceAll("_", " ");
  const title = (assessment) => {
    if (assessment.status === "assessed") return (assessment.needs_review ?? !assessment.predicted_correct) ? "Flagged for review" : "Looks correct";
    return ({ calibration_reference: "Reference rep", awaiting_reference: "Needs reference reps",
      insufficient_data: "Insufficient movement data", unavailable: "Assessment unavailable", error: "Assessment unavailable" })[assessment.status] ?? "Assessment unavailable";
  };
  return (
    <div className="form-assessments">
      <h3>Movement feedback</h3>
      <p className="muted">Reference reps collected: {analysis.reference_reps_used ?? 0} / {analysis.reference_reps_required ?? 3} for this participant and camera view.</p>
      {analysis.status === "unavailable" && <p className="notice">{analysis.error}</p>}
      {feedbackLoading && <p role="status" className="notice">Writing your AI feedback. Your movement assessments are ready below.</p>}
      {feedbackError && <p role="alert" className="notice">{feedbackError}</p>}
      <div className="assessment-grid">
        {reps.map((rep) => {
          const assessment = rep.assessment;
          if (!assessment) return null;
          const ai = assessment.llm_feedback;
          const flagged = assessment.status === "assessed" && (assessment.needs_review ?? !assessment.predicted_correct);
          return (
            <article key={rep.rep_index} className={`card assessment-card ${flagged ? "assessment-flagged" : ""}`}>
              <h4>Rep {rep.rep_index + 1} <span className="assessment-status">{title(assessment)}</span></h4>
              {assessment.status !== "assessed" && <p>{assessment.message}</p>}
              {ai && <div className="ai-feedback">
                <strong>Coaching feedback</strong>
                {ai.status === "pending" && <p>{feedbackError ? "AI feedback is unavailable for this request." : "Waiting for AI feedback…"}</p>}
                {ai.status === "error" && <p role="status">{ai.message}</p>}
                {ai.summary && <p>{ai.summary}</p>}
              </div>}
              {assessment.status === "assessed" && <details>
                <summary>Movement details</summary>
                <p>{assessment.message}</p>
                {(assessment.movement_findings ?? []).map((finding) => (
                  <p className="movement-finding" key={finding.feature}>{finding.comparison.description}</p>
                ))}
                {assessment.flagged_joints?.length > 0 && <p><strong>Joints involved: </strong>{assessment.flagged_joints.map((joint) => jointName(joint.name)).join(", ")}.</p>}
                {(assessment.flagged_joint_groups ?? []).map((group) => (
                  <div className="movement-finding" key={group.group}>
                    <strong>{jointName(group.group)}</strong>
                    <ul>{(group.descriptions ?? []).map((description, index) => <li key={index}>{description}</li>)}</ul>
                  </div>
                ))}
                {(assessment.unlocalized_flags ?? []).map((finding) => (
                  <p className="movement-finding" key={finding.feature}>{finding.comparison?.description}</p>
                ))}
                {flagged && !assessment.flagged_joint_ids?.length && !assessment.unlocalized_flags?.length && !assessment.movement_findings?.length && <p className="muted">No feature effects passed the current joint flag threshold.</p>}
                {ai?.feedback_basis === "measurement_comparisons" && <p className="muted small">Replay coaching uses measured comparisons rather than model-attributed findings.</p>}
                <p className="muted small">Research model: measurements and flags do not establish a specific mistake.</p>
              </details>}
            </article>
          );
        })}
      </div>
    </div>
  );
}
