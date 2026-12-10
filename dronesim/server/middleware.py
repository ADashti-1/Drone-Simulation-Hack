"""HTTP middleware for CORS, security/cache headers, uniform JSON errors, and rate limiting."""

from __future__ import annotations

import collections
import json
import logging
import time
from typing import Deque, Dict, Optional, Tuple

from aiohttp import web

from .config import ServerConfig

logger = logging.getLogger("dronesim.server")

_ALLOWED_METHODS = "GET, POST, PUT, DELETE, OPTIONS"
_ALLOWED_HEADERS = "Authorization, Content-Type, X-Requested-With"


def get_client_ip(request: web.Request, trust_proxy: bool = False) -> str:
    if trust_proxy:
        xff = request.headers.get("X-Forwarded-For", "").strip()
        if xff:
            return xff.split(",")[0].strip()
        xri = request.headers.get("X-Real-IP", "").strip()
        if xri:
            return xri
    return request.remote or "unknown"


def _match_cors_origin(origin: Optional[str], allowed: Tuple[str, ...]) -> Optional[str]:
    if not allowed:
        return None
    if "*" in allowed:
        return "*"
    if origin and origin.rstrip("/") in allowed:
        return origin
    return None


def _apply_cors_headers(response: web.StreamResponse, allow_origin: Optional[str], wildcard: bool) -> None:
    if not allow_origin:
        return
    response.headers["Access-Control-Allow-Origin"] = allow_origin
    response.headers["Access-Control-Allow-Methods"] = _ALLOWED_METHODS
    response.headers["Access-Control-Allow-Headers"] = _ALLOWED_HEADERS
    response.headers["Access-Control-Max-Age"] = "86400"
    if not wildcard:
        existing_vary = response.headers.get("Vary", "")
        if "Origin" not in existing_vary:
            response.headers["Vary"] = f"{existing_vary}, Origin".strip(", ")


def make_cors_middleware(cors_origins: Tuple[str, ...]):
    wildcard = "*" in cors_origins

    @web.middleware
    async def cors_middleware(request: web.Request, handler):
        origin = request.headers.get("Origin")
        allow_origin = _match_cors_origin(origin, cors_origins)

        if request.method == "OPTIONS":
            resp = web.Response(status=204)
            _apply_cors_headers(resp, allow_origin or ("*" if wildcard else None), wildcard)
            return resp

        try:
            resp = await handler(request)
        except web.HTTPException as exc:
            _apply_cors_headers(exc, allow_origin, wildcard)
            raise

        if not isinstance(resp, web.WebSocketResponse):
            _apply_cors_headers(resp, allow_origin, wildcard)
        return resp

    return cors_middleware


def make_security_cache_middleware():
    @web.middleware
    async def security_cache_middleware(request: web.Request, handler):
        resp = await handler(request)
        if isinstance(resp, web.WebSocketResponse):
            return resp

        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("Referrer-Policy", "same-origin")

        path = request.path
        if path.startswith("/api/") or path == "/app-config.json":
            resp.headers.setdefault("Cache-Control", "no-store")
        elif path.startswith("/static/vendor/") or path.startswith("/vendor/"):
            resp.headers.setdefault("Cache-Control", "public, max-age=86400")
        elif path in ("/icon.svg", "/icon-192.png", "/icon-512.png", "/apple-touch-icon.png", "/favicon.ico"):
            resp.headers.setdefault("Cache-Control", "public, max-age=86400")
        elif path in ("/", "/index.html", "/sw.js", "/manifest.json") or path.startswith(("/static/", "/css/", "/js/")):
            resp.headers.setdefault("Cache-Control", "no-cache")
        if path == "/sw.js":
            resp.headers.setdefault("Service-Worker-Allowed", "/")
        return resp

    return security_cache_middleware


def make_json_error_middleware():
    @web.middleware
    async def json_error_middleware(request: web.Request, handler):
        try:
            return await handler(request)
        except web.HTTPException as exc:
            if request.path.startswith("/api/") and exc.content_type != "application/json":
                msg = (exc.text or exc.reason or f"HTTP {exc.status}").strip()
                payload = json.dumps({"error": msg})
                headers = {k: v for k, v in exc.headers.items() if k.lower() not in ("content-type", "content-length")}
                return web.Response(status=exc.status, text=payload, content_type="application/json", headers=headers)
            raise
        except Exception:
            logger.exception("Unhandled error handling %s %s", request.method, request.path)
            if request.path.startswith("/ws/"):
                raise
            if request.path.startswith("/api/"):
                return web.json_response({"error": "Internal server error"}, status=500)
            return web.Response(status=500, text="Internal server error")

    return json_error_middleware


class SlidingWindowRateLimiter:
    """In-memory per-IP sliding window rate limiter with periodic key cleanup."""

    def __init__(self) -> None:
        self._hits: Dict[Tuple[str, str], Deque[float]] = {}
        self._last_prune = time.monotonic()

    def allow(self, ip: str, bucket: str, limit: int, window_s: float) -> Tuple[bool, float]:
        now = time.monotonic()
        if now - self._last_prune > 60.0:
            self._prune(now)

        key = (ip, bucket)
        dq = self._hits.get(key)
        if dq is None:
            dq = collections.deque()
            self._hits[key] = dq

        cutoff = now - window_s
        while dq and dq[0] <= cutoff:
            dq.popleft()

        if len(dq) >= limit:
            retry_after = max(1.0, dq[0] + window_s - now)
            return False, retry_after

        dq.append(now)
        return True, 0.0

    def _prune(self, now: float) -> None:
        self._last_prune = now
        stale = [k for k, dq in self._hits.items() if not dq or (now - dq[-1]) > 120.0]
        for k in stale:
            del self._hits[k]


def make_rate_limit_middleware(config: ServerConfig):
    limiter = SlidingWindowRateLimiter()

    @web.middleware
    async def rate_limit_middleware(request: web.Request, handler):
        if not config.rate_limit_enabled or request.method == "OPTIONS":
            return await handler(request)

        path = request.path
        if not path.startswith("/api/"):
            return await handler(request)

        bucket: Optional[str] = None
        limit = 0
        window_s = 60.0

        if path in ("/api/auth/login", "/api/auth/register") and request.method == "POST":
            bucket, limit = "auth", 60
        elif path == "/api/sim/start" and request.method == "POST":
            bucket, limit = "sim_start", 60
        elif path == "/api/code/validate" and request.method == "POST":
            bucket, limit = "code_validate", 180
        elif request.method in ("POST", "PUT", "DELETE"):
            bucket, limit = "api_write", 300

        if bucket is not None:
            ip = get_client_ip(request, trust_proxy=config.trust_proxy)
            ok, retry_after = limiter.allow(ip, bucket, limit, window_s)
            if not ok:
                return web.json_response(
                    {"error": "Rate limit exceeded. Please retry shortly."},
                    status=429,
                    headers={"Retry-After": str(int(retry_after))},
                )

        return await handler(request)

    return rate_limit_middleware
