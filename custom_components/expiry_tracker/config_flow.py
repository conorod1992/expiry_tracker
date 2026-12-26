"""Single-entry configuration and collection-wide options."""

from __future__ import annotations

import re
from typing import Any

from homeassistant import config_entries
from homeassistant.core import callback

from .compat import vol
from .const import (
    CONF_ASSIST_READ,
    CONF_ASSIST_WRITE,
    CONF_DEFAULT_URGENT_DAYS,
    CONF_DEFAULT_WARNING_THRESHOLDS,
    CONF_NOTIFICATION_SERVICE,
    CONF_NOTIFICATION_TARGET,
    CONF_SHOW_PANEL,
    CONF_USE_REMINDERS,
    DEFAULT_ASSIST_READ,
    DEFAULT_ASSIST_WRITE,
    DEFAULT_NOTIFICATION_SERVICE,
    DEFAULT_SHOW_PANEL,
    DEFAULT_URGENT_DAYS,
    DEFAULT_USE_REMINDERS,
    DEFAULT_WARNING_THRESHOLDS,
    DOMAIN,
    NAME,
)
from .helpers import valid_notify_service
from .reminders import reminders_available


class ExpiryTrackerConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1
    MINOR_VERSION = 0

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        if self._async_current_entries():
            return self.async_abort(reason="single_instance_allowed")
        if user_input is not None:
            return self.async_create_entry(title=NAME, data={})
        return self.async_show_form(step_id="user", data_schema=vol.Schema({}))

    @staticmethod
    @callback
    def async_get_options_flow(
        config_entry: config_entries.ConfigEntry,
    ) -> ExpiryTrackerOptionsFlow:
        return ExpiryTrackerOptionsFlow()


def parse_thresholds(value: str) -> list[int]:
    """Accept an empty schedule or whole day offsets including day zero."""
    if not value.strip():
        return []
    parts = [part.strip() for part in value.split(",")]
    if any(not re.fullmatch(r"[0-9]{1,5}", part) for part in parts):
        raise ValueError("invalid_thresholds")
    days = {int(part) for part in parts}
    if max(days) > 36500:
        raise ValueError("invalid_thresholds")
    return sorted(days, reverse=True)


class ExpiryTrackerOptionsFlow(config_entries.OptionsFlow):
    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        reminders_supported = reminders_available(self.hass)
        options = self.config_entry.options
        errors: dict[str, str] = {}
        if user_input is not None:
            data = dict(user_input)
            try:
                data[CONF_DEFAULT_WARNING_THRESHOLDS] = parse_thresholds(
                    data.get(CONF_DEFAULT_WARNING_THRESHOLDS, "")
                )
            except ValueError:
                errors[CONF_DEFAULT_WARNING_THRESHOLDS] = "invalid_thresholds"
            notify = data.get(CONF_NOTIFICATION_SERVICE, "").strip()
            data[CONF_NOTIFICATION_SERVICE] = notify
            data[CONF_NOTIFICATION_TARGET] = data.get(CONF_NOTIFICATION_TARGET, "").strip()
            if notify and not valid_notify_service(notify):
                errors[CONF_NOTIFICATION_SERVICE] = "invalid_notify"
            if data.get(CONF_ASSIST_WRITE) and not data.get(CONF_ASSIST_READ):
                errors[CONF_ASSIST_WRITE] = "enable_reads"
            if (
                not reminders_supported
                and CONF_USE_REMINDERS in options
                and CONF_USE_REMINDERS not in data
            ):
                data[CONF_USE_REMINDERS] = options[CONF_USE_REMINDERS]
            if not errors:
                return self.async_create_entry(title="", data=data)
        thresholds = ", ".join(
            map(str, options.get(CONF_DEFAULT_WARNING_THRESHOLDS, DEFAULT_WARNING_THRESHOLDS))
        )
        schema: dict[Any, Any] = {
            vol.Required(
                CONF_SHOW_PANEL, default=options.get(CONF_SHOW_PANEL, DEFAULT_SHOW_PANEL)
            ): bool,
            vol.Optional(CONF_DEFAULT_WARNING_THRESHOLDS): str,
            vol.Required(
                CONF_DEFAULT_URGENT_DAYS,
                default=options.get(CONF_DEFAULT_URGENT_DAYS, DEFAULT_URGENT_DAYS),
            ): vol.All(vol.Coerce(int), vol.Range(min=0, max=36500)),
            vol.Optional(CONF_NOTIFICATION_SERVICE): str,
            vol.Optional(CONF_NOTIFICATION_TARGET): str,
        }
        schema[
            vol.Required(
                CONF_ASSIST_READ, default=options.get(CONF_ASSIST_READ, DEFAULT_ASSIST_READ)
            )
        ] = bool
        schema[
            vol.Required(
                CONF_ASSIST_WRITE, default=options.get(CONF_ASSIST_WRITE, DEFAULT_ASSIST_WRITE)
            )
        ] = bool
        if reminders_supported or options.get(CONF_USE_REMINDERS):
            schema[
                vol.Optional(
                    CONF_USE_REMINDERS,
                    default=options.get(CONF_USE_REMINDERS, DEFAULT_USE_REMINDERS),
                )
            ] = bool
        # The frontend omits cleared strings. A schema default would reinsert
        # yesterday's destination, and a required string would reject an empty schedule.
        suggestions = (
            user_input
            if user_input is not None
            else {
                CONF_DEFAULT_WARNING_THRESHOLDS: thresholds,
                CONF_NOTIFICATION_SERVICE: options.get(
                    CONF_NOTIFICATION_SERVICE, DEFAULT_NOTIFICATION_SERVICE
                ),
                CONF_NOTIFICATION_TARGET: options.get(CONF_NOTIFICATION_TARGET, ""),
            }
        )
        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(vol.Schema(schema), suggestions),
            errors=errors,
        )
