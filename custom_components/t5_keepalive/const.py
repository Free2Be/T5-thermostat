"""Constants for the Honeywell T5 Keep-Alive integration."""

from __future__ import annotations

DOMAIN = "t5_keepalive"
HKC_DOMAIN = "homekit_controller"

CONF_HKC_ENTRY_ID = "hkc_entry_id"
CONF_CHECK_INTERVAL = "check_interval"
CONF_GRACE_PERIOD = "grace_period"
CONF_STATIC_HOST = "static_host"
CONF_PORT_SCAN = "port_scan"

DEFAULT_CHECK_INTERVAL = 60  # seconds
DEFAULT_GRACE_PERIOD = 120  # seconds unavailable before we intervene
DEFAULT_PORT_SCAN = False

# Back-off between forced reloads: 1, 2, 4, 8, 16, 30 minutes (capped).
RELOAD_BACKOFF_MIN = 60
RELOAD_BACKOFF_MAX = 30 * 60

# How long the device may be unreachable before a repair issue is raised.
REPAIR_AFTER = 30 * 60

# Minimum time between full port scans of the thermostat.
PORT_SCAN_MIN_INTERVAL = 30 * 60

HAP_TYPE = "_hap._tcp.local."

SIGNAL_UPDATE = f"{DOMAIN}_update_{{}}"
