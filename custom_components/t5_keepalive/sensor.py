"""Diagnostic sensors for the T5 connection."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import T5KeepAliveConfigEntry
from .entity import T5KeepAliveEntity
from .keeper import STATUSES, T5Keeper


@dataclass(frozen=True, kw_only=True)
class T5SensorDescription(SensorEntityDescription):
    """Describes a keep-alive sensor."""

    value_fn: Callable[[T5Keeper], Any]


SENSORS: tuple[T5SensorDescription, ...] = (
    T5SensorDescription(
        key="status",
        device_class=SensorDeviceClass.ENUM,
        options=STATUSES,
        value_fn=lambda k: k.status,
    ),
    T5SensorDescription(
        key="reconnects",
        state_class=SensorStateClass.TOTAL_INCREASING,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda k: k.reconnect_count,
    ),
    T5SensorDescription(
        key="last_reconnect",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda k: k.last_reconnect,
    ),
    T5SensorDescription(
        key="address",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda k: k.address,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: T5KeepAliveConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the sensors."""
    keeper = entry.runtime_data
    async_add_entities(T5Sensor(keeper, desc) for desc in SENSORS)


class T5Sensor(T5KeepAliveEntity, SensorEntity):
    """A keep-alive diagnostic sensor."""

    entity_description: T5SensorDescription

    def __init__(self, keeper: T5Keeper, description: T5SensorDescription) -> None:
        """Initialize."""
        super().__init__(keeper, description.key)
        self.entity_description = description

    @property
    def native_value(self) -> Any:
        """Return the value."""
        return self.entity_description.value_fn(self.keeper)
