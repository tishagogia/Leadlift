"""FastAPI application. Run: uvicorn leadlift.api.app:app --reload"""

from __future__ import annotations

import logging

from fastapi import BackgroundTasks, FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session, sessionmaker

from leadlift import __version__
from leadlift.api.proposals import router as proposals_router
from leadlift.core.config import Settings, get_settings
from leadlift.crm import CRMAdapter
from leadlift.db.session import make_session_factory
from leadlift.ingest.signature import verify_v3
from leadlift.ingest.webhooks import BadPayload, parse_events, process_pending, store_events

log = logging.getLogger(__name__)


def _default_crm(settings: Settings) -> CRMAdapter | None:
    token = settings.hubspot_token.get_secret_value()
    if not token:
        return None  # events are stored and processed once a CRM is configured
    from leadlift.crm.hubspot import HubSpotAdapter

    return HubSpotAdapter(token)


def create_app(
    settings: Settings | None = None,
    session_factory: sessionmaker[Session] | None = None,
    crm: CRMAdapter | None = None,
) -> FastAPI:
    settings = settings or get_settings()
    app = FastAPI(title="Leadlift", version=__version__)
    app.state.settings = settings
    app.state.sf = session_factory or make_session_factory(settings.database_url)
    app.state.crm = crm if crm is not None else _default_crm(settings)

    app.include_router(proposals_router)

    @app.get("/health")
    def health() -> dict:
        return {"status": "ok", "version": __version__}

    @app.post("/webhooks/hubspot")
    async def hubspot_webhook(request: Request, background: BackgroundTasks):
        body = await request.body()  # raw bytes: the signature is over these exact bytes
        headers = {k.lower(): v for k, v in request.headers.items()}
        uri = _signed_uri(request, settings.public_base_url)
        ok, reason = verify_v3(
            settings.hubspot_app_secret.get_secret_value(), request.method, uri, body, headers
        )
        if not ok:
            log.warning("webhook rejected: %s", reason)
            return JSONResponse({"detail": "invalid signature"}, status_code=401)
        try:
            events = parse_events(body)
        except BadPayload as exc:
            return JSONResponse({"detail": str(exc)}, status_code=400)
        new = await run_in_threadpool(store_events, app.state.sf, events)
        background.add_task(process_pending, app.state.sf, app.state.crm)
        return {"received": len(events), "new": new}

    return app


def _signed_uri(request: Request, public_base_url: str) -> str:
    """HubSpot signs the PUBLIC URL (e.g. the ngrok domain), not what uvicorn sees locally."""
    if not public_base_url:
        return str(request.url)
    query = f"?{request.url.query}" if request.url.query else ""
    return public_base_url.rstrip("/") + request.url.path + query


app = create_app()
