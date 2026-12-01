"""Location Sharing: Find My-style locations without tracking anyone all day.

Nothing runs on a schedule. When someone checks a person (the `location_ping.locate` action, a
dashboard button, or asking the assistant), Home Assistant sends that phone ONE
`request_location_update` push. The phone takes a single fix, reports it, and goes back to sleep.

Every fix a phone reports is kept, whoever asked for it and whatever caused it, so the next person
to check sees the latest one with its age ("at Home, 24 hours ago") even if the phone doesn't
answer. A fix younger than `fresh_seconds` is reused without pinging the phone again.
"""
from __future__ import annotations

import asyncio
import logging
import re
from datetime import timedelta
from pathlib import Path

import voluptuous as vol

from homeassistant.components.frontend import add_extra_js_url
from homeassistant.components.http import StaticPathConfig
from homeassistant.components.zone import async_active_zone
from homeassistant.core import (
    HomeAssistant,
    ServiceCall,
    ServiceResponse,
    SupportsResponse,
    callback,
)
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.storage import Store
from homeassistant.helpers.typing import ConfigType
from homeassistant.util import dt as dt_util
from homeassistant.util import slugify

from .const import (
    CONF_COOLDOWN,
    CONF_DEVICES,
    CONF_FRESH,
    CONF_MAX_ACCURACY,
    CONF_MOVING_DISTANCE,
    CONF_MOVING_SPEED,
    CONF_NAME,
    CONF_NOTIFY,
    CONF_TRACKERS,
    CONF_WAIT,
    DEFAULT_COOLDOWN,
    DEFAULT_FRESH,
    DEFAULT_MAX_ACCURACY,
    DEFAULT_MOVING_DISTANCE,
    DEFAULT_MOVING_SPEED,
    DEFAULT_WAIT,
    DOMAIN,
    PING_MESSAGE,
    RECENT_SECONDS,
    SERVICE_LOCATE,
    STORE_VERSION,
)
from .motion import Fix, ago, haversine_m, is_moving, miles

_LOGGER = logging.getLogger(__name__)

DEVICE_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_NAME): cv.string,
        # The phone's device_tracker(s) from the Companion App. List more than one if the phone
        # was registered twice; an update from any of them counts.
        vol.Required(CONF_TRACKERS): cv.entity_ids,
        # notify service WITHOUT "notify.", e.g. mobile_app_pixel_8. Default: from the tracker.
        vol.Optional(CONF_NOTIFY): cv.string,
    }
)

CONFIG_SCHEMA = vol.Schema(
    {
        DOMAIN: vol.Schema(
            {
                vol.Optional(CONF_FRESH, default=DEFAULT_FRESH): vol.All(vol.Coerce(int), vol.Range(min=0)),
                vol.Optional(CONF_COOLDOWN, default=DEFAULT_COOLDOWN): vol.All(vol.Coerce(int), vol.Range(min=0)),
                vol.Optional(CONF_WAIT, default=DEFAULT_WAIT): vol.All(vol.Coerce(int), vol.Range(min=1, max=120)),
                vol.Optional(CONF_MOVING_SPEED, default=DEFAULT_MOVING_SPEED): vol.Coerce(float),
                vol.Optional(CONF_MOVING_DISTANCE, default=DEFAULT_MOVING_DISTANCE): vol.Coerce(int),
                vol.Optional(CONF_MAX_ACCURACY, default=DEFAULT_MAX_ACCURACY): vol.Coerce(int),
                vol.Required(CONF_DEVICES): vol.All(cv.ensure_list, [DEVICE_SCHEMA]),
            }
        )
    },
    extra=vol.ALLOW_EXTRA,
)

LOCATE_SCHEMA = vol.Schema(
    {
        vol.Optional("device"): cv.string,
        vol.Optional("wait_seconds"): vol.All(vol.Coerce(int), vol.Range(min=0, max=120)),
    }
)


