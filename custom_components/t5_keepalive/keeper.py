"""Connection watchdog for a T5 thermostat paired through HomeKit."""

from __future__ import annotations

import asyncio
import logging
import time
from datetime import datetime, timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers import (
    device_registry as dr,
)
from homeassistant.helpers import (
    entity_registry as er,
)
from homeassistant.helpers import (
    issue_registry as ir,
)
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.util import dt as dt_util

from .const import (
    CONF_CHECK_INTERVAL,
    CONF_GRACE_PERIOD,
    CONF_HKC_ENTRY_ID,
    CONF_PORT_SCAN,
    CONF_STATIC_HOST,
    DEFAULT_CHECK_INTERVAL,
    DEFAULT_GRACE_PERIOD,
    DEFAULT_PORT_SCAN,
    DOMAIN,
    PORT_SCAN_MIN_INTERVAL,
    RELOAD_BACKOFF_MAX,
    RELOAD_BACKOFF_MIN,
    REPAIR_AFTER,
    SIGNAL_UPDATE,
)
from .discovery import FoundAddress, async_find_on_host, async_find_via_mdns

_LOGGER = logging.getLogger(__name__)

STATUS_CONNECTED = "connected"
STATUS_WAITING = "waiting"
STATUS_SEARCHING = "searching"
STATUS_RECONNECTING = "reconnecting"
STATUS_NOT_FOUND = "not_found"
STATUS_MISSING_ENTRY = "missing_entry"

STATUSES = [
    STATUS_CONNECTED,
    STATUS_WAITING,
    STATUS_SEARCHING,
    STATUS_RECONNECTING,
    STATUS_NOT_FOUND,
    STATUS_MISSING_ENTRY,
]

_RELOADABLE = {
    ConfigEntryState.LOADED,
    ConfigEntryState.SETUP_RETRY,
    ConfigEntryState.SETUP_ERROR,
    ConfigEntryState.NOT_LOADED,
}


