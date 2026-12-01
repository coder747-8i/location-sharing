// Location Ping: tapping a person (on the Map or anywhere else) pings their phone once.
// Home Assistant opens the person's details as usual; the location updates there when the phone answers.
(() => {
  if (window.__locationPing) return;
  window.__locationPing = true;
  const PREFIX = "device_tracker.location_ping_";
  const recent = {};

  const hass = () => document.querySelector("home-assistant")?.hass;

  window.addEventListener("hass-more-info", (ev) => {
    const entityId = ev.detail?.entityId;
    const h = hass();
    if (!entityId || !h) return;
    let tracker = entityId.startsWith(PREFIX) ? entityId : null;
    if (!tracker && entityId.startsWith("person.")) {
      tracker = (h.states[entityId]?.attributes?.device_trackers || []).find((t) => t.startsWith(PREFIX));
    }
    if (!tracker) return;
    const device = tracker.slice(PREFIX.length);
    const now = Date.now();
    if (recent[device] && now - recent[device] < 15000) return; // double taps
    recent[device] = now;
    h.callService("location_ping", "locate", { device }).catch((err) =>
      console.warn("location_ping: couldn't ping", device, err)
    );
  }, true);
})();
