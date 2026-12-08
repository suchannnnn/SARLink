"""
routes.py - where each bot walks.

If nodes/routes.json exists, it is used:
    {"NODE-03": [[lat, lng], [lat, lng], ...], "NODE-04": [...]}
Trace real roads/trails for your demo area at https://geojson.io and paste the
coordinates here so bots follow roads on the map (report 3.4 "bot realism").

Otherwise a loop route is generated around the operation centre, a different
direction and size per node, so the 8 bots spread out believably.
"""
import json
import math
from pathlib import Path

ROUTES_FILE = Path(__file__).with_name("routes.json")
CENTER = (7.8562, 125.3244)


def meters_to_deg(lat: float, dn: float, de: float) -> tuple[float, float]:
    return dn / 111_320, de / (111_320 * math.cos(math.radians(lat)))


def generated_route(node_id: str, center=CENTER) -> list[tuple[float, float]]:
    n = int(node_id.split("-")[1])
    bearing = math.radians((n * 45) % 360)              # each bot heads a different way
    dist = 250 + (n % 4) * 120                          # loop centre 250..610 m from base
    radius = 120 + (n % 3) * 60                         # loop size
    clat, clng = center
    dlat, dlng = meters_to_deg(clat, dist * math.cos(bearing), dist * math.sin(bearing))
    lc, gc = clat + dlat, clng + dlng
    pts = [(clat, clng)]                                # start at base camp
    for k in range(10):                                 # wobbly polygon = trail-like loop
        a = 2 * math.pi * k / 10
        r = radius * (0.75 + 0.5 * ((k * 7 + n) % 5) / 4)
        dn, de = meters_to_deg(lc, r * math.cos(a), r * math.sin(a))
        pts.append((lc + dn, gc + de))
    pts.append((clat, clng))                            # return to base
    return pts


def route_for(node_id: str, center=CENTER) -> list[tuple[float, float]]:
    if ROUTES_FILE.exists():
        data = json.loads(ROUTES_FILE.read_text())
        if node_id in data and len(data[node_id]) >= 2:
            return [tuple(p) for p in data[node_id]]
    return generated_route(node_id, center)


def haversine_m(a, b) -> float:
    R = 6_371_000
    la1, lo1, la2, lo2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 2 * R * math.asin(math.sqrt(h))
