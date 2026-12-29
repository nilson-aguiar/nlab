"""Config flow for Toyota Trip Logger."""

from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.core import callback

from .const import (
    CONF_DB_SCHEMA,
    CONF_DB_URL,
    CONF_ENABLE_GEOCODING,
    CONF_SOURCE_ENTITY,
    DEFAULT_ENABLE_GEOCODING,
    DEFAULT_SCHEMA,
    DEFAULT_SOURCE_ENTITY,
    DOMAIN,
)
from .db import TripDatabase, resolve_db_url, validate_schema_name

_LOGGER = logging.getLogger(__name__)


def _test_db_connection(db_url: str, schema: str) -> None:
    db = TripDatabase(db_url, schema=schema)
    try:
        db.ensure_schema()
        db.get_trip_count()
    finally:
        db.dispose()


class ToyotaTripLoggerConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Toyota Trip Logger."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle the initial configuration step."""
        errors: dict[str, str] = {}

        if user_input is not None:
            source_entity = (user_input.get(CONF_SOURCE_ENTITY) or "").strip()
            raw_db_url = (user_input.get(CONF_DB_URL) or "").strip()
            raw_schema = (user_input.get(CONF_DB_SCHEMA) or DEFAULT_SCHEMA).strip()
            enable_geocoding = bool(
                user_input.get(CONF_ENABLE_GEOCODING, DEFAULT_ENABLE_GEOCODING)
            )

            try:
                schema = validate_schema_name(raw_schema)
            except ValueError:
                errors[CONF_DB_SCHEMA] = "invalid_schema"
                schema = DEFAULT_SCHEMA

            resolved_url = ""
            if not errors:
                try:
                    resolved_url = resolve_db_url(raw_db_url)
                except ValueError:
                    errors[CONF_DB_URL] = "missing_db_url"

            if not errors:
                try:
                    await self.hass.async_add_executor_job(
                        _test_db_connection, resolved_url, schema
                    )
                except Exception as err:
                    _LOGGER.error("Database connection test failed: %s", err)
                    errors["base"] = "cannot_connect"

            if not errors:
                await self.async_set_unique_id(f"{DOMAIN}:{source_entity}:{schema}")
                self._abort_if_unique_id_configured()
                return self.async_create_entry(
                    title=f"Toyota Trip Logger ({schema})",
                    data={
                        CONF_SOURCE_ENTITY: source_entity,
                        CONF_DB_URL: raw_db_url,
                        CONF_DB_SCHEMA: schema,
                    },
                    options={
                        CONF_SOURCE_ENTITY: source_entity,
                        CONF_ENABLE_GEOCODING: enable_geocoding,
                    },
                )

        defaults = user_input or {}
        data_schema = vol.Schema(
            {
                vol.Required(
                    CONF_SOURCE_ENTITY,
                    default=defaults.get(CONF_SOURCE_ENTITY, DEFAULT_SOURCE_ENTITY),
                ): str,
                vol.Optional(
                    CONF_DB_URL,
                    default=defaults.get(CONF_DB_URL, ""),
                ): str,
                vol.Required(
                    CONF_DB_SCHEMA,
                    default=defaults.get(CONF_DB_SCHEMA, DEFAULT_SCHEMA),
                ): str,
                vol.Required(
                    CONF_ENABLE_GEOCODING,
                    default=defaults.get(CONF_ENABLE_GEOCODING, DEFAULT_ENABLE_GEOCODING),
                ): bool,
            }
        )

        return self.async_show_form(
            step_id="user",
            data_schema=data_schema,
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        """Return options flow handler."""
        return ToyotaTripLoggerOptionsFlow(config_entry)


class ToyotaTripLoggerOptionsFlow(OptionsFlow):
    """Handle options updates for Toyota Trip Logger."""

    def __init__(self, config_entry: ConfigEntry) -> None:
        self._config_entry = config_entry

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Manage integration options."""
        if user_input is not None:
            return self.async_create_entry(
                title="",
                data={
                    CONF_SOURCE_ENTITY: (
                        user_input.get(CONF_SOURCE_ENTITY) or DEFAULT_SOURCE_ENTITY
                    ).strip(),
                    CONF_ENABLE_GEOCODING: bool(
                        user_input.get(CONF_ENABLE_GEOCODING, DEFAULT_ENABLE_GEOCODING)
                    ),
                },
            )

        current_source = self._config_entry.options.get(
            CONF_SOURCE_ENTITY,
            self._config_entry.data.get(CONF_SOURCE_ENTITY, DEFAULT_SOURCE_ENTITY),
        )
        current_geocoding = self._config_entry.options.get(
            CONF_ENABLE_GEOCODING, DEFAULT_ENABLE_GEOCODING
        )

        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_SOURCE_ENTITY, default=current_source): str,
                    vol.Required(
                        CONF_ENABLE_GEOCODING, default=current_geocoding
                    ): bool,
                }
            ),
        )
