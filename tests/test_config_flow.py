"""Config flow tests."""

from __future__ import annotations

from unittest.mock import patch

from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType

from custom_components.t5_keepalive.const import DOMAIN


async def test_no_homekit(hass: HomeAssistant) -> None:
    """Abort if nothing is paired over HomeKit."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "no_homekit_devices"


async def test_full_flow(hass: HomeAssistant, hkc_entry) -> None:
    """Pick the T5, set options, and get an entry."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"hkc_entry_id": hkc_entry.entry_id}
    )
    assert result["step_id"] == "settings"
    assert "192.168.1.94:80" in result["description_placeholders"]["address"]
    with patch("custom_components.t5_keepalive.async_setup_entry", return_value=True):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                "check_interval": 60,
                "grace_period": 120,
                "static_host": " 192.168.1.50 ",
                "port_scan": True,
            },
        )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Tstat-EDA2B6 keep-alive"
    assert result["options"]["static_host"] == "192.168.1.50"

    # Second time: already configured.
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"hkc_entry_id": hkc_entry.entry_id}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
