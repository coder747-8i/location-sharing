import importlib.util
import pathlib
import sys
from datetime import datetime, timedelta, timezone

p = pathlib.Path(__file__).parent.parent / "custom_components/location_ping/motion.py"
spec = importlib.util.spec_from_file_location("motion", p)
motion = importlib.util.module_from_spec(spec)
sys.modules["motion"] = motion  # needed by @dataclass
spec.loader.exec_module(motion)

T0 = datetime(2026, 12, 1, 8, 0, tzinfo=timezone.utc)
KW = dict(speed_mps=1.5, distance_m=150, max_accuracy_m=150, recent_s=1800)


def fix(lat, lon, mins, acc=10, speed=None):
    return motion.Fix(lat, lon, T0 + timedelta(minutes=mins), acc, speed)


def test_haversine():
    assert abs(motion.haversine_m(0, 0, 1, 0) / 1000 - 111.19) < 0.1


def test_phone_speed_wins():
    assert motion.is_moving(fix(39, -105, 0, speed=13.0), None, **KW) is True
    assert motion.is_moving(fix(39, -105, 0, speed=0.2), None, **KW) is False
    assert motion.is_moving(fix(39, -105, 0, speed=-1), None, **KW) is None  # iOS: no reading


def test_compare_recent_fix():
    assert motion.is_moving(fix(39.01, -105, 5), fix(39.0, -105, 0), **KW) is True  # ~1.1 km in 5 min
    assert motion.is_moving(fix(39.0003, -105, 5), fix(39.0, -105, 0), **KW) is False  # ~33 m: jitter


def test_old_or_fuzzy_fix_cant_tell():
    assert motion.is_moving(fix(39.01, -105, 600), fix(39.0, -105, 0), **KW) is None  # 10 h apart
    assert motion.is_moving(fix(39.01, -105, 5, acc=500), fix(39.0, -105, 0), **KW) is None


def test_ago_and_roundtrip():
    now = T0 + timedelta(hours=24, minutes=3)
    assert motion.ago(T0, now) == "1 day ago"
    assert motion.ago(T0, T0 + timedelta(seconds=20)) == "just now"
    assert motion.ago(T0, T0 + timedelta(minutes=5)) == "5 minutes ago"
    assert motion.ago(None, now) == "at an unknown time"
    f = fix(39, -105, 0, speed=2.0)
    assert motion.Fix.from_dict(f.as_dict()) == f
