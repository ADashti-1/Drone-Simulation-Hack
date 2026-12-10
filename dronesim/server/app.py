"""Authoritative aiohttp HTTP + WebSocket Server for Multiplayer Drone Hackathon Platform."""

from __future__ import annotations

import asyncio
import json
import logging
import math
import os
import re
import time
from typing import Any, Dict, List, Optional, Tuple

from aiohttp import WSMsgType, web

from ..autonomy import runner as autonomy_runner
from ..competition.database import HackathonDatabase
from ..hardware.catalog import serialize_catalog
from ..hardware.config import DroneConfig, build_standard_wiring
from ..hardware.validator import validate_drone_config
from .config import MAX_RENDER_HEIGHT, MAX_RENDER_WIDTH, SERVER_VERSION, ServerConfig
from .middleware import (
    make_cors_middleware,
    make_json_error_middleware,
    make_rate_limit_middleware,
    make_security_cache_middleware,
)
from .room_manager import VALID_VIEW_MODES, ConnectedClient, HostMonitorClient, ManagedRoom, RoomManager

logger = logging.getLogger("dronesim.server")

FRONTEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "frontend"))
APP_CONFIG_KEY = web.AppKey("config", ServerConfig)
APP_DB_KEY = web.AppKey("db", HackathonDatabase)
APP_RM_KEY = web.AppKey("rm", RoomManager)
_DRONE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,47}$")
_LINE_RE = re.compile(r"\bline\s+(\d+)\b", re.IGNORECASE)
_VALID_SIM_ACTIONS = frozenset({"start", "pause", "resume", "stop", "reset"})
_VALID_TRACKS = frozenset({"track_a", "track_b"})
_VALID_RANKING_FORMULAS = frozenset({"score_primary", "time_weighted", "efficiency_weighted"})


def _get_token(request: web.Request) -> str:
    auth = request.headers.get("Authorization", "")
    if auth.startswith("Bearer "):
        return auth[7:].strip()
    return request.query.get("token", "").strip()


def _require_user(request: web.Request) -> Dict[str, Any]:
    db: HackathonDatabase = request.app[APP_DB_KEY]
    user = db.get_user_by_token(_get_token(request))
    if not user:
        raise web.HTTPUnauthorized(text="Authentication required")
    return user


def _require_host(request: web.Request) -> Dict[str, Any]:
    user = _require_user(request)
    if user["role"] != "host":
        raise web.HTTPForbidden(text="Host administrator privileges required")
    return user


def _require_team(user: Dict[str, Any]) -> str:
    if not user.get("team_id"):
        raise web.HTTPBadRequest(text="You must create or join a team first")
    return str(user["team_id"])


async def _read_json(request: web.Request) -> Dict[str, Any]:
    try:
        data = await request.json()
    except Exception:
        raise web.HTTPBadRequest(text="Invalid JSON request body")
    if not isinstance(data, dict):
        raise web.HTTPBadRequest(text="JSON body must be an object")
    return data


def _validate_drone_id(drone_id: str) -> str:
    did = str(drone_id or "").strip()
    if not _DRONE_ID_RE.match(did) or "__" in did:
        raise web.HTTPBadRequest(
            text="Invalid drone_id: use 1-48 alphanumeric, '_' or '-' characters without '__'."
        )
    return did


def _parse_drone_config(raw: Any) -> DroneConfig:
    if not isinstance(raw, dict):
        raise web.HTTPBadRequest(text="Drone config must be a JSON object")
    try:
        return DroneConfig.from_dict(raw)
    except (KeyError, TypeError, ValueError) as exc:
        raise web.HTTPBadRequest(text=f"Invalid drone configuration: {exc}")


def _finite_float(val: Any, name: str, lo: float, hi: float, default: Optional[float] = None) -> float:
    if val is None:
        if default is not None:
            return default
        raise ValueError(f"Missing numeric field '{name}'")
    try:
        num = float(val)
    except (TypeError, ValueError):
        raise ValueError(f"Field '{name}' must be a number")
    if not math.isfinite(num):
        raise ValueError(f"Field '{name}' must be finite")
    if num < lo or num > hi:
        raise ValueError(f"Field '{name}' must be between {lo} and {hi}")
    return num


def _int_range(val: Any, name: str, lo: int, hi: int, default: Optional[int] = None) -> int:
    if val is None:
        if default is not None:
            return default
        raise ValueError(f"Missing integer field '{name}'")
    if isinstance(val, bool):
        raise ValueError(f"Field '{name}' must be an integer")
    try:
        num = int(val)
    except (TypeError, ValueError):
        raise ValueError(f"Field '{name}' must be an integer")
    if num < lo or num > hi:
        raise ValueError(f"Field '{name}' must be between {lo} and {hi}")
    return num


def _validate_settings_patch(body: Dict[str, Any]) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    float_bounds: Dict[str, Tuple[float, float]] = {
        "duration_s": (5.0, 1800.0),
        "timestep_s": (0.001, 0.02),
        "lab_length_x": (6.0, 60.0),
        "lab_width_y": (6.0, 60.0),
        "lab_height_z": (2.5, 15.0),
        "obstacle_density": (0.0, 1.0),
        "hoop_min_dist_m": (0.8, 15.0),
        "hoop_max_dist_m": (1.0, 25.0),
        "hoop_max_horiz_disp_m": (0.5, 20.0),
        "hoop_max_vert_disp_m": (0.0, 6.0),
        "hoop_diameter_m": (0.5, 4.0),
        "hoop_orient_var_deg": (0.0, 90.0),
        "object_min_size_m": (0.02, 0.4),
        "object_max_size_m": (0.03, 0.5),
        "object_min_mass_kg": (0.005, 2.0),
        "object_max_mass_kg": (0.01, 5.0),
        "max_drone_weight_kg": (0.2, 25.0),
    }
    int_bounds: Dict[str, Tuple[int, int]] = {
        "max_teams": (1, 256),
        "max_team_size": (1, 20),
        "max_drones_per_team": (1, 8),
        "seed": (0, 2_147_483_647),
        "num_hoops": (1, 30),
        "num_objects": (1, 30),
        "num_drop_zones": (1, 8),
        "max_frame_size_inch": (3, 24),
    }
    bool_fields = {
        "hoop_vary_heights",
        "hoop_partial_occlusion",
        "object_place_floor",
        "object_place_tables",
        "object_place_shelves",
        "object_place_under_tables",
        "object_grouped",
        "object_partially_obscured",
        "submissions_locked",
    }

    for k, v in body.items():
        if k == "track":
            s = str(v)
            if s not in _VALID_TRACKS:
                raise ValueError(f"Invalid track '{s}'")
            out[k] = s
        elif k == "ranking_formula":
            s = str(v)
            if s not in _VALID_RANKING_FORMULAS:
                raise ValueError(f"Invalid ranking_formula '{s}'")
            out[k] = s
        elif k == "name":
            s = str(v).strip()
            if not s or len(s) > 80:
                raise ValueError("Competition name must be 1-80 characters")
            out[k] = s
        elif k in float_bounds:
            lo, hi = float_bounds[k]
            out[k] = _finite_float(v, k, lo, hi)
        elif k in int_bounds:
            lo, hi = int_bounds[k]
            out[k] = _int_range(v, k, lo, hi)
        elif k in bool_fields:
            out[k] = bool(v)
        elif k in ("allowed_battery_cells", "blocked_sensor_categories", "permitted_libraries", "object_types"):
            if not isinstance(v, list):
                raise ValueError(f"Field '{k}' must be a list")
            out[k] = v
        elif k in ("track_a_weights", "track_b_weights"):
            if not isinstance(v, dict):
                raise ValueError(f"Field '{k}' must be an object")
            out[k] = v
        elif k == "hoop_color_rgb":
            if not isinstance(v, (list, tuple)) or len(v) != 3:
                raise ValueError("hoop_color_rgb must be a 3-element RGB list")
            out[k] = [_finite_float(c, "hoop_color_rgb", 0.0, 1.0) for c in v]
    return out


