"""Fixtures."""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

PAIRING_ID = "45:6A:6B:4C:8F:2A"
CLIMATE = "climate.tstat_eda2b6_t5_thermostat"


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations, hass):
    """Enable custom integrations; pretend the HomeKit stack is loaded."""
    hass.config.components.update({"homekit_controller", "zeroconf"})


@pytest.fixture(autouse=True)
def no_network():
    """Never touch the real network unless a test patches in a result."""
    with (
        patch(
            "custom_components.t5_keepalive.keeper.async_find_via_mdns",
            AsyncMock(return_value=None),
        ),
        patch(
            "custom_components.t5_keepalive.keeper.async_find_on_host",
            AsyncMock(return_value=None),
        ),
    ):
        yield


@pytest.fixture
def expected_lingering_timers() -> bool:
    """HA's own daily device-registry cleanup timer outlives each test."""
    return True


@pytest.fixture
def hkc_entry(hass: HomeAssistant):
    """A homekit_controller entry for a T5 that HA has lost track of."""
    hass.config.components.update({"homekit_controller", "zeroconf"})
    entry = MockConfigEntry(
        domain="homekit_controller",
        title="Tstat-EDA2B6",
        unique_id=PAIRING_ID.lower(),
        data={
            "AccessoryPairingID": PAIRING_ID,
            "AccessoryIP": "192.168.1.94",
            "AccessoryIPs": ["192.168.1.94"],
            "AccessoryPort": 80,
            "Connection": "IP",
        },
    )
    entry.add_to_hass(hass)
    entry.mock_state(hass, ConfigEntryState.SETUP_RETRY)
    dev = dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={("homekit_controller:accessory-id", f"{PAIRING_ID}:aid:1")},
        manufacturer="Resideo Technologies, Inc.",
        model="T5/T6",
        name="Tstat-EDA2B6",
    )
    er.async_get(hass).async_get_or_create(
        "climate",
        "homekit_controller",
        "t5-climate",
        suggested_object_id="tstat_eda2b6_t5_thermostat",
        config_entry=entry,
        device_id=dev.id,
    )
    hass.states.async_set(CLIMATE, "unavailable")
    yield entry
    # Don't let teardown import the real homekit_controller.
    entry.mock_state(hass, ConfigEntryState.NOT_LOADED)
