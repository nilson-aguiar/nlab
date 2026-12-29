"""Coordinator handling trip ingestion, backfill, and state snapshots."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
import logging
from typing import Any

from homeassistant.components.recorder import get_instance as get_recorder_instance
from homeassistant.components.recorder.history import get_significant_states
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import DOMAIN
from .db import TripDatabase, parse_trip_dict
from .geocoder import TripGeocoder, build_route_label

_LOGGER = logging.getLogger(__name__)


class TripLoggerCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Coordinates PostgreSQL trip storage and entity updates."""

    def __init__(
        self,
        hass: HomeAssistant,
        db: TripDatabase,
        geocoder: TripGeocoder,
        source_entity: str,
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            update_interval=None,
        )
        self.db = db
        self.geocoder = geocoder
        self.source_entity = source_entity
        self._ingest_lock = asyncio.Lock()

    def _collect_zones(self) -> list[dict[str, Any]]:
        zones: list[dict[str, Any]] = []
        for state in self.hass.states.async_all("zone"):
            attrs = state.attributes or {}
            lat = attrs.get("latitude")
            lon = attrs.get("longitude")
            radius = attrs.get("radius")
            name = attrs.get("friendly_name") or state.name
            if lat is not None and lon is not None and radius is not None and name:
                zones.append(
                    {
                        "name": str(name),
                        "latitude": float(lat),
                        "longitude": float(lon),
                        "radius": float(radius),
                    }
                )
        return zones

    async def _async_update_data(self) -> dict[str, Any]:
        try:
            latest_trip = await self.hass.async_add_executor_job(self.db.get_latest_trip)
            trip_count = await self.hass.async_add_executor_job(self.db.get_trip_count)
        except Exception as err:
            raise UpdateFailed(f"Failed querying trip database: {err}") from err
        return {
            "latest_trip": latest_trip,
            "trip_count": trip_count,
        }

    async def async_ingest_trips(self, raw_trips: list[dict[str, Any]]) -> dict[str, int]:
        """Deduplicate, geocode, and store a batch of raw Toyota trip dicts."""
        inserted = 0
        skipped = 0
        invalid = 0

        async with self._ingest_lock:
            zones = self._collect_zones()
            for raw in raw_trips:
                parsed = parse_trip_dict(raw)
                if parsed is None:
                    invalid += 1
                    continue

                exists = await self.hass.async_add_executor_job(
                    self.db.trip_exists, parsed["trip_id"]
                )
                if exists:
                    skipped += 1
                    continue

                start_geo = await self.geocoder.resolve_point(
                    parsed["start_lat"],
                    parsed["start_lon"],
                    zones,
                    self.hass.async_add_executor_job,
                )
                end_geo = await self.geocoder.resolve_point(
                    parsed["end_lat"],
                    parsed["end_lon"],
                    zones,
                    self.hass.async_add_executor_job,
                )

                parsed["start_zone"] = start_geo["zone"]
                parsed["start_place"] = start_geo["place"]
                parsed["start_city"] = start_geo["city"]
                parsed["start_address"] = start_geo["address"]
                parsed["end_zone"] = end_geo["zone"]
                parsed["end_place"] = end_geo["place"]
                parsed["end_city"] = end_geo["city"]
                parsed["end_address"] = end_geo["address"]
                parsed["route_label"] = build_route_label(start_geo, end_geo)

                was_inserted = await self.hass.async_add_executor_job(
                    self.db.insert_trip, parsed
                )
                if was_inserted:
                    inserted += 1
                else:
                    skipped += 1

        if inserted > 0:
            await self.async_refresh()

        return {"inserted": inserted, "skipped": skipped, "invalid": invalid}

    async def async_ingest_current_state(self) -> dict[str, int]:
        """Ingest trips from the current state of the source entity."""
        state = self.hass.states.get(self.source_entity)
        if state is None:
            _LOGGER.debug("Source entity %s not available yet", self.source_entity)
            return {"inserted": 0, "skipped": 0, "invalid": 0}
        trips = state.attributes.get("trips")
        if not isinstance(trips, list) or not trips:
            return {"inserted": 0, "skipped": 0, "invalid": 0}
        return await self.async_ingest_trips(trips)

    async def async_backfill_from_recorder(self, days: int = 30) -> dict[str, int]:
        """Scan HA recorder history for source_entity and archive all unique trips."""
        end_dt = datetime.now(timezone.utc)
        start_dt = end_dt - timedelta(days=max(1, int(days)))

        def _fetch_history() -> dict[str, list[Any]]:
            return get_significant_states(
                self.hass,
                start_dt,
                end_dt,
                [self.source_entity],
                include_start_time_state=True,
                significant_changes_only=False,
                minimal_response=False,
                no_attributes=False,
            )

        history = await get_recorder_instance(self.hass).async_add_executor_job(
            _fetch_history
        )
        states = history.get(self.source_entity, []) if isinstance(history, dict) else []

        unique_by_id: dict[str, dict[str, Any]] = {}
        for st in states:
            attrs = getattr(st, "attributes", None) or {}
            trips = attrs.get("trips")
            if not isinstance(trips, list):
                continue
            for trip in trips:
                if isinstance(trip, dict) and trip.get("id"):
                    unique_by_id.setdefault(str(trip["id"]), trip)

        ordered_trips = sorted(
            unique_by_id.values(),
            key=lambda item: str(item.get("start_ts") or ""),
        )
        _LOGGER.info(
            "Backfill found %d unique trips in recorder for %s (past %d days)",
            len(ordered_trips),
            self.source_entity,
            days,
        )
        result = await self.async_ingest_trips(ordered_trips)
        result["scanned_states"] = len(states)
        result["unique_found"] = len(ordered_trips)
        return result
