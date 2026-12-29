"""Sensor entities for Toyota Trip Logger."""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import SensorEntity, SensorStateClass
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
    """Set up Toyota Trip Logger sensor entities."""
    coordinator: TripLoggerCoordinator = hass.data[DOMAIN]["entries"][entry.entry_id]
    device_info = DeviceInfo(
        identifiers={(DOMAIN, entry.entry_id)},
        name="Corolla Trip Logger",
        manufacturer="Toyota Trip Logger",
        model="PostgreSQL Trip Archive",
    )

    async_add_entities(
        [
            LastTripRouteSensor(coordinator, entry.entry_id, device_info),
            LastTripEndpointSensor(coordinator, entry.entry_id, device_info, "start"),
            LastTripEndpointSensor(coordinator, entry.entry_id, device_info, "end"),
            LoggedTripsCountSensor(coordinator, entry.entry_id, device_info),
        ]
    )


class _TripLoggerBaseSensor(CoordinatorEntity[TripLoggerCoordinator], SensorEntity):
    _attr_has_entity_name = False

    def __init__(
        self,
        coordinator: TripLoggerCoordinator,
        entry_id: str,
        device_info: DeviceInfo,
    ) -> None:
        super().__init__(coordinator)
        self._entry_id = entry_id
        self._attr_device_info = device_info

    @property
    def _latest_trip(self) -> dict[str, Any] | None:
        if not self.coordinator.data:
            return None
        return self.coordinator.data.get("latest_trip")


class LastTripRouteSensor(_TripLoggerBaseSensor):
    """Displays the latest trip's 'From → To' route with full metadata."""

    _attr_name = "Corolla Last Trip Route"
    _attr_icon = "mdi:map-marker-path"

    def __init__(
        self,
        coordinator: TripLoggerCoordinator,
        entry_id: str,
        device_info: DeviceInfo,
    ) -> None:
        super().__init__(coordinator, entry_id, device_info)
        self._attr_unique_id = f"{entry_id}_last_trip_route"

    @property
    def native_value(self) -> str | None:
        trip = self._latest_trip
        return trip.get("route_label") if trip else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        trip = self._latest_trip
        if not trip:
            return {}
        return {
            "trip_id": trip.get("trip_id"),
            "start_ts": trip.get("start_ts"),
            "end_ts": trip.get("end_ts"),
            "start_zone": trip.get("start_zone"),
            "start_place": trip.get("start_place"),
            "start_city": trip.get("start_city"),
            "start_address": trip.get("start_address"),
            "start_lat": trip.get("start_lat"),
            "start_lon": trip.get("start_lon"),
            "end_zone": trip.get("end_zone"),
            "end_place": trip.get("end_place"),
            "end_city": trip.get("end_city"),
            "end_address": trip.get("end_address"),
            "end_lat": trip.get("end_lat"),
            "end_lon": trip.get("end_lon"),
            "distance_km": trip.get("distance_km"),
            "duration_min": trip.get("duration_min"),
            "average_speed_kmh": trip.get("average_speed_kmh"),
            "fuel_l": trip.get("fuel_l"),
            "fuel_economy_kml": trip.get("fuel_economy_kml"),
            "ev_distance_km": trip.get("ev_distance_km"),
            "ev_time_min": trip.get("ev_time_min"),
            "ev_ratio_pct": trip.get("ev_ratio_pct"),
            "score_global": trip.get("score_global"),
            "score_acceleration": trip.get("score_acceleration"),
            "score_braking": trip.get("score_braking"),
            "score_constant_speed": trip.get("score_constant_speed"),
            "behaviours_count": trip.get("behaviours_count"),
        }


class LastTripEndpointSensor(_TripLoggerBaseSensor):
    """Displays the latest trip's start or end location."""

    def __init__(
        self,
        coordinator: TripLoggerCoordinator,
        entry_id: str,
        device_info: DeviceInfo,
        endpoint: str,
    ) -> None:
        super().__init__(coordinator, entry_id, device_info)
        self._endpoint = endpoint
        if endpoint == "start":
            self._attr_name = "Corolla Last Trip From"
            self._attr_unique_id = f"{entry_id}_last_trip_from"
            self._attr_icon = "mdi:map-marker-outline"
        else:
            self._attr_name = "Corolla Last Trip To"
            self._attr_unique_id = f"{entry_id}_last_trip_to"
            self._attr_icon = "mdi:map-marker-check"

    def _endpoint_geo(self) -> dict[str, Any] | None:
        trip = self._latest_trip
        if not trip:
            return None
        p = self._endpoint
        return {
            "zone": trip.get(f"{p}_zone"),
            "place": trip.get(f"{p}_place"),
            "city": trip.get(f"{p}_city"),
            "address": trip.get(f"{p}_address"),
            "lat": trip.get(f"{p}_lat"),
            "lon": trip.get(f"{p}_lon"),
        }

    @property
    def native_value(self) -> str | None:
        geo = self._endpoint_geo()
        if not geo:
            return None
        return endpoint_display_label(geo, prefer_place=True)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        trip = self._latest_trip
        geo = self._endpoint_geo()
        if not trip or not geo:
            return {}
        return {
            "trip_id": trip.get("trip_id"),
            "timestamp": trip.get(f"{self._endpoint}_ts"),
            "zone": geo["zone"],
            "place": geo["place"],
            "city": geo["city"],
            "address": geo["address"],
            "latitude": geo["lat"],
            "longitude": geo["lon"],
        }


class LoggedTripsCountSensor(_TripLoggerBaseSensor):
    """Total number of trips permanently stored in PostgreSQL."""

    _attr_name = "Corolla Logged Trips Count"
    _attr_unique_id_suffix = "logged_trips_count"
    _attr_icon = "mdi:database-check"
    _attr_state_class = SensorStateClass.TOTAL

    def __init__(
        self,
        coordinator: TripLoggerCoordinator,
        entry_id: str,
        device_info: DeviceInfo,
    ) -> None:
        super().__init__(coordinator, entry_id, device_info)
        self._attr_unique_id = f"{entry_id}_{self._attr_unique_id_suffix}"

    @property
    def native_value(self) -> int:
        if not self.coordinator.data:
            return 0
        return int(self.coordinator.data.get("trip_count") or 0)
