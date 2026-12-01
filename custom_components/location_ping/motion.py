"""Pure logic (no Home Assistant imports, so it is easy to test)."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from math import asin, cos, radians, sin, sqrt


def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance in metres."""
    r = 6_371_000.0
    p1, p2 = radians(lat1), radians(lat2)
    dphi = p2 - p1
    dlmb = radians(lon2 - lon1)
    a = sin(dphi / 2) ** 2 + cos(p1) * cos(p2) * sin(dlmb / 2) ** 2
    return 2 * r * asin(sqrt(a))


@dataclass
class Fix:
    lat: float
    lon: float
    ts: datetime | None  # None = we don't know when the phone reported it
    accuracy: float | None = None
    speed: float | None = None  # metres per second, as the phone reported it

    def as_dict(self) -> dict:
        return {"lat": self.lat, "lon": self.lon, "ts": self.ts.isoformat() if self.ts else None,
                "accuracy": self.accuracy, "speed": self.speed}

    @classmethod
    def from_dict(cls, d: dict) -> "Fix":
        ts = datetime.fromisoformat(d["ts"]) if d.get("ts") else None
        return cls(float(d["lat"]), float(d["lon"]), ts, d.get("accuracy"), d.get("speed"))


def is_moving(fix: Fix, prev: Fix | None, *, speed_mps: float, distance_m: float,
              max_accuracy_m: float, recent_s: float) -> bool | None:
    """True / False, or None when one fix can't tell.

    The phone's own speed reading wins (iOS sends -1 when it has none). Otherwise compare with the
    previous fix, but only if that one is recent and both are sharp enough.
    """
    if fix.speed is not None and fix.speed >= 0:
        return fix.speed >= speed_mps
    if prev is None or prev.ts is None or fix.ts is None:
        return None
    secs = (fix.ts - prev.ts).total_seconds()
    if secs <= 0 or secs > recent_s:
        return None
    if any(a is not None and a > max_accuracy_m for a in (fix.accuracy, prev.accuracy)):
        return None
    dist = haversine_m(prev.lat, prev.lon, fix.lat, fix.lon)
    noise = (prev.accuracy or 0.0) + (fix.accuracy or 0.0)  # two fuzzy fixes differ by their error alone
    return dist > max(distance_m, noise)


def ago(ts: datetime | None, now: datetime) -> str:
    """'just now', '5 minutes ago', '3 hours ago', '2 days ago'."""
    if ts is None:
        return "at an unknown time"
    secs = max(0, (now - ts).total_seconds())
    if secs < 60:
        return "just now"
    for unit, size in (("day", 86400), ("hour", 3600), ("minute", 60)):
        if secs >= size:
            n = int(secs // size)
            return f"{n} {unit}{'s' if n != 1 else ''} ago"
    return "just now"


def miles(metres: float) -> float:
    return round(metres / 1609.344, 1)
