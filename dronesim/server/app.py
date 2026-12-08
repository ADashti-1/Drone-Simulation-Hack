"""Authoritative aiohttp HTTP + WebSocket Server for Multiplayer Drone Hackathon Platform."""

from __future__ import annotations

import os
from typing import Any, Dict, List, Optional

from aiohttp import WSMsgType, web

from ..autonomy.runner import validate_participant_code
from ..competition.database import HackathonDatabase
from ..hardware.catalog import serialize_catalog
from ..hardware.config import DroneConfig, build_standard_wiring
from ..hardware.validator import validate_drone_config
from .room_manager import ConnectedClient, RoomManager

FRONTEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "frontend"))


def _get_token(request: web.Request) -> str:
    auth = request.headers.get("Authorization", "")
    if auth.startswith("Bearer "):
        return auth[7:].strip()
    return request.query.get("token", "").strip()


def _require_user(request: web.Request) -> Dict[str, Any]:
    db: HackathonDatabase = request.app["db"]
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


def create_app(db_path: str = "data/hackathon.db", enable_camera_render: bool = True) -> web.Application:
    app = web.Application(client_max_size=4 * 1024 * 1024)
    db = HackathonDatabase(db_path)
    db.ensure_default_host("host", "host123")
    rm = RoomManager(db, enable_camera_render=enable_camera_render)
    app["db"] = db
    app["rm"] = rm

    async def on_startup(_app: web.Application) -> None:
        rm.start_background_loop()

    async def on_cleanup(_app: web.Application) -> None:
        await rm.stop_background_loop()

    app.on_startup.append(on_startup)
    app.on_cleanup.append(on_cleanup)

    # ------------------------------------------------------------------
    # HEALTH & AUTH
    # ------------------------------------------------------------------
    async def health(_req: web.Request) -> web.Response:
        return web.json_response({"status": "ok", "track": rm.settings.track})

    async def register(req: web.Request) -> web.Response:
        body = await req.json()
        username = str(body.get("username", "")).strip()
        password = str(body.get("password", ""))
        if len(password) < 3:
            return web.json_response({"error": "Password must be at least 3 characters"}, status=400)
        try:
            # Public registration is strictly participant role; host is provisioned administratively
            db.create_user(username, password, role="participant")
            auth_info = db.authenticate(username, password)
            db.add_audit_log(username, "register", "New participant registered")
            return web.json_response(auth_info)
        except ValueError as exc:
            return web.json_response({"error": str(exc)}, status=400)

    async def login(req: web.Request) -> web.Response:
        body = await req.json()
        auth_info = db.authenticate(str(body.get("username", "")), str(body.get("password", "")))
        if not auth_info:
            return web.json_response({"error": "Invalid username or password"}, status=401)
        team = db.get_team(auth_info["team_id"]) if auth_info.get("team_id") else None
        auth_info["team"] = team
        return web.json_response(auth_info)

    async def auth_me(req: web.Request) -> web.Response:
        user = _require_user(req)
        team = db.get_team(user["team_id"]) if user.get("team_id") else None
        return web.json_response({**user, "team": team})

    # ------------------------------------------------------------------
    # TEAMS (CREATE / JOIN / LEAVE / VIEW)
    # ------------------------------------------------------------------
    async def team_create(req: web.Request) -> web.Response:
        user = _require_user(req)
        body = await req.json()
        try:
            team = db.create_team(str(body.get("name", "")), user["user_id"])
            rm.ensure_team_has_default_drone(team["team_id"])
            db.add_audit_log(user["username"], "team_create", f"Created team {team['name']}", team["team_id"])
            return web.json_response({"team": team})
        except ValueError as exc:
            return web.json_response({"error": str(exc)}, status=400)

    async def team_join(req: web.Request) -> web.Response:
        user = _require_user(req)
        body = await req.json()
        try:
            team = db.join_team(user["user_id"], str(body.get("invite_code", "")), rm.settings.max_team_size)
            db.add_audit_log(user["username"], "team_join", f"Joined team {team['name']}", team["team_id"])
            return web.json_response({"team": team})
        except ValueError as exc:
            return web.json_response({"error": str(exc)}, status=400)

    async def team_leave(req: web.Request) -> web.Response:
        user = _require_user(req)
        old_tid = user.get("team_id")
        db.leave_team(user["user_id"])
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
                "viewers": [c.username for c in rm.rooms[tid].clients],
            }
        return web.json_response({"team": team, "drones": drones, "room": room_info})

    # ------------------------------------------------------------------
    # HARDWARE CATALOG, DRONE BUILDER, VALIDATION, EXAMPLES
    # ------------------------------------------------------------------
    async def get_catalog(_req: web.Request) -> web.Response:
        return web.json_response({"catalog": serialize_catalog(), "competition": rm.settings.to_dict()})

    async def get_examples(_req: web.Request) -> web.Response:
        return web.json_response({"examples": rm.examples})

    async def validate_drone_ep(req: web.Request) -> web.Response:
        body = await req.json()
        dcfg = DroneConfig.from_dict(body.get("config", body))
        rep = validate_drone_config(dcfg, restrictions=rm.settings.to_hardware_restrictions())
        return web.json_response(rep.to_dict())

    async def standard_wiring_ep(req: web.Request) -> web.Response:
        """Returns recommended wiring harness connections for the user to inspect/apply explicitly."""
        body = await req.json()
        dcfg = DroneConfig.from_dict(body.get("config", body))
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
        body = await req.json()
        dcfg = DroneConfig.from_dict(body["config"])
        code = str(body.get("code", ""))
        existing = db.get_team_drones(tid)
        existing_ids = {d["drone_id"] for d in existing}
        if dcfg.drone_id not in existing_ids and len(existing) >= rm.settings.max_drones_per_team:
            return web.json_response(
                {"error": f"Max {rm.settings.max_drones_per_team} drones per team allowed."}, status=400
            )
        if not code.strip():
            # Preserve existing code if omitted
            for item in existing:
                if item["drone_id"] == dcfg.drone_id:
                    code = item["code"]
                    break
        if not code.strip():
            code = rm.examples.get("01_basic_stabilization.py", "def step(drone):\n    pass\n")

        db.save_team_drone(tid, dcfg.drone_id, dcfg.to_dict(), code)
        rep = validate_drone_config(dcfg, restrictions=rm.settings.to_hardware_restrictions())
        code_violations = validate_participant_code(code, rm.settings.permitted_libraries)
        # Rebuild idle room on GL thread so new drone hardware/code takes effect immediately
        if tid in rm.rooms and rm.rooms[tid].session.status != "running":
            await rm.run_in_gl(rm.get_or_create_team_room, tid, True)
        db.add_audit_log(user["username"], "save_drone", f"Saved drone {dcfg.drone_id} (valid={rep.valid})", tid)
        return web.json_response({"ok": True, "validation": rep.to_dict(), "code_violations": code_violations})

    async def team_drones_delete(req: web.Request) -> web.Response:
        user = _require_user(req)
        tid = _require_team(user)
        did = req.match_info["drone_id"]
        existing = db.get_team_drones(tid)
        if len(existing) <= 1:
            return web.json_response({"error": "Team must keep at least one configured drone."}, status=400)
        db.delete_team_drone(tid, did)
        if tid in rm.rooms and rm.rooms[tid].session.status != "running":
            await rm.run_in_gl(rm.get_or_create_team_room, tid, True)
        return web.json_response({"ok": True})

    async def code_validate(req: web.Request) -> web.Response:
        _require_user(req)
        body = await req.json()
        violations = validate_participant_code(str(body.get("code", "")), rm.settings.permitted_libraries)
        return web.json_response({"valid": len(violations) == 0, "violations": violations})

    # ------------------------------------------------------------------
    # TEAM ROOM SIMULATION CONTROLS (ISOLATED PER TEAM)
    # ------------------------------------------------------------------
    async def sim_control(req: web.Request) -> web.Response:
        user = _require_user(req)
        tid = _require_team(user)
        action = req.match_info["action"]
        room = await rm.run_in_gl(rm.get_or_create_team_room, tid, action == "reset")

        if action == "start":
            # Always rebuild from latest saved team drones & scripts when idle/completed/stopped/error
            if room.session.status in ("idle", "completed", "stopped", "error"):
                room = await rm.run_in_gl(rm.get_or_create_team_room, tid, True)
            room.result_recorded = False
            ok, msg = await rm.run_in_gl(room.session.start, True)
            db.add_audit_log(user["username"], "sim_start", msg, tid)
            return web.json_response({"ok": ok, "message": msg, "status": room.session.status}, status=200 if ok else 400)
        elif action == "pause":
            room.session.pause()
        elif action == "resume":
            room.session.resume()
        elif action == "stop":
            room.session.stop()
            rm.record_room_result_if_needed(room, actor_user=user)
        elif action == "reset":
            room.result_recorded = False
            await rm.run_in_gl(room.session.reset, rm.settings)
        else:
            return web.json_response({"error": f"Unknown action: {action}"}, status=400)
        return web.json_response({"ok": True, "status": room.session.status})

    async def sim_camera(req: web.Request) -> web.Response:
        user = _require_user(req)
        body = await req.json()
        room_id = body.get("room_id") or user.get("team_id")
        if room_id != user.get("team_id") and user["role"] != "host":
            return web.json_response({"error": "Access denied to another team's simulation"}, status=403)
        room = rm.get_room_by_id(room_id)
        if not room:
            return web.json_response({"error": "Room not found"}, status=404)
        room.session.set_orbit_camera(
            azimuth=float(body.get("azimuth", room.session.orbit_azimuth)),
            elevation=float(body.get("elevation", room.session.orbit_elevation)),
            distance=float(body.get("distance", room.session.orbit_distance)),
            focus_drone_id=body.get("focus_drone_id"),
        )
        return web.json_response({"ok": True})

    async def sim_replay_seek(req: web.Request) -> web.Response:
        user = _require_user(req)
        body = await req.json()
        room_id = body.get("room_id") or user.get("team_id")
        if room_id != user.get("team_id") and user["role"] != "host":
            return web.json_response({"error": "Access denied"}, status=403)
        room = rm.get_room_by_id(room_id)
        if not room:
            return web.json_response({"error": "Room not found"}, status=404)
        ok = room.session.seek_replay(int(body.get("frame_index", 0)))
        return web.json_response({"ok": ok, "replay_index": room.session.replay_index})

    async def sim_state(req: web.Request) -> web.Response:
        user = _require_user(req)
        tid = _require_team(user)
        room = await rm.run_in_gl(rm.get_or_create_team_room, tid, False)
        return web.json_response({
            "telemetry": room.session.get_telemetry(include_privileged_host_info=False),
            "viewers": [c.username for c in room.clients],
        })

    # ------------------------------------------------------------------
    # WEBSOCKET LIVE MULTIPLAYER STREAM (SINGLE AUTHORITATIVE SESSION)
    # ------------------------------------------------------------------
    async def ws_room(req: web.Request) -> web.WebSocketResponse:
        room_id = req.match_info["room_id"]
        user = db.get_user_by_token(_get_token(req))
        if not user:
            raise web.HTTPUnauthorized(text="Invalid token")

        # Strict isolation check: participants may ONLY subscribe to their own team room or final_arena spectator
        if room_id != "final_arena" and user["role"] != "host" and user.get("team_id") != room_id:
            raise web.HTTPForbidden(text="Cannot access another team's private simulation room")

        if room_id == "final_arena":
            if rm.final_arena is None:
                raise web.HTTPNotFound(text="Main Competition Final Arena is not active yet")
            room = rm.final_arena
        else:
            room = await rm.run_in_gl(rm.get_or_create_team_room, room_id, False)

        ws = web.WebSocketResponse(heartbeat=20.0)
        await ws.prepare(req)

        client = ConnectedClient(
            ws=ws,
            user_id=user["user_id"],
            username=user["username"],
            role=user["role"],
            view_mode=req.query.get("view", "third_person"),
        )
        room.clients.add(client)

        # Send immediate initial frame so UI shows live 3D lab immediately even when idle
        init_frame = None
        if rm.enable_camera_render and client.view_mode != "lidar":
            init_frame = await rm.run_in_gl(room.session.render_view_jpeg_b64, client.view_mode, 640, 380)
        await ws.send_json({
            "type": "sim_frame",
            "room_id": room.room_id,
            "is_final_arena": room.is_final_arena,
            "view_mode": client.view_mode,
            "frame_b64": init_frame,
            "telemetry": room.session.get_telemetry(include_privileged_host_info=(user["role"] == "host")),
            "viewers": [c.username for c in room.clients],
        })

        try:
            async for msg in ws:
                if msg.type == WSMsgType.TEXT:
                    data = msg.json()
                    mtype = data.get("type")
                    if mtype == "set_view":
                        vm = str(data.get("view_mode", "third_person"))
                        if vm in ("third_person", "drone_fpv", "top_down", "lidar"):
                            client.view_mode = vm
                    elif mtype == "orbit":
                        room.session.set_orbit_camera(
                            azimuth=float(data.get("azimuth", room.session.orbit_azimuth)),
                            elevation=float(data.get("elevation", room.session.orbit_elevation)),
                            distance=float(data.get("distance", room.session.orbit_distance)),
                            focus_drone_id=data.get("focus_drone_id"),
                        )
        finally:
            room.clients.discard(client)
        return ws

    # ------------------------------------------------------------------
    # HOST-ONLY CONTROL PANEL ENDPOINTS
    # ------------------------------------------------------------------
    async def host_overview(req: web.Request) -> web.Response:
        _require_host(req)
        teams = db.list_teams()
        users = db.list_users()
        rooms_summary = []
        for t in teams:
            tid = t["team_id"]
            drones = db.get_team_drones(tid)
            room = rm.rooms.get(tid)
            tel = room.session.get_telemetry(include_privileged_host_info=True) if room else None
            rooms_summary.append({
                "team": t,
                "drone_count": len(drones),
                "drones": [{"drone_id": d["drone_id"], "name": d["config"].get("name"), "frame_id": d["config"].get("frame_id"), "gripper_id": d["config"].get("gripper_id")} for d in drones],
                "sim_status": room.session.status if room else "inactive",
                "sim_time": tel["sim_time"] if tel else 0.0,
                "score": tel["score"] if tel else None,
                "viewers": [c.username for c in room.clients] if room else [],
                "crashes": tel["score"].get("crashes", 0) if tel and tel.get("score") else 0,
            })
        final_info = None
        if rm.final_arena:
            ftel = rm.final_arena.session.get_telemetry(include_privileged_host_info=True)
            final_info = {
                "status": rm.final_arena.session.status,
                "participating_teams": rm.final_arena.participating_teams,
                "sim_time": ftel["sim_time"],
                "score": ftel["score"],
                "drones": list(ftel["drones"].keys()),
            }
        return web.json_response({
            "settings": rm.settings.to_dict(),
            "teams_count": len(teams),
            "users_count": len(users),
            "users": users,
            "rooms": rooms_summary,
            "final_arena": final_info,
            "audit_logs": db.get_audit_logs(50),
        })

    async def host_settings_get(req: web.Request) -> web.Response:
        _require_host(req)
        return web.json_response({"settings": rm.settings.to_dict()})

    async def host_settings_update(req: web.Request) -> web.Response:
        host = _require_host(req)
        body = await req.json()
        updated = await rm.run_in_gl(rm.update_settings, body, host["username"])
        return web.json_response({"ok": True, "settings": updated.to_dict()})

    async def host_room_control(req: web.Request) -> web.Response:
        host = _require_host(req)
        tid = req.match_info["team_id"]
        body = await req.json()
        action = str(body.get("action", ""))
        room = await rm.run_in_gl(rm.get_or_create_team_room, tid, action == "reset")
        if action == "start":
            if room.session.status in ("idle", "completed", "stopped", "error"):
                room = await rm.run_in_gl(rm.get_or_create_team_room, tid, True)
            room.result_recorded = False
            ok, msg = await rm.run_in_gl(room.session.start, True)
            db.add_audit_log(host["username"], "host_start_room", msg, tid)
            return web.json_response({"ok": ok, "message": msg, "status": room.session.status}, status=200 if ok else 400)
        elif action == "pause":
            room.session.pause()
        elif action == "resume":
            room.session.resume()
        elif action == "stop":
            room.session.stop()
            rm.record_room_result_if_needed(room, actor_user=host)
        elif action == "reset":
            room.result_recorded = False
            await rm.run_in_gl(room.session.reset, rm.settings)
        else:
            return web.json_response({"error": f"Unknown action: {action}"}, status=400)
        db.add_audit_log(host["username"], f"host_{action}_room", f"Action={action}", tid)
        return web.json_response({"ok": True, "status": room.session.status})

    async def host_room_inspect(req: web.Request) -> web.Response:
        _require_host(req)
        tid = req.match_info["team_id"]
        team = db.get_team(tid)
        if not team:
            return web.json_response({"error": "Team not found"}, status=404)
        drones = db.get_team_drones(tid)
        room = await rm.run_in_gl(rm.get_or_create_team_room, tid, False)
        frame_b64 = await rm.run_in_gl(room.session.render_view_jpeg_b64, "third_person", 480, 280) if rm.enable_camera_render else None
        return web.json_response({
            "team": team,
            "drones": drones,
            "telemetry": room.session.get_telemetry(include_privileged_host_info=True),
            "preview_b64": frame_b64,
        })

    async def host_final_load(req: web.Request) -> web.Response:
        host = _require_host(req)
        body = await req.json()
        team_ids = list(body.get("team_ids", []))
        try:
            arena = await rm.run_in_gl(rm.load_final_arena, team_ids)
            db.add_audit_log(host["username"], "final_arena_load", f"Loaded teams: {team_ids}")
            return web.json_response({
                "ok": True,
                "participating_teams": arena.participating_teams,
                "telemetry": arena.session.get_telemetry(include_privileged_host_info=True),
            })
        except ValueError as exc:
            return web.json_response({"error": str(exc)}, status=400)

    async def host_final_control(req: web.Request) -> web.Response:
        host = _require_host(req)
        if rm.final_arena is None:
            return web.json_response({"error": "Load one or more teams into the Final Arena first."}, status=400)
        body = await req.json()
        action = str(body.get("action", ""))
        arena = rm.final_arena
        if action == "start":
            arena.result_recorded = False
            ok, msg = await rm.run_in_gl(arena.session.start, True)
            db.add_audit_log(host["username"], "final_arena_start", msg)
            return web.json_response({"ok": ok, "message": msg, "status": arena.session.status}, status=200 if ok else 400)
        elif action == "pause":
            arena.session.pause()
        elif action == "resume":
            arena.session.resume()
        elif action == "stop":
            arena.session.stop()
            rm.record_room_result_if_needed(arena, actor_user=host)
        elif action == "reset":
            arena.result_recorded = False
            await rm.run_in_gl(arena.session.reset, rm.settings)
        else:
            return web.json_response({"error": f"Unknown action: {action}"}, status=400)
        return web.json_response({"ok": True, "status": arena.session.status})

    async def host_reset_leaderboard(req: web.Request) -> web.Response:
        host = _require_host(req)
        db.clear_results()
        db.add_audit_log(host["username"], "reset_leaderboard", "Cleared competition leaderboard")
        return web.json_response({"ok": True})

    # ------------------------------------------------------------------
    # LEADERBOARD & COMPETITION INFO
    # ------------------------------------------------------------------
    async def leaderboard_ep(req: web.Request) -> web.Response:
        track = req.query.get("track") or None
        mode = req.query.get("mode", "team")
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
    async def index_page(_req: web.Request) -> web.StreamResponse:
        index_path = os.path.join(FRONTEND_DIR, "index.html")
        if os.path.exists(index_path):
            return web.FileResponse(index_path)
        return web.Response(text="Frontend not built yet", status=404)

    # Routes
    app.router.add_get("/api/health", health)
    app.router.add_post("/api/auth/register", register)
    app.router.add_post("/api/auth/login", login)
    app.router.add_get("/api/auth/me", auth_me)

    app.router.add_post("/api/teams/create", team_create)
    app.router.add_post("/api/teams/join", team_join)
    app.router.add_post("/api/teams/leave", team_leave)
    app.router.add_get("/api/teams/mine", team_mine)

    app.router.add_get("/api/catalog", get_catalog)
    app.router.add_get("/api/examples", get_examples)
    app.router.add_post("/api/drones/validate", validate_drone_ep)
    app.router.add_post("/api/drones/standard-wiring", standard_wiring_ep)
    app.router.add_get("/api/team/drones", team_drones_get)
    app.router.add_post("/api/team/drones", team_drones_save)
    app.router.add_delete("/api/team/drones/{drone_id}", team_drones_delete)
    app.router.add_post("/api/code/validate", code_validate)

    app.router.add_post("/api/sim/{action}", sim_control)
    app.router.add_post("/api/sim/camera/orbit", sim_camera)
    app.router.add_post("/api/sim/replay/seek", sim_replay_seek)
    app.router.add_get("/api/sim/state", sim_state)
    app.router.add_get("/ws/room/{room_id}", ws_room)

    app.router.add_get("/api/host/overview", host_overview)
    app.router.add_get("/api/host/settings", host_settings_get)
    app.router.add_post("/api/host/settings", host_settings_update)
    app.router.add_post("/api/host/room/{team_id}/control", host_room_control)
    app.router.add_get("/api/host/room/{team_id}/inspect", host_room_inspect)
    app.router.add_post("/api/host/final-arena/load", host_final_load)
    app.router.add_post("/api/host/final-arena/control", host_final_control)
    app.router.add_post("/api/host/reset-leaderboard", host_reset_leaderboard)

    app.router.add_get("/api/leaderboard", leaderboard_ep)

    app.router.add_get("/", index_page)
    if os.path.isdir(FRONTEND_DIR):
        app.router.add_static("/static", FRONTEND_DIR, show_index=False)

    return app
