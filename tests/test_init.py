"""Watchdog behaviour."""

from __future__ import annotations

from datetime import timedelta
from unittest.mock import AsyncMock, patch

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

from custom_components.t5_keepalive.const import (
    CONF_CHECK_INTERVAL,
    CONF_GRACE_PERIOD,
    CONF_HKC_ENTRY_ID,
    CONF_PORT_SCAN,
    CONF_STATIC_HOST,
    DOMAIN,
    REPAIR_AFTER,
)
from custom_components.t5_keepalive.discovery import FoundAddress

from .conftest import CLIMATE

FIND_MDNS = "custom_components.t5_keepalive.keeper.async_find_via_mdns"
FIND_HOST = "custom_components.t5_keepalive.keeper.async_find_on_host"


async def _setup(hass: HomeAssistant, hkc_entry, **opts) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id=hkc_entry.entry_id,
        data={CONF_HKC_ENTRY_ID: hkc_entry.entry_id},
        options={
            CONF_CHECK_INTERVAL: 60,
            CONF_GRACE_PERIOD: 120,
            CONF_STATIC_HOST: "",
            CONF_PORT_SCAN: False,
            **opts,
        },
    )
    entry.add_to_hass(hass)
    with patch(FIND_MDNS, AsyncMock(return_value=None)):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    return entry


async def _tick(hass: HomeAssistant, freezer, seconds: int) -> None:
    freezer.tick(timedelta(seconds=seconds))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()


async def test_healthy_device_left_alone(
    hass: HomeAssistant, hkc_entry, freezer
) -> None:
    """A connected thermostat is reported connected and never reloaded."""
    hkc_entry.mock_state(hass, ConfigEntryState.LOADED)
    hass.states.async_set(CLIMATE, "cool")
    with patch.object(hass.config_entries, "async_reload") as reload:
        entry = await _setup(hass, hkc_entry)
        await _tick(hass, freezer, 600)
    reload.assert_not_called()
    keeper = entry.runtime_data
    assert keeper.connected is True
    assert (
        hass.states.get("binary_sensor.tstat_eda2b6_keep_alive_connected").state == "on"
    )
    assert (
        hass.states.get("sensor.tstat_eda2b6_keep_alive_connection_status").state
        == "connected"
    )


async def test_moved_device_is_found_and_reloaded(
    hass: HomeAssistant, hkc_entry, freezer
) -> None:
    """The case from the logs: stale 192.168.1.94:80, device moved."""
    found = FoundAddress(
        host="192.168.1.120", port=50123, hosts=["192.168.1.120"], source="mdns"
    )
    reload = AsyncMock(return_value=True)
    with patch.object(hass.config_entries, "async_reload", reload):
        entry = await _setup(hass, hkc_entry)
        keeper = entry.runtime_data
        assert keeper.connected is False
        reload.assert_not_called()  # still inside grace period

        with patch(FIND_MDNS, AsyncMock(return_value=found)):
            await _tick(hass, freezer, 180)

    reload.assert_awaited_once_with(hkc_entry.entry_id)
    assert hkc_entry.data["AccessoryIP"] == "192.168.1.120"
    assert hkc_entry.data["AccessoryIPs"] == ["192.168.1.120"]
    assert hkc_entry.data["AccessoryPort"] == 50123
    assert hkc_entry.data["AccessoryPairingID"] == "45:6A:6B:4C:8F:2A"
    assert keeper.reconnect_count == 1
    assert hass.states.get("sensor.tstat_eda2b6_keep_alive_reconnects").state == "1"
    assert (
        hass.states.get("sensor.tstat_eda2b6_keep_alive_homekit_address").state
        == "192.168.1.120:50123"
    )


async def test_backoff_between_reloads(hass: HomeAssistant, hkc_entry) -> None:
    """Reloads back off instead of hammering the thermostat."""
    reload = AsyncMock(return_value=False)
    with (
        patch.object(hass.config_entries, "async_reload", reload),
        patch(FIND_MDNS, AsyncMock(return_value=None)),
        patch(FIND_HOST, AsyncMock(return_value=None)),
    ):
        entry = await _setup(hass, hkc_entry)
        keeper = entry.runtime_data
        keeper.unavailable_since = dt_util.utcnow() - timedelta(seconds=300)
        await keeper.async_check()
        await keeper.async_check()
        await keeper.async_check()
    assert reload.await_count == 1
    assert keeper.status == "not_found"


