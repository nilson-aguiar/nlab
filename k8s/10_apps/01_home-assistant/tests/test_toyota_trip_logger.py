"""Unit tests for the toyota_trip_logger custom Home Assistant integration."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
import importlib.util
import pathlib
import re
import sqlite3
import sys
import types
import unittest

COMPONENT_DIR = (
    pathlib.Path(__file__).resolve().parent.parent
    / "base"
    / "home-assistant"
    / "custom_components"
    / "toyota_trip_logger"
)


def _install_sqlite_sqlalchemy_shim() -> None:
    """Install a minimal SQLAlchemy shim backed by stdlib sqlite3 for local tests."""
    if "sqlalchemy" in sys.modules:
        return
    try:
        import sqlalchemy  # noqa: F401
        return
    except ModuleNotFoundError:
        pass

    sa = types.ModuleType("sqlalchemy")

    class _TextClause:
        def __init__(self, sql: str) -> None:
            self.sql = sql

    class _Row:
        def __init__(self, mapping: dict) -> None:
            self._mapping = mapping

    class _Result:
        def __init__(self, cursor: sqlite3.Cursor) -> None:
            self._cursor = cursor
            self.rowcount = cursor.rowcount
            self._cols = [d[0] for d in cursor.description] if cursor.description else []

        def first(self):
            row = self._cursor.fetchone()
            if row is None:
                return None
            return _Row(dict(zip(self._cols, row)))

        def all(self):
            return [_Row(dict(zip(self._cols, row))) for row in self._cursor.fetchall()]

        def scalar(self):
            row = self._cursor.fetchone()
            return row[0] if row is not None else None

    class _Conn:
        def __init__(self, raw: sqlite3.Connection) -> None:
            self._raw = raw

        def execute(self, clause: _TextClause, params: dict | None = None) -> _Result:
            sql = clause.sql
            bound: list = []
            if params:
                def _repl(match: re.Match) -> str:
                    key = match.group(1)
                    bound.append(params[key])
                    return "?"

                sql = re.sub(r":([a-zA-Z_][a-zA-Z0-9_]*)", _repl, sql)
            cur = self._raw.execute(sql, bound)
            return _Result(cur)

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            if exc_type is None:
                self._raw.commit()
            else:
                self._raw.rollback()
            return False

    class _Engine:
        def __init__(self, url: str) -> None:
            self.dialect = types.SimpleNamespace(name="sqlite")
            self._raw = sqlite3.connect(":memory:")

        def begin(self):
            return _Conn(self._raw)

        def connect(self):
            return _Conn(self._raw)

        def dispose(self):
            self._raw.close()

    sa.text = lambda sql: _TextClause(sql)
    sa.create_engine = lambda url, **kwargs: _Engine(url)
    sys.modules["sqlalchemy"] = sa


def _load_module(name: str, path: pathlib.Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


_install_sqlite_sqlalchemy_shim()
db_mod = _load_module("toyota_trip_logger_db", COMPONENT_DIR / "db.py")
geo_mod = _load_module("toyota_trip_logger_geocoder", COMPONENT_DIR / "geocoder.py")


def _sample_trip(
    trip_id: str = "1642baa8-adf8-44f5-8f30-221e49be644f",
    start_ts: str | None = None,
    distance_m: int = 29946,
    fuel_ml: float = 1314.0,
    ev_distance_m: int = 8183,
    constant_speed: int | None = 74,
) -> dict:
    if start_ts is None:
        start_dt = datetime.now(timezone.utc) - timedelta(hours=2)
    else:
        start_dt = datetime.fromisoformat(start_ts)
    end_dt = start_dt + timedelta(minutes=30, seconds=10)
    return {
        "id": trip_id,
        "source": "sb1z93be30e168438",
        "activity_type": "drive",
        "start_ts": start_dt.isoformat(),
        "end_ts": end_dt.isoformat(),
        "start": {"lat": 52.1054, "lon": 5.1825},
        "end": {"lat": 52.0346, "lon": 5.5518},
        "stats": {
            "distance_m": distance_m,
            "duration_s": 1810,
            "average_speed_kmh": 59.56,
            "fuel_consumption_ml": fuel_ml,
            "ev_time_s": 809,
            "ev_distance_m": ev_distance_m,
        },
        "scores": {
            "global": 80,
            "acceleration": 79,
            "braking": 80,
            "advice": None,
            "constantSpeed": constant_speed,
        },
        "behaviours": [
            {"ts": end_dt.isoformat(), "type": "C", "coachingMsgParams": None}
        ],
        "route_point_count": 821,
    }


class TestHelpers(unittest.TestCase):
    def test_validate_schema_name(self) -> None:
        self.assertEqual(db_mod.validate_schema_name("toyota_trips"), "toyota_trips")
        self.assertEqual(db_mod.validate_schema_name("_custom_1"), "_custom_1")
        for bad in ["", "Toyota", "1abc", "a; DROP TABLE x", "a-b"]:
            with self.assertRaises(ValueError):
                db_mod.validate_schema_name(bad)

    def test_normalize_db_url(self) -> None:
        self.assertEqual(
            db_mod.normalize_db_url("postgres://u:p@h/db"),
            "postgresql://u:p@h/db",
        )

    def test_parse_trip_dict(self) -> None:
        parsed = db_mod.parse_trip_dict(_sample_trip())
        assert parsed is not None
        self.assertEqual(parsed["distance_m"], 29946)
        self.assertAlmostEqual(parsed["fuel_economy_kml"], 22.79, places=2)
        self.assertAlmostEqual(parsed["ev_ratio_pct"], 27.3, places=1)
        self.assertEqual(parsed["score_constant_speed"], 74)

    def test_parse_trip_dict_zero_fuel_and_invalid(self) -> None:
        ev_only = db_mod.parse_trip_dict(_sample_trip(fuel_ml=0, constant_speed=None))
        assert ev_only is not None
        self.assertIsNone(ev_only["fuel_economy_kml"])
        self.assertIsNone(ev_only["score_constant_speed"])
        self.assertIsNone(db_mod.parse_trip_dict({"id": "missing-ts"}))


class TestGeocoder(unittest.TestCase):
    def test_zone_matching(self) -> None:
        zones = [
            {"name": "Home", "latitude": 52.0348722, "longitude": 5.5522864, "radius": 100},
            {"name": "Work", "latitude": 52.1054, "longitude": 5.1825, "radius": 200},
        ]
        self.assertEqual(geo_mod.match_zone(52.0346, 5.5518, zones), "Home")
        self.assertIsNone(geo_mod.match_zone(52.2000, 5.3000, zones))

    def test_parse_nominatim_response(self) -> None:
        payload = {
            "display_name": "Kerkstraat 12, Utrecht, Netherlands",
            "address": {
                "road": "Kerkstraat",
                "house_number": "12",
                "city": "Utrecht",
            },
        }
        parsed = geo_mod.parse_nominatim_response(payload)
        self.assertEqual(parsed["city"], "Utrecht")
        self.assertEqual(parsed["place"], "Kerkstraat 12, Utrecht")
        self.assertEqual(parsed["address"], "Kerkstraat 12, Utrecht, Netherlands")

    def test_route_label_modes(self) -> None:
        start = {"zone": None, "city": "Utrecht", "place": "Kerkstraat, Utrecht", "lat": 52.1, "lon": 5.1}
        end_home = {"zone": "Home", "city": "Veenendaal", "place": "Home", "lat": 52.03, "lon": 5.55}
        self.assertEqual(geo_mod.build_route_label(start, end_home), "Utrecht \u2192 Home")

        end_same_city = {"zone": None, "city": "Utrecht", "place": "Station, Utrecht", "lat": 52.09, "lon": 5.11}
        self.assertEqual(
            geo_mod.build_route_label(start, end_same_city),
            "Kerkstraat, Utrecht \u2192 Station, Utrecht",
        )

    def test_async_geocoder_uses_cache(self) -> None:
        database = db_mod.TripDatabase("sqlite:///:memory:")
        database.ensure_schema()
        key = geo_mod.grid_key(52.1054, 5.1825)
        database.set_cached_geocode(
            key, 52.1054, 5.1825, "Test Street, Utrecht", "Utrecht", "Test Street, Utrecht, NL"
        )
        calls = 0

        def _should_not_be_called():
            nonlocal calls
            calls += 1
            raise AssertionError("HTTP session should not be called on cache hit")

        geocoder = geo_mod.TripGeocoder(database, _should_not_be_called, enable_geocoding=True)

        async def _executor(fn, *args):
            return fn(*args)

        resolved = asyncio.run(geocoder.resolve_point(52.1054, 5.1825, [], _executor))
        self.assertEqual(calls, 0)
        self.assertEqual(resolved["city"], "Utrecht")
        database.dispose()


class TestTripDatabase(unittest.TestCase):
    def setUp(self) -> None:
        self.db = db_mod.TripDatabase("sqlite:///:memory:")
        self.db.ensure_schema()

    def tearDown(self) -> None:
        self.db.dispose()

    def _insert(
        self,
        trip_id: str,
        route_label: str,
        distance_m: int,
        days_ago: int,
        start_city: str,
        end_city: str,
    ) -> bool:
        start_dt = datetime.now(timezone.utc) - timedelta(days=days_ago)
        rec = db_mod.parse_trip_dict(
            _sample_trip(
                trip_id=trip_id,
                start_ts=start_dt.isoformat(),
                distance_m=distance_m,
            )
        )
        assert rec is not None
        rec.update(
            {
                "start_zone": None,
                "start_place": start_city,
                "start_city": start_city,
                "start_address": f"{start_city}, NL",
                "end_zone": "Home" if end_city == "Home" else None,
                "end_place": end_city,
                "end_city": end_city,
                "end_address": f"{end_city}, NL",
                "route_label": route_label,
            }
        )
        return self.db.insert_trip(rec)

    def test_insert_dedup_and_queries(self) -> None:
        self.assertTrue(self._insert("t1", "Utrecht \u2192 Home", 30000, 1, "Utrecht", "Home"))
        self.assertFalse(self._insert("t1", "Utrecht \u2192 Home", 30000, 1, "Utrecht", "Home"))
        self.assertTrue(self._insert("t2", "Utrecht \u2192 Home", 28000, 3, "Utrecht", "Home"))
        self.assertTrue(self._insert("t3", "Home \u2192 Amsterdam", 65000, 40, "Home", "Amsterdam"))

        self.assertTrue(self.db.trip_exists("t1"))
        self.assertFalse(self.db.trip_exists("missing"))
        self.assertEqual(self.db.get_trip_count(), 3)

        latest = self.db.get_latest_trip()
        assert latest is not None
        self.assertEqual(latest["trip_id"], "t1")

        # Filter by days
        last_7 = self.db.query_trips(days=7)
        self.assertEqual(last_7["total"], 2)
        self.assertAlmostEqual(last_7["summary"]["total_distance_km"], 58.0, places=1)

        # Case-insensitive search
        ams = self.db.query_trips(search="amster")
        self.assertEqual(ams["total"], 1)
        self.assertEqual(ams["trips"][0]["trip_id"], "t3")

        # Minimum distance filter
        long_trips = self.db.query_trips(min_distance_km=50)
        self.assertEqual(long_trips["total"], 1)

        # Route summary grouping
        routes = self.db.route_summary()
        self.assertEqual(len(routes), 2)
        self.assertEqual(routes[0]["route_label"], "Utrecht \u2192 Home")
        self.assertEqual(routes[0]["trip_count"], 2)
        self.assertAlmostEqual(routes[0]["avg_distance_km"], 29.0, places=1)


if __name__ == "__main__":
    unittest.main()
