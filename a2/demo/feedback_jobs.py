"""Per-session feedback jobs with replayable progress for duplicate subscribers."""

from copy import deepcopy
import logging
from threading import Condition, Thread
from time import perf_counter

LOGGER = logging.getLogger(__name__)


class FeedbackJob:
    """One producer per session; readers never hold a lock while the LLM runs."""

    def __init__(self, summary, analysis, publish):
        self.summary = deepcopy(summary)
        self.analysis = analysis
        self.publish = publish
        self.condition = Condition()
        self.events = [{"type": "snapshot", "summary": deepcopy(summary)}]
        self.done = False
        self.thread = Thread(target=self._run, name="session-feedback", daemon=True)

    def _run(self):
        started = perf_counter()
        try:
            updates = self.analysis.iter_feedback(self.summary) if self.analysis is not None else ()
            for update in updates:
                elapsed = round(perf_counter() - started, 6)
                self.summary.setdefault("timings_s", {}).setdefault("feedback_first_result", elapsed)
                self.publish(deepcopy(self.summary), False)
                with self.condition:
                    self.events.append({"type": "rep_feedback", **deepcopy(update), "elapsed_s": elapsed})
                    self.condition.notify_all()
        except Exception:
            # Never expose internal exception text or discard the local assessment.
            self.summary["feedback_error"] = "AI feedback could not be completed. Movement assessments remain available."
            for rep in self.summary["reps"]:
                assessment = rep.get("assessment", {})
                if assessment.get("llm_feedback", {}).get("status") == "pending":
                    assessment["llm_feedback"] = {"status": "error", "message": self.summary["feedback_error"]}
        finally:
            self.summary.setdefault("timings_s", {})["feedback_total"] = round(perf_counter() - started, 6)
            try:
                self.publish(deepcopy(self.summary), True)
            except Exception as error:
                LOGGER.warning("Feedback persistence failed (%s)", type(error).__name__)
                self.summary["feedback_persistence_error"] = "Feedback is available but could not be saved."
            with self.condition:
                self.events.append({"type": "complete", "summary": deepcopy(self.summary)})
                self.done = True
                self.condition.notify_all()

    def stream(self):
        """Replay completed events to duplicates; a disconnect does not cancel the job."""
        position = 0
        while True:
            with self.condition:
                self.condition.wait_for(lambda: position < len(self.events) or self.done, timeout=5)
                events = self.events[position:]
                position += len(events)
                done = self.done
            if not events and not done:
                yield {"type": "heartbeat"}
            yield from events
            if done:
                return

    def result(self):
        with self.condition:
            self.condition.wait_for(lambda: self.done)
            return deepcopy(self.events[-1]["summary"])