def _default_notify(hass: HomeAssistant, tracker: str) -> str:
    """device_tracker.pixel_8 -> mobile_app_pixel_8; a re-registered device_tracker.pixel_8_2 too."""
    name = tracker.split(".", 1)[1]
    for candidate in (name, re.sub(r"_\d+$", "", name)):
        if hass.services.has_service("notify", f"mobile_app_{candidate}"):
            return f"mobile_app_{candidate}"
    return f"mobile_app_{name}"


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    conf = config[DOMAIN]
    devices: dict[str, dict] = {slugify(d[CONF_NAME]): d for d in conf[CONF_DEVICES]}
    by_tracker = {t: slug for slug, d in devices.items() for t in d[CONF_TRACKERS]}
    store: Store = Store(hass, STORE_VERSION, f"{DOMAIN}.fixes")
    data: dict[str, dict] = await store.async_load() or {}
    waiters: dict[str, list[asyncio.Future]] = {slug: [] for slug in devices}
    last_ping: dict[str, float] = {}

    def _save() -> None:
        store.async_delay_save(lambda: data, 5)

    def _fix(slug: str) -> Fix | None:
        raw = (data.get(slug) or {}).get("fix")
        return Fix.from_dict(raw) if raw else None

    # ------------------------------------------------------------ describing a fix
    def _place(fix: Fix) -> tuple[str, float | None]:
        """('Home', 0.0) or ('away', miles from home)."""
        zone = async_active_zone(hass, fix.lat, fix.lon, fix.accuracy or 0)
        home = hass.states.get("zone.home")
        dist = None
        if home and home.attributes.get("latitude") is not None:
            dist = miles(haversine_m(fix.lat, fix.lon, home.attributes["latitude"], home.attributes["longitude"]))
        if zone is not None:
            return zone.attributes.get("friendly_name") or zone.name, dist
        return "away", dist

    def _describe(slug: str, answered: bool | None) -> dict:
        dev = devices[slug]
        rec = data.get(slug) or {}
        fix = _fix(slug)
        now = dt_util.utcnow()
        out: dict = {"name": dev[CONF_NAME], "answered_ping": answered}
        if fix is None:
            out["summary"] = f"I don't have a location for {dev[CONF_NAME]} yet."
            return out
        place, dist = _place(fix)
        moving = rec.get("moving")
        speed_mph = round(fix.speed * 2.23694) if fix.speed is not None and fix.speed >= 0 else None
        out.update(
            latitude=fix.lat, longitude=fix.lon, accuracy_m=fix.accuracy, place=place,
            miles_from_home=dist, updated=fix.ts.isoformat() if fix.ts else None,
            updated_ago=ago(fix.ts, now), moving=moving, speed_mph=speed_mph,
            map=f"https://maps.google.com/?q={fix.lat:.6f},{fix.lon:.6f}",
        )
        where = f"at {place}" if place != "away" else (f"{dist} miles from home" if dist is not None else "away from home")
        if moving is True:
            how = f"moving{f' at about {speed_mph} mph' if speed_mph else ''}"
        elif moving is False:
            how = "not moving"
        else:
            how = ""
        when = out["updated_ago"] if fix.ts else "time unknown"
        if answered is False:
            out["summary"] = f"{dev[CONF_NAME]}'s phone didn't answer; last seen {where} ({when})."
        else:
            out["summary"] = f"{dev[CONF_NAME]} is {where} (updated {when}{', ' + how if how else ''})."
        return out

    def _publish(slug: str) -> None:
        """Two plain states per person, both rebuilt from the store at every start.

        device_tracker.location_ping_<name>: where they were last seen. Assign it to the person
        (Settings > People) and the Map and the person's home/away come from Location Ping.
        sensor.location_ping_<name>: when that was (shows as "5 minutes ago"), with the details.
        """
        dev = devices[slug]
        rec = data.get(slug) or {}
        fix = _fix(slug)
        details: dict = {"last_checked": rec.get("checked")}
        sensor_state = "unknown"
        if fix is not None:
            place, dist = _place(fix)
            sensor_state = fix.ts.isoformat() if fix.ts else "unknown"
            details.update(
                place=place, miles_from_home=dist, moving=rec.get("moving"),
                speed_mph=round(fix.speed * 2.23694) if fix.speed is not None and fix.speed >= 0 else None,
            )
            zone = async_active_zone(hass, fix.lat, fix.lon, fix.accuracy or 0)
            if zone is None:
                where = "not_home"
            elif zone.entity_id == "zone.home":
                where = "home"
            else:
                where = zone.attributes.get("friendly_name") or zone.name
            hass.states.async_set(
                f"device_tracker.{DOMAIN}_{slug}", where,
                {"friendly_name": dev[CONF_NAME], "source_type": "gps", "latitude": fix.lat,
                 "longitude": fix.lon, "gps_accuracy": fix.accuracy or 0, "last_seen": sensor_state,
                 **details},
            )
        hass.states.async_set(
            f"sensor.{DOMAIN}_{slug}", sensor_state,
            {"friendly_name": f"{dev[CONF_NAME]} last seen", "device_class": "timestamp",
             "icon": "mdi:map-marker-account", **details},
        )

    # ------------------------------------------------------------ receiving fixes
    @callback
    def _on_location(slug: str, report: dict) -> None:
        """A phone posted a location (mobile_app's update_location webhook): whoever asked for it."""
        gps = report.get("gps")
        if not gps:
            return  # e.g. a zone name without coordinates
        speed = report.get("speed")
        fix = Fix(float(gps[0]), float(gps[1]), dt_util.utcnow(), report.get("gps_accuracy"),
                  float(speed) if isinstance(speed, (int, float)) else None)
        prev = _fix(slug)
        rec = data.setdefault(slug, {})
        rec["moving"] = is_moving(
            fix, prev, speed_mps=conf[CONF_MOVING_SPEED], distance_m=conf[CONF_MOVING_DISTANCE],
            max_accuracy_m=conf[CONF_MAX_ACCURACY], recent_s=RECENT_SECONDS,
        )
        rec["fix"] = fix.as_dict()
        _save()
        _publish(slug)
        for fut in waiters[slug]:
            if not fut.done():
                fut.set_result(True)
        waiters[slug].clear()
        _LOGGER.debug("%s reported a location", devices[slug][CONF_NAME])

    def _listener(slug: str):
        @callback  # runs in the event loop, not a worker thread
        def _cb(report: dict) -> None:
            _on_location(slug, report)
        return _cb

    # Listen to the phones themselves, not to tracker states: a tracker's state is also rewritten on
    # restarts and settings changes, which would look like a fresh report with a wrong time.
    registry = er.async_get(hass)
    for tracker, slug in by_tracker.items():
        entry = registry.async_get(tracker)
        if entry is None or entry.platform != "mobile_app" or not entry.config_entry_id:
            _LOGGER.warning("%s is not a Companion App tracker; ignoring it", tracker)
            continue
        async_dispatcher_connect(hass, f"mobile_app_location_update_{entry.config_entry_id}", _listener(slug))

    # Before the first report, start from what the trackers already show (age unknown).
    for slug, dev in devices.items():
        if _fix(slug) is None:
            for t in dev[CONF_TRACKERS]:
                st = hass.states.get(t)
                if st and st.attributes.get("latitude") is not None:
                    data.setdefault(slug, {})["fix"] = Fix(
                        float(st.attributes["latitude"]), float(st.attributes["longitude"]), None,
                        st.attributes.get("gps_accuracy")).as_dict()
                    break
        _publish(slug)

    # ------------------------------------------------------------ checking on someone
    async def _locate(slug: str, wait: int) -> dict:
        dev = devices[slug]
        fix = _fix(slug)
        now = dt_util.utcnow()
        data.setdefault(slug, {})["checked"] = now.isoformat()
        _save()
        if fix and fix.ts and (now - fix.ts) < timedelta(seconds=conf[CONF_FRESH]):
            _publish(slug)
            return _describe(slug, None)  # fresh enough: leave the phone alone
        fut: asyncio.Future = hass.loop.create_future()
        waiters[slug].append(fut)
        since = now.timestamp() - last_ping.get(slug, 0)
        if since < conf[CONF_COOLDOWN]:
            # Pinged a moment ago: wait for that answer instead of pinging again. iPhones only
            # accept a few silent pushes an hour, so repeated taps must not use them up.
            _LOGGER.debug("%s was pinged %.0f s ago; not pinging again", dev[CONF_NAME], since)
        else:
            last_ping[slug] = now.timestamp()
            service = dev.get(CONF_NOTIFY) or _default_notify(hass, dev[CONF_TRACKERS][0])
            try:
                payload: dict = {"message": PING_MESSAGE}
                if _is_android(dev):
                    # Without this Android holds the push until the phone wakes up on its own.
                    payload["data"] = {"priority": "high", "ttl": 0}
                await hass.services.async_call("notify", service, payload, blocking=True)
            except Exception as err:  # noqa: BLE001 - report it, still return the last known fix
                _LOGGER.warning("couldn't ping %s via notify.%s: %s", dev[CONF_NAME], service, err)
                waiters[slug].remove(fut)
                return _describe(slug, False)
        answered = True
        try:
            await asyncio.wait_for(asyncio.shield(fut), wait)
        except TimeoutError:
            answered = False
        finally:
            if fut in waiters[slug]:
                waiters[slug].remove(fut)
        _publish(slug)
        return _describe(slug, answered)

    def _is_android(dev: dict) -> bool:
        registry = er.async_get(hass)
        for tracker in dev[CONF_TRACKERS]:
            entry = registry.async_get(tracker)
            config = hass.config_entries.async_get_entry(entry.config_entry_id) if entry and entry.config_entry_id else None
            if config is not None:
                return "android" in str(config.data.get("os_name", "")).lower()
        return False

    def _pick(name: str | None) -> list[str]:
        if not name or name.strip().lower() in ("all", "everyone", "everybody", "family"):
            return list(devices)
        key = slugify(name)
        hits = [s for s, d in devices.items() if key in (s, slugify(d[CONF_NAME]))] or [
            s for s in devices if key in s or s in key
        ]
        if not hits:
            raise ServiceValidationError(
                f"No one called {name!r}. Known: {', '.join(d[CONF_NAME] for d in devices.values())}"
            )
        return hits

    async def handle_locate(call: ServiceCall) -> ServiceResponse:
        slugs = _pick(call.data.get("device"))
        wait = call.data.get("wait_seconds", conf[CONF_WAIT])
        if not call.return_response:
            for slug in slugs:  # a dashboard button: ping and return right away
                hass.async_create_task(_locate(slug, wait))
            return None
        results = await asyncio.gather(*(_locate(slug, wait) for slug in slugs))
        return {"people": list(results), "summary": " ".join(r["summary"] for r in results)}

    # Tapping a person on the Map pings them. The Map shows a person's details by asking for their
    # last day of history, so a history request for exactly one person, up to now, counts as a check.
    def _person_slug(entity_id: str) -> str | None:
        tracker = entity_id if entity_id.startswith(f"device_tracker.{DOMAIN}_") else None
        if tracker is None and entity_id.startswith("person."):
            st = hass.states.get(entity_id)
            tracker = next((t for t in (st.attributes.get("device_trackers") or []) if st
                            and t.startswith(f"device_tracker.{DOMAIN}_")), None) if st else None
        slug = tracker.removeprefix(f"device_tracker.{DOMAIN}_") if tracker else None
        return slug if slug in devices else None

    tapped: dict[str, float] = {}

    @callback
    def _hook_history(_event=None) -> None:
        handlers = hass.data.get("websocket_api") or {}
        command = "history/history_during_period"
        if command not in handlers or getattr(handlers[command][0], "_location_ping", False):
            return
        original, schema = handlers[command]

        def wrapped(hass_, connection, msg):
            try:
                ids = msg.get("entity_ids") or []
                end = dt_util.parse_datetime(msg["end_time"]) if msg.get("end_time") else dt_util.utcnow()
                slug = _person_slug(ids[0]) if len(ids) == 1 else None
                now = dt_util.utcnow()
                if slug and end and abs((now - end).total_seconds()) < 300 and \
                        now.timestamp() - tapped.get(slug, 0) > 15:
                    tapped[slug] = now.timestamp()
                    _LOGGER.debug("%s opened %s: pinging", connection.user.name if connection.user else "?", slug)
                    hass.async_create_task(_locate(slug, conf[CONF_WAIT]))
            except Exception as err:  # noqa: BLE001 - never break the history request
                _LOGGER.debug("tap hook: %s", err)
            return original(hass_, connection, msg)

        wrapped._location_ping = True  # type: ignore[attr-defined]
        handlers[command] = (wrapped, schema)

    if hass.is_running:
        _hook_history()
    else:
        hass.bus.async_listen_once("homeassistant_started", _hook_history)

    # Tapping a person elsewhere (a more-info dialog): a small script added to every frontend.
    js = Path(__file__).parent / "frontend" / "location-ping.js"
    await hass.http.async_register_static_paths([StaticPathConfig(f"/{DOMAIN}/location-ping.js", str(js), False)])
    mtime = int((await hass.async_add_executor_job(js.stat)).st_mtime)
    add_extra_js_url(hass, f"/{DOMAIN}/location-ping.js?v={mtime}")

    hass.services.async_register(
        DOMAIN, SERVICE_LOCATE, handle_locate, LOCATE_SCHEMA, supports_response=SupportsResponse.OPTIONAL
    )
    return True
