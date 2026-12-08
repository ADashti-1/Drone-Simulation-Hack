"""Authoritative multiplayer room manager: isolated private team rooms + Main Competition Final Arena."""

from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
import os
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Set, Tuple

from aiohttp import web

from ..competition.database import HackathonDatabase
from ..competition.settings import CompetitionSettings
from ..engine.session import SimulationSession
from ..hardware.config import (
    DroneConfig,
    create_default_track_a_drone,
    create_default_track_b_drone,
)

EXAMPLES_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "examples"))


def load_example_scripts() -> Dict[str, str]:
    scripts: Dict[str, str] = {}
    if os.path.isdir(EXAMPLES_DIR):
        for fname in sorted(os.listdir(EXAMPLES_DIR)):
            if fname.endswith(".py"):
                with open(os.path.join(EXAMPLES_DIR, fname), "r", encoding="utf-8") as f:
                    scripts[fname] = f.read()
    return scripts


@dataclass(eq=False)
class ConnectedClient:
    ws: web.WebSocketResponse
    user_id: str
    username: str
    role: str
    view_mode: str = "third_person"


class ManagedRoom:
    """Wraps one authoritative SimulationSession and all subscribed WebSocket clients."""

    def __init__(self, room_id: str, team_id: str, session: SimulationSession, is_final_arena: bool = False) -> None:
        self.room_id = room_id
        self.team_id = team_id
        self.session = session
        self.is_final_arena = is_final_arena
        self.clients: Set[ConnectedClient] = set()
        self.result_recorded: bool = False
        self.participating_teams: List[str] = [team_id] if team_id else []
        self.last_active_ts: float = time.time()


