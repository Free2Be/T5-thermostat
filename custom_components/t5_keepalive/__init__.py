"""Honeywell T5 Keep-Alive: keeps a HomeKit-paired T5 thermostat connected."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant

from .keeper import T5Keeper

PLATFORMS = [Platform.BINARY_SENSOR, Platform.BUTTON, Platform.SENSOR]

type T5KeepAliveConfigEntry = ConfigEntry[T5Keeper]


async def async_setup_entry(hass: HomeAssistant, entry: T5KeepAliveConfigEntry) -> bool:
    """Set up the watchdog from a config entry."""
    keeper = T5Keeper(hass, entry)
    entry.runtime_data = keeper
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    keeper.async_link_device()
    keeper.async_start()
    entry.async_on_unload(keeper.async_stop)
    entry.async_on_unload(entry.add_update_listener(_async_options_updated))
    return True


async def async_unload_entry(
    hass: HomeAssistant, entry: T5KeepAliveConfigEntry
) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def _async_options_updated(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)
