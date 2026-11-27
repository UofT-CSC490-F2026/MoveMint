"""Bounded feedback workers and application-owned HTTP connection pools."""

from concurrent.futures import ThreadPoolExecutor
from contextvars import ContextVar
from threading import Lock
from time import perf_counter


HTTP_TRACE = ContextVar("feedback_http_trace", default=None)
API_TRACE = ContextVar("feedback_api_trace", default=None)


def _request_started(request):
    trace = HTTP_TRACE.get()
    if trace is not None:
        attempt = {"started": perf_counter()}
        trace.append(attempt)
        request.extensions["movemint_feedback_attempt"] = attempt


def _response_received(response):
    attempt = response.request.extensions.get("movemint_feedback_attempt")
    if attempt is not None:
        attempt.update(seconds=perf_counter() - attempt["started"], status=response.status_code)


class FeedbackRuntime:
    """Share at most three active feedback tasks across sessions and reuse clients.

    Configuration and SDK loading remain lazy: local outcomes need neither a key
    nor an installed SDK. No generated cue is reused for a different rep.
    """

    def __init__(self, *, workers=3):
        self.executor = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="coaching")
        self._clients = {}
        self._lock = Lock()

    def client(self, config):
        from openai import DefaultHttpxClient, OpenAI

        with self._lock:
            if config not in self._clients:
                self._clients[config] = OpenAI(
                    api_key=config.api_key, timeout=config.timeout_seconds, max_retries=1,
                    http_client=DefaultHttpxClient(event_hooks={
                        "request": [_request_started], "response": [_response_received],
                    }),
                )
            return self._clients[config]

    def generate(self, prediction):
        from .llm_feedback import generate_feedback

        return generate_feedback(prediction, client_provider=self.client)

    def submit(self, generator, prediction):
        queued = perf_counter()

        def run():
            started = perf_counter()
            attempts = []
            api_calls = []
            token = HTTP_TRACE.set(attempts)
            api_token = API_TRACE.set(api_calls)
            try:
                result = generator(prediction)
                result["telemetry"] = {
                    **result.get("telemetry", {}),
                    "queue_s": round(started - queued, 6),
                    "worker_s": round(perf_counter() - started, 6),
                    "http_attempts": len(attempts),
                    "api_calls": len(api_calls),
                    "api_call_s": [round(seconds, 6) for seconds in api_calls],
                    "grounding_retries": max(0, len(api_calls) - 1),
                    "transport_retries": max(0, len(attempts) - len(api_calls)),
                    "http_responses": [
                        {"seconds": round(attempt["seconds"], 6), "status": attempt["status"]}
                        for attempt in attempts if "seconds" in attempt
                    ],
                }
                return result
            finally:
                HTTP_TRACE.reset(token)
                API_TRACE.reset(api_token)

        return self.executor.submit(run)

    def close(self):
        self.executor.shutdown(wait=True)
        with self._lock:
            for client in self._clients.values():
                client.close()
            self._clients.clear()
