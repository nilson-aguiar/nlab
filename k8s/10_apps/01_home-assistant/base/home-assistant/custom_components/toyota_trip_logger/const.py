"""Constants for the Toyota Trip Logger integration."""

DOMAIN = "toyota_trip_logger"
VERSION = "1.0.0"

DEFAULT_SOURCE_ENTITY = "sensor.carro_corolla_recent_trips"
DEFAULT_SCHEMA = "toyota_trips"
DEFAULT_ENABLE_GEOCODING = True
DEFAULT_BACKFILL_DAYS = 30

CONF_SOURCE_ENTITY = "source_entity"
CONF_DB_URL = "db_url"
CONF_DB_SCHEMA = "db_schema"
CONF_ENABLE_GEOCODING = "enable_geocoding"

FRONTEND_URL = "/toyota_trip_logger/toyota-trip-explorer-card.js"
PLATFORMS = ["sensor", "device_tracker"]

SERVICE_BACKFILL = "backfill"
SERVICE_SEARCH_TRIPS = "search_trips"
