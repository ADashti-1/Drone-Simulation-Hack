"""Main entry point for the Multiplayer MuJoCo Drone Hackathon Server."""

from __future__ import annotations

import logging
import os
import ssl
import sys
from typing import Optional

# Configure headless EGL on Linux BEFORE importing any dronesim / mujoco module
if (
    not os.environ.get("MUJOCO_GL")
    and sys.platform.startswith("linux")
    and not os.environ.get("DISPLAY")
    and not os.environ.get("WAYLAND_DISPLAY")
):
    os.environ["MUJOCO_GL"] = "egl"

from dronesim.server.config import SERVER_VERSION, ServerConfig, configure_headless_gl


def _build_ssl_context(cert_path: Optional[str], key_path: Optional[str]) -> Optional[ssl.SSLContext]:
    if not cert_path and not key_path:
        return None
    if not cert_path or not key_path:
        raise SystemExit("Both --ssl-cert and --ssl-key must be specified together.")
    ctx = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
    ctx.load_cert_chain(certfile=cert_path, keyfile=key_path)
    return ctx


def main() -> None:
    cfg = ServerConfig.from_env_and_args()
    logging.basicConfig(
        level=getattr(logging, cfg.log_level, logging.INFO),
        format="%(asctime)s %(levelname)-7s [%(name)s] %(message)s",
        datefmt="%H:%M:%S",
    )
    logger = logging.getLogger("dronesim")

    gl_backend = configure_headless_gl()
    if gl_backend:
        logger.info("MuJoCo GL backend: %s", gl_backend)

    ssl_context = _build_ssl_context(cfg.ssl_cert, cfg.ssl_key)

    from aiohttp import web
    from dronesim.server.app import create_app

    scheme = "https" if ssl_context else "http"
    display_host = "127.0.0.1" if cfg.host in ("0.0.0.0", "::") else cfg.host
    url = cfg.public_url or f"{scheme}://{display_host}:{cfg.port}"

    logger.info("Drone Simulation Hack server v%s starting", SERVER_VERSION)
    logger.info("Listening on %s:%d (%s)", cfg.host, cfg.port, url)
    logger.info(
        "Database=%s | Render=%s (%dx%d q=%d @ %.0f FPS) | MaxRooms=%d | CORS=%s | TrustProxy=%s",
        os.path.abspath(cfg.db_path),
        cfg.enable_camera_render,
        cfg.render_width,
        cfg.render_height,
        cfg.jpeg_quality,
        cfg.stream_fps,
        cfg.max_rooms,
        ",".join(cfg.cors_origins),
        cfg.trust_proxy,
    )
    if cfg.is_public_bind and cfg.using_default_host_password:
        logger.warning(
            "Server is bound to '%s' using the default host password. "
            "Set DRONESIM_HOST_PASSWORD or pass --host-password before exposing publicly.",
            cfg.host,
        )

    app = create_app(config=cfg)
    web.run_app(
        app,
        host=cfg.host,
        port=cfg.port,
        ssl_context=ssl_context,
        access_log=logging.getLogger("aiohttp.access") if cfg.access_log else None,
        print=None,
    )


if __name__ == "__main__":
    main()
