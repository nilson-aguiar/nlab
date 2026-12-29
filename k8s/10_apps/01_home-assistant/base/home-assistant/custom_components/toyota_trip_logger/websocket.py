"""WebSocket API endpoints for the Toyota Trip Explorer Lovelace card."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant, callback

from .const import DOMAIN
from .coordinator import TripLoggerCoordinator


def _get_coordinator(hass: HomeAssistant) -> TripLoggerCoordinator | None:
    entries: dict[str, TripLoggerCoordinator] = hass.data.get(DOMAIN, {}).get(
        "entries", {}
    )
    if not entries:
        return None
    return next(iter(entries.values()))


@callback
def async_register_websocket_commands(hass: HomeAssistant) -> None:
    """Register Toyota Trip Logger WebSocket commands."""
    websocket_api.async_register_command(hass, ws_query_trips)
    websocket_api.async_register_command(hass, ws_route_summary)


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/query_trips",
        vol.Optional("days"): vol.Any(None, vol.All(vol.Coerce(int), vol.Range(min=1, max=3650))),
        vol.Optional("start_date"): vol.Any(None, str),
        vol.Optional("end_date"): vol.Any(None, str),
        vol.Optional("search"): vol.Any(None, str),
        vol.Optional("min_distance_km"): vol.Any(
            None, vol.All(vol.Coerce(float), vol.Range(min=0.0))
        ),
        vol.Optional("limit", default=25): vol.All(
            vol.Coerce(int), vol.Range(min=1, max=200)
        ),
        vol.Optional("offset", default=0): vol.All(vol.Coerce(int), vol.Range(min=0)),
    }
)
@websocket_api.async_response
async def ws_query_trips(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Return filtered, paginated trips and summary KPIs."""
    coordinator = _get_coordinator(hass)
    if coordinator is None:
        connection.send_error(msg["id"], "not_configured", "Toyota Trip Logger is not configured.")
        return

    try:
        result = await hass.async_add_executor_job(
            lambda: coordinator.db.query_trips(
                days=msg.get("days"),
                start_date=msg.get("start_date"),
                end_date=msg.get("end_date"),
                search=msg.get("search"),
                min_distance_km=msg.get("min_distance_km"),
                limit=msg.get("limit", 25),
                offset=msg.get("offset", 0),
            )
        )
    except Exception as err:
        connection.send_error(msg["id"], "query_failed", str(err))
        return

    connection.send_result(msg["id"], result)


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/route_summary",
        vol.Optional("days"): vol.Any(None, vol.All(vol.Coerce(int), vol.Range(min=1, max=3650))),
        vol.Optional("search"): vol.Any(None, str),
        vol.Optional("min_distance_km"): vol.Any(
            None, vol.All(vol.Coerce(float), vol.Range(min=0.0))
        ),
        vol.Optional("limit", default=25): vol.All(
            vol.Coerce(int), vol.Range(min=1, max=200)
        ),
    }
)
@websocket_api.async_response
async def ws_route_summary(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Return trips grouped by route_label with per-route averages."""
    coordinator = _get_coordinator(hass)
    if coordinator is None:
        connection.send_error(msg["id"], "not_configured", "Toyota Trip Logger is not configured.")
        return

    try:
        routes = await hass.async_add_executor_job(
            lambda: coordinator.db.route_summary(
                days=msg.get("days"),
                search=msg.get("search"),
                min_distance_km=msg.get("min_distance_km"),
                limit=msg.get("limit", 25),
            )
        )
    except Exception as err:
        connection.send_error(msg["id"], "query_failed", str(err))
        return

    connection.send_result(msg["id"], {"routes": routes})