async def test_static_host_and_port_scan(hass: HomeAssistant, hkc_entry) -> None:
    """With mDNS silent, the static IP is checked, then scanned."""
    calls = []

    async def fake_find(host, known_port, port_scan):
        calls.append((host, known_port, port_scan))
        if port_scan and host == "192.168.1.50":
            return FoundAddress(host=host, port=55555, source="port_scan")
        return None

    reload = AsyncMock(return_value=True)
    with (
        patch.object(hass.config_entries, "async_reload", reload),
        patch(FIND_MDNS, AsyncMock(return_value=None)),
        patch(FIND_HOST, side_effect=fake_find),
    ):
        entry = await _setup(
            hass, hkc_entry, static_host="192.168.1.50", port_scan=True
        )
        await entry.runtime_data.async_force_reconnect()

    assert calls[0] == ("192.168.1.50", 80, False)
    assert ("192.168.1.50", None, True) in calls
    assert hkc_entry.data["AccessoryIP"] == "192.168.1.50"
    assert hkc_entry.data["AccessoryPort"] == 55555
    reload.assert_awaited_once()


async def test_recovers_and_clears_issue(hass: HomeAssistant, hkc_entry) -> None:
    """A long outage raises a repair issue that clears once it reconnects."""
    with (
        patch.object(hass.config_entries, "async_reload", AsyncMock()),
        patch(FIND_MDNS, AsyncMock(return_value=None)),
        patch(FIND_HOST, AsyncMock(return_value=None)),
    ):
        entry = await _setup(hass, hkc_entry)
        keeper = entry.runtime_data
        keeper.unavailable_since = dt_util.utcnow() - timedelta(
            seconds=REPAIR_AFTER + 1
        )
        await keeper.async_check()
    issues = ir.async_get(hass)
    assert issues.async_get_issue(DOMAIN, f"unreachable_{hkc_entry.entry_id}")

    hkc_entry.mock_state(hass, ConfigEntryState.LOADED)
    hass.states.async_set(CLIMATE, "heat")
    await keeper.async_check()
    assert keeper.connected is True
    assert issues.async_get_issue(DOMAIN, f"unreachable_{hkc_entry.entry_id}") is None


async def test_reconnect_button(hass: HomeAssistant, hkc_entry) -> None:
    """The button forces a recovery right away."""
    reload = AsyncMock(return_value=True)
    with (
        patch.object(hass.config_entries, "async_reload", reload),
        patch(FIND_MDNS, AsyncMock(return_value=None)),
    ):
        await _setup(hass, hkc_entry)
        await hass.services.async_call(
            "button",
            "press",
            {"entity_id": "button.tstat_eda2b6_keep_alive_reconnect_now"},
            blocking=True,
        )
    reload.assert_awaited_once()


async def test_unload(hass: HomeAssistant, hkc_entry) -> None:
    """The entry unloads cleanly."""
    entry = await _setup(hass, hkc_entry)
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert entry.state is ConfigEntryState.NOT_LOADED


async def test_button_works_while_setup_in_progress(
    hass: HomeAssistant, hkc_entry
) -> None:
    """Pressing the button mid-retry still searches and applies the address."""
    found = FoundAddress(host="192.168.1.94", port=51826, source="port_scan")
    reload = AsyncMock(return_value=True)
    with patch.object(hass.config_entries, "async_reload", reload):
        entry = await _setup(hass, hkc_entry)
        hkc_entry.mock_state(hass, ConfigEntryState.SETUP_IN_PROGRESS)

        async def _finish_retry() -> None:
            hkc_entry.mock_state(hass, ConfigEntryState.SETUP_RETRY)

        hass.loop.call_later(0.05, lambda: hass.async_create_task(_finish_retry()))
        with patch(FIND_MDNS, AsyncMock(return_value=found)):
            await entry.runtime_data.async_force_reconnect()
    assert hkc_entry.data["AccessoryPort"] == 51826
    reload.assert_awaited_once()
