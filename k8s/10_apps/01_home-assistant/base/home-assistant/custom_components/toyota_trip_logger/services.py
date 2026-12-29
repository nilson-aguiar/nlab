"""Service handlers for Toyota Trip Logger."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv

from .const import DEFAULT_BACKFILL_DAYS, DOMAIN, SERVICE_BACKFILL, SERVICE_SEARCH_TRIPS
from .coordinator import TripLoggerCoordinator

BACKFILL_SCHEMA = vol.Schema(
    {
        vol.Optional("days", default=DEFAULT_BACKFILL_DAYS): vol.All(
            vol.Coerce(int), vol.Range(min=1, max=365)
        ),
    }
)

SEARCH_SCHEMA = vol.Schema(
    {
        vol.Optional("days"): vol.All(vol.Coerce(int), vol.Range(min=1, max=3650)),
        vol.Optional("start_date"): cv.string,
        vol.Optional("end_date"): cv.string,
        vol.Optional("search"): cv.string,
        vol.Optional("min_distance_km"): vol.All(vol.Coerce(float), vol.Range(min=0.0)),
        vol.Optional("limit", default=25): vol.All(
            vol.Coerce(int), vol.Range(min=1, max=200)
        ),
        vol.Optional("offset", default=0): vol.All(
            vol.Coerce(int), vol.Range(min=0)
        ),
    }
)


def _get_primary_coordinator(hass: HomeAssistant) -> TripLoggerCoordinator:
    entries: dict[str, TripLoggerCoordinator] = hass.data.get(DOMAIN, {}).get(
        "entries", {}
    )
    if not entries:
        raise HomeAssistantError("No Toyota Trip Logger config entry is loaded.")
    return next(iter(entries.values()))


def async_register_services(hass: HomeAssistant) -> None:
    """Register domain services once."""

    async def handle_backfill(call: ServiceCall) -> ServiceResponse:
        coordinator = _get_primary_coordinator(hass)
        days = int(call.data.get("days", DEFAULT_BACKFILL_DAYS))
        result: dict[str, Any] = await coordinator.async_backfill_from_recorder(days)
        return result

    async def handle_search_trips(call: ServiceCall) -> ServiceResponse:
        coordinator = _get_primary_coordinator(hass)
        result: dict[str, Any] = await hass.async_add_executor_job(
            lambda: coordinator.db.query_trips(
                days=call.data.get("days"),
                start_date=call.data.get("start_date"),
                end_date=call.data.get("end_date"),
                search=call.data.get("search"),
                min_distance_km=call.data.get("min_distance_km"),
                limit=call.data.get("limit", 25),
                offset=call.data.get("offset", 0),
            )
        )
        return result

    if not hass.services.has_service(DOMAIN, SERVICE_BACKFILL):
        hass.services.async_register(
            DOMAIN,
            SERVICE_BACKFILL,
            handle_backfill,
            schema=BACKFILL_SCHEMA,
            supports_response=SupportsResponse.OPTIONAL,
        )

    if not hass.services.has_service(DOMAIN, SERVICE_SEARCH_TRIPS):
        hass.services.async_register(
            DOMAIN,
            SERVICE_SEARCH_TRIPS,
            handle_search_trips,
            schema=SEARCH_SCHEMA,
            supports_response=SupportsResponse.ONLY,
        )