class T5Keeper:
    """Watches one homekit_controller entry and recovers it when it drops."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        """Initialize."""
        self.hass = hass
        self.entry = entry
        self.hkc_entry_id: str = entry.data[CONF_HKC_ENTRY_ID]

        self.status: str = STATUS_WAITING
        self.connected: bool | None = None
        self.unavailable_since: datetime | None = None
        self.reconnect_count = 0
        self.last_reconnect: datetime | None = None
        self.last_address_change: datetime | None = None
        self.last_error: str | None = None

        self._lock = asyncio.Lock()
        self._next_reload_at = 0.0  # monotonic
        self._backoff = RELOAD_BACKOFF_MIN
        self._last_port_scan = 0.0  # monotonic
        self._unsub: CALLBACK_TYPE | None = None

    # ------------------------------------------------------------------ options
    def _opt(self, key: str, default: Any) -> Any:
        return self.entry.options.get(key, self.entry.data.get(key, default))

    @property
    def check_interval(self) -> int:
        """Seconds between health checks."""
        return int(self._opt(CONF_CHECK_INTERVAL, DEFAULT_CHECK_INTERVAL))

    @property
    def grace_period(self) -> int:
        """Seconds to wait before intervening."""
        return int(self._opt(CONF_GRACE_PERIOD, DEFAULT_GRACE_PERIOD))

    @property
    def static_host(self) -> str | None:
        """A fixed IP/hostname for the thermostat, if the user set one."""
        return (self._opt(CONF_STATIC_HOST, "") or "").strip() or None

    @property
    def port_scan(self) -> bool:
        """Whether port scanning is allowed as a last resort."""
        return bool(self._opt(CONF_PORT_SCAN, DEFAULT_PORT_SCAN))

    # ------------------------------------------------------------ hkc helpers
    @property
    def hkc_entry(self) -> ConfigEntry | None:
        """The homekit_controller config entry being watched."""
        return self.hass.config_entries.async_get_entry(self.hkc_entry_id)

    @property
    def address(self) -> str | None:
        """The address homekit_controller is currently using."""
        if (hkc := self.hkc_entry) is None:
            return None
        host = hkc.data.get("AccessoryIP")
        port = hkc.data.get("AccessoryPort")
        if not host:
            return None
        return f"{host}:{port}"

    @property
    def hkc_device_id(self) -> str | None:
        """Device registry id of the thermostat's HomeKit device."""
        dev_reg = dr.async_get(self.hass)
        for device in dr.async_entries_for_config_entry(dev_reg, self.hkc_entry_id):
            return device.id
        return None

    @callback
    def async_link_device(self) -> None:
        """Show the keep-alive device as connected via the thermostat."""
        dev_reg = dr.async_get(self.hass)
        ident = (DOMAIN, self.hkc_entry_id)
        if hasattr(dev_reg, "async_get_device_by_identifier"):  # HA 2026.10+
            own = dev_reg.async_get_device_by_identifier(ident, self.entry.entry_id)
        else:
            own = dev_reg.async_get_device(identifiers={ident})
        target = self.hkc_device_id
        if own is None or target is None or own.via_device_id == target:
            return
        try:
            dev_reg.async_update_device(own.id, via_device_id=target)
        except Exception:  # noqa: BLE001 - cosmetic only, never block setup
            _LOGGER.debug("Could not link keep-alive device", exc_info=True)

    def _hkc_entities_available(self) -> bool:
        """True if homekit_controller reports any of its entities available."""
        ent_reg = er.async_get(self.hass)
        entities = er.async_entries_for_config_entry(ent_reg, self.hkc_entry_id)
        for ent in entities:
            if ent.disabled_by is not None:
                continue
            state = self.hass.states.get(ent.entity_id)
            if state is not None and state.state != STATE_UNAVAILABLE:
                return True
        return False

    # ---------------------------------------------------------------- lifecycle
    @callback
    def async_start(self) -> None:
        """Start the periodic health check."""
        self._unsub = async_track_time_interval(
            self.hass,
            self._async_tick,
            timedelta(seconds=self.check_interval),
            name=f"{DOMAIN} health check {self.hkc_entry_id}",
        )
        self.entry.async_create_background_task(
            self.hass, self.async_check(), f"{DOMAIN} first check"
        )

    @callback
    def async_stop(self) -> None:
        """Stop the health check."""
        if self._unsub:
            self._unsub()
            self._unsub = None

    @callback
    def _async_tick(self, _now: datetime) -> None:
        self.entry.async_create_background_task(
            self.hass, self.async_check(), f"{DOMAIN} health check"
        )

    @callback
    def _notify(self) -> None:
        async_dispatcher_send(self.hass, SIGNAL_UPDATE.format(self.entry.entry_id))

    # ------------------------------------------------------------------- checks
    async def async_check(self) -> None:
        """Run one health check, recovering the connection if needed."""
        if self._lock.locked():
            return
        async with self._lock:
            await self._async_check_locked()
        self._notify()

    async def _async_check_locked(self) -> None:
        hkc = self.hkc_entry
        if hkc is None:
            self.status = STATUS_MISSING_ENTRY
            self.connected = False
            self.last_error = "The HomeKit entry for the thermostat no longer exists"
            return

        now = dt_util.utcnow()
        healthy = (
            hkc.state is ConfigEntryState.LOADED and self._hkc_entities_available()
        )

        if healthy:
            if self.connected is False:
                _LOGGER.info("%s is connected again", hkc.title)
            self.connected = True
            self.status = STATUS_CONNECTED
            self.unavailable_since = None
            self.last_error = None
            self._backoff = RELOAD_BACKOFF_MIN
            self._next_reload_at = 0.0
            ir.async_delete_issue(self.hass, DOMAIN, self._issue_id)
            return

        self.connected = False
        if self.unavailable_since is None:
            self.unavailable_since = now
            _LOGGER.info(
                "%s is unavailable (entry state: %s)", hkc.title, hkc.state.value
            )

        if hkc.state is ConfigEntryState.SETUP_RETRY and hkc.reason:
            self.last_error = hkc.reason

        down_for = (now - self.unavailable_since).total_seconds()
        if down_for >= REPAIR_AFTER:
            self._raise_issue(hkc, down_for)

        if down_for < self.grace_period:
            self.status = STATUS_WAITING
            return

        await self._async_recover(hkc, force=False)

    async def async_force_reconnect(self) -> None:
        """Run a recovery now, ignoring the grace period and back-off."""
        async with self._lock:
            if (hkc := self.hkc_entry) is None:
                self.status = STATUS_MISSING_ENTRY
            else:
                await self._async_recover(hkc, force=True)
        self._notify()

    # ----------------------------------------------------------------- recovery
    async def _async_recover(self, hkc: ConfigEntry, *, force: bool) -> None:
        if not force and time.monotonic() < self._next_reload_at:
            return
        self.status = STATUS_SEARCHING
        self._notify()

        found = await self._async_locate(hkc, force=force)
        if found is not None:
            self._apply_address(hkc, found)
        else:
            self.status = STATUS_NOT_FOUND
            _LOGGER.warning(
                "Could not find %s on the network (last known address %s). "
                "Reloading the HomeKit entry anyway",
                hkc.title,
                self.address,
            )

        # Wait out a setup attempt that is already running (each one takes
        # up to ~10 s); it picks up any address written above.
        for _ in range(30):
            if hkc.state is not ConfigEntryState.SETUP_IN_PROGRESS:
                break
            await asyncio.sleep(1)
        if hkc.state not in _RELOADABLE:
            _LOGGER.debug("Not reloading %s: entry is %s", hkc.title, hkc.state.value)
            self._notify()
            return

        if found is not None:
            self.status = STATUS_RECONNECTING
        self._notify()
        self.reconnect_count += 1
        self.last_reconnect = dt_util.utcnow()
        try:
            await self.hass.config_entries.async_reload(hkc.entry_id)
        except Exception as err:  # noqa: BLE001 - keep the watchdog alive
            self.last_error = f"Reload failed: {err}"
            _LOGGER.warning("Reloading %s failed: %s", hkc.title, err)

        self._next_reload_at = time.monotonic() + self._backoff
        self._backoff = min(self._backoff * 2, RELOAD_BACKOFF_MAX)

        # A successful reload makes the entities available almost at once.
        if hkc.state is ConfigEntryState.LOADED and self._hkc_entities_available():
            self.connected = True
            self.status = STATUS_CONNECTED
            self.unavailable_since = None
            self.last_error = None
            self._backoff = RELOAD_BACKOFF_MIN
            self._next_reload_at = 0.0
            ir.async_delete_issue(self.hass, DOMAIN, self._issue_id)
        elif found is not None:
            self.status = STATUS_WAITING

    async def _async_locate(
        self, hkc: ConfigEntry, *, force: bool
    ) -> FoundAddress | None:
        pairing_id = hkc.data.get("AccessoryPairingID") or hkc.unique_id or ""
        try:
            found = await async_find_via_mdns(self.hass, pairing_id, hkc.title)
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("mDNS lookup failed: %s", err, exc_info=True)
            found = None
        if found:
            _LOGGER.debug(
                "Found %s via mDNS at %s:%s", hkc.title, found.host, found.port
            )
            return found

        known_port = hkc.data.get("AccessoryPort")
        hosts: list[str] = []
        if self.static_host:
            hosts.append(self.static_host)
        if (last := hkc.data.get("AccessoryIP")) and last not in hosts:
            hosts.append(last)

        scan_ok = self.port_scan and (
            force or time.monotonic() - self._last_port_scan >= PORT_SCAN_MIN_INTERVAL
        )
        for host in hosts:
            found = await async_find_on_host(host, known_port, port_scan=False)
            if found:
                return found
        if scan_ok:
            for host in hosts:
                self._last_port_scan = time.monotonic()
                found = await async_find_on_host(host, None, port_scan=True)
                if found:
                    _LOGGER.info(
                        "Found %s's HomeKit server at %s:%s by port scan",
                        hkc.title,
                        found.host,
                        found.port,
                    )
                    return found
        return None

    @callback
    def _apply_address(self, hkc: ConfigEntry, found: FoundAddress) -> None:
        new = found.as_entry_data()
        old = {k: hkc.data.get(k) for k in new}
        if old == new:
            return
        _LOGGER.info(
            "%s moved from %s:%s to %s:%s (found by %s); updating the HomeKit entry",
            hkc.title,
            old.get("AccessoryIP"),
            old.get("AccessoryPort"),
            found.host,
            found.port,
            found.source,
        )
        self.hass.config_entries.async_update_entry(hkc, data={**hkc.data, **new})
        self.last_address_change = dt_util.utcnow()

    # ------------------------------------------------------------------ repairs
    @property
    def _issue_id(self) -> str:
        return f"unreachable_{self.hkc_entry_id}"

    @callback
    def _raise_issue(self, hkc: ConfigEntry, down_for: float) -> None:
        ir.async_create_issue(
            self.hass,
            DOMAIN,
            self._issue_id,
            is_fixable=False,
            severity=ir.IssueSeverity.WARNING,
            translation_key="unreachable",
            translation_placeholders={
                "name": hkc.title,
                "minutes": str(int(down_for // 60)),
                "address": self.address or "unknown",
            },
        )
