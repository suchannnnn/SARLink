"""
admin.py - ENTRY POINT 2: the private admin app.

    uvicorn app.admin:app --host 100.x.y.z --port 8001     (host's Tailscale IP)

Same service layer and database as the public app, but a separate process on a
separate listener bound to the Tailscale interface. ngrok never points here.
Swagger UI is enabled at /docs because only the team can reach this listener.
"""
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI

from . import db, errors
from .api.admin import routes

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(name)s: %(message)s")


@asynccontextmanager
async def lifespan(_: FastAPI):
    db.create_all()
    yield


def create_app() -> FastAPI:
    app = FastAPI(title="SARLink Admin API (private)", version="1.0", lifespan=lifespan)
    errors.install(app)
    app.include_router(routes.router)
    return app


app = create_app()
