"""
runtime.py - the shared service objects (one of each per server process).

    hub       WebSocket hub that replicates state to dashboards
    tracking  current state of every node + fault detection
    adapter   turns MQTT and phone payloads into canonical events

Routers import these instead of creating their own, so every entry point
(MQTT, HTTPS ingest, REST, WebSocket) talks to the same state.
"""
from .services.broadcaster import Hub
from .services.ingest import IngestAdapter
from .services.tracking import TrackingService

hub = Hub()
tracking = TrackingService(hub)
adapter = IngestAdapter(tracking)
