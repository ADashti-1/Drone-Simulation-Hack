"""Server configuration parsed from CLI arguments and environment variables."""

from __future__ import annotations

import argparse
import os
import sys
from dataclasses import dataclass
from typing import Optional, Sequence, Tuple

SERVER_VERSION = "0.3.0"
DEFAULT_HOST_USER = "host"
DEFAULT_HOST_PASSWORD = "host123"
MAX_RENDER_WIDTH = 2560
MAX_RENDER_HEIGHT = 1440


def _env_bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    try:
        return int(raw.strip())
    except ValueError:
        return default


def _env_float(name: str, default: float) -> float:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    try:
        return float(raw.strip())
    except ValueError:
        return default


def parse_cors_origins(raw: str) -> Tuple[str, ...]:
    items = [part.strip().rstrip("/") for part in raw.split(",") if part.strip()]
    return tuple(items) if items else ("*",)


def configure_headless_gl() -> Optional[str]:
    """Configure MUJOCO_GL=egl automatically on headless Linux before importing mujoco."""
    if os.environ.get("MUJOCO_GL"):
        return os.environ["MUJOCO_GL"]
    if sys.platform.startswith("linux") and not os.environ.get("DISPLAY") and not os.environ.get("WAYLAND_DISPLAY"):
        os.environ["MUJOCO_GL"] = "egl"
        return "egl"
    return None


