# Location Sharing for Home Assistant

Find My-style family location sharing for Home Assistant, built around one idea: **a phone only looks up its
location when a person actually checks on it.** No background tracking, no location polling every few minutes,
no GPS running all day. Your battery stays where it should be.

Open the Map, tap someone, and their phone is asked for a single fresh location. It answers in a couple of
seconds, then goes back to sleep. Nobody checking? Nothing happens.

## Why

The Home Assistant Companion App can track location really well, but out of the box it does it the expensive
way: background location updates all day long. That's great if you want a breadcrumb trail of everywhere you've
been, and overkill if all you want is to answer "where's Mom?" a few times a day.

This integration flips it around, the way Apple's Find My works:

- **Pull, not push.** Location is fetched on demand, when someone looks.
- **Shared result.** Every location a phone reports is kept, no matter who asked for it. If someone checked on
  Dad this morning and you look tonight, you see where he was this morning and *how long ago* that was, even if
  his phone doesn't answer right now.
- **No background refresh.** Between checks the phone doesn't report anything (unless you choose to keep the
  nearly free arrive/leave home geofence, see below).

## What you get

- **Tap a person on the Map to locate them.** The integration notices when someone opens a person on the Map
  and pings that person's phone. Their marker moves when the answer comes in.
- **`location_ping.locate` action** for scripts, automations, dashboard buttons and voice assistants. With a
  response it waits for the phone and returns where they are, how long ago, how far from home, and whether
  they're moving:

  > *Sam is 7.9 miles from home (updated just now, not moving).*

- **A tracker per person** (`device_tracker.location_ping_<name>`) to use as that person's only tracker, so the
  Map, home/away and your automations all run on shared, on-demand locations.
- **A "last seen" sensor per person** (`sensor.location_ping_<name>`) whose state is the time of the last real
  report, with `place`, `miles_from_home`, `moving`, `speed_mph` and `last_checked`.
- **Moving or not**, from the phone's own speed reading, or by comparing with a recent earlier fix.
- **Battery-friendly limits.** A phone is pinged at most once every 5 minutes. Tapping again in the meantime just
  waits for the answer that's already on its way, and a location less than a minute old is reused.
- **Honest timestamps.** Only real reports from a phone count. Restarting Home Assistant or changing settings
  never shows up as a "fresh" location.

## How it works

The Companion App supports a notification command, `request_location_update`, that makes the phone take one
location fix and send it to Home Assistant. This integration sends that command only when someone checks, then
listens for the phone's answer. Pings to Android phones are sent as high-priority messages, so a locked phone
receives them immediately instead of whenever it next wakes up.

Everything stays between the phones and your own Home Assistant server. The push only carries the command, never
a location.

## Installation

### HACS

1. HACS → ⋮ → *Custom repositories* → add `https://github.com/coder747-8i/location-sharing` as an *Integration*.
2. Install **Location Sharing** and restart Home Assistant.

### Manual

Copy `custom_components/location_ping` into your Home Assistant `config/custom_components/` folder and restart.

## Configuration

Add this to `configuration.yaml` and restart:

```yaml
location_ping:
  devices:
    - name: Sam
      trackers: [device_tracker.sams_pixel]
    - name: Alex
      trackers: [device_tracker.alexs_iphone]
      notify: mobile_app_alexs_iphone     # optional, worked out from the tracker if left out
```

| Option | Default | What it does |
|---|---|---|
| `devices[].name` | (required) | The person's name, as used by the action and the entity IDs |
| `devices[].trackers` | (required) | The Companion App `device_tracker` for their phone. List more than one if the phone was registered twice |
| `devices[].notify` | from the tracker | The phone's notify action, without `notify.` |
| `fresh_seconds` | `60` | A location this new is reused instead of pinging again |
| `cooldown_seconds` | `300` | Ping each phone at most once in this many seconds |
| `wait_seconds` | `30` | How long the action waits for a phone to answer |
| `moving_speed_mps` | `1.5` | Faster than this counts as moving (about 3.4 mph) |
| `moving_distance_m` | `150` | Without a speed reading, moving this far since a recent fix counts as moving |
| `max_accuracy_m` | `150` | Fixes fuzzier than this aren't used to judge movement |

