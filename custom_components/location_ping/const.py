"""Constants for Location Ping."""

DOMAIN = "location_ping"

CONF_DEVICES = "devices"
CONF_NAME = "name"
CONF_NOTIFY = "notify"
CONF_TRACKERS = "trackers"
CONF_FRESH = "fresh_seconds"
CONF_WAIT = "wait_seconds"
CONF_COOLDOWN = "cooldown_seconds"
CONF_MOVING_SPEED = "moving_speed_mps"
CONF_MOVING_DISTANCE = "moving_distance_m"
CONF_MAX_ACCURACY = "max_accuracy_m"

# A fix younger than this is reused instead of pinging the phone again.
DEFAULT_FRESH = 60
# Ping a phone at most once in this many seconds (iPhones accept only a few silent pushes an hour).
DEFAULT_COOLDOWN = 300
# How long a check waits for the phone to answer a ping.
DEFAULT_WAIT = 30
# Faster than this (metres per second, about 3.4 mph) counts as moving.
DEFAULT_MOVING_SPEED = 1.5
# Without a speed reading: moved further than this since a recent fix counts as moving.
DEFAULT_MOVING_DISTANCE = 150
# Fixes fuzzier than this aren't used to judge movement.
DEFAULT_MAX_ACCURACY = 150
# Only compare with the previous fix if it's at most this old.
RECENT_SECONDS = 30 * 60

# The Companion App command that asks the phone for ONE fresh location fix (Android and iOS).
PING_MESSAGE = "request_location_update"

SERVICE_LOCATE = "locate"
STORE_VERSION = 1
