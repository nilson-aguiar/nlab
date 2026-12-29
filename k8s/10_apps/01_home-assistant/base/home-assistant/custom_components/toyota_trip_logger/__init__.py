"""Toyota Trip Logger integration."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from homeassistant.components.frontend import add_extra_js_url
from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import async_track_state_change_event

from .const import (
    CONF_DB_SCHEMA,
    CONF_DB_URL,
    CONF_ENABLE_GEOCODING,
    CONF_SOURCE_ENTITY,
    DEFAULT_ENABLE_GEOCODING,
    DEFAULT_SCHEMA,
    DEFAULT_SOURCE_ENTITY,
    DOMAIN,
    FRONTEND_URL,
    PLATFORMS,
    VERSION,
)
from .coordinator import TripLoggerCoordinator
from .db import TripDatabase, resolve_db_url
from .geocoder import TripGeocoder
from .services import async_register_services
from .websocket import async_register_websocket_commands

_LOGGER = logging.getLogger(__name__)


async def _async_register_frontend(hass: HomeAssistant) -> None:
    domain_data = hass.data.setdefault(DOMAIN, {"entries": {}})
    if domain_data.get("frontend_registered"):
        return

    js_path = Path(__file__).parent / "frontend" / "toyota-trip-explorer-card.js"
    await hass.http.async_register_static_paths(
        [StaticPathConfig(FRONTEND_URL, str(js_path), cache_headers=False)]
    )
    add_extra_js_url(hass, f"{FRONTEND_URL}?v={VERSION}")
    domain_data["frontend_registered"] = True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up Toyota Trip Logger from a config entry."""
    domain_data = hass.data.setdefault(DOMAIN, {"entries": {}})

    await _async_register_frontend(hass)

    if not domain_data.get("ws_registered"):
        async_register_websocket_commands(hass)
        domain_data["ws_registered"] = True

    if not domain_data.get("services_registered"):
        async_register_services(hass)
        domain_data["services_registered"] = True

    source_entity = entry.options.get(
        CONF_SOURCE_ENTITY,
        entry.data.get(CONF_SOURCE_ENTITY, DEFAULT_SOURCE_ENTITY),
    )
    enable_geocoding = bool(
        entry.options.get(CONF_ENABLE_GEOCODING, DEFAULT_ENABLE_GEOCODING)
    )
    schema = entry.data.get(CONF_DB_SCHEMA, DEFAULT_SCHEMA)

    try:
        db_url = resolve_db_url(entry.data.get(CONF_DB_URL))
        db = TripDatabase(db_url, schema=schema)
        await hass.async_add_executor_job(db.ensure_schema)
    except Exception as err:
        raise ConfigEntryNotReady(
            f"Unable to initialize Toyota trip database schema '{schema}': {err}"
        ) from err

    geocoder = TripGeocoder(
        db=db,
        session_getter=lambda: async_get_clientsession(hass),
        enable_geocoding=enable_geocoding,
    )
    coordinator = TripLoggerCoordinator(
        hass=hass,
        db=db,
        geocoder=geocoder,
        source_entity=source_entity,
    )

    domain_data["entries"][entry.entry_id] = coordinator
    await coordinator.async_config_entry_first_refresh()

    @callback
    def _handle_source_change(event: Event[Any]) -> None:
        new_state = event.data.get("new_state")
        if new_state is None:
            return
        trips = new_state.attributes.get("trips")
        if isinstance(trips, list) and trips:
            hass.async_create_task(coordinator.async_ingest_trips(trips))

    entry.async_on_unload(
        async_track_state_change_event(hass, [source_entity], _handle_source_change)
    )
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    hass.async_create_task(coordinator.async_ingest_current_state())
    _LOGGER.info(
        "Toyota Trip Logger initialized for %s using schema %s", source_entity, schema
    )
    return True


async def _async_update_listener(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Reload config entry when options change."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a Toyota Trip Logger config entry."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        domain_data = hass.data.get(DOMAIN, {})
        coordinator: TripLoggerCoordinator | None = domain_data.get(
            "entries", {}
        ).pop(entry.entry_id, None)
        if coordinator is not None:
            await hass.async_add_executor_job(coordinator.db.dispose)
    return unload_ok
