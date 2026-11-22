"""MoveMint API.

Local:   uvicorn backend.app.main:app --reload --port 8000   (from the repo root)
Lambda:  handler = backend.app.main.handler                  (Mangum adapter)

Endpoints (same responses as a2/demo/server.py):
  GET  /api/health          liveness
  POST /api/sessions        body = frontend payload JSON; returns a processing summary
  GET  /api/sessions        summaries processed since the server started (newest first)
"""

from http import HTTPStatus
import json
import logging

from fastapi import FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response
from mangum import Mangum
from starlette.exceptions import HTTPException as StarletteHTTPException

from a2.pipelines.shared.config import FrontendConfig

from .config import Settings
from .sessions import MAX_BODY_BYTES, SessionProcessor


class DemoJSONResponse(Response):
    """Serializes like the demo server (indent=2, default=str), so dates and paths look the same."""

    media_type = "application/json"

    def render(self, content):
        return json.dumps(content, indent=2, default=str).encode("utf-8")


def create_app(settings=None, processor=None):
    settings = settings or Settings.from_env()
    app = FastAPI(title="MoveMint API", default_response_class=DemoJSONResponse)
    app.state.settings = settings
    app.state.processor = processor

    def get_processor():
        # Built on first use, so importing the app (e.g. on a Lambda cold start) reads no config.
        if app.state.processor is None:
            app.state.processor = SessionProcessor(FrontendConfig.load(settings.frontend_config))
        return app.state.processor

    @app.exception_handler(StarletteHTTPException)
    async def unknown_path(request, exc):
        if exc.status_code in (HTTPStatus.NOT_FOUND, HTTPStatus.METHOD_NOT_ALLOWED):
            return DemoJSONResponse({"error": f"unknown path {request.url.path}"}, status_code=HTTPStatus.NOT_FOUND)
        return DemoJSONResponse({"error": exc.detail}, status_code=exc.status_code)

    @app.get("/api/health")
    def health():
        return {"ok": True}

    @app.get("/api/sessions")
    def list_sessions():
        return get_processor().list()

    @app.post("/api/sessions")
    async def create_session(request: Request):
        try:
            length = int(request.headers.get("content-length") or 0)
        except ValueError:
            length = 0
        if not 0 < length <= MAX_BODY_BYTES:
            return DemoJSONResponse({"error": f"body must be 1..{MAX_BODY_BYTES} bytes"},
                                    status_code=HTTPStatus.REQUEST_ENTITY_TOO_LARGE)
        body = await request.body()
        status, response = await run_in_threadpool(get_processor().process, body)
        return DemoJSONResponse(response, status_code=status)

    return app


logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
app = create_app()
handler = Mangum(app, lifespan="off")
