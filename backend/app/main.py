"""MoveMint API.

Local:   uvicorn backend.app.main:app --reload --port 8000   (from the repo root)
Lambda:  handler = backend.app.main.handler                  (Mangum adapter)

Endpoints (same responses as a2/demo/server.py):
  GET  /api/health          liveness
  POST /api/sessions        body = frontend payload JSON; returns a processing summary
  GET  /api/sessions        every saved summary, newest first (from the sessions table)
"""

from datetime import datetime
from http import HTTPStatus
import json
import logging

from fastapi import Depends, FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response
from mangum import Mangum
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from starlette.exceptions import HTTPException as StarletteHTTPException

from a2.pipelines.shared.config import FrontendConfig

from . import models
from .config import Settings
from .db import make_engine, make_sessionmaker
from .sessions import MAX_BODY_BYTES, SessionProcessor

LOGGER = logging.getLogger("movemint.api")


def _dumps(content):
    return json.dumps(content, indent=2, default=str)


class DemoJSONResponse(Response):
    """Serializes like the demo server (indent=2, default=str), so dates and paths look the same."""

    media_type = "application/json"

    def render(self, content):
        return _dumps(content).encode("utf-8")


def save_session(db, summary, payload):
    """Index one processed upload. The stored summary is exactly what POST returned."""
    db.add(models.Session(
        session_id=payload["session_id"],
        participant_id=payload["participant_id"],
        exercise_id=payload["exercise_id"],
        captured_at=datetime.fromisoformat(payload["captured_at"]),
        landed_path=str(summary["paths"]["landed"]),
        summary=json.loads(_dumps(summary)),
    ))
    db.commit()


def create_app(settings=None, processor=None, engine=None):
    settings = settings or Settings.from_env()
    app = FastAPI(title="MoveMint API", default_response_class=DemoJSONResponse)
    app.state.settings = settings
    app.state.processor = processor
    app.state.sessionmaker = make_sessionmaker(engine) if engine is not None else None

    # Both are built on first use, so importing the app (e.g. on a Lambda cold start) reads no
    # config and opens no database connection.
    def get_processor():
        if app.state.processor is None:
            app.state.processor = SessionProcessor(FrontendConfig.load(settings.frontend_config))
        return app.state.processor

    def get_db():
        if app.state.sessionmaker is None:
            app.state.sessionmaker = make_sessionmaker(make_engine(settings.database_url))
        with app.state.sessionmaker() as db:
            yield db

    @app.exception_handler(StarletteHTTPException)
    async def unknown_path(request, exc):
        if exc.status_code in (HTTPStatus.NOT_FOUND, HTTPStatus.METHOD_NOT_ALLOWED):
            return DemoJSONResponse({"error": f"unknown path {request.url.path}"}, status_code=HTTPStatus.NOT_FOUND)
        return DemoJSONResponse({"error": exc.detail}, status_code=exc.status_code)

    @app.get("/api/health")
    def health():
        return {"ok": True}

    @app.get("/api/sessions")
    def list_sessions(db=Depends(get_db)):
        return list(db.scalars(select(models.Session.summary).order_by(models.Session.id.desc())))

    @app.post("/api/sessions")
    async def create_session(request: Request, db=Depends(get_db)):
        try:
            length = int(request.headers.get("content-length") or 0)
        except ValueError:
            length = 0
        if not 0 < length <= MAX_BODY_BYTES:
            return DemoJSONResponse({"error": f"body must be 1..{MAX_BODY_BYTES} bytes"},
                                    status_code=HTTPStatus.REQUEST_ENTITY_TOO_LARGE)
        body = await request.body()
        status, response, payload = await run_in_threadpool(get_processor().process, body)
        if status == HTTPStatus.OK:
            try:
                await run_in_threadpool(save_session, db, response, payload)
            except IntegrityError:
                db.rollback()
                LOGGER.warning("Session %s is already in the database", payload["session_id"])
                return DemoJSONResponse({"error": f"session {payload['session_id']} was already uploaded",
                                         "stage": "save"}, status_code=HTTPStatus.CONFLICT)
        return DemoJSONResponse(response, status_code=status)

    return app


logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
app = create_app()
handler = Mangum(app, lifespan="off")