@dataclass
class ServerConfig:
    host: str = "127.0.0.1"
    port: int = 8080
    db_path: str = "data/hackathon.db"
    host_username: str = DEFAULT_HOST_USER
    host_password: str = DEFAULT_HOST_PASSWORD
    host_password_explicit: bool = False
    enable_camera_render: bool = True
    cors_origins: Tuple[str, ...] = ("*",)
    trust_proxy: bool = False
    stream_fps: float = 20.0
    render_width: int = 1920
    render_height: int = 1080
    jpeg_quality: int = 90
    max_rooms: int = 32
    room_idle_ttl_s: float = 900.0
    max_code_bytes: int = 262144
    rate_limit_enabled: bool = True
    ssl_cert: Optional[str] = None
    ssl_key: Optional[str] = None
    public_url: Optional[str] = None
    log_level: str = "INFO"
    access_log: bool = False

    def __post_init__(self) -> None:
        self.stream_fps = max(2.0, min(30.0, float(self.stream_fps)))
        self.render_width = max(320, min(MAX_RENDER_WIDTH, int(self.render_width))) & ~1
        self.render_height = max(180, min(MAX_RENDER_HEIGHT, int(self.render_height))) & ~1
        self.jpeg_quality = max(40, min(95, int(self.jpeg_quality)))
        self.max_rooms = max(1, min(256, int(self.max_rooms)))
        self.room_idle_ttl_s = max(30.0, float(self.room_idle_ttl_s))
        self.max_code_bytes = max(4096, min(2 * 1024 * 1024, int(self.max_code_bytes)))

    @property
    def is_public_bind(self) -> bool:
        return self.host not in ("127.0.0.1", "localhost", "::1")

    @property
    def using_default_host_password(self) -> bool:
        return self.host_password == DEFAULT_HOST_PASSWORD

    @classmethod
    def from_env_and_args(cls, argv: Optional[Sequence[str]] = None) -> "ServerConfig":
        # Default to 0.0.0.0 automatically when a PaaS/container injects PORT
        default_host = os.environ.get("DRONESIM_HOST") or os.environ.get("HOST") or (
            "0.0.0.0" if os.environ.get("PORT") else "127.0.0.1"
        )
        default_port = _env_int("DRONESIM_PORT", _env_int("PORT", 8080))
        default_db = os.environ.get("DRONESIM_DB_PATH") or os.environ.get("DRONESIM_DB") or "data/hackathon.db"
        env_host_pw = os.environ.get("DRONESIM_HOST_PASSWORD")
        default_cors = os.environ.get("DRONESIM_CORS_ORIGINS", "*")

        parser = argparse.ArgumentParser(description="Multiplayer MuJoCo Drone Hackathon Server")
        parser.add_argument("--host", default=default_host, help="Bind host (default: 127.0.0.1, or 0.0.0.0 when $PORT is set)")
        parser.add_argument("--port", type=int, default=default_port, help="HTTP/WebSocket server port (default: 8080)")
        parser.add_argument("--db", default=default_db, help="SQLite persistence database path")
        parser.add_argument("--host-user", default=os.environ.get("DRONESIM_HOST_USER", DEFAULT_HOST_USER), help="Host admin username")
        parser.add_argument("--host-password", default=None, help="Host admin password (or set DRONESIM_HOST_PASSWORD)")
        parser.add_argument("--no-render", action="store_true", default=not _env_bool("DRONESIM_ENABLE_RENDER", True), help="Disable MuJoCo camera rendering")
        parser.add_argument("--cors-origins", default=default_cors, help="Comma-separated CORS origins (default: *)")
        parser.add_argument("--trust-proxy", action="store_true", default=_env_bool("DRONESIM_TRUST_PROXY", False), help="Trust X-Forwarded-For / X-Forwarded-Proto headers from reverse proxy")
        parser.add_argument("--fps", type=float, default=_env_float("DRONESIM_FPS", 20.0), help="Maximum simulation broadcast FPS (default: 20)")
        parser.add_argument("--render-width", type=int, default=_env_int("DRONESIM_RENDER_WIDTH", 1920), help="Default stream render width in pixels (default: 1920)")
        parser.add_argument("--render-height", type=int, default=_env_int("DRONESIM_RENDER_HEIGHT", 1080), help="Default stream render height in pixels (default: 1080)")
        parser.add_argument("--jpeg-quality", type=int, default=_env_int("DRONESIM_JPEG_QUALITY", 90), help="Default JPEG stream quality 40-95 (default: 90)")
        parser.add_argument("--max-rooms", type=int, default=_env_int("DRONESIM_MAX_ROOMS", 32), help="Maximum concurrent team simulation rooms")
        parser.add_argument("--room-idle-ttl", type=float, default=_env_float("DRONESIM_ROOM_IDLE_TTL_S", 900.0), help="Idle room eviction timeout in seconds")
        parser.add_argument("--no-rate-limit", action="store_true", default=not _env_bool("DRONESIM_RATE_LIMIT", True), help="Disable HTTP rate limiting")
        parser.add_argument("--ssl-cert", default=os.environ.get("DRONESIM_SSL_CERT"), help="Path to TLS certificate PEM file")
        parser.add_argument("--ssl-key", default=os.environ.get("DRONESIM_SSL_KEY"), help="Path to TLS private key PEM file")
        parser.add_argument("--public-url", default=os.environ.get("DRONESIM_PUBLIC_URL"), help="External public URL (for startup logging)")
        parser.add_argument("--log-level", default=os.environ.get("DRONESIM_LOG_LEVEL", "INFO"), help="Logging level (DEBUG, INFO, WARNING, ERROR)")
        parser.add_argument("--access-log", action="store_true", default=_env_bool("DRONESIM_ACCESS_LOG", False), help="Enable aiohttp HTTP access logs")

        args = parser.parse_args(argv)
        explicit_pw = args.host_password is not None or (env_host_pw is not None and len(env_host_pw) > 0)
        resolved_pw = args.host_password if args.host_password is not None else (env_host_pw or DEFAULT_HOST_PASSWORD)

        return cls(
            host=args.host,
            port=args.port,
            db_path=args.db,
            host_username=args.host_user,
            host_password=resolved_pw,
            host_password_explicit=explicit_pw,
            enable_camera_render=not args.no_render,
            cors_origins=parse_cors_origins(args.cors_origins),
            trust_proxy=args.trust_proxy,
            stream_fps=args.fps,
            render_width=args.render_width,
            render_height=args.render_height,
            jpeg_quality=args.jpeg_quality,
            max_rooms=args.max_rooms,
            room_idle_ttl_s=args.room_idle_ttl,
            rate_limit_enabled=not args.no_rate_limit,
            ssl_cert=args.ssl_cert,
            ssl_key=args.ssl_key,
            public_url=args.public_url,
            log_level=str(args.log_level).upper(),
            access_log=args.access_log,
        )
