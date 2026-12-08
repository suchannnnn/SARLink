"""
services/heartbeat.py - failure detector (Distributed Systems: failure detection).

An async background task that, every second, asks the tracking service to
compare each node's last-seen time (receivedAt, on the SERVER clock, so phone
clock drift cannot cause false alarms) with the operation's timeout:

    silence > stale_after_s       -> Stale   (yellow)
    silence > heartbeat_timeout_s -> Offline (red) + NodeWentOffline event

Recovery (NodeReconnected) is detected in tracking.handle() when the next
message from that node arrives.
"""
import asyncio
import logging

from .tracking import TrackingService

log = logging.getLogger("sarlink.heartbeat")


async def run_monitor(tracking: TrackingService, interval_s: float) -> None:
    log.info("heartbeat monitor started (every %.1fs)", interval_s)
    while True:
        try:
            await tracking.check_liveness()
        except Exception:
            log.exception("liveness check failed")
        await asyncio.sleep(interval_s)
