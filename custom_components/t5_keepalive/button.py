"""Button that forces a reconnect to the T5."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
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
    """Set up the reconnect button."""
    async_add_entities([T5ReconnectButton(entry.runtime_data, "reconnect")])


class T5ReconnectButton(T5KeepAliveEntity, ButtonEntity):
    """Search for the thermostat and reload its HomeKit connection now."""

    _attr_entity_category = EntityCategory.CONFIG

    async def async_press(self) -> None:
        """Handle the press."""
        await self.keeper.async_force_reconnect()