Then, in **Settings → People**, give each person **only** their `device_tracker.location_ping_<name>` tracker.
You can hide the Companion App trackers: the integration still listens to them, they just won't show twice on
the Map.

## Setting up the phones

Each person needs the Home Assistant Companion App, signed in to your server. These settings are where the
battery savings come from.

### Android

Use the **full** app from the Google Play Store. The "minimal" build has no location sensors and can't answer.

In the app: **Settings → Companion app → Manage sensors**

| Sensor | Setting |
|---|---|
| Single accurate location | **On** (this is what answers a check) |
| ↳ Include in sensor update | **Off** (otherwise it takes a GPS fix on every sensor update) |
| Background location | **Off** |
| High accuracy mode | **Off** |
| Location zone | Optional, see below |

In Android settings, for the Home Assistant app: Location **Allow all the time** with precise location on, and
Battery **Unrestricted**. On Samsung phones, also make sure it isn't in *Sleeping apps*.

### iPhone

- iOS **Settings → Home Assistant → Location**: **Always**, Precise Location on.
- iOS **Settings → General → Background App Refresh**: on, and on for Home Assistant. A check reaches an iPhone
  as a silent notification, and iOS drops those for apps without Background App Refresh. This doesn't make the
  app track you; it just lets it wake for a moment when asked. Low Power Mode turns it off.
- In the app's location settings: **Push notification request** on, **Significant location change** off.
- Don't swipe the app away; iOS doesn't wake apps that were force-closed.

### Optional: home / away for free

If you still want Home Assistant to know the moment someone gets home or leaves (for automations), turn on
**Location zone** (Android) or **Zone enter/exit** (iPhone). Both use the phone's built-in geofencing, which
costs almost nothing, and the phone only reports when it crosses a zone boundary.

## Using it

### From the Map

Tap a person. Their phone is pinged and their marker moves when it answers, usually in a few seconds.

### From a script, automation or voice assistant

```yaml
script:
  locate_person:
    alias: Locate person
    description: Find where a family member is right now.
    fields:
      who:
        description: A person's name, or "everyone"
        required: true
        selector:
          text:
    sequence:
      - action: location_ping.locate
        data:
          device: "{{ who }}"
        response_variable: result
      - stop: done
        response_variable: result
```

Expose that script to Assist and "where is Alex?" just works. The response has a ready-made `summary` sentence
plus the details for each person (`place`, `miles_from_home`, `updated`, `updated_ago`, `moving`, `speed_mph`,
`latitude`, `longitude`, `answered_ping`).

### From a dashboard button

```yaml
type: button
name: Find everyone
icon: mdi:crosshairs-gps
tap_action:
  action: perform-action
  perform_action: location_ping.locate
```

Called without a response, the action pings and returns right away; the entities update when the phones answer.

## Things to know

- **iPhones accept only a few silent pings an hour.** Apple throttles them. Normal checking stays well inside
  that, which is what the 5-minute cooldown is for, but tapping someone over and over can run it out for a
  while. When a phone doesn't answer, you see its last location and how old it is.
- **The Map's "x min ago" is Home Assistant's**, and it counts from when the person last changed place (home ↔
  away), not from the last check. The exact time of the last report is the `sensor.location_ping_<name>` state.
- **A first fix can take longer** when the phone has had no GPS lock for a while, especially indoors.
- Map taps are detected by watching for the Map asking for one person's recent history. That's how the Map shows
  a person's details today; if a future Home Assistant changes it, the action and everything else keep working.

## Development

The location logic (distances, moving or not, "5 minutes ago") lives in `motion.py` without any Home Assistant
imports, so it's easy to test:

```bash
pip install pytest
pytest tests
```

## License

MIT
