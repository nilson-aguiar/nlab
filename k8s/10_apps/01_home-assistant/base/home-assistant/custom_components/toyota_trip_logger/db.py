"""Database storage layer for Toyota Trip Logger.

Pure Python + SQLAlchemy (no Home Assistant imports) so it can be unit-tested
independently against SQLite while running against PostgreSQL in production.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
import os
import re
from typing import Any

from sqlalchemy import create_engine, text

try:
    from .const import DEFAULT_SCHEMA
except ImportError:
    DEFAULT_SCHEMA = "toyota_trips"

_SCHEMA_RE = re.compile(r"^[a-z_][a-z0-9_]*$")


def validate_schema_name(schema: str) -> str:
    """Validate PostgreSQL schema identifier to prevent SQL injection."""
    cleaned = (schema or "").strip()
    if not _SCHEMA_RE.match(cleaned):
        raise ValueError(
            f"Invalid schema name '{schema}'. Use lowercase letters, digits, and underscores."
        )
    return cleaned


def normalize_db_url(raw_url: str) -> str:
    """Normalize SQLAlchemy database URL."""
    cleaned = (raw_url or "").strip()
    if cleaned.startswith("postgres://"):
        cleaned = "postgresql://" + cleaned[len("postgres://") :]
    return cleaned


def resolve_db_url(configured_url: str | None) -> str:
    """Resolve database URL from config entry or RECORDER_DB_URL env var."""
    url = normalize_db_url(configured_url or "")
    if not url:
        url = normalize_db_url(os.environ.get("RECORDER_DB_URL", ""))
    if not url:
        raise ValueError(
            "No database URL configured and RECORDER_DB_URL environment variable is empty."
        )
    return url


def _to_float(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _to_int(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return int(round(float(value)))
    except (TypeError, ValueError):
        return None


def _iso_str(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.isoformat()
    return str(value)


def _parse_json_field(value: Any, default: Any) -> Any:
    if value is None:
        return default
    if isinstance(value, (list, dict)):
        return value
    if isinstance(value, str):
        try:
            return json.loads(value)
        except json.JSONDecodeError:
            return default
    return default


def parse_trip_dict(raw_trip: dict[str, Any]) -> dict[str, Any] | None:
    """Parse a raw Toyota trip dictionary from recent_trips attribute."""
    if not isinstance(raw_trip, dict):
        return None

    trip_id = raw_trip.get("id")
    start_ts = raw_trip.get("start_ts")
    end_ts = raw_trip.get("end_ts")
    if not trip_id or not start_ts or not end_ts:
        return None

    start = raw_trip.get("start") if isinstance(raw_trip.get("start"), dict) else {}
    end = raw_trip.get("end") if isinstance(raw_trip.get("end"), dict) else {}
    stats = raw_trip.get("stats") if isinstance(raw_trip.get("stats"), dict) else {}
    scores = raw_trip.get("scores") if isinstance(raw_trip.get("scores"), dict) else {}
    behaviours = raw_trip.get("behaviours") if isinstance(raw_trip.get("behaviours"), list) else []

    distance_m = _to_int(stats.get("distance_m"))
    duration_s = _to_int(stats.get("duration_s"))
    avg_speed_kmh = _to_float(stats.get("average_speed_kmh"))
    fuel_ml = _to_float(stats.get("fuel_consumption_ml"))
    ev_distance_m = _to_int(stats.get("ev_distance_m"))
    ev_time_s = _to_int(stats.get("ev_time_s"))

    fuel_economy_kml = None
    if distance_m is not None and fuel_ml is not None and fuel_ml > 0:
        fuel_economy_kml = round(distance_m / fuel_ml, 2)

    ev_ratio_pct = None
    if distance_m is not None and distance_m > 0 and ev_distance_m is not None:
        ev_ratio_pct = round((ev_distance_m / distance_m) * 100.0, 1)

    return {
        "trip_id": str(trip_id),
        "source": str(raw_trip.get("source")) if raw_trip.get("source") is not None else None,
        "activity_type": (
            str(raw_trip.get("activity_type"))
            if raw_trip.get("activity_type") is not None
            else None
        ),
        "start_ts": str(start_ts),
        "end_ts": str(end_ts),
        "start_lat": _to_float(start.get("lat")),
        "start_lon": _to_float(start.get("lon")),
        "end_lat": _to_float(end.get("lat")),
        "end_lon": _to_float(end.get("lon")),
        "distance_m": distance_m,
        "duration_s": duration_s,
        "average_speed_kmh": avg_speed_kmh,
        "fuel_consumption_ml": fuel_ml,
        "fuel_economy_kml": fuel_economy_kml,
        "ev_distance_m": ev_distance_m,
        "ev_time_s": ev_time_s,
        "ev_ratio_pct": ev_ratio_pct,
        "score_global": _to_int(scores.get("global")),
        "score_acceleration": _to_int(scores.get("acceleration")),
        "score_braking": _to_int(scores.get("braking")),
        "score_constant_speed": _to_int(scores.get("constantSpeed")),
        "behaviours": behaviours,
        "route_point_count": _to_int(raw_trip.get("route_point_count")),
        "raw_payload": raw_trip,
    }


def _serialize_trip_row(row: Any) -> dict[str, Any]:
    mapping = dict(row._mapping)
    distance_m = mapping.get("distance_m")
    duration_s = mapping.get("duration_s")
    fuel_ml = mapping.get("fuel_consumption_ml")
    ev_distance_m = mapping.get("ev_distance_m")
    ev_time_s = mapping.get("ev_time_s")
    behaviours = _parse_json_field(mapping.get("behaviours"), [])

    return {
        "trip_id": mapping.get("trip_id"),
        "source": mapping.get("source"),
        "activity_type": mapping.get("activity_type"),
        "start_ts": _iso_str(mapping.get("start_ts")),
        "end_ts": _iso_str(mapping.get("end_ts")),
        "recorded_at": _iso_str(mapping.get("recorded_at")),
        "start_lat": mapping.get("start_lat"),
        "start_lon": mapping.get("start_lon"),
        "start_zone": mapping.get("start_zone"),
        "start_place": mapping.get("start_place"),
        "start_city": mapping.get("start_city"),
        "start_address": mapping.get("start_address"),
        "end_lat": mapping.get("end_lat"),
        "end_lon": mapping.get("end_lon"),
        "end_zone": mapping.get("end_zone"),
        "end_place": mapping.get("end_place"),
        "end_city": mapping.get("end_city"),
        "end_address": mapping.get("end_address"),
        "route_label": mapping.get("route_label"),
        "distance_m": distance_m,
        "distance_km": round(distance_m / 1000.0, 2) if distance_m is not None else None,
        "duration_s": duration_s,
        "duration_min": round(duration_s / 60.0, 1) if duration_s is not None else None,
        "average_speed_kmh": (
            round(float(mapping["average_speed_kmh"]), 1)
            if mapping.get("average_speed_kmh") is not None
            else None
        ),
        "fuel_consumption_ml": fuel_ml,
        "fuel_l": round(float(fuel_ml) / 1000.0, 3) if fuel_ml is not None else None,
        "fuel_economy_kml": (
            round(float(mapping["fuel_economy_kml"]), 1)
            if mapping.get("fuel_economy_kml") is not None
            else None
        ),
        "ev_distance_m": ev_distance_m,
        "ev_distance_km": (
            round(ev_distance_m / 1000.0, 2) if ev_distance_m is not None else None
        ),
        "ev_time_s": ev_time_s,
        "ev_time_min": round(ev_time_s / 60.0, 1) if ev_time_s is not None else None,
        "ev_ratio_pct": (
            round(float(mapping["ev_ratio_pct"]), 1)
            if mapping.get("ev_ratio_pct") is not None
            else None
        ),
        "score_global": mapping.get("score_global"),
        "score_acceleration": mapping.get("score_acceleration"),
        "score_braking": mapping.get("score_braking"),
        "score_constant_speed": mapping.get("score_constant_speed"),
        "behaviours": behaviours,
        "behaviours_count": len(behaviours) if isinstance(behaviours, list) else 0,
        "route_point_count": mapping.get("route_point_count"),
    }


def _round_or_none(value: Any, digits: int) -> float | None:
    if value is None:
        return None
    try:
        return round(float(value), digits)
    except (TypeError, ValueError):
        return None


class TripDatabase:
    """Synchronous SQLAlchemy repository for Toyota trips (run in HA executor)."""

    def __init__(self, db_url: str, schema: str = DEFAULT_SCHEMA) -> None:
        self._schema = validate_schema_name(schema)
        self._db_url = normalize_db_url(db_url)
        self._engine = create_engine(self._db_url, pool_pre_ping=True, future=True)
        self.is_pg = self._engine.dialect.name == "postgresql"
        self.trips_table = f"{self._schema}.trips" if self.is_pg else "trips"
        self.geocode_table = (
            f"{self._schema}.geocode_cache" if self.is_pg else "geocode_cache"
        )

    def ensure_schema(self) -> None:
        """Create schema, tables, and indexes if they do not exist."""
        with self._engine.begin() as conn:
            if self.is_pg:
                conn.execute(text(f"CREATE SCHEMA IF NOT EXISTS {self._schema}"))
                conn.execute(
                    text(
                        f"""
                        CREATE TABLE IF NOT EXISTS {self.trips_table} (
                            trip_id TEXT PRIMARY KEY,
                            source TEXT,
                            activity_type TEXT,
                            start_ts TIMESTAMPTZ NOT NULL,
                            end_ts TIMESTAMPTZ NOT NULL,
                            recorded_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                            start_lat DOUBLE PRECISION,
                            start_lon DOUBLE PRECISION,
                            start_zone TEXT,
                            start_place TEXT,
                            start_city TEXT,
                            start_address TEXT,
                            end_lat DOUBLE PRECISION,
                            end_lon DOUBLE PRECISION,
                            end_zone TEXT,
                            end_place TEXT,
                            end_city TEXT,
                            end_address TEXT,
                            route_label TEXT NOT NULL,
                            distance_m INTEGER,
                            duration_s INTEGER,
                            average_speed_kmh DOUBLE PRECISION,
                            fuel_consumption_ml DOUBLE PRECISION,
                            fuel_economy_kml DOUBLE PRECISION,
                            ev_distance_m INTEGER,
                            ev_time_s INTEGER,
                            ev_ratio_pct DOUBLE PRECISION,
                            score_global INTEGER,
                            score_acceleration INTEGER,
                            score_braking INTEGER,
                            score_constant_speed INTEGER,
                            behaviours JSONB,
                            route_point_count INTEGER,
                            raw_payload JSONB
                        )
                        """
                    )
                )
                conn.execute(
                    text(
                        f"CREATE INDEX IF NOT EXISTS idx_trips_start_ts "
                        f"ON {self.trips_table} (start_ts DESC)"
                    )
                )
                conn.execute(
                    text(
                        f"CREATE INDEX IF NOT EXISTS idx_trips_route_label "
                        f"ON {self.trips_table} (route_label)"
                    )
                )
                conn.execute(
                    text(
                        f"""
                        CREATE TABLE IF NOT EXISTS {self.geocode_table} (
                            grid_key TEXT PRIMARY KEY,
                            lat DOUBLE PRECISION NOT NULL,
                            lon DOUBLE PRECISION NOT NULL,
                            place TEXT,
                            city TEXT,
                            address TEXT,
                            provider TEXT NOT NULL DEFAULT 'nominatim',
                            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                        )
                        """
                    )
                )
            else:
                conn.execute(
                    text(
                        f"""
                        CREATE TABLE IF NOT EXISTS {self.trips_table} (
                            trip_id TEXT PRIMARY KEY,
                            source TEXT,
                            activity_type TEXT,
                            start_ts TEXT NOT NULL,
                            end_ts TEXT NOT NULL,
                            recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                            start_lat REAL,
                            start_lon REAL,
                            start_zone TEXT,
                            start_place TEXT,
                            start_city TEXT,
                            start_address TEXT,
                            end_lat REAL,
                            end_lon REAL,
                            end_zone TEXT,
                            end_place TEXT,
                            end_city TEXT,
                            end_address TEXT,
                            route_label TEXT NOT NULL,
                            distance_m INTEGER,
                            duration_s INTEGER,
                            average_speed_kmh REAL,
                            fuel_consumption_ml REAL,
                            fuel_economy_kml REAL,
                            ev_distance_m INTEGER,
                            ev_time_s INTEGER,
                            ev_ratio_pct REAL,
                            score_global INTEGER,
                            score_acceleration INTEGER,
                            score_braking INTEGER,
                            score_constant_speed INTEGER,
                            behaviours TEXT,
                            route_point_count INTEGER,
                            raw_payload TEXT
                        )
                        """
                    )
                )
                conn.execute(
                    text(
                        f"CREATE INDEX IF NOT EXISTS idx_trips_start_ts "
                        f"ON {self.trips_table} (start_ts DESC)"
                    )
                )
                conn.execute(
                    text(
                        f"CREATE INDEX IF NOT EXISTS idx_trips_route_label "
                        f"ON {self.trips_table} (route_label)"
                    )
                )
                conn.execute(
                    text(
                        f"""
                        CREATE TABLE IF NOT EXISTS {self.geocode_table} (
                            grid_key TEXT PRIMARY KEY,
                            lat REAL NOT NULL,
                            lon REAL NOT NULL,
                            place TEXT,
                            city TEXT,
                            address TEXT,
                            provider TEXT NOT NULL DEFAULT 'nominatim',
                            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                        )
                        """
                    )
                )

    def trip_exists(self, trip_id: str) -> bool:
        """Return True if a trip with trip_id is already stored."""
        with self._engine.connect() as conn:
            row = conn.execute(
                text(f"SELECT 1 FROM {self.trips_table} WHERE trip_id = :trip_id LIMIT 1"),
                {"trip_id": trip_id},
            ).first()
            return row is not None

    def insert_trip(self, record: dict[str, Any]) -> bool:
        """Insert a trip idempotently. Returns True if inserted, False if duplicate."""
        behaviours_val = json.dumps(record.get("behaviours") or [])
        raw_payload_val = json.dumps(record.get("raw_payload") or {})

        behaviours_expr = "CAST(:behaviours AS JSONB)" if self.is_pg else ":behaviours"
        raw_payload_expr = "CAST(:raw_payload AS JSONB)" if self.is_pg else ":raw_payload"

        params = {
            "trip_id": record["trip_id"],
            "source": record.get("source"),
            "activity_type": record.get("activity_type"),
            "start_ts": record["start_ts"],
            "end_ts": record["end_ts"],
            "start_lat": record.get("start_lat"),
            "start_lon": record.get("start_lon"),
            "start_zone": record.get("start_zone"),
            "start_place": record.get("start_place"),
            "start_city": record.get("start_city"),
            "start_address": record.get("start_address"),
            "end_lat": record.get("end_lat"),
            "end_lon": record.get("end_lon"),
            "end_zone": record.get("end_zone"),
            "end_place": record.get("end_place"),
            "end_city": record.get("end_city"),
            "end_address": record.get("end_address"),
            "route_label": record["route_label"],
            "distance_m": record.get("distance_m"),
            "duration_s": record.get("duration_s"),
            "average_speed_kmh": record.get("average_speed_kmh"),
            "fuel_consumption_ml": record.get("fuel_consumption_ml"),
            "fuel_economy_kml": record.get("fuel_economy_kml"),
            "ev_distance_m": record.get("ev_distance_m"),
            "ev_time_s": record.get("ev_time_s"),
            "ev_ratio_pct": record.get("ev_ratio_pct"),
            "score_global": record.get("score_global"),
            "score_acceleration": record.get("score_acceleration"),
            "score_braking": record.get("score_braking"),
            "score_constant_speed": record.get("score_constant_speed"),
            "behaviours": behaviours_val,
            "route_point_count": record.get("route_point_count"),
            "raw_payload": raw_payload_val,
        }

        sql = text(
            f"""
            INSERT INTO {self.trips_table} (
                trip_id, source, activity_type, start_ts, end_ts,
                start_lat, start_lon, start_zone, start_place, start_city, start_address,
                end_lat, end_lon, end_zone, end_place, end_city, end_address,
                route_label,
                distance_m, duration_s, average_speed_kmh,
                fuel_consumption_ml, fuel_economy_kml,
                ev_distance_m, ev_time_s, ev_ratio_pct,
                score_global, score_acceleration, score_braking, score_constant_speed,
                behaviours, route_point_count, raw_payload
            ) VALUES (
                :trip_id, :source, :activity_type, :start_ts, :end_ts,
                :start_lat, :start_lon, :start_zone, :start_place, :start_city, :start_address,
                :end_lat, :end_lon, :end_zone, :end_place, :end_city, :end_address,
                :route_label,
                :distance_m, :duration_s, :average_speed_kmh,
                :fuel_consumption_ml, :fuel_economy_kml,
                :ev_distance_m, :ev_time_s, :ev_ratio_pct,
                :score_global, :score_acceleration, :score_braking, :score_constant_speed,
                {behaviours_expr}, :route_point_count, {raw_payload_expr}
            )
            ON CONFLICT (trip_id) DO NOTHING
            """
        )

        with self._engine.begin() as conn:
            result = conn.execute(sql, params)
            return bool(result.rowcount and result.rowcount > 0)

    def get_cached_geocode(self, grid_key: str) -> dict[str, Any] | None:
        """Fetch a cached reverse-geocode record by grid_key."""
        with self._engine.connect() as conn:
            row = conn.execute(
                text(
                    f"""
                    SELECT grid_key, lat, lon, place, city, address, provider
                    FROM {self.geocode_table}
                    WHERE grid_key = :grid_key
                    LIMIT 1
                    """
                ),
                {"grid_key": grid_key},
            ).first()
            if row is None:
                return None
            return dict(row._mapping)

    def set_cached_geocode(
        self,
        grid_key: str,
        lat: float,
        lon: float,
        place: str | None,
        city: str | None,
        address: str | None,
        provider: str = "nominatim",
    ) -> None:
        """Insert or update a cached reverse-geocode record."""
        updated_expr = "NOW()" if self.is_pg else "CURRENT_TIMESTAMP"
        with self._engine.begin() as conn:
            conn.execute(
                text(
                    f"""
                    INSERT INTO {self.geocode_table} (
                        grid_key, lat, lon, place, city, address, provider, updated_at
                    ) VALUES (
                        :grid_key, :lat, :lon, :place, :city, :address, :provider, {updated_expr}
                    )
                    ON CONFLICT (grid_key) DO UPDATE SET
                        lat = EXCLUDED.lat,
                        lon = EXCLUDED.lon,
                        place = EXCLUDED.place,
                        city = EXCLUDED.city,
                        address = EXCLUDED.address,
                        provider = EXCLUDED.provider,
                        updated_at = {updated_expr}
                    """
                ),
                {
                    "grid_key": grid_key,
                    "lat": lat,
                    "lon": lon,
                    "place": place,
                    "city": city,
                    "address": address,
                    "provider": provider,
                },
            )

    def get_latest_trip(self) -> dict[str, Any] | None:
        """Return the most recent stored trip, or None."""
        with self._engine.connect() as conn:
            row = conn.execute(
                text(
                    f"""
                    SELECT * FROM {self.trips_table}
                    ORDER BY start_ts DESC
                    LIMIT 1
                    """
                )
            ).first()
            if row is None:
                return None
            return _serialize_trip_row(row)

    def get_trip_count(self) -> int:
        """Return total number of stored trips."""
        with self._engine.connect() as conn:
            count = conn.execute(
                text(f"SELECT COUNT(*) FROM {self.trips_table}")
            ).scalar()
            return int(count or 0)

    def _build_where_clause(
        self,
        days: int | None = None,
        start_date: str | None = None,
        end_date: str | None = None,
        search: str | None = None,
        min_distance_km: float | None = None,
    ) -> tuple[str, dict[str, Any]]:
        clauses: list[str] = []
        params: dict[str, Any] = {}

        if days is not None and days > 0:
            cutoff = (datetime.now(timezone.utc) - timedelta(days=int(days))).isoformat()
            clauses.append("start_ts >= :days_cutoff")
            params["days_cutoff"] = cutoff

        if start_date:
            clauses.append("start_ts >= :start_date")
            params["start_date"] = start_date

        if end_date:
            end_val = end_date
            if len(end_date) == 10 and "T" not in end_date:
                end_val = f"{end_date}T23:59:59+00:00"
            clauses.append("start_ts <= :end_date")
            params["end_date"] = end_val

        if min_distance_km is not None and min_distance_km > 0:
            clauses.append("distance_m >= :min_distance_m")
            params["min_distance_m"] = int(round(float(min_distance_km) * 1000))

        search_clean = (search or "").strip()
        if search_clean:
            params["search_pattern"] = f"%{search_clean}%"
            cols = [
                "route_label",
                "start_place",
                "start_city",
                "start_address",
                "start_zone",
                "end_place",
                "end_city",
                "end_address",
                "end_zone",
            ]
            if self.is_pg:
                expr = " OR ".join(f"COALESCE({c}, '') ILIKE :search_pattern" for c in cols)
            else:
                expr = " OR ".join(
                    f"LOWER(COALESCE({c}, '')) LIKE LOWER(:search_pattern)" for c in cols
                )
            clauses.append(f"({expr})")

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        return where_sql, params

    def query_trips(
        self,
        days: int | None = None,
        start_date: str | None = None,
        end_date: str | None = None,
        search: str | None = None,
        min_distance_km: float | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict[str, Any]:
        """Query stored trips with filtering, pagination, and aggregate summary."""
        limit = max(1, min(int(limit), 200))
        offset = max(0, int(offset))

        where_sql, params = self._build_where_clause(
            days=days,
            start_date=start_date,
            end_date=end_date,
            search=search,
            min_distance_km=min_distance_km,
        )

        summary_sql = text(
            f"""
            SELECT
                COUNT(*) AS trip_count,
                SUM(distance_m) AS total_distance_m,
                SUM(duration_s) AS total_duration_s,
                SUM(fuel_consumption_ml) AS total_fuel_ml,
                AVG(fuel_economy_kml) AS avg_fuel_economy_kml,
                AVG(ev_ratio_pct) AS avg_ev_ratio_pct,
                AVG(score_global) AS avg_score_global
            FROM {self.trips_table}
            {where_sql}
            """
        )

        rows_sql = text(
            f"""
            SELECT * FROM {self.trips_table}
            {where_sql}
            ORDER BY start_ts DESC
            LIMIT :limit OFFSET :offset
            """
        )

        with self._engine.connect() as conn:
            s_row = dict(conn.execute(summary_sql, params).first()._mapping)
            trip_rows = conn.execute(
                rows_sql, {**params, "limit": limit, "offset": offset}
            ).all()

        total = int(s_row.get("trip_count") or 0)
        total_dist_m = s_row.get("total_distance_m")
        total_dur_s = s_row.get("total_duration_s")
        total_fuel_ml = s_row.get("total_fuel_ml")

        summary = {
            "trip_count": total,
            "total_distance_km": round(float(total_dist_m) / 1000.0, 1) if total_dist_m else 0.0,
            "total_duration_min": round(float(total_dur_s) / 60.0, 0) if total_dur_s else 0.0,
            "total_fuel_l": round(float(total_fuel_ml) / 1000.0, 2) if total_fuel_ml else 0.0,
            "avg_fuel_economy_kml": _round_or_none(s_row.get("avg_fuel_economy_kml"), 1),
            "avg_ev_ratio_pct": _round_or_none(s_row.get("avg_ev_ratio_pct"), 1),
            "avg_score_global": _round_or_none(s_row.get("avg_score_global"), 0),
        }

        return {
            "trips": [_serialize_trip_row(r) for r in trip_rows],
            "total": total,
            "summary": summary,
        }

    def route_summary(
        self,
        days: int | None = None,
        search: str | None = None,
        min_distance_km: float | None = None,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        """Group trips by route_label and compute per-route averages."""
        limit = max(1, min(int(limit), 200))
        where_sql, params = self._build_where_clause(
            days=days,
            search=search,
            min_distance_km=min_distance_km,
        )

        sql = text(
            f"""
            SELECT
                route_label,
                COUNT(*) AS trip_count,
                AVG(distance_m) AS avg_distance_m,
                AVG(duration_s) AS avg_duration_s,
                AVG(fuel_economy_kml) AS avg_fuel_economy_kml,
                AVG(ev_ratio_pct) AS avg_ev_ratio_pct,
                AVG(score_global) AS avg_score_global,
                MAX(start_ts) AS last_trip_ts
            FROM {self.trips_table}
            {where_sql}
            GROUP BY route_label
            ORDER BY trip_count DESC, last_trip_ts DESC
            LIMIT :limit
            """
        )

        with self._engine.connect() as conn:
            rows = conn.execute(sql, {**params, "limit": limit}).all()

        results: list[dict[str, Any]] = []
        for row in rows:
            m = dict(row._mapping)
            avg_dist_m = m.get("avg_distance_m")
            avg_dur_s = m.get("avg_duration_s")
            results.append(
                {
                    "route_label": m.get("route_label"),
                    "trip_count": int(m.get("trip_count") or 0),
                    "avg_distance_km": (
                        round(float(avg_dist_m) / 1000.0, 2)
                        if avg_dist_m is not None
                        else None
                    ),
                    "avg_duration_min": (
                        round(float(avg_dur_s) / 60.0, 1)
                        if avg_dur_s is not None
                        else None
                    ),
                    "avg_fuel_economy_kml": _round_or_none(
                        m.get("avg_fuel_economy_kml"), 1
                    ),
                    "avg_ev_ratio_pct": _round_or_none(m.get("avg_ev_ratio_pct"), 1),
                    "avg_score_global": _round_or_none(m.get("avg_score_global"), 0),
                    "last_trip_ts": _iso_str(m.get("last_trip_ts")),
                }
            )
        return results

    def dispose(self) -> None:
        """Dispose underlying SQLAlchemy engine pool."""
        self._engine.dispose()
