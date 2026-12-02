"""Config flow for Honeywell T5 Keep-Alive."""

from __future__ import annotations

from typing import Any

import voluptuous as vol
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import selector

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
    HKC_DOMAIN,
)

_T5_HINTS = ("t5", "t6", "resideo", "honeywell", "tstat")


def _hkc_choices(hass: HomeAssistant) -> list[selector.SelectOptionDict]:
    """List HomeKit entries, likely T5 thermostats first."""
    dev_reg = dr.async_get(hass)
    scored: list[tuple[int, selector.SelectOptionDict]] = []
    for entry in hass.config_entries.async_entries(HKC_DOMAIN):
        label = entry.title
        text = entry.title.lower()
        for device in dr.async_entries_for_config_entry(dev_reg, entry.entry_id):
            label = f"{entry.title} ({device.manufacturer or ''} {device.model or ''})".replace(
                "( ", "("
            )
            text += f" {device.manufacturer or ''} {device.model or ''}".lower()
            break
        score = 0 if any(h in text for h in _T5_HINTS) else 1
        scored.append((score, {"value": entry.entry_id, "label": label}))
    scored.sort(key=lambda s: (s[0], s[1]["label"]))
    return [opt for _, opt in scored]


def _options_schema(defaults: dict[str, Any]) -> vol.Schema:
    return vol.Schema(
        {
            vol.Required(
                CONF_CHECK_INTERVAL,
                default=defaults.get(CONF_CHECK_INTERVAL, DEFAULT_CHECK_INTERVAL),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=15,
                    max=900,
                    step=5,
                    unit_of_measurement="s",
                    mode=selector.NumberSelectorMode.BOX,
                )
            ),
            vol.Required(
                CONF_GRACE_PERIOD,
                default=defaults.get(CONF_GRACE_PERIOD, DEFAULT_GRACE_PERIOD),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=30,
                    max=3600,
                    step=10,
                    unit_of_measurement="s",
                    mode=selector.NumberSelectorMode.BOX,
                )
            ),
            vol.Optional(
                CONF_STATIC_HOST,
                description={"suggested_value": defaults.get(CONF_STATIC_HOST, "")},
            ): selector.TextSelector(),
            vol.Required(
                CONF_PORT_SCAN,
                default=defaults.get(CONF_PORT_SCAN, DEFAULT_PORT_SCAN),
            ): selector.BooleanSelector(),
        }
    )


def _clean(user_input: dict[str, Any]) -> dict[str, Any]:
    data = dict(user_input)
    data[CONF_CHECK_INTERVAL] = int(data[CONF_CHECK_INTERVAL])
    data[CONF_GRACE_PERIOD] = int(data[CONF_GRACE_PERIOD])
    data[CONF_STATIC_HOST] = (data.get(CONF_STATIC_HOST) or "").strip()
    return data


class T5KeepAliveConfigFlow(ConfigFlow, domain=DOMAIN):
    """Pick the HomeKit-paired thermostat to keep connected."""

    VERSION = 1

    def __init__(self) -> None:
        """Initialize."""
        self._hkc_entry_id: str | None = None

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Choose the thermostat."""
        choices = _hkc_choices(self.hass)
        if not choices:
            return self.async_abort(reason="no_homekit_devices")

        if user_input is not None:
            self._hkc_entry_id = user_input[CONF_HKC_ENTRY_ID]
            await self.async_set_unique_id(self._hkc_entry_id)
            self._abort_if_unique_id_configured()
            return await self.async_step_settings()

        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_HKC_ENTRY_ID, default=choices[0]["value"]
                    ): selector.SelectSelector(
                        selector.SelectSelectorConfig(options=choices)
                    )
                }
            ),
        )

    async def async_step_settings(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Tune the watchdog."""
        assert self._hkc_entry_id
        hkc = self.hass.config_entries.async_get_entry(self._hkc_entry_id)
        if user_input is not None:
            return self.async_create_entry(
                title=f"{hkc.title if hkc else 'T5'} keep-alive",
                data={CONF_HKC_ENTRY_ID: self._hkc_entry_id},
                options=_clean(user_input),
            )
        return self.async_show_form(
            step_id="settings",
            data_schema=_options_schema({}),
            description_placeholders={
                "address": (
                    f"{hkc.data.get('AccessoryIP')}:{hkc.data.get('AccessoryPort')}"
                    if hkc
                    else "unknown"
                )
            },
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        """Return the options flow."""
        return T5KeepAliveOptionsFlow()


class T5KeepAliveOptionsFlow(OptionsFlow):
    """Change watchdog settings."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Manage the options."""
        if user_input is not None:
            return self.async_create_entry(data=_clean(user_input))
        return self.async_show_form(
            step_id="init", data_schema=_options_schema(dict(self.config_entry.options))
        )