def _validate_code_with_diagnostics(
    code: str, permitted_libraries: List[str]
) -> Tuple[List[str], List[Dict[str, Any]]]:
    detailed_fn = getattr(autonomy_runner, "validate_participant_code_detailed", None)
    if callable(detailed_fn):
        diagnostics = detailed_fn(code, permitted_libraries)
        violations = [str(d.get("message", "")) for d in diagnostics]
        return violations, diagnostics

    violations = autonomy_runner.validate_participant_code(code, permitted_libraries)
    diagnostics: List[Dict[str, Any]] = []
    for msg in violations:
        m = _LINE_RE.search(msg)
        line = int(m.group(1)) if m else 1
        diagnostics.append({"line": line, "col": 1, "message": msg})
    return violations, diagnostics


def create_app(
    db_path: str = "data/hackathon.db",
    enable_camera_render: bool = True,
    config: Optional[ServerConfig] = None,
) -> web.Application:
    cfg = config or ServerConfig(db_path=db_path, enable_camera_render=enable_camera_render)
    started_at = time.monotonic()

    middlewares = [
        make_cors_middleware(cfg.cors_origins),
        make_security_cache_middleware(),
        make_json_error_middleware(),
        make_rate_limit_middleware(cfg),
    ]
    app = web.Application(client_max_size=4 * 1024 * 1024, middlewares=middlewares)

    db = HackathonDatabase(cfg.db_path)
    rm = RoomManager(
        db,
        enable_camera_render=cfg.enable_camera_render,
        stream_fps=cfg.stream_fps,
        render_width=cfg.render_width,
        render_height=cfg.render_height,
        jpeg_quality=cfg.jpeg_quality,
        max_rooms=cfg.max_rooms,
        room_idle_ttl_s=cfg.room_idle_ttl_s,
    )
    app[APP_CONFIG_KEY] = cfg
    app[APP_DB_KEY] = db
    app[APP_RM_KEY] = rm

    async def on_startup(_app: web.Application) -> None:
        await asyncio.to_thread(
            db.ensure_default_host,
            cfg.host_username,
            cfg.host_password,
            cfg.host_password_explicit,
        )
        rm.start_background_loop()

    async def on_cleanup(_app: web.Application) -> None:
        await rm.stop_background_loop()

    app.on_startup.append(on_startup)
    app.on_cleanup.append(on_cleanup)

    # ------------------------------------------------------------------
    # SHARED ROOM ACTION HELPER
    # ------------------------------------------------------------------
    async def _execute_room_action(
        room_id: str,
        action: str,
        actor_user: Dict[str, Any],
        audit_prefix: str = "sim",
    ) -> Tuple[int, Dict[str, Any]]:
        if action not in _VALID_SIM_ACTIONS:
            return 400, {"error": f"Unknown action: {action}"}

        is_final = room_id == "final_arena"
        if is_final:
            if rm.final_arena is None:
                return 400, {"error": "Load one or more teams into the Final Arena first."}
            room = rm.final_arena
        else:
            if not db.team_exists(room_id):
                return 404, {"error": "Team not found"}
            try:
                room = await rm.run_in_gl(rm.get_or_create_team_room, room_id, action == "reset")
            except RuntimeError as exc:
                return 503, {"error": str(exc)}

        tid_for_log = None if is_final else room_id
        if action == "start":
            if not is_final and room.session.status in ("idle", "completed", "stopped", "error"):
                room = await rm.run_in_gl(rm.get_or_create_team_room, room_id, True)
            room.result_recorded = False
            ok, msg = await rm.run_in_gl(room.session.start, True)
            room.mark_dirty()
            room.broadcast_event("status_changed", {"status": room.session.status, "message": msg})
            db.add_audit_log(actor_user["username"], f"{audit_prefix}_start", msg, tid_for_log)
            rm.notify_host_monitors(tid_for_log)
            return (200 if ok else 400), {"ok": ok, "message": msg, "status": room.session.status}

        if action == "pause":
            await rm.run_in_gl(room.session.pause)
        elif action == "resume":
            await rm.run_in_gl(room.session.resume)
        elif action == "stop":
            await rm.run_in_gl(room.session.stop)
            rm.record_room_result_if_needed(room, actor_user=actor_user)
        elif action == "reset":
            room.result_recorded = False
            if is_final:
                # Final arena is not rebuilt via get_or_create_team_room, so reset its session directly
                await rm.run_in_gl(room.session.reset, rm.settings)

        room.mark_dirty()
        room.broadcast_event("status_changed", {"status": room.session.status})
        if action == "reset":
            await rm.broadcast_room_now(room.room_id)
        db.add_audit_log(actor_user["username"], f"{audit_prefix}_{action}", f"Action={action}", tid_for_log)
        rm.notify_host_monitors(tid_for_log)
        return 200, {"ok": True, "status": room.session.status}

    # ------------------------------------------------------------------
    # HEALTH, DISCOVERY & AUTH
    # ------------------------------------------------------------------
    async def health(_req: web.Request) -> web.Response:
        active_rooms = len(rm.rooms) + (1 if rm.final_arena is not None else 0)
        return web.json_response({
            "status": "ok",
            "version": SERVER_VERSION,
            "track": rm.settings.track,
            "camera_render": rm.enable_camera_render,
            "max_drones_per_team": rm.settings.max_drones_per_team,
            "permitted_libraries": list(rm.settings.permitted_libraries),
            "submissions_locked": rm.settings.submissions_locked,
            "active_rooms": active_rooms,
            "uptime_s": round(time.monotonic() - started_at, 2),
        })

    async def server_info(_req: web.Request) -> web.Response:
        return web.json_response({
            "version": SERVER_VERSION,
            "ws_path": "/ws/room/{room_id}",
            "cors_enabled": bool(cfg.cors_origins),
            "camera_render": rm.enable_camera_render,
            "max_code_bytes": cfg.max_code_bytes,
            "default_stream_fps": rm.stream_fps,
            "default_render_width": rm.render_width,
            "default_render_height": rm.render_height,
            "default_jpeg_quality": rm.jpeg_quality,
            "max_render_width": MAX_RENDER_WIDTH,
            "max_render_height": MAX_RENDER_HEIGHT,
            "track": rm.settings.track,
            "permitted_libraries": list(rm.settings.permitted_libraries),
        })

    async def register(req: web.Request) -> web.Response:
        body = await _read_json(req)
        username = str(body.get("username", "")).strip()
        password = str(body.get("password", ""))
        if len(password) < 3 or len(password) > 128:
            return web.json_response({"error": "Password must be between 3 and 128 characters"}, status=400)
        try:
            created = await asyncio.to_thread(db.create_user, username, password, "participant")
            token = await asyncio.to_thread(db.create_session, created["user_id"])
            db.add_audit_log(username, "register", "New participant registered")
            return web.json_response({**created, "token": token})
        except ValueError as exc:
            return web.json_response({"error": str(exc)}, status=400)

    async def login(req: web.Request) -> web.Response:
        body = await _read_json(req)
        auth_info = await asyncio.to_thread(
            db.authenticate, str(body.get("username", "")), str(body.get("password", ""))
        )
        if not auth_info:
            return web.json_response({"error": "Invalid username or password"}, status=401)
        team = db.get_team(auth_info["team_id"]) if auth_info.get("team_id") else None
        auth_info["team"] = team
        return web.json_response(auth_info)

    async def logout(req: web.Request) -> web.Response:
        token = _get_token(req)
        user = _require_user(req)
        db.delete_session(token)
        await rm.disconnect_token(token, reason="Signed out")
        db.add_audit_log(user["username"], "logout", "Signed out", user.get("team_id"))
        return web.json_response({"ok": True})

    async def auth_me(req: web.Request) -> web.Response:
        user = _require_user(req)
        team = db.get_team(user["team_id"]) if user.get("team_id") else None
        return web.json_response({**user, "team": team, "submissions_locked": rm.settings.submissions_locked})

    # ------------------------------------------------------------------
    # TEAMS (CREATE / JOIN / LEAVE / VIEW)
    # ------------------------------------------------------------------
    async def team_create(req: web.Request) -> web.Response:
        user = _require_user(req)
        body = await _read_json(req)
        try:
            team = db.create_team(str(body.get("name", "")), user["user_id"], max_teams=rm.settings.max_teams)
            rm.ensure_team_has_default_drone(team["team_id"])
            db.add_audit_log(user["username"], "team_create", f"Created team {team['name']}", team["team_id"])
            rm.notify_host_monitors(team["team_id"])
            return web.json_response({"team": team})
        except ValueError as exc:
            return web.json_response({"error": str(exc)}, status=400)

    async def team_join(req: web.Request) -> web.Response:
        user = _require_user(req)
        body = await _read_json(req)
        try:
            team = db.join_team(user["user_id"], str(body.get("invite_code", "")), rm.settings.max_team_size)
            db.add_audit_log(user["username"], "team_join", f"Joined team {team['name']}", team["team_id"])
            rm.broadcast_room_event(team["team_id"], "team_updated", {"team_id": team["team_id"]})
            rm.notify_host_monitors(team["team_id"])
            return web.json_response({"team": team})
        except ValueError as exc:
            return web.json_response({"error": str(exc)}, status=400)

    async def team_leave(req: web.Request) -> web.Response:
        user = _require_user(req)
        old_tid = user.get("team_id")
        db.leave_team(user["user_id"])
        if old_tid:
            await rm.disconnect_user_from_room(user["user_id"], old_tid, reason="Left team")
            rm.broadcast_room_event(old_tid, "team_updated", {"team_id": old_tid})
        db.add_audit_log(user["username"], "team_leave", "Left team", old_tid)
        return web.json_response({"ok": True})

    async def team_mine(req: web.Request) -> web.Response:
        user = _require_user(req)
        tid = user.get("team_id")
        team = db.get_team(tid) if tid else None
        drones = rm.ensure_team_has_default_drone(tid) if tid else []
        room_info = None
        if tid and tid in rm.rooms:
            room_info = {
                "status": rm.rooms[tid].session.status,
                "viewers": rm.rooms[tid].viewer_names(),
            }
        return web.json_response({
            "team": team,
            "drones": drones,
            "room": room_info,
            "submissions_locked": rm.settings.submissions_locked,
        })

    def _team_edit_lock_error(tid: str) -> Optional[str]:
        if rm.settings.submissions_locked:
            return "Submissions are frozen by the host for Final Arena. Wait for the host to unfreeze before editing."
        team = db.get_team(tid)
        if team and team.get("submission_locked"):
            return "Team submission is locked for Final Arena. Unlock your submission before editing drones or code."
        return None

    def _validate_team_fleet_for_final(tid: str) -> Tuple[bool, List[str], List[Dict[str, Any]]]:
        drones = rm.ensure_team_has_default_drone(tid)
        if not drones:
            return False, ["Team has no configured drones."], []
        errors: List[str] = []
        checks: List[Dict[str, Any]] = []
        restrictions = rm.settings.to_hardware_restrictions()
        for item in drones:
            did = str(item["drone_id"])
            rep = validate_drone_config(DroneConfig.from_dict(item["config"]), restrictions=restrictions)
            code_str = str(item.get("code") or "")
            code_violations: List[str] = []
            if not code_str.strip():
                code_violations = ["Autonomy script is empty."]
            else:
                code_violations, _ = _validate_code_with_diagnostics(code_str, rm.settings.permitted_libraries)
            hw_errors = list(rep.errors)
            for err in hw_errors:
                errors.append(f"{did} hardware: {err}")
            for cv in code_violations:
                errors.append(f"{did} code: {cv}")
            checks.append({
                "drone_id": did,
                "hardware_valid": rep.valid,
                "hardware_errors": hw_errors,
                "code_valid": len(code_violations) == 0,
                "code_violations": code_violations,
            })
        return len(errors) == 0, errors, checks

    async def team_submission(req: web.Request) -> web.Response:
        user = _require_user(req)
        tid = _require_team(user)
        body = await _read_json(req)
        if rm.settings.submissions_locked:
            return web.json_response(
                {
                    "error": "Submissions are frozen by the host for Final Arena and cannot be changed right now.",
                    "locked": True,
                    "global_freeze": True,
                },
                status=423,
            )

        ready = bool(body.get("ready", True))
        lock = bool(body.get("lock", ready))
        if ready:
            ok, errors, checks = _validate_team_fleet_for_final(tid)
            if not ok:
                return web.json_response(
                    {
                        "error": f"Cannot submit for Final Arena — {errors[0]}",
                        "errors": errors,
                        "fleet_checks": checks,
                    },
                    status=400,
                )

        updated_team = db.set_team_submission(
            tid,
            ready_for_final=ready,
            submission_locked=lock,
            actor=user["username"] if ready else None,
        )
        if not updated_team:
            return web.json_response({"error": "Team not found"}, status=404)

        action = "team_submit_final" if ready else "team_unlock_submission"
        detail = f"Marked ready={ready}, locked={lock}"
        db.add_audit_log(user["username"], action, detail, tid)
        rm.broadcast_room_event(
            tid,
            "submission_updated",
            {"team": updated_team, "submissions_locked": rm.settings.submissions_locked},
        )
        rm.notify_host_monitors(tid)
        return web.json_response({
            "ok": True,
            "team": updated_team,
            "submissions_locked": rm.settings.submissions_locked,
        })

    # ------------------------------------------------------------------
    # HARDWARE CATALOG, DRONE BUILDER, VALIDATION, EXAMPLES
    # ------------------------------------------------------------------
    async def get_catalog(_req: web.Request) -> web.Response:
        return web.json_response({"catalog": serialize_catalog(), "competition": rm.settings.to_dict()})

    async def get_examples(_req: web.Request) -> web.Response:
        return web.json_response({"examples": rm.examples})

    async def validate_drone_ep(req: web.Request) -> web.Response:
        body = await _read_json(req)
        dcfg = _parse_drone_config(body.get("config", body))
        rep = validate_drone_config(dcfg, restrictions=rm.settings.to_hardware_restrictions())
        return web.json_response(rep.to_dict())

    async def standard_wiring_ep(req: web.Request) -> web.Response:
        body = await _read_json(req)
        dcfg = _parse_drone_config(body.get("config", body))
        wires = build_standard_wiring(dcfg.sensors, dcfg.gripper_id)
        return web.json_response({
            "wiring": [
                {"source": w.source, "source_port": w.source_port, "target": w.target, "target_port": w.target_port}
                for w in wires
            ],
            "note": "Explicitly generated standard harness; review each connection before saving.",
        })

    async def team_drones_get(req: web.Request) -> web.Response:
        user = _require_user(req)
        tid = _require_team(user)
        drones = rm.ensure_team_has_default_drone(tid)
        enriched = []
        for item in drones:
            rep = validate_drone_config(
                DroneConfig.from_dict(item["config"]),
                restrictions=rm.settings.to_hardware_restrictions(),
            )
            enriched.append({**item, "validation": rep.to_dict()})
        return web.json_response({"drones": enriched})

    async def team_drones_save(req: web.Request) -> web.Response:
        user = _require_user(req)
        tid = _require_team(user)
        lock_err = _team_edit_lock_error(tid)
        if lock_err:
            return web.json_response(
                {"error": lock_err, "locked": True, "global_freeze": rm.settings.submissions_locked},
                status=423,
            )
        body = await _read_json(req)
        if "config" not in body:
            return web.json_response({"error": "Missing 'config' object"}, status=400)
        dcfg = _parse_drone_config(body["config"])
        dcfg.drone_id = _validate_drone_id(dcfg.drone_id)

        raw_code = body.get("code", "")
        if raw_code is None:
            raw_code = ""
        code = str(raw_code)
        if len(code.encode("utf-8")) > cfg.max_code_bytes:
            return web.json_response(
                {"error": f"Autonomy script exceeds maximum size ({cfg.max_code_bytes} bytes)."}, status=400
            )

        existing = db.get_team_drones(tid)
        existing_ids = {d["drone_id"] for d in existing}
        is_new = dcfg.drone_id not in existing_ids
        if is_new and len(existing) >= rm.settings.max_drones_per_team:
            return web.json_response(
                {"error": f"Max {rm.settings.max_drones_per_team} drones per team allowed."}, status=400
            )

        if not code.strip():
            for item in existing:
                if item["drone_id"] == dcfg.drone_id:
                    code = item["code"]
                    break
        if not code.strip():
            # Always default newly created drones to the active track's objective starter script
            code = rm.default_code_for_track()

        apply_to_all = bool(body.get("apply_to_all", False))
        db.save_team_drone(tid, dcfg.drone_id, dcfg.to_dict(), code)
        updated_drones = [dcfg.drone_id]
        if apply_to_all:
            updated_drones = db.update_all_team_drones_code(tid, code)

        fleet_count = len(db.get_team_drones(tid))
        max_drones = rm.settings.max_drones_per_team

        rep = validate_drone_config(dcfg, restrictions=rm.settings.to_hardware_restrictions())
        code_violations, diagnostics = _validate_code_with_diagnostics(code, rm.settings.permitted_libraries)

        needs_restart = False
        rebuilt = False
        if tid in rm.rooms:
            room = rm.rooms[tid]
            if room.session.status in ("running", "paused"):
                needs_restart = True
            else:
                await rm.run_in_gl(rm.get_or_create_team_room, tid, True)
                rebuilt = True
                await rm.broadcast_room_now(tid)
            rm.broadcast_room_event(
                tid,
                "fleet_updated",
                {
                    "drone_id": dcfg.drone_id,
                    "updated_drones": updated_drones,
                    "is_new": is_new,
                    "rebuilt": rebuilt,
                    "needs_restart": needs_restart,
                    "fleet_count": fleet_count,
                    "max_drones": max_drones,
                },
            )

        db.add_audit_log(
            user["username"],
            "save_drone",
            f"Saved drone {dcfg.drone_id} (valid={rep.valid}, apply_to_all={apply_to_all})",
            tid,
        )
        rm.notify_host_monitors(tid)
        return web.json_response({
            "ok": True,
            "drone_id": dcfg.drone_id,
            "updated_drones": updated_drones,
            "validation": rep.to_dict(),
            "code_violations": code_violations,
            "diagnostics": diagnostics,
            "needs_restart": needs_restart,
            "rebuilt": rebuilt,
            "is_new": is_new,
            "fleet_count": fleet_count,
            "max_drones": max_drones,
        })

    async def team_drones_delete(req: web.Request) -> web.Response:
        user = _require_user(req)
        tid = _require_team(user)
        lock_err = _team_edit_lock_error(tid)
        if lock_err:
            return web.json_response(
                {"error": lock_err, "locked": True, "global_freeze": rm.settings.submissions_locked},
                status=423,
            )
        did = req.match_info["drone_id"]
        existing = db.get_team_drones(tid)
        if not any(d["drone_id"] == did for d in existing):
            return web.json_response({"error": f"Drone '{did}' not found."}, status=404)
        if len(existing) <= 1:
            return web.json_response({"error": "Team must keep at least one configured drone."}, status=400)
        db.delete_team_drone(tid, did)
        fleet_count = len(db.get_team_drones(tid))
        max_drones = rm.settings.max_drones_per_team
        needs_restart = False
        rebuilt = False
        if tid in rm.rooms:
            if rm.rooms[tid].session.status in ("running", "paused"):
                needs_restart = True
            else:
                await rm.run_in_gl(rm.get_or_create_team_room, tid, True)
                rebuilt = True
                await rm.broadcast_room_now(tid)
            rm.broadcast_room_event(
                tid,
                "fleet_updated",
                {
                    "deleted_drone_id": did,
                    "rebuilt": rebuilt,
                    "needs_restart": needs_restart,
                    "fleet_count": fleet_count,
                    "max_drones": max_drones,
                },
            )
        db.add_audit_log(user["username"], "delete_drone", f"Deleted drone {did}", tid)
        rm.notify_host_monitors(tid)
        return web.json_response({
            "ok": True,
            "deleted_drone_id": did,
            "needs_restart": needs_restart,
            "rebuilt": rebuilt,
            "fleet_count": fleet_count,
            "max_drones": max_drones,
        })

    async def code_validate(req: web.Request) -> web.Response:
        _require_user(req)
        body = await _read_json(req)
        code = str(body.get("code", ""))
        if len(code.encode("utf-8")) > cfg.max_code_bytes:
            return web.json_response(
                {"error": f"Autonomy script exceeds maximum size ({cfg.max_code_bytes} bytes)."}, status=400
            )
        violations, diagnostics = _validate_code_with_diagnostics(code, rm.settings.permitted_libraries)
        return web.json_response({
            "valid": len(violations) == 0,
            "violations": violations,
            "diagnostics": diagnostics,
        })

    # ------------------------------------------------------------------
    # TEAM ROOM SIMULATION CONTROLS (ISOLATED PER TEAM)
    # ------------------------------------------------------------------
    async def sim_control(req: web.Request) -> web.Response:
        user = _require_user(req)
        tid = _require_team(user)
        action = req.match_info["action"]
        status_code, payload = await _execute_room_action(tid, action, user, audit_prefix="sim")
        return web.json_response(payload, status=status_code)

    async def sim_camera(req: web.Request) -> web.Response:
        user = _require_user(req)
        body = await _read_json(req)
        room_id = body.get("room_id") or user.get("team_id")
        if not room_id or (room_id != user.get("team_id") and user["role"] != "host"):
            return web.json_response({"error": "Access denied to another team's simulation"}, status=403)
        room = rm.get_room_by_id(str(room_id))
        if not room:
            return web.json_response({"error": "Room not found"}, status=404)
        try:
            az = _finite_float(body.get("azimuth"), "azimuth", -3600.0, 3600.0, default=room.session.orbit_azimuth)
            el = _finite_float(body.get("elevation"), "elevation", -89.0, -1.0, default=room.session.orbit_elevation)
            dist = _finite_float(body.get("distance"), "distance", 0.5, 30.0, default=room.session.orbit_distance)
        except ValueError as exc:
            return web.json_response({"error": str(exc)}, status=400)
        focus = body.get("focus_drone_id")
        await rm.run_in_gl(room.session.set_orbit_camera, az, el, dist, focus)
        room.mark_dirty()
        return web.json_response({"ok": True})

    async def sim_replay_seek(req: web.Request) -> web.Response:
        user = _require_user(req)
        body = await _read_json(req)
        room_id = body.get("room_id") or user.get("team_id")
        if not room_id or (room_id != user.get("team_id") and user["role"] != "host"):
            return web.json_response({"error": "Access denied"}, status=403)
        room = rm.get_room_by_id(str(room_id))
        if not room:
            return web.json_response({"error": "Room not found"}, status=404)
        try:
            idx = _int_range(body.get("frame_index", 0), "frame_index", 0, 100_000)
        except ValueError as exc:
            return web.json_response({"error": str(exc)}, status=400)
        ok = await rm.run_in_gl(room.session.seek_replay, idx)
        room.mark_dirty()
        return web.json_response({"ok": ok, "replay_index": room.session.replay_index})

    async def sim_state(req: web.Request) -> web.Response:
        user = _require_user(req)
        tid = _require_team(user)
        try:
            room = await rm.run_in_gl(rm.get_or_create_team_room, tid, False)
        except RuntimeError as exc:
            return web.json_response({"error": str(exc)}, status=503)
        tel = await rm.run_in_gl(room.session.get_telemetry, False)
        return web.json_response({"telemetry": tel, "viewers": room.viewer_names()})

    # ------------------------------------------------------------------
    # WEBSOCKET LIVE MULTIPLAYER STREAM (SINGLE AUTHORITATIVE SESSION)
    # ------------------------------------------------------------------
    def _authorize_room_access(user: Dict[str, Any], room_id: str) -> Optional[Tuple[int, str, str]]:
        if room_id != "final_arena" and user["role"] != "host" and user.get("team_id") != room_id:
            return 403, "forbidden", "Cannot access another team's private simulation room"
        if room_id == "final_arena" and rm.final_arena is None:
            return 404, "not_found", "Main Competition Final Arena is not active yet"
        if room_id != "final_arena" and not db.team_exists(room_id):
            return 404, "not_found", "Team simulation room not found"
        return None

    async def ws_room(req: web.Request) -> web.WebSocketResponse:
        room_id = req.match_info["room_id"]
        token = _get_token(req)
        initial_view = req.query.get("view", "third_person")
        if initial_view not in VALID_VIEW_MODES:
            initial_view = "third_person"
        req_width = rm.render_width
        req_height = rm.render_height
        req_quality = rm.jpeg_quality
        try:
            if req.query.get("width"):
                req_width = _int_range(req.query.get("width"), "width", 320, MAX_RENDER_WIDTH) & ~1
            if req.query.get("height"):
                req_height = _int_range(req.query.get("height"), "height", 180, MAX_RENDER_HEIGHT) & ~1
            if req.query.get("quality"):
                req_quality = _int_range(req.query.get("quality"), "quality", 40, 95)
        except ValueError:
            pass

        used_first_frame_auth = False
        user: Optional[Dict[str, Any]] = None

        if token:
            user = db.get_user_by_token(token)
            if not user:
                raise web.HTTPUnauthorized(text="Invalid token")
            err = _authorize_room_access(user, room_id)
            if err is not None:
                status_code, _code, msg = err
                if status_code == 403:
                    raise web.HTTPForbidden(text=msg)
                raise web.HTTPNotFound(text=msg)

        ws = web.WebSocketResponse(heartbeat=20.0, max_msg_size=64 * 1024)
        await ws.prepare(req)

        if user is None:
            used_first_frame_auth = True
            try:
                first_msg = await asyncio.wait_for(ws.receive(), timeout=5.0)
            except asyncio.TimeoutError:
                await ws.send_json({"type": "error", "code": "auth_timeout", "message": "Authentication timed out"})
                await ws.close(code=4401, message=b"Auth timeout")
                return ws

            if first_msg.type != WSMsgType.TEXT:
                await ws.send_json({"type": "error", "code": "unauthorized", "message": "First message must be auth JSON"})
                await ws.close(code=4401, message=b"Unauthorized")
                return ws

            try:
                auth_data = json.loads(first_msg.data)
            except Exception:
                await ws.send_json({"type": "error", "code": "bad_request", "message": "Malformed auth JSON"})
                await ws.close(code=4400, message=b"Malformed JSON")
                return ws

            if not isinstance(auth_data, dict) or auth_data.get("type") != "auth":
                await ws.send_json({"type": "error", "code": "unauthorized", "message": "Expected auth message"})
                await ws.close(code=4401, message=b"Unauthorized")
                return ws

            token = str(auth_data.get("token", "")).strip()
            req_view = str(auth_data.get("view_mode", initial_view))
            if req_view in VALID_VIEW_MODES:
                initial_view = req_view
            try:
                if auth_data.get("width") is not None:
                    req_width = _int_range(auth_data.get("width"), "width", 320, MAX_RENDER_WIDTH) & ~1
                if auth_data.get("height") is not None:
                    req_height = _int_range(auth_data.get("height"), "height", 180, MAX_RENDER_HEIGHT) & ~1
                if auth_data.get("quality") is not None:
                    req_quality = _int_range(auth_data.get("quality"), "quality", 40, 95)
            except ValueError:
                pass

            user = db.get_user_by_token(token)
            if not user:
                await ws.send_json({"type": "error", "code": "unauthorized", "message": "Invalid or expired token"})
                await ws.close(code=4401, message=b"Unauthorized")
                return ws

            err = _authorize_room_access(user, room_id)
            if err is not None:
                status_code, err_code, err_msg = err
                await ws.send_json({"type": "error", "code": err_code, "message": err_msg})
                await ws.close(code=4000 + status_code, message=err_msg.encode("utf-8"))
                return ws

        if room_id == "final_arena":
            if rm.final_arena is None:
                await ws.send_json({"type": "error", "code": "not_found", "message": "Final Arena is not active"})
                await ws.close(code=4404, message=b"Final Arena inactive")
                return ws
            room = rm.final_arena
        else:
            try:
                room = await rm.run_in_gl(rm.get_or_create_team_room, room_id, False)
            except RuntimeError as exc:
                await ws.send_json({"type": "error", "code": "capacity", "message": str(exc)})
                await ws.close(code=4503, message=b"Room capacity reached")
                return ws

        def _live_room() -> ManagedRoom:
            return rm.get_room_by_id(room_id) or room

        active = _live_room()
        client = ConnectedClient(
            ws=ws,
            token=token,
            user_id=user["user_id"],
            username=user["username"],
            role=user["role"],
            view_mode=initial_view,
            focus_drone_id=active.session.focus_drone_id,
            stream_fps=rm.stream_fps,
            jpeg_quality=req_quality,
            render_width=req_width,
            render_height=req_height,
        )

        # Send auth_ok (for first-frame auth) and immediate initial frame before subscribing to tick broadcasts
        init_payload = await rm.build_initial_frame(active, client)
        if used_first_frame_auth:
            await ws.send_json({
                "type": "auth_ok",
                "room_id": active.room_id,
                "user": {
                    "user_id": user["user_id"],
                    "username": user["username"],
                    "role": user["role"],
                },
            })
        await ws.send_json(init_payload)

        cur_room = _live_room()
        if cur_room is not active:
            if cur_room.session.world and client.focus_drone_id not in cur_room.session.world.drones:
                client.focus_drone_id = cur_room.session.focus_drone_id
            client.dirty = True
            cur_room.mark_dirty()
        elif not cur_room.clients and cur_room.session.status != "running":
            cur_room.dirty = False
        cur_room.clients.add(client)

        # Notify existing peers that viewers changed
        for peer in list(cur_room.clients):
            if peer is not client:
                peer.enqueue_control({
                    "type": "room_event",
                    "room_id": cur_room.room_id,
                    "event": "viewers_changed",
                    "data": {"viewers": cur_room.viewer_names()},
                })

        def _on_dead(dead_c: ConnectedClient) -> None:
            _live_room().clients.discard(dead_c)
            room.clients.discard(dead_c)

        client.start_sender(on_dead=_on_dead)

        try:
            async for msg in ws:
                if msg.type == WSMsgType.TEXT:
                    try:
                        data = json.loads(msg.data)
                    except Exception:
                        client.enqueue_control({"type": "error", "code": "bad_json", "message": "Invalid JSON message"})
                        continue
                    if not isinstance(data, dict):
                        client.enqueue_control({"type": "error", "code": "bad_message", "message": "Message must be a JSON object"})
                        continue

                    mtype = data.get("type")
                    if mtype == "ping":
                        client.enqueue_control({
                            "type": "pong",
                            "ts": data.get("ts"),
                            "server_time": round(time.time(), 3),
                        })
                    elif mtype == "set_view":
                        cur = _live_room()
                        vm = str(data.get("view_mode", "third_person"))
                        if vm in VALID_VIEW_MODES:
                            client.view_mode = vm
                            client.dirty = True
                            cur.last_active_ts = time.time()
                        else:
                            client.enqueue_control({"type": "error", "code": "invalid_view", "message": f"Unsupported view_mode: {vm}"})
                    elif mtype == "focus_drone":
                        cur = _live_room()
                        did = data.get("drone_id") or data.get("focus_drone_id")
                        if did and cur.session.world and str(did) in cur.session.world.drones:
                            client.focus_drone_id = str(did)
                            client.dirty = True
                            cur.last_active_ts = time.time()
                        else:
                            client.enqueue_control({"type": "error", "code": "invalid_drone", "message": "Unknown drone_id"})
                    elif mtype == "orbit":
                        cur = _live_room()
                        try:
                            if "azimuth" in data and data["azimuth"] is not None:
                                client.orbit_azimuth = _finite_float(data["azimuth"], "azimuth", -3600.0, 3600.0) % 360.0
                            if "elevation" in data and data["elevation"] is not None:
                                client.orbit_elevation = max(-85.0, min(-4.0, _finite_float(data["elevation"], "elevation", -89.0, -1.0)))
                            if "distance" in data and data["distance"] is not None:
                                client.orbit_distance = max(1.0, min(18.0, _finite_float(data["distance"], "distance", 0.5, 30.0)))
                            if data.get("focus_drone_id") and cur.session.world and str(data["focus_drone_id"]) in cur.session.world.drones:
                                client.focus_drone_id = str(data["focus_drone_id"])
                            client.dirty = True
                            cur.last_active_ts = time.time()
                        except ValueError as exc:
                            client.enqueue_control({"type": "error", "code": "invalid_orbit", "message": str(exc)})
                    elif mtype == "set_stream":
                        cur = _live_room()
                        try:
                            if "fps" in data and data["fps"] is not None:
                                client.stream_fps = min(rm.stream_fps, _finite_float(data["fps"], "fps", 1.0, 60.0))
                            if "quality" in data and data["quality"] is not None:
                                client.jpeg_quality = _int_range(data["quality"], "quality", 40, 95)
                            if "width" in data and data["width"] is not None:
                                client.render_width = _int_range(data["width"], "width", 320, MAX_RENDER_WIDTH) & ~1
                            if "height" in data and data["height"] is not None:
                                client.render_height = _int_range(data["height"], "height", 180, MAX_RENDER_HEIGHT) & ~1
                            client.dirty = True
                            cur.last_active_ts = time.time()
                        except ValueError as exc:
                            client.enqueue_control({"type": "error", "code": "invalid_stream", "message": str(exc)})
                    elif mtype == "sim_control":
                        cur = _live_room()
                        action = str(data.get("action", ""))
                        if cur.is_final_arena and user["role"] != "host":
                            client.enqueue_control({"type": "error", "code": "forbidden", "message": "Host privileges required to control Final Arena"})
                        else:
                            prefix = "final_arena" if cur.is_final_arena else ("host" if user["role"] == "host" and user.get("team_id") != cur.room_id else "sim")
                            code_num, res = await _execute_room_action(cur.room_id, action, user, audit_prefix=prefix)
                            if code_num >= 400:
                                client.enqueue_control({"type": "error", "code": "sim_control_failed", "message": res.get("error") or res.get("message") or "Action failed"})
                    elif mtype == "seek_replay":
                        cur = _live_room()
                        if cur.is_final_arena and user["role"] != "host":
                            client.enqueue_control({"type": "error", "code": "forbidden", "message": "Host privileges required"})
                        else:
                            try:
                                idx = _int_range(data.get("frame_index", 0), "frame_index", 0, 100_000)
                                await rm.run_in_gl(cur.session.seek_replay, idx)
                                cur.mark_dirty()
                            except ValueError as exc:
                                client.enqueue_control({"type": "error", "code": "invalid_replay", "message": str(exc)})
                    else:
                        client.enqueue_control({"type": "error", "code": "unknown_type", "message": f"Unknown WS message type: {mtype}"})
                elif msg.type == WSMsgType.ERROR:
                    logger.warning("WebSocket error for %s in room %s: %s", user["username"], room_id, ws.exception())
                    break
        finally:
            cur = _live_room()
            cur.clients.discard(client)
            room.clients.discard(client)
            await client.close()
            cur.broadcast_event("viewers_changed", {"viewers": cur.viewer_names()})
        return ws

    # ------------------------------------------------------------------
    # HOST-ONLY CONTROL PANEL ENDPOINTS
    # ------------------------------------------------------------------
    async def host_overview(req: web.Request) -> web.Response:
        _require_host(req)
        include_thumbs = req.query.get("include_thumbs", "0").lower() in ("1", "true", "yes")
        thumb_view = req.query.get("thumb_view", "third_person")
        payload = await rm.build_host_overview_payload(
            include_thumbs=include_thumbs,
            thumb_view=thumb_view,
        )
        return web.json_response(payload)

    async def host_settings_get(req: web.Request) -> web.Response:
        _require_host(req)
        return web.json_response({"settings": rm.settings.to_dict()})

    async def host_settings_update(req: web.Request) -> web.Response:
        host = _require_host(req)
        body = await _read_json(req)
        try:
            clean_patch = _validate_settings_patch(body)
        except ValueError as exc:
            return web.json_response({"error": str(exc)}, status=400)
        updated = await rm.run_in_gl(rm.update_settings, clean_patch, host["username"])
        updated_dict = updated.to_dict()
        rm.broadcast_all_event("settings_updated", {"settings": updated_dict})
        rm.notify_host_monitors()
        return web.json_response({"ok": True, "settings": updated_dict})

    async def host_room_control(req: web.Request) -> web.Response:
        host = _require_host(req)
        tid = req.match_info["team_id"]
        body = await _read_json(req)
        action = str(body.get("action", ""))
        status_code, payload = await _execute_room_action(tid, action, host, audit_prefix="host_room")
        return web.json_response(payload, status=status_code)

    async def host_room_submission(req: web.Request) -> web.Response:
        host = _require_host(req)
        tid = req.match_info["team_id"]
        existing = db.get_team(tid)
        if not existing:
            return web.json_response({"error": "Team not found"}, status=404)
        body = await _read_json(req)
        new_ready = bool(body["ready"]) if "ready" in body else bool(existing.get("ready_for_final", False))
        if "lock" in body:
            new_lock = bool(body["lock"])
        elif "ready" in body:
            new_lock = new_ready
        else:
            new_lock = bool(existing.get("submission_locked", False))

        updated_team = db.set_team_submission(
            tid,
            ready_for_final=new_ready,
            submission_locked=new_lock,
            actor=host["username"] if new_ready else None,
        )
        assert updated_team is not None
        db.add_audit_log(
            host["username"],
            "host_team_submission",
            f"Host set team {updated_team['name']} ready={new_ready}, locked={new_lock}",
            tid,
        )
        rm.broadcast_room_event(
            tid,
            "submission_updated",
            {"team": updated_team, "submissions_locked": rm.settings.submissions_locked},
        )
        rm.notify_host_monitors(tid)
        return web.json_response({
            "ok": True,
            "team": updated_team,
            "submissions_locked": rm.settings.submissions_locked,
        })

    async def host_room_inspect(req: web.Request) -> web.Response:
        _require_host(req)
        tid = req.match_info["team_id"]
        view_mode = req.query.get("view", "third_person")
        focus_did = req.query.get("drone_id") or None
        try:
            detail = await rm.build_host_team_detail_payload(
                tid,
                view_mode=view_mode,
                focus_drone_id=focus_did,
                last_code_hashes=None,
                width=1280,
                height=720,
                quality=86,
            )
        except RuntimeError as exc:
            return web.json_response({"error": str(exc)}, status=503)
        if detail is None:
            return web.json_response({"error": "Team not found"}, status=404)
        return web.json_response(detail)

    async def ws_host_monitor(req: web.Request) -> web.WebSocketResponse:
        """Host-only live overseer stream pushing all teams' status, thumbnails, live lab feed, and live code."""
        token = _get_token(req)
        used_first_frame_auth = False
        user: Optional[Dict[str, Any]] = None

        if token:
            user = db.get_user_by_token(token)
            if not user:
                raise web.HTTPUnauthorized(text="Invalid token")
            if user.get("role") != "host":
                raise web.HTTPForbidden(text="Host administrator privileges required")

        ws = web.WebSocketResponse(heartbeat=20.0, max_msg_size=64 * 1024)
        await ws.prepare(req)

        if user is None:
            used_first_frame_auth = True
            try:
                first_msg = await asyncio.wait_for(ws.receive(), timeout=5.0)
            except asyncio.TimeoutError:
                await ws.send_json({"type": "error", "code": "auth_timeout", "message": "Authentication timed out"})
                await ws.close(code=4401, message=b"Auth timeout")
                return ws

            if first_msg.type != WSMsgType.TEXT:
                await ws.send_json({"type": "error", "code": "unauthorized", "message": "First message must be auth JSON"})
                await ws.close(code=4401, message=b"Unauthorized")
                return ws

            try:
                auth_data = json.loads(first_msg.data)
            except Exception:
                await ws.send_json({"type": "error", "code": "bad_request", "message": "Malformed auth JSON"})
                await ws.close(code=4400, message=b"Malformed JSON")
                return ws

            if not isinstance(auth_data, dict) or auth_data.get("type") != "auth":
                await ws.send_json({"type": "error", "code": "unauthorized", "message": "Expected auth message"})
                await ws.close(code=4401, message=b"Unauthorized")
                return ws

            token = str(auth_data.get("token", "")).strip()
            user = db.get_user_by_token(token)
            if not user:
                await ws.send_json({"type": "error", "code": "unauthorized", "message": "Invalid or expired token"})
                await ws.close(code=4401, message=b"Unauthorized")
                return ws
            if user.get("role") != "host":
                await ws.send_json({"type": "error", "code": "forbidden", "message": "Host administrator privileges required"})
                await ws.close(code=4403, message=b"Forbidden")
                return ws

        include_thumbs = req.query.get("include_thumbs", "1").lower() not in ("0", "false", "no")
        thumb_view = req.query.get("thumb_view", "third_person")
        monitor = HostMonitorClient(
            ws=ws,
            token=token,
            user_id=user["user_id"],
            username=user["username"],
            include_thumbs=include_thumbs,
            thumb_view=thumb_view,
        )
        rm.host_monitors.add(monitor)

        if used_first_frame_auth:
            await ws.send_json({
                "type": "auth_ok",
                "scope": "host_monitor",
                "user": {
                    "user_id": user["user_id"],
                    "username": user["username"],
                    "role": user["role"],
                },
            })

        async def _push_loop() -> None:
            last_overview_ts = 0.0
            last_detail_ts = 0.0
            try:
                while not monitor.closed and not ws.closed:
                    now = time.monotonic()
                    if not monitor.paused:
                        overview_due = monitor.dirty_overview or (now - last_overview_ts >= 1.0)
                        if overview_due:
                            monitor.dirty_overview = False
                            snap = await rm.build_host_overview_payload(
                                include_thumbs=monitor.include_thumbs,
                                thumb_view=monitor.thumb_view,
                            )
                            if monitor.closed or ws.closed:
                                break
                            await asyncio.wait_for(
                                ws.send_json({"type": "host_snapshot", "data": snap}),
                                timeout=3.0,
                            )
                            last_overview_ts = time.monotonic()

                        if monitor.watch_team_id:
                            w_room = rm.rooms.get(monitor.watch_team_id)
                            w_running = bool(w_room and w_room.session.status == "running")
                            detail_interval = 0.22 if w_running else 1.25
                            if monitor.dirty_detail or (time.monotonic() - last_detail_ts >= detail_interval):
                                monitor.dirty_detail = False
                                detail = await rm.build_host_team_detail_payload(
                                    monitor.watch_team_id,
                                    view_mode=monitor.watch_view,
                                    focus_drone_id=monitor.watch_drone_id,
                                    last_code_hashes=monitor.last_code_hashes,
                                    width=960,
                                    height=540,
                                    quality=82,
                                )
                                if monitor.closed or ws.closed:
                                    break
                                if detail is not None:
                                    await asyncio.wait_for(
                                        ws.send_json({"type": "host_team_detail", "data": detail}),
                                        timeout=3.0,
                                    )
                                last_detail_ts = time.monotonic()

                    next_wait = 0.22 if (monitor.watch_team_id and not monitor.paused) else 0.9
                    monitor.wakeup.clear()
                    try:
                        await asyncio.wait_for(monitor.wakeup.wait(), timeout=next_wait)
                    except asyncio.TimeoutError:
                        pass
            except asyncio.CancelledError:
                pass
            except Exception:
                monitor.closed = True

        push_task = asyncio.create_task(_push_loop())
        try:
            async for msg in ws:
                if msg.type == WSMsgType.TEXT:
                    try:
                        data = json.loads(msg.data)
                    except Exception:
                        continue
                    if not isinstance(data, dict):
                        continue
                    mtype = data.get("type")
                    if mtype == "ping":
                        await ws.send_json({
                            "type": "pong",
                            "ts": data.get("ts"),
                            "server_time": round(time.time(), 3),
                        })
                    elif mtype == "set_options":
                        if "include_thumbs" in data:
                            monitor.include_thumbs = bool(data["include_thumbs"])
                        if "thumb_view" in data and data["thumb_view"] in ("third_person", "top_down"):
                            monitor.thumb_view = data["thumb_view"]
                        if "paused" in data:
                            monitor.paused = bool(data["paused"])
                        if "watch_team_id" in data:
                            new_tid = str(data["watch_team_id"]).strip() if data["watch_team_id"] else None
                            if new_tid != monitor.watch_team_id:
                                monitor.watch_team_id = new_tid
                                monitor.last_code_hashes.clear()
                        if "watch_view" in data and data["watch_view"] in VALID_VIEW_MODES and data["watch_view"] != "lidar":
                            monitor.watch_view = data["watch_view"]
                        if "watch_drone_id" in data:
                            monitor.watch_drone_id = str(data["watch_drone_id"]).strip() if data["watch_drone_id"] else None
                        if data.get("force_code_sync"):
                            monitor.last_code_hashes.clear()
                        monitor.trigger(overview=True, detail=bool(monitor.watch_team_id))
                    elif mtype == "refresh":
                        monitor.last_code_hashes.clear()
                        monitor.trigger(overview=True, detail=bool(monitor.watch_team_id))
                elif msg.type == WSMsgType.ERROR:
                    break
        finally:
            monitor.closed = True
            monitor.wakeup.set()
            rm.host_monitors.discard(monitor)
            push_task.cancel()
            try:
                await push_task
            except (asyncio.CancelledError, Exception):
                pass
            await monitor.close()
        return ws

    async def host_final_load(req: web.Request) -> web.Response:
        host = _require_host(req)
        body = await _read_json(req)
        raw_ids = body.get("team_ids")
        if not isinstance(raw_ids, list):
            return web.json_response({"error": "team_ids must be a list"}, status=400)
        try:
            arena = await rm.run_in_gl(rm.load_final_arena, raw_ids)
            db.add_audit_log(host["username"], "final_arena_load", f"Loaded teams: {arena.participating_teams}")
            tel = await rm.run_in_gl(arena.session.get_telemetry, True)
            arena.broadcast_event("status_changed", {"status": arena.session.status, "participating_teams": arena.participating_teams})
            await rm.broadcast_room_now("final_arena")
            rm.notify_host_monitors()
            return web.json_response({
                "ok": True,
                "participating_teams": arena.participating_teams,
                "telemetry": tel,
            })
        except ValueError as exc:
            return web.json_response({"error": str(exc)}, status=400)

    async def host_final_control(req: web.Request) -> web.Response:
        host = _require_host(req)
        body = await _read_json(req)
        action = str(body.get("action", ""))
        status_code, payload = await _execute_room_action("final_arena", action, host, audit_prefix="final_arena")
        return web.json_response(payload, status=status_code)

    async def host_reset_leaderboard(req: web.Request) -> web.Response:
        host = _require_host(req)
        db.clear_results()
        db.add_audit_log(host["username"], "reset_leaderboard", "Cleared competition leaderboard")
        rm.notify_host_monitors()
        return web.json_response({"ok": True})

    # ------------------------------------------------------------------
    # LEADERBOARD & COMPETITION INFO
    # ------------------------------------------------------------------
    async def leaderboard_ep(req: web.Request) -> web.Response:
        track = req.query.get("track") or None
        mode = req.query.get("mode", "team")
        if mode not in ("team", "individual", "overall"):
            mode = "team"
        final_only = req.query.get("final_only", "false").lower() == "true"
        rows = db.get_leaderboard(track=track, mode=mode, final_only=final_only)
        return web.json_response({
            "leaderboard": rows,
            "competition": rm.settings.to_dict(),
            "mode": mode,
            "track": track or "all",
        })

    # ------------------------------------------------------------------
    # FRONTEND STATIC FILES
    # ------------------------------------------------------------------
    async def _frontend_file(filename: str, content_type: Optional[str] = None) -> web.StreamResponse:
        fpath = os.path.join(FRONTEND_DIR, filename)
        if os.path.isfile(fpath):
            headers = {"Content-Type": content_type} if content_type else None
            return web.FileResponse(fpath, headers=headers)
        return web.Response(status=404, text="Not found")

    async def index_page(_req: web.Request) -> web.StreamResponse:
        index_path = os.path.join(FRONTEND_DIR, "index.html")
        if os.path.exists(index_path):
            return web.FileResponse(index_path)
        return web.Response(text="Frontend not built yet", status=404)

    async def favicon(_req: web.Request) -> web.StreamResponse:
        ico_path = os.path.join(FRONTEND_DIR, "favicon.ico")
        if os.path.exists(ico_path):
            return web.FileResponse(ico_path)
        svg_path = os.path.join(FRONTEND_DIR, "icon.svg")
        if os.path.exists(svg_path):
            return web.FileResponse(svg_path, headers={"Content-Type": "image/svg+xml"})
        return web.Response(status=204)

    # Routes
    app.router.add_get("/api/health", health)
    app.router.add_get("/api/server/info", server_info)
    app.router.add_post("/api/auth/register", register)
    app.router.add_post("/api/auth/login", login)
    app.router.add_post("/api/auth/logout", logout)
    app.router.add_get("/api/auth/me", auth_me)

    app.router.add_post("/api/teams/create", team_create)
    app.router.add_post("/api/teams/join", team_join)
    app.router.add_post("/api/teams/leave", team_leave)
    app.router.add_get("/api/teams/mine", team_mine)
    app.router.add_post("/api/team/submission", team_submission)

    app.router.add_get("/api/catalog", get_catalog)
    app.router.add_get("/api/examples", get_examples)
    app.router.add_post("/api/drones/validate", validate_drone_ep)
    app.router.add_post("/api/drones/standard-wiring", standard_wiring_ep)
    app.router.add_get("/api/team/drones", team_drones_get)
    app.router.add_post("/api/team/drones", team_drones_save)
    app.router.add_delete("/api/team/drones/{drone_id}", team_drones_delete)
    app.router.add_post("/api/code/validate", code_validate)

    app.router.add_post("/api/sim/camera/orbit", sim_camera)
    app.router.add_post("/api/sim/replay/seek", sim_replay_seek)
    app.router.add_get("/api/sim/state", sim_state)
    app.router.add_post("/api/sim/{action}", sim_control)
    app.router.add_get("/ws/room/{room_id}", ws_room)

    app.router.add_get("/api/host/overview", host_overview)
    app.router.add_get("/api/host/settings", host_settings_get)
    app.router.add_post("/api/host/settings", host_settings_update)
    app.router.add_post("/api/host/room/{team_id}/control", host_room_control)
    app.router.add_post("/api/host/room/{team_id}/submission", host_room_submission)
    app.router.add_get("/api/host/room/{team_id}/inspect", host_room_inspect)
    app.router.add_get("/ws/host/monitor", ws_host_monitor)
    app.router.add_post("/api/host/final-arena/load", host_final_load)
    app.router.add_post("/api/host/final-arena/control", host_final_control)
    app.router.add_post("/api/host/reset-leaderboard", host_reset_leaderboard)

    app.router.add_get("/api/leaderboard", leaderboard_ep)

    app.router.add_get("/", index_page)
    app.router.add_get("/index.html", index_page)
    app.router.add_get("/favicon.ico", favicon)
    def _make_frontend_handler(filename: str, content_type: Optional[str] = None):
        async def _handler(_req: web.Request) -> web.StreamResponse:
            return await _frontend_file(filename, content_type)
        return _handler

    for fname, ctype in (
        ("manifest.json", "application/manifest+json"),
        ("sw.js", "application/javascript"),
        ("app-config.json", "application/json"),
        ("icon.svg", "image/svg+xml"),
        ("icon-192.png", "image/png"),
        ("icon-512.png", "image/png"),
        ("apple-touch-icon.png", "image/png"),
    ):
        app.router.add_get(f"/{fname}", _make_frontend_handler(fname, ctype))

    if os.path.isdir(FRONTEND_DIR):
        # Root-mounted asset directories match Firebase Hosting / static CDN layout identically
        for sub in ("css", "js", "vendor"):
            sub_dir = os.path.join(FRONTEND_DIR, sub)
            if os.path.isdir(sub_dir):
                app.router.add_static(f"/{sub}", sub_dir, show_index=False, follow_symlinks=False)
        # Keep /static alias for backwards compatibility
        app.router.add_static("/static", FRONTEND_DIR, show_index=False, follow_symlinks=False)

    return app
