/** Keep the active assessment and cue; coalesce subsequent attempts into one pending snapshot. */
export const ASSESSMENT_TIMEOUT_MS = 60000;
export const COACHING_TIMEOUT_MS = 45000;

export function createLiveCoaching({
  request,
  onCue,
  onState = () => {},
  onAssessment = () => {},
  clock = () => performance.now(),
  setTimer = setTimeout,
  clearTimer = clearTimeout,
}) {
  let active = null;
  let pending = null;
  let generation = 0;
  let closed = false;
  let delay = null;
  let standing = null;
  let lowest = null;
  let returnedAt = null;

  function queue(payload) {
    pending = { payload, startedAt: clock(), retries: 0 };
    clearTimer(delay);
    delay = setTimer(() => {
      delay = null;
      void drain();
    }, 150);
  }

  async function drain() {
    if (closed || active || !pending) return;
    const item = pending;
    pending = null;
    const controller = new AbortController();
    active = controller;
    const epoch = generation;
    let receivedAssessment = false;
    let awaitingCompletedRep = false;
    onState({ status: "checking", message: "Checking your movement. Please stay in view." });
    const reportFailure = (reason, message) => {
      if (!closed && epoch === generation)
        onState({
          status: receivedAssessment ? "coaching_unavailable" : "unavailable",
          reason,
          message,
        });
    };
    let deadline;
    const armDeadline = (milliseconds, reason, message) => {
      clearTimer(deadline);
      deadline = setTimer(() => {
        controller.abort();
        reportFailure(reason, message);
      }, milliseconds);
    };
    armDeadline(ASSESSMENT_TIMEOUT_MS, "assessment_timeout", "Movement checking took too long. Your count is on hold.");
    try {
      await request(item.payload(), {
        signal: controller.signal,
        onEvent(event) {
          if (closed || controller.signal.aborted || epoch !== generation) return;
          if (event.type === "snapshot") {
            receivedAssessment = true;
            // Classification and optional generated wording have separate budgets and failure states.
            armDeadline(
              COACHING_TIMEOUT_MS,
              "coaching_timeout",
              "The spoken coaching cue took too long. Movement checking is still available.",
            );
            const reps = event.summary.reps;
            awaitingCompletedRep =
              event.summary.attempt_status === "awaiting_completed_rep" || (Array.isArray(reps) && reps.length === 0);
            onState(
              awaitingCompletedRep
                ? {
                    status: "awaiting_completed_rep",
                    message: "Please finish the movement and hold still briefly so I can check it.",
                  }
                : event.summary.form_analysis,
            );
            for (const rep of event.summary.reps ?? []) onAssessment(rep);
            const latest = reps?.at(-1)?.assessment;
            if (latest && latest.status !== "assessed" && latest.status !== "calibration_reference") {
              onState({
                status: "assessment_blocked",
                message: latest.message ?? "This movement could not be checked. Please try again.",
              });
            }
          }
          if (event.type !== "rep_feedback") return;
          const feedback = event.feedback;
          if (feedback?.status === "error") {
            onState({ status: "coaching_unavailable", reason: "feedback_error", message: feedback.message });
            return;
          }
          if (feedback?.status !== "generated" || !feedback.summary?.trim()) return;
          onCue({
            text: feedback.summary,
            repIndex: event.rep_index,
            source: feedback.source ?? "llm",
            heuristic: feedback.selected ?? null,
            latencyMs: Math.round(clock() - item.startedAt),
            telemetry: feedback.telemetry,
          });
        },
      });
    } catch (error) {
      if (error.name !== "AbortError") reportFailure("request_failed", error.message);
    } finally {
      clearTimer(deadline);
      if (active === controller) active = null;
      if (!closed && epoch === generation) {
        if (awaitingCompletedRep && !pending && item.retries < 2) {
          pending = { ...item, retries: item.retries + 1 };
          delay = setTimer(() => {
            delay = null;
            void drain();
          }, 500);
        } else {
          if (awaitingCompletedRep && !pending)
            onState({
              status: "assessment_blocked",
              reason: "no_completed_rep",
              message: "I couldn't find a completed movement. Please stand still briefly, then try another repetition.",
            });
          void drain();
        }
      }
    }
  }

  return {
    submit(payload) {
      if (closed) return;
      standing = lowest = returnedAt = null;
      queue(payload);
    },
    // Detect returned attempts independently of the full-depth counter: shallow attempts still need coaching.
    observe(knee, now, payload) {
      if (closed || !Number.isFinite(knee)) return;
      standing ??= knee;
      standing = Math.max(standing, knee);
      lowest = Math.min(lowest ?? knee, knee);
      if (standing - lowest < 20) return;
      if (knee < standing - 10) {
        returnedAt = null;
        return;
      }
      returnedAt ??= now;
      if (now - returnedAt < 300) return;
      lowest = knee;
      returnedAt = null;
      // The return hold supplies the server's segmentation dwell; capture at send time.
      queue(payload);
    },
    suspend() {
      generation += 1;
      pending = null;
      clearTimer(delay);
      active?.abort();
      standing = lowest = returnedAt = null;
    },
    close() {
      closed = true;
      this.suspend();
    },
  };
}
