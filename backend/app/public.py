"""
public.py - ENTRY POINT 1: the public app (the ONLY thing ngrok tunnels).

    uvicorn app.public:app --host 127.0.0.1 --port 8000

Serves the dashboard, the phone page, /api/v1/..., /ws/live and /ws/ingest. It also runs
the tracking service: the MQTT subscriber and the heartbeat monitor start here
as background tasks. It contains NO admin routes, so nothing that arrives
through the tunnel can reach admin functions, even if a rule is misconfigured.
"""
import asyncio
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from . import db, errors
from .api.public import auth, history, ingest, nodes, operations, responders, ws, ws_ingest
from .config import get_settings
from .messaging.mqtt_subscriber import run_subscriber
from .runtime import adapter, hub, tracking
from .services.heartbeat import run_monitor

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(name)s: %(message)s")
log = logging.getLogger("sarlink.public")


async def _refresh_registry_forever() -> None:
    """Pick up node revocations / new nodes made from the admin app (another process)."""
    while True:
        await asyncio.sleep(10)
        try:
            await asyncio.to_thread(tracking.refresh)
        except Exception:
            log.exception("registry refresh failed")


@asynccontextmanager
async def lifespan(_: FastAPI):
    s = get_settings()
    db.create_all()
    tracking.load()
    tasks = [asyncio.create_task(run_monitor(tracking, s.monitor_interval_s)),
             asyncio.create_task(_refresh_registry_forever())]
    if s.mqtt_enabled:
        tasks.append(asyncio.create_task(run_subscriber(adapter, tracking, s.mqtt_host, s.mqtt_port,
                                                        s.mqtt_username, s.mqtt_password, s.mqtt_topic)))
    log.info("SARLink public app ready")
    yield
    for t in tasks:
        t.cancel()


def create_app() -> FastAPI:
    s = get_settings()
    app = FastAPI(title="SARLink Public API", version="1.0", lifespan=lifespan,
                  docs_url="/docs" if s.public_docs else None, redoc_url=None,
                  openapi_url="/openapi.json" if s.public_docs else None)
    errors.install(app)
    for r in (auth.router, operations.router, responders.router, history.router, nodes.router,
              ingest.router, ws.router, ws_ingest.router):
        app.include_router(r)

    @app.get("/healthz", include_in_schema=False)
    def healthz():
        return {"ok": True, "dashboards": hub.count, "brokerConnected": tracking.stats.broker_connected}

    frontend = Path(s.frontend_dir)
    if not frontend.is_absolute():
        frontend = (Path(__file__).resolve().parent.parent / s.frontend_dir).resolve()
    if frontend.exists():
        # Mounted last: an unknown path such as /admin/v1/health falls through to here and gets a 404.
        app.mount("/", StaticFiles(directory=frontend, html=True), name="frontend")
    return app


app = create_app()
