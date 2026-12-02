"""Connectivity sensor for the T5."""

from __future__ import annotations

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import T5KeepAliveConfigEntry
from .entity import T5KeepAliveEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: T5KeepAliveConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the connectivity sensor."""
    async_add_entities([T5ConnectedSensor(entry.runtime_data, "connected")])


class T5ConnectedSensor(T5KeepAliveEntity, BinarySensorEntity):
    """On while Home Assistant can talk to the thermostat."""

    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    @property
    def is_on(self) -> bool | None:
        """Return True when connected."""
        return self.keeper.connected

    @property
    def extra_state_attributes(self) -> dict:
        """Extra details for troubleshooting."""
        k = self.keeper
        return {
            "unavailable_since": k.unavailable_since,
            "last_error": k.last_error,
        }
