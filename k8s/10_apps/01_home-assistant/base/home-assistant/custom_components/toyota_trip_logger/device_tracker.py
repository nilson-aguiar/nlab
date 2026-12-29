"""Device tracker entities for plotting latest trip start and end pins."""

from __future__ import annotations

from typing import Any

from homeassistant.components.device_tracker import SourceType, TrackerEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import TripLoggerCoordinator
from .geocoder import endpoint_display_label


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Toyota Trip Logger device_tracker entities."""
    coordinator: TripLoggerCoordinator = hass.data[DOMAIN]["entries"][entry.entry_id]
    device_info = DeviceInfo(
        identifiers={(DOMAIN, entry.entry_id)},
        name="Corolla Trip Logger",
        manufacturer="Toyota Trip Logger",
        model="PostgreSQL Trip Archive",
    )

    async_add_entities(
        [
            TripEndpointTracker(coordinator, entry.entry_id, device_info, "start"),
            TripEndpointTracker(coordinator, entry.entry_id, device_info, "end"),
        ]
    )


class TripEndpointTracker(CoordinatorEntity[TripLoggerCoordinator], TrackerEntity):
    """GPS tracker marking the start or end of the most recent logged trip."""

    _attr_has_entity_name = False
    _attr_source_type = SourceType.GPS

    def __init__(
        self,
        coordinator: TripLoggerCoordinator,
        entry_id: str,
        device_info: DeviceInfo,
        endpoint: str,
    ) -> None:
        super().__init__(coordinator)
        self._endpoint = endpoint
        self._attr_device_info = device_info
        if endpoint == "start":
            self._attr_name = "Corolla Last Trip Start"
            self._attr_unique_id = f"{entry_id}_last_trip_start"
            self._attr_icon = "mdi:flag-outline"
        else:
            self._attr_name = "Corolla Last Trip End"
            self._attr_unique_id = f"{entry_id}_last_trip_end"
            self._attr_icon = "mdi:flag-checkered"

    @property
    def _latest_trip(self) -> dict[str, Any] | None:
        if not self.coordinator.data:
            return None
        return self.coordinator.data.get("latest_trip")

    @property
    def latitude(self) -> float | None:
        trip = self._latest_trip
        if not trip:
            return None
        return trip.get(f"{self._endpoint}_lat")

    @property
    def longitude(self) -> float | None:
        trip = self._latest_trip
        if not trip:
            return None
        return trip.get(f"{self._endpoint}_lon")

    @property
    def location_name(self) -> str | None:
        trip = self._latest_trip
        if not trip:
            return None
        p = self._endpoint
        return endpoint_display_label(
            {
                "zone": trip.get(f"{p}_zone"),
                "place": trip.get(f"{p}_place"),
                "city": trip.get(f"{p}_city"),
                "lat": trip.get(f"{p}_lat"),
                "lon": trip.get(f"{p}_lon"),
            },
            prefer_place=True,
        )

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        trip = self._latest_trip
        if not trip:
            return {}
        p = self._endpoint
        return {
            "trip_id": trip.get("trip_id"),
            "timestamp": trip.get(f"{p}_ts"),
            "address": trip.get(f"{p}_address"),
            "route_label": trip.get("route_label"),
        }
