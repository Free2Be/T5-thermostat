"""Base entity for Honeywell T5 Keep-Alive."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity import Entity

from .const import DOMAIN, SIGNAL_UPDATE
from .keeper import T5Keeper


class T5KeepAliveEntity(Entity):
    """Entity on the keep-alive device for one thermostat."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, keeper: T5Keeper, key: str) -> None:
        """Initialize."""
        self.keeper = keeper
        self._attr_translation_key = key
        self._attr_unique_id = f"{keeper.hkc_entry_id}_{key}"
        hkc = keeper.hkc_entry
        name = hkc.title if hkc else "T5"
        # A device belongs to one integration, so the watchdog gets its own
        # device. It is linked to the thermostat in async_setup_entry, because
        # DeviceInfo.via_device is rejected by newer Home Assistant versions.
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, keeper.hkc_entry_id)},
            name=f"{name} Keep-Alive",
            manufacturer="Honeywell T5 Keep-Alive",
            model="HomeKit connection watchdog",
            entry_type=DeviceEntryType.SERVICE,
        )

    async def async_added_to_hass(self) -> None:
        """Subscribe to watchdog updates."""
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass,
                SIGNAL_UPDATE.format(self.keeper.entry.entry_id),
                self.async_write_ha_state,
            )
        )
