"""FastAPI application. Run: uvicorn leadlift.api.app:app --reload"""

from __future__ import annotations

from fastapi import FastAPI

from leadlift import __version__


def create_app() -> FastAPI:
    app = FastAPI(title="Leadlift", version=__version__)

    @app.get("/health")
    def health() -> dict:
        return {"status": "ok", "version": __version__}

    return app


app = create_app()