class RoomManager:
    """Coordinates all private team rooms, the Main Competition Final Arena,
    competition settings, and the authoritative physics/render broadcast loop.
    """

    def __init__(self, db: HackathonDatabase, enable_camera_render: bool = True) -> None:
        self.db = db
        self.enable_camera_render = enable_camera_render
        saved_settings = db.load_competition_settings("comp_default")
        self.settings = CompetitionSettings.from_dict(saved_settings) if saved_settings else CompetitionSettings()
        self.db.save_competition_settings(self.settings.competition_id, self.settings.to_dict())

        self.rooms: Dict[str, ManagedRoom] = {}  # team_id -> ManagedRoom
        self.final_arena: Optional[ManagedRoom] = None
        self.examples = load_example_scripts()
        self._bg_task: Optional[asyncio.Task] = None
        self._running = False

    async def run_in_gl(self, fn, *args):
        """Execute MuJoCo/GLFW OpenGL operations strictly on the OS main thread (GLFW Win32 requirement)."""
        return fn(*args)

    def start_background_loop(self) -> None:
        if not self._running:
            self._running = True
            self._bg_task = asyncio.create_task(self._tick_loop())

    async def stop_background_loop(self) -> None:
        self._running = False
        if self._bg_task:
            self._bg_task.cancel()
            try:
                await self._bg_task
            except asyncio.CancelledError:
                pass
            self._bg_task = None
        for r in list(self.rooms.values()):
            await self.run_in_gl(r.session.close)
        self.rooms.clear()
        if self.final_arena:
            await self.run_in_gl(self.final_arena.session.close)
            self.final_arena = None

    def ensure_team_has_default_drone(self, team_id: str) -> List[Dict[str, Any]]:
        drones = self.db.get_team_drones(team_id)
        if drones:
            return drones
        if self.settings.track == "track_b":
            dcfg = create_default_track_b_drone("drone_1", "Strider-7 Retriever")
            code = self.examples.get("06_track_b_autonomous_retrieval.py", "def step(drone):\n    pass\n")
        else:
            dcfg = create_default_track_a_drone("drone_1", "Vortex-5 Navigator")
            code = self.examples.get("04_track_a_autonomous_hoops.py", "def step(drone):\n    pass\n")
        self.db.save_team_drone(team_id, dcfg.drone_id, dcfg.to_dict(), code)
        return self.db.get_team_drones(team_id)

    def get_or_create_team_room(self, team_id: str, rebuild: bool = False) -> ManagedRoom:
        if team_id in self.rooms and not rebuild:
            return self.rooms[team_id]

        old_clients: Set[ConnectedClient] = set()
        if team_id in self.rooms:
            old_clients = set(self.rooms[team_id].clients)
            self.rooms[team_id].session.close()

        stored = self.ensure_team_has_default_drone(team_id)
        configs = [DroneConfig.from_dict(item["config"]) for item in stored]
        scripts = {item["drone_id"]: item["code"] for item in stored}

        sess = SimulationSession(
            session_id=f"room_{team_id}",
            team_id=team_id,
            drone_configs=configs,
            drone_scripts=scripts,
            settings=self.settings,
            is_final_arena=False,
            enable_camera_render=self.enable_camera_render,
        )
        room = ManagedRoom(room_id=team_id, team_id=team_id, session=sess, is_final_arena=False)
        room.clients = old_clients
        self.rooms[team_id] = room
        return room

    def load_final_arena(self, team_ids: List[str]) -> ManagedRoom:
        """Host loads 1 (sequential demo) or multiple teams (simultaneous competition) into Main Competition Arena."""
        if not team_ids:
            raise ValueError("Select at least one team to load into the Main Competition Final Arena.")

        old_clients: Set[ConnectedClient] = set()
        if self.final_arena:
            old_clients = set(self.final_arena.clients)
            self.final_arena.session.close()

        all_configs: List[DroneConfig] = []
        all_scripts: Dict[str, str] = {}
        palette = ["#00d4ff", "#ff9f1c", "#2ec4b6", "#ff4d6d", "#a855f7", "#eab308"]

        for t_idx, tid in enumerate(team_ids):
            team = self.db.get_team(tid)
            tname = team["name"] if team else tid
            stored = self.ensure_team_has_default_drone(tid)
            for item in stored[: self.settings.max_drones_per_team]:
                dcfg = DroneConfig.from_dict(item["config"])
                # Namespace drone_id uniquely across teams in shared arena
                unique_did = f"{tid}__{dcfg.drone_id}"
                dcfg.drone_id = unique_did
                dcfg.name = f"[{tname}] {dcfg.name}"
                dcfg.color_hex = palette[t_idx % len(palette)]
                all_configs.append(dcfg)
                all_scripts[unique_did] = item["code"]

        sess = SimulationSession(
            session_id="final_arena",
            team_id=team_ids[0] if len(team_ids) == 1 else "multi_team",
            drone_configs=all_configs,
            drone_scripts=all_scripts,
            settings=self.settings,
            is_final_arena=True,
            enable_camera_render=self.enable_camera_render,
        )
        arena = ManagedRoom(room_id="final_arena", team_id=sess.team_id, session=sess, is_final_arena=True)
        arena.participating_teams = list(team_ids)
        arena.clients = old_clients
        self.final_arena = arena
        return arena

    def update_settings(self, new_settings_dict: Dict[str, Any], actor: str) -> CompetitionSettings:
        merged = self.settings.to_dict()
        merged.update(new_settings_dict)
        self.settings = CompetitionSettings.from_dict(merged)
        self.db.save_competition_settings(self.settings.competition_id, self.settings.to_dict())
        self.db.add_audit_log(actor, "update_settings", f"Track={self.settings.track}, duration={self.settings.duration_s}s, seed={self.settings.seed}")
        # Reset idle rooms so they pick up new track/settings on next run
        for tid, room in list(self.rooms.items()):
            if room.session.status in ("idle", "completed", "stopped"):
                room.session.reset(self.settings)
                room.result_recorded = False
        if self.final_arena and self.final_arena.session.status in ("idle", "completed", "stopped"):
            self.final_arena.session.reset(self.settings)
            self.final_arena.result_recorded = False
        return self.settings

    def record_room_result_if_needed(self, room: ManagedRoom, actor_user: Optional[Dict[str, Any]] = None) -> None:
        if room.result_recorded or room.session.scorer is None or room.session.sim_time < 0.2:
            return
        st = room.session.scorer.state
        rank_metric = room.session.scorer.compute_rank_metric()
        for tid in room.participating_teams:
            team = self.db.get_team(tid)
            tname = team["name"] if team else tid
            self.db.record_result({
                "competition_id": self.settings.competition_id,
                "team_id": tid,
                "team_name": tname,
                "user_id": actor_user["user_id"] if actor_user else None,
                "username": actor_user["username"] if actor_user else None,
                "track": st.track,
                "is_final_arena": room.is_final_arena,
                "score": st.total_score,
                "rank_metric": rank_metric,
                "hoops_completed": st.hoops_completed,
                "hoops_total": st.hoops_total,
                "objects_discovered": st.objects_discovered,
                "objects_picked_up": st.objects_picked_up,
                "objects_delivered": st.objects_delivered,
                "objects_total": st.objects_total,
                "collisions": st.collisions,
                "crashes": st.crashes,
                "completion_time_s": st.completion_time_s,
                "duration_s": self.settings.duration_s,
                "energy_wh": st.energy_used_wh,
                "completed": st.completed,
            })
        room.result_recorded = True

    def get_room_by_id(self, room_id: str) -> Optional[ManagedRoom]:
        if room_id == "final_arena":
            return self.final_arena
        return self.rooms.get(room_id)

    async def _tick_loop(self) -> None:
        """Authoritative simulation loop stepping all active sessions and streaming updates at ~15 Hz."""
        while self._running:
            t0 = time.perf_counter()
            all_rooms: List[ManagedRoom] = list(self.rooms.values())
            if self.final_arena is not None:
                all_rooms.append(self.final_arena)

            for room in all_rooms:
                try:
                    if room.session.status == "running":
                        # Step ~12 substeps * 4ms = 48ms simulated time per tick (~1x real-time)
                        await self.run_in_gl(room.session.step_physics, 12)
                        room.last_active_ts = time.time()
                        if room.session.status == "completed":
                            self.record_room_result_if_needed(room)

                    # Broadcast authoritative telemetry & rendered JPEG frame to subscribed WS clients
                    if room.clients:
                        await self._broadcast_room(room)
                except Exception:
                    pass

            elapsed = time.perf_counter() - t0
            await asyncio.sleep(max(0.015, 0.065 - elapsed))

    async def _broadcast_room(self, room: ManagedRoom) -> None:
        dead: List[ConnectedClient] = []
        # Render each unique requested camera view only once per room tick (on dedicated GL thread)
        views_needed = {c.view_mode for c in room.clients}
        rendered: Dict[str, Optional[str]] = {}
        if self.enable_camera_render:
            for vm in views_needed:
                if vm != "lidar":
                    rendered[vm] = await self.run_in_gl(room.session.render_view_jpeg_b64, vm, 640, 380)

        tel_part = room.session.get_telemetry(include_privileged_host_info=False)
        tel_host = None
        if any(c.role == "host" for c in room.clients):
            tel_host = room.session.get_telemetry(include_privileged_host_info=True)

        for client in list(room.clients):
            payload = {
                "type": "sim_frame",
                "room_id": room.room_id,
                "is_final_arena": room.is_final_arena,
                "view_mode": client.view_mode,
                "frame_b64": rendered.get(client.view_mode),
                "telemetry": tel_host if client.role == "host" else tel_part,
                "viewers": [c.username for c in room.clients],
            }
            try:
                await client.ws.send_json(payload)
            except Exception:
                dead.append(client)
        for d in dead:
            room.clients.discard(d)
