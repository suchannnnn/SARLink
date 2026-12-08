"""
messaging/mqtt_subscriber.py - the server's connection to the private MQTT broker.

Subscribes to sarlink/+/nodes/+/+ with its own service credential
(fastapi-service, read-only in the broker ACL) and hands every message to the
ingest adapter. If the broker goes down it retries with exponential backoff and
the Node Monitor shows "broker: disconnected".
"""
import asyncio
import logging

import aiomqtt

from ..db import utcnow
from ..services.ingest import IngestAdapter
from ..services.tracking import TrackingService

log = logging.getLogger("sarlink.mqtt")


async def run_subscriber(adapter: IngestAdapter, tracking: TrackingService, host: str, port: int,
                         username: str, password: str, topic: str) -> None:
    delay = 1.0
    while True:
        try:
            async with aiomqtt.Client(hostname=host, port=port, username=username, password=password,
                                      identifier="sarlink-tracking-service", keepalive=15) as client:
                await client.subscribe(topic, qos=1)
                tracking.stats.broker_connected = True
                await tracking.hub.publish({"type": "broker", "connected": True})
                log.info("subscribed to %s on %s:%s", topic, host, port)
                delay = 1.0
                async for msg in client.messages:
                    tracking.stats.broker_last_message = utcnow()
                    try:
                        await adapter.from_mqtt(str(msg.topic), bytes(msg.payload))
                    except Exception:
                        log.exception("failed to process message on %s", msg.topic)
        except aiomqtt.MqttError as e:
            log.warning("broker unavailable (%s); retry in %.0fs", e, delay)
        except asyncio.CancelledError:
            raise
        tracking.stats.broker_connected = False
        await tracking.hub.publish({"type": "broker", "connected": False})
        await asyncio.sleep(delay)
        delay = min(delay * 2, 30)
