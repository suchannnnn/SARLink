"""
config.py - every setting in one place, read from environment variables / .env.

Why: secrets and addresses never live in the code (Week 11 "Secrets" control).
Changing the broker address for the LAN fallback, the heartbeat timeout, or the
database is a .env edit, not a code change.
"""
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # --- Database (system of record) -------------------------------------
    # MySQL in production/demo; SQLite works for quick local tests.
    database_url: str = "mysql+pymysql://sarlink:sarlink@127.0.0.1:3306/sarlink"

    # --- Security ----------------------------------------------------------
    jwt_secret: str = "change-me-in-.env"
    jwt_ttl_minutes: int = 12 * 60

    # --- MQTT (private core) -----------------------------------------------
    mqtt_enabled: bool = True
    mqtt_host: str = "127.0.0.1"
    mqtt_port: int = 1883
    mqtt_username: str = "fastapi-service"
    mqtt_password: str = "change-me"
    mqtt_topic: str = "sarlink/+/nodes/+/+"

    # --- Fault detection defaults (an operation can override them) --------
    heartbeat_timeout_s: int = 30      # Offline after this many seconds of silence
    stale_after_s: int = 15            # Stale (yellow) before Offline
    low_accuracy_m: float = 50.0       # GPS fixes worse than this are flagged
    monitor_interval_s: float = 1.0    # how often the heartbeat monitor checks

    # --- Rate limits (requests per minute per client) ---------------------
    rate_login_per_min: int = 10
    rate_write_per_min: int = 120
    rate_ingest_per_min: int = 240

    # --- Public app ----------------------------------------------------------
    public_docs: bool = False          # keep Swagger off the public edge
    frontend_dir: str = "../frontend"

    # --- Admin app (health checks look at these) ---------------------------
    public_app_url: str = "http://127.0.0.1:8000"
    ngrok_api_url: str = "http://127.0.0.1:4040/api/tunnels"


@lru_cache
def get_settings() -> Settings:
    return Settings()
