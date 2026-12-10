"""Authoritative multiplayer room manager: isolated team rooms, Final Arena, and non-blocking GL/WS streaming."""

from __future__ import annotations

import asyncio
import functools
import inspect
import logging
import os
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

from aiohttp import web

from ..competition.database import HackathonDatabase
from ..competition.settings import CompetitionSettings
from ..engine.session import SimulationSession, encode_rgb_jpeg_b64
from .config import MAX_RENDER_HEIGHT, MAX_RENDER_WIDTH
from ..hardware.config import (
    DroneConfig,
    create_default_track_a_drone,
    create_default_track_b_drone,
)

logger = logging.getLogger("dronesim.rooms")

EXAMPLES_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "examples"))
VALID_VIEW_MODES = frozenset({"third_person", "drone_fpv", "drone_fpv_secondary", "drone_fpv_sensor", "top_down", "lidar"})
# Neutral/cool avionics palette that does not trigger Track A orange hoop or Track B bright-green drop-zone detectors
FINAL_ARENA_PALETTE = ("#38bdf8", "#94a3b8", "#2dd4bf", "#60a5fa", "#cbd5e1", "#0ea5e9")

_RENDER_PARAMS = inspect.signature(SimulationSession.render_view_jpeg_b64).parameters
_SUPPORTS_CAMERA_OVERRIDES = "focus_drone_id" in _RENDER_PARAMS


def load_example_scripts() -> Dict[str, str]:
    scripts: Dict[str, str] = {}
    if os.path.isdir(EXAMPLES_DIR):
        for fname in sorted(os.listdir(EXAMPLES_DIR)):
            if fname.endswith(".py"):
                with open(os.path.join(EXAMPLES_DIR, fname), "r", encoding="utf-8") as f:
                    scripts[fname] = f.read()
    return scripts


class ConnectedClient:
    """Per-WebSocket client state with independent camera/focus controls and drop-oldest frame backpressure."""

    def __init__(
        self,
        ws: web.WebSocketResponse,
        token: str,
        user_id: str,
        username: str,
        role: str,
        view_mode: str = "third_person",
        focus_drone_id: Optional[str] = None,
        stream_fps: float = 30.0,
        jpeg_quality: int = 88,
        render_width: int = 1920,
        render_height: int = 1080,
    ) -> None:
        self.ws = ws
        self.token = token
        self.user_id = user_id
        self.username = username
        self.role = role
        self.view_mode = view_mode if view_mode in VALID_VIEW_MODES else "third_person"
        self.focus_drone_id = focus_drone_id
        self.orbit_azimuth: float = 135.0
        self.orbit_elevation: float = -24.0
        self.orbit_distance: float = 4.2
        self.stream_fps: float = max(1.0, min(60.0, float(stream_fps)))
        self.jpeg_quality: int = max(40, min(95, int(jpeg_quality)))
        self.render_width: int = max(320, min(MAX_RENDER_WIDTH, int(render_width))) & ~1
        self.render_height: int = max(180, min(MAX_RENDER_HEIGHT, int(render_height))) & ~1
        self.last_sent_ts: float = 0.0
        self.dirty: bool = True

        self._control_queue: asyncio.Queue[Dict[str, Any]] = asyncio.Queue(maxsize=64)
        self._pending_frame: Optional[Dict[str, Any]] = None
        self._wakeup = asyncio.Event()
        self._closed = False
        self._sender_task: Optional[asyncio.Task] = None

    def enqueue_control(self, msg: Dict[str, Any]) -> None:
        if self._closed:
            return
        if self._control_queue.full():
            try:
                self._control_queue.get_nowait()
            except asyncio.QueueEmpty:
                pass
        try:
            self._control_queue.put_nowait(msg)
        except asyncio.QueueFull:
            return
        self._wakeup.set()

    def enqueue_frame(self, frame_msg: Dict[str, Any]) -> None:
        if self._closed:
            return
        self._pending_frame = frame_msg
        self._wakeup.set()

    def start_sender(self, on_dead: Callable[["ConnectedClient"], None]) -> None:
        if self._sender_task is None:
            self._sender_task = asyncio.create_task(self._sender_loop(on_dead))

    async def _sender_loop(self, on_dead: Callable[["ConnectedClient"], None]) -> None:
        try:
            while not self._closed and not self.ws.closed:
                await self._wakeup.wait()
                self._wakeup.clear()

                while not self._control_queue.empty():
                    msg = self._control_queue.get_nowait()
                    await asyncio.wait_for(self.ws.send_json(msg), timeout=3.0)

                frame = self._pending_frame
                if frame is not None:
                    self._pending_frame = None
                    await asyncio.wait_for(self.ws.send_json(frame), timeout=3.0)
        except asyncio.CancelledError:
            pass
        except Exception:
            self._closed = True
            on_dead(self)

    async def close(self, code: int = 1000, message: bytes = b"") -> None:
        self._closed = True
        self._wakeup.set()
        if self._sender_task is not None:
            self._sender_task.cancel()
            try:
                await self._sender_task
            except asyncio.CancelledError:
                pass
            except Exception:
                pass
            self._sender_task = None
        if not self.ws.closed:
            try:
                await self.ws.close(code=code, message=message)
            except Exception:
                pass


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
        self.dirty: bool = True
        self.seq: int = 0
        self._last_step_mono: Optional[float] = None
        self._sim_accum_s: float = 0.0
        self._encode_task: Optional[asyncio.Task] = None

    def mark_dirty(self) -> None:
        self.dirty = True
        self.last_active_ts = time.time()

    def viewer_names(self) -> List[str]:
        return sorted({c.username for c in self.clients})

    def broadcast_event(self, event: str, data: Optional[Dict[str, Any]] = None) -> None:
        msg = {
            "type": "room_event",
            "room_id": self.room_id,
            "event": event,
            "data": data or {},
        }
        for client in list(self.clients):
            client.enqueue_control(msg)


class RoomManager:
    """Coordinates private team rooms, Final Arena, competition settings, and non-blocking simulation ticks."""

    def __init__(
        self,
        db: HackathonDatabase,
        enable_camera_render: bool = True,
        stream_fps: float = 30.0,
        render_width: int = 1920,
        render_height: int = 1080,
        jpeg_quality: int = 88,
        max_rooms: int = 32,
        room_idle_ttl_s: float = 900.0,
    ) -> None:
        self.db = db
        self.enable_camera_render = enable_camera_render
        self.stream_fps = max(2.0, min(60.0, float(stream_fps)))
        self.render_width = max(320, min(MAX_RENDER_WIDTH, int(render_width))) & ~1
        self.render_height = max(180, min(MAX_RENDER_HEIGHT, int(render_height))) & ~1
        self.jpeg_quality = max(40, min(95, int(jpeg_quality)))
        self.max_rooms = max(1, int(max_rooms))
        self.room_idle_ttl_s = max(30.0, float(room_idle_ttl_s))

        saved_settings = db.load_competition_settings("comp_default")
        self.settings = CompetitionSettings.from_dict(saved_settings) if saved_settings else CompetitionSettings()
        self.db.save_competition_settings(self.settings.competition_id, self.settings.to_dict())

        self.rooms: Dict[str, ManagedRoom] = {}  # team_id -> ManagedRoom
        self.final_arena: Optional[ManagedRoom] = None
        self.examples = load_example_scripts()
        self._bg_task: Optional[asyncio.Task] = None
        self._running = False
        self._last_reap_ts = time.time()
        self._room_broadcast_locks: Dict[str, asyncio.Lock] = {}
        # Dedicated single-thread executor preserves OpenGL context affinity without blocking aiohttp
        self._gl_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="dronesim-gl")
        # Multi-threaded CPU pool for GIL-free libjpeg-turbo/OpenCV encoding off the GL thread
        self._encode_executor = ThreadPoolExecutor(max_workers=4, thread_name_prefix="dronesim-enc")

    async def run_in_gl(self, fn: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
        """Run MuJoCo physics / OpenGL operations on the dedicated worker thread."""
        loop = asyncio.get_running_loop()
        call = functools.partial(fn, *args, **kwargs) if kwargs else functools.partial(fn, *args)
        return await loop.run_in_executor(self._gl_executor, call)

    async def run_in_encoder(self, fn: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
        """Run CPU JPEG encoding off the GL thread so GPU rendering and physics never stall."""
        loop = asyncio.get_running_loop()
        call = functools.partial(fn, *args, **kwargs) if kwargs else functools.partial(fn, *args)
        return await loop.run_in_executor(self._encode_executor, call)

    def start_background_loop(self) -> None:
        if not self._running:
            self._running = True
            self._bg_task = asyncio.create_task(self._tick_loop())

    async def stop_background_loop(self) -> None:
        self._running = False
        if self._bg_task is not None:
            self._bg_task.cancel()
            try:
                await self._bg_task
            except asyncio.CancelledError:
                pass
            self._bg_task = None

        all_rooms: List[ManagedRoom] = list(self.rooms.values())
        if self.final_arena is not None:
            all_rooms.append(self.final_arena)

        for room in all_rooms:
            if room._encode_task is not None and not room._encode_task.done():
                room._encode_task.cancel()
                try:
                    await room._encode_task
                except (asyncio.CancelledError, Exception):
                    pass
                room._encode_task = None
            for client in list(room.clients):
                await client.close(code=1001, message=b"Server shutting down")
            room.clients.clear()

        for room in list(self.rooms.values()):
            await self.run_in_gl(room.session.close)
        self.rooms.clear()

        if self.final_arena is not None:
            await self.run_in_gl(self.final_arena.session.close)
            self.final_arena = None

        self._room_broadcast_locks.clear()
        self._encode_executor.shutdown(wait=True)
        self._gl_executor.shutdown(wait=True)

    def default_code_for_track(self, track: Optional[str] = None) -> str:
        active_track = track or self.settings.track
        if active_track == "track_b":
            return self.examples.get("06_track_b_autonomous_retrieval.py", "def step(drone):\n    pass\n")
        return self.examples.get("04_track_a_autonomous_hoops.py", "def step(drone):\n    pass\n")

    def ensure_team_has_default_drone(self, team_id: str) -> List[Dict[str, Any]]:
        drones = self.db.get_team_drones(team_id)
        if drones:
            return drones
        if self.settings.track == "track_b":
            dcfg = create_default_track_b_drone("drone_1", "Strider-7 Retriever")
        else:
            dcfg = create_default_track_a_drone("drone_1", "Vortex-5 Navigator")
        code = self.default_code_for_track(self.settings.track)
        self.db.save_team_drone(team_id, dcfg.drone_id, dcfg.to_dict(), code)
        return self.db.get_team_drones(team_id)

    def _evict_idle_rooms_sync(self, force_one: bool = False) -> int:
        now = time.time()
        evicted = 0
        candidates: List[Tuple[float, str]] = []
        for tid, room in list(self.rooms.items()):
            if room.clients or room.session.status == "running":
                continue
            idle_for = now - room.last_active_ts
            if idle_for >= self.room_idle_ttl_s or force_one:
                candidates.append((room.last_active_ts, tid))

        candidates.sort(key=lambda pair: pair[0])
        for _ts, tid in candidates:
            room = self.rooms.pop(tid, None)
            if room is not None:
                try:
                    room.session.close()
                except Exception:
                    logger.exception("Error closing evicted room %s", tid)
                evicted += 1
                if force_one:
                    break
        return evicted

    def get_or_create_team_room(self, team_id: str, rebuild: bool = False) -> ManagedRoom:
        if team_id in self.rooms and not rebuild:
            self.rooms[team_id].last_active_ts = time.time()
            return self.rooms[team_id]

        if team_id not in self.rooms and len(self.rooms) >= self.max_rooms:
            self._evict_idle_rooms_sync(force_one=True)
            if len(self.rooms) >= self.max_rooms:
                raise RuntimeError(f"Server at active room capacity ({self.max_rooms} rooms).")

        old_clients: Set[ConnectedClient] = set()
        if team_id in self.rooms:
            old_clients = set(self.rooms[team_id].clients)
            self.rooms[team_id].session.close()

        stored = self.ensure_team_has_default_drone(team_id)[: self.settings.max_drones_per_team]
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
        valid_ids = {c.drone_id for c in configs}
        for client in old_clients:
            if client.focus_drone_id not in valid_ids:
                client.focus_drone_id = configs[0].drone_id if configs else None
            client.dirty = True
        room.clients = old_clients
        room.mark_dirty()
        self.rooms[team_id] = room
        return room

    def load_final_arena(self, team_ids: List[str]) -> ManagedRoom:
        """Load one or more distinct teams into the shared Main Competition Final Arena."""
        deduped: List[str] = []
        seen: Set[str] = set()
        for raw_tid in team_ids:
            tid = str(raw_tid).strip()
            if tid and tid not in seen:
                seen.add(tid)
                deduped.append(tid)

        if not deduped:
            raise ValueError("Select at least one team to load into the Main Competition Final Arena.")

        missing = [tid for tid in deduped if not self.db.team_exists(tid)]
        if missing:
            raise ValueError(f"Unknown team(s): {', '.join(missing)}")

        old_clients: Set[ConnectedClient] = set()
        if self.final_arena is not None:
            old_clients = set(self.final_arena.clients)
            self.final_arena.session.close()

        all_configs: List[DroneConfig] = []
        all_scripts: Dict[str, str] = {}

        for t_idx, tid in enumerate(deduped):
            team = self.db.get_team(tid)
            tname = team["name"] if team else tid
            stored = self.ensure_team_has_default_drone(tid)
            for item in stored[: self.settings.max_drones_per_team]:
                dcfg = DroneConfig.from_dict(item["config"])
                unique_did = f"{tid}__{dcfg.drone_id}"
                dcfg.drone_id = unique_did
                dcfg.name = f"[{tname}] {dcfg.name}"
                dcfg.color_hex = FINAL_ARENA_PALETTE[t_idx % len(FINAL_ARENA_PALETTE)]
                all_configs.append(dcfg)
                all_scripts[unique_did] = item["code"]

        sess = SimulationSession(
            session_id="final_arena",
            team_id=deduped[0] if len(deduped) == 1 else "multi_team",
            drone_configs=all_configs,
            drone_scripts=all_scripts,
            settings=self.settings,
            is_final_arena=True,
            enable_camera_render=self.enable_camera_render,
        )
        arena = ManagedRoom(room_id="final_arena", team_id=sess.team_id, session=sess, is_final_arena=True)
        arena.participating_teams = list(deduped)
        valid_ids = {c.drone_id for c in all_configs}
        for client in old_clients:
            if client.focus_drone_id not in valid_ids:
                client.focus_drone_id = all_configs[0].drone_id if all_configs else None
            client.dirty = True
        arena.clients = old_clients
        arena.mark_dirty()
        self.final_arena = arena
        return arena

    def update_settings(self, new_settings_dict: Dict[str, Any], actor: str) -> CompetitionSettings:
        merged = self.settings.to_dict()
        merged.update(new_settings_dict)
        self.settings = CompetitionSettings.from_dict(merged)
        self.db.save_competition_settings(self.settings.competition_id, self.settings.to_dict())
        self.db.add_audit_log(
            actor,
            "update_settings",
            f"Track={self.settings.track}, duration={self.settings.duration_s}s, seed={self.settings.seed}",
        )
        for room in list(self.rooms.values()):
            if room.session.status in ("idle", "completed", "stopped", "error"):
                room.session.reset(self.settings)
                room.result_recorded = False
                room.mark_dirty()
        if self.final_arena and self.final_arena.session.status in ("idle", "completed", "stopped", "error"):
            self.final_arena.session.reset(self.settings)
            self.final_arena.result_recorded = False
            self.final_arena.mark_dirty()
        return self.settings

    def broadcast_all_event(self, event: str, data: Optional[Dict[str, Any]] = None) -> None:
        for room in list(self.rooms.values()):
            room.broadcast_event(event, data)
        if self.final_arena is not None:
            self.final_arena.broadcast_event(event, data)

    def broadcast_room_event(self, room_id: str, event: str, data: Optional[Dict[str, Any]] = None) -> None:
        room = self.get_room_by_id(room_id)
        if room is not None:
            room.broadcast_event(event, data)

    async def disconnect_user_from_room(self, user_id: str, room_id: Optional[str], reason: str = "Access revoked") -> None:
        if not room_id:
            return
        room = self.get_room_by_id(room_id)
        if room is None:
            return
        removed = False
        for client in list(room.clients):
            if client.user_id == user_id:
                room.clients.discard(client)
                await client.close(code=4403, message=reason.encode("utf-8"))
                removed = True
        if removed:
            room.broadcast_event("viewers_changed", {"viewers": room.viewer_names()})

    async def disconnect_token(self, token: str, reason: str = "Signed out") -> None:
        if not token:
            return
        all_rooms: List[ManagedRoom] = list(self.rooms.values())
        if self.final_arena is not None:
            all_rooms.append(self.final_arena)
        for room in all_rooms:
            removed = False
            for client in list(room.clients):
                if client.token == token:
                    room.clients.discard(client)
                    await client.close(code=4401, message=reason.encode("utf-8"))
                    removed = True
            if removed:
                room.broadcast_event("viewers_changed", {"viewers": room.viewer_names()})

    def _compute_team_rank_metric(self, score: float, completion_time_s: Optional[float], energy_wh: float) -> float:
        formula = self.settings.ranking_formula
        if formula == "time_weighted":
            t_bonus = max(0.0, self.settings.duration_s - (completion_time_s or self.settings.duration_s)) * 3.0
            return round(score + t_bonus, 2)
        if formula == "efficiency_weighted":
            eff = max(0.0, 100.0 - energy_wh * 4.0)
            return round(score + eff, 2)
        return round(score, 2)

    def record_room_result_if_needed(self, room: ManagedRoom, actor_user: Optional[Dict[str, Any]] = None) -> None:
        if room.result_recorded or room.session.scorer is None or room.session.sim_time < 0.2:
            return
        room.session.scorer.ensure_synced()
        st = room.session.scorer.state
        score_dict = st.to_dict()
        per_team = score_dict.get("per_team") if isinstance(score_dict, dict) else None
        default_rank_metric = room.session.scorer.compute_rank_metric()

        for tid in room.participating_teams:
            team = self.db.get_team(tid)
            tname = team["name"] if team else tid
            ts = per_team.get(tid) if (room.is_final_arena and isinstance(per_team, dict)) else None

            if isinstance(ts, dict):
                t_score = float(ts.get("total_score", ts.get("score", 0.0)))
                t_energy = float(ts.get("energy_used_wh", ts.get("energy_wh", 0.0)))
                t_comp_t = ts.get("completion_time_s")
                t_rank = float(
                    ts["rank_metric"]
                    if "rank_metric" in ts
                    else self._compute_team_rank_metric(t_score, t_comp_t, t_energy)
                )
                entry = {
                    "competition_id": self.settings.competition_id,
                    "team_id": tid,
                    "team_name": tname,
                    "user_id": actor_user["user_id"] if actor_user else None,
                    "username": actor_user["username"] if actor_user else None,
                    "track": st.track,
                    "is_final_arena": room.is_final_arena,
                    "score": t_score,
                    "rank_metric": t_rank,
                    "hoops_completed": int(ts.get("hoops_completed", 0)),
                    "hoops_total": int(ts.get("hoops_total", st.hoops_total)),
                    "objects_discovered": int(ts.get("objects_discovered", 0)),
                    "objects_picked_up": int(ts.get("objects_picked_up", 0)),
                    "objects_delivered": int(ts.get("objects_delivered", 0)),
                    "objects_total": int(ts.get("objects_total", st.objects_total)),
                    "collisions": int(ts.get("collisions", 0)),
                    "crashes": int(ts.get("crashes", 0)),
                    "completion_time_s": t_comp_t,
                    "duration_s": self.settings.duration_s,
                    "energy_wh": t_energy,
                    "completed": bool(ts.get("completed", False)),
                }
            else:
                entry = {
                    "competition_id": self.settings.competition_id,
                    "team_id": tid,
                    "team_name": tname,
                    "user_id": actor_user["user_id"] if actor_user else None,
                    "username": actor_user["username"] if actor_user else None,
                    "track": st.track,
                    "is_final_arena": room.is_final_arena,
                    "score": st.total_score,
                    "rank_metric": default_rank_metric,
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
                }
            self.db.record_result(entry)
        room.result_recorded = True

    def get_room_by_id(self, room_id: str) -> Optional[ManagedRoom]:
        if room_id == "final_arena":
            return self.final_arena
        return self.rooms.get(room_id)

    def render_for_client_sync(
        self,
        session: SimulationSession,
        view_mode: str,
        focus_drone_id: Optional[str],
        azimuth: float,
        elevation: float,
        distance: float,
        jpeg_quality: int = 90,
        width: int = 1920,
        height: int = 1080,
    ) -> Optional[str]:
        """Render a frame with per-client camera/focus overrides (compatible pre- and post-merge)."""
        if not self.enable_camera_render or view_mode == "lidar":
            return None

        try:
            if _SUPPORTS_CAMERA_OVERRIDES:
                return session.render_view_jpeg_b64(
                    view_mode,
                    width=width,
                    height=height,
                    focus_drone_id=focus_drone_id,
                    azimuth=azimuth,
                    elevation=elevation,
                    distance=distance,
                    jpeg_quality=jpeg_quality,
                )

            # Pre-merge fallback: apply client camera state inside session lock and restore afterward
            mapped_mode = "drone_fpv" if view_mode == "drone_fpv_secondary" else view_mode
            with session._lock:
                orig_focus = session.focus_drone_id
                orig_az = session.orbit_azimuth
                orig_el = session.orbit_elevation
                orig_dist = session.orbit_distance
                try:
                    if focus_drone_id and session.world and focus_drone_id in session.world.drones:
                        session.focus_drone_id = focus_drone_id
                    session.orbit_azimuth = azimuth
                    session.orbit_elevation = elevation
                    session.orbit_distance = distance
                    return session.render_view_jpeg_b64(mapped_mode, width, height)
                finally:
                    session.focus_drone_id = orig_focus
                    session.orbit_azimuth = orig_az
                    session.orbit_elevation = orig_el
                    session.orbit_distance = orig_dist
        except Exception:
            logger.exception("Camera render failed for view '%s' (returning null frame)", view_mode)
            return None

    def render_rgb_for_client_sync(
        self,
        session: SimulationSession,
        view_mode: str,
        focus_drone_id: Optional[str],
        azimuth: float,
        elevation: float,
        distance: float,
        width: int = 1920,
        height: int = 1080,
    ) -> Any:
        """Render raw RGB frame on the GL thread without blocking it on CPU JPEG encoding."""
        if not self.enable_camera_render or view_mode == "lidar":
            return None
        try:
            return session.render_view_rgb(
                view_mode,
                width=width,
                height=height,
                focus_drone_id=focus_drone_id,
                azimuth=azimuth,
                elevation=elevation,
                distance=distance,
            )
        except Exception:
            logger.exception("Camera render failed for view '%s' (returning null frame)", view_mode)
            return None

    async def build_initial_frame(self, room: ManagedRoom, client: ConnectedClient) -> Dict[str, Any]:
        """Render and build the immediate first sim_frame for a newly subscribed client."""
        focus = client.focus_drone_id or room.session.focus_drone_id
        rgb = await self.run_in_gl(
            self.render_rgb_for_client_sync,
            room.session,
            client.view_mode,
            focus,
            client.orbit_azimuth,
            client.orbit_elevation,
            client.orbit_distance,
            client.render_width,
            client.render_height,
        )
        frame_b64, tel = await asyncio.gather(
            self.run_in_encoder(encode_rgb_jpeg_b64, rgb, client.jpeg_quality),
            self.run_in_gl(room.session.get_telemetry, client.role == "host"),
        )
        client.dirty = False
        client.last_sent_ts = time.monotonic()
        viewers = sorted(set(room.viewer_names()) | {client.username})
        return {
            "type": "sim_frame",
            "room_id": room.room_id,
            "is_final_arena": room.is_final_arena,
            "view_mode": client.view_mode,
            "focus_drone_id": focus,
            "render_width": client.render_width,
            "render_height": client.render_height,
            "frame_b64": frame_b64,
            "telemetry": tel,
            "viewers": viewers,
            "seq": room.seq,
        }

    def _get_broadcast_lock(self, room_id: str) -> asyncio.Lock:
        lock = self._room_broadcast_locks.get(room_id)
        if lock is None:
            lock = asyncio.Lock()
            self._room_broadcast_locks[room_id] = lock
        return lock

    async def broadcast_room_now(self, room_id: str) -> bool:
        """Immediately broadcast the latest frame/state for room_id to active WS clients."""
        lock = self._get_broadcast_lock(room_id)
        async with lock:
            room = self.get_room_by_id(room_id)
            if room is None or getattr(room.session, "_closed", False):
                return False
            active_clients: List[ConnectedClient] = []
            for client in list(room.clients):
                if client._closed or client.ws.closed:
                    room.clients.discard(client)
                    continue
                active_clients.append(client)
            if not active_clients:
                if room.session.status != "running":
                    room.dirty = False
                return False
            try:
                sent = await self._broadcast_room(room, active_clients, time.monotonic())
            except RuntimeError:
                return False
            if self.get_room_by_id(room_id) is room:
                room.dirty = False
            return sent

    async def _tick_loop(self) -> None:
        """Step active simulations on the GL thread and push dirty/running frames without idle flooding."""
        tick_period = 1.0 / self.stream_fps
        while self._running:
            t0 = time.perf_counter()
            now_mono = time.monotonic()
            all_rooms: List[ManagedRoom] = list(self.rooms.values())
            if self.final_arena is not None:
                all_rooms.append(self.final_arena)

            for room in all_rooms:
                try:
                    if self.get_room_by_id(room.room_id) is not room:
                        continue
                    is_running = room.session.status == "running"
                    if is_running:
                        dt_sim = float(room.session.settings.timestep_s)
                        if room._last_step_mono is None:
                            room._last_step_mono = now_mono
                            substeps = max(4, min(16, int(round(tick_period / dt_sim))))
                        else:
                            wall_dt = min(0.06, max(0.0, now_mono - room._last_step_mono))
                            room._last_step_mono = now_mono
                            room._sim_accum_s += wall_dt
                            substeps = int(room._sim_accum_s / dt_sim)
                            if substeps > 12:
                                substeps = 12
                                room._sim_accum_s = 0.0
                            else:
                                room._sim_accum_s = max(0.0, room._sim_accum_s - substeps * dt_sim)
                        if substeps > 0:
                            await self.run_in_gl(room.session.step_physics, substeps)
                            room.last_active_ts = time.time()
                            room.dirty = True
                        if room.session.status == "completed":
                            self.record_room_result_if_needed(room)
                            room.broadcast_event(
                                "status_changed",
                                {"status": "completed", "sim_time": round(room.session.sim_time, 2)},
                            )
                        is_running = room.session.status == "running"
                    else:
                        room._last_step_mono = None
                        room._sim_accum_s = 0.0

                    if room.clients:
                        lock = self._get_broadcast_lock(room.room_id)
                        async with lock:
                            if self.get_room_by_id(room.room_id) is not room:
                                continue
                            due: List[ConnectedClient] = []
                            for client in list(room.clients):
                                if client._closed or client.ws.closed:
                                    room.clients.discard(client)
                                    continue
                                if client.dirty or room.dirty:
                                    if not is_running or client.dirty or (now_mono - client.last_sent_ts) >= (1.0 / client.stream_fps) - 0.005:
                                        due.append(client)
                            if due:
                                # Pipeline JPEG encoding on _encode_executor during live streaming so GPU & physics never stall
                                enc_busy = room._encode_task is not None and not room._encode_task.done()
                                if not is_running or not enc_busy:
                                    await self._broadcast_room(room, due, now_mono, wait_encode=not is_running)
                                    if not is_running and self.get_room_by_id(room.room_id) is room:
                                        room.dirty = False
                            elif not is_running:
                                room.dirty = False
                    else:
                        room.dirty = False
                except Exception:
                    logger.exception("Error stepping/broadcasting room %s", room.room_id)

            # Periodically evict long-idle rooms and expired auth sessions
            now_wall = time.time()
            if now_wall - self._last_reap_ts >= 30.0:
                self._last_reap_ts = now_wall
                try:
                    evicted = await self.run_in_gl(self._evict_idle_rooms_sync, False)
                    if evicted:
                        logger.info("Evicted %d idle simulation room(s)", evicted)
                    for lock_rid, lock_obj in list(self._room_broadcast_locks.items()):
                        if lock_rid != "final_arena" and lock_rid not in self.rooms and not lock_obj.locked():
                            self._room_broadcast_locks.pop(lock_rid, None)
                    self.db.prune_expired_sessions()
                except Exception:
                    logger.exception("Error during idle room/session cleanup")

            elapsed = time.perf_counter() - t0
            await asyncio.sleep(max(0.001, tick_period - elapsed))

    async def _broadcast_room(
        self,
        room: ManagedRoom,
        due_clients: List[ConnectedClient],
        now_mono: float,
        wait_encode: bool = True,
    ) -> bool:
        if self.get_room_by_id(room.room_id) is not room or getattr(room.session, "_closed", False):
            return False

        live_clients = [c for c in due_clients if not c._closed and not c.ws.closed and c in room.clients]
        if not live_clients:
            return False

        # Deduplicate camera renders across clients sharing the same view/focus/orbit/resolution/quality
        render_keys: Dict[Tuple[Any, ...], Tuple[str, Optional[str], float, float, float, int, int, int]] = {}
        client_keys: Dict[ConnectedClient, Tuple[Any, ...]] = {}
        client_snapshots: Dict[ConnectedClient, Tuple[str, Optional[str], float, float, float, int, int, int]] = {}

        for client in live_clients:
            focus = client.focus_drone_id or room.session.focus_drone_id
            snap = (
                client.view_mode,
                focus,
                client.orbit_azimuth,
                client.orbit_elevation,
                client.orbit_distance,
                client.jpeg_quality,
                client.render_width,
                client.render_height,
            )
            client_snapshots[client] = snap
            if client.view_mode == "third_person":
                key: Tuple[Any, ...] = (
                    client.view_mode,
                    focus,
                    round(client.orbit_azimuth, 1),
                    round(client.orbit_elevation, 1),
                    round(client.orbit_distance, 2),
                    client.jpeg_quality,
                    client.render_width,
                    client.render_height,
                )
            elif client.view_mode in ("drone_fpv", "drone_fpv_secondary", "drone_fpv_sensor"):
                key = (client.view_mode, focus, client.jpeg_quality, client.render_width, client.render_height)
            elif client.view_mode == "top_down":
                key = (client.view_mode, client.jpeg_quality, client.render_width, client.render_height)
            else:
                key = ("lidar",)
            client_keys[client] = key
            if key not in render_keys and client.view_mode != "lidar":
                render_keys[key] = snap

        rgb_frames: Dict[Tuple[Any, ...], Tuple[Any, int]] = {}
        if self.enable_camera_render and render_keys:
            for key, (vm, focus, az, el, dist, qual, rw, rh) in render_keys.items():
                if self.get_room_by_id(room.room_id) is not room or getattr(room.session, "_closed", False):
                    return False
                rgb = await self.run_in_gl(
                    self.render_rgb_for_client_sync,
                    room.session,
                    vm,
                    focus,
                    az,
                    el,
                    dist,
                    rw,
                    rh,
                )
                rgb_frames[key] = (rgb, qual)

        if self.get_room_by_id(room.room_id) is not room or getattr(room.session, "_closed", False):
            return False

        live_clients = [c for c in live_clients if not c._closed and not c.ws.closed and c in room.clients]
        if not live_clients:
            return False

        need_part = any(c.role != "host" for c in live_clients)
        need_host = any(c.role == "host" for c in live_clients)
        tel_part = await self.run_in_gl(room.session.get_telemetry, False) if need_part else None
        tel_host = await self.run_in_gl(room.session.get_telemetry, True) if need_host else None

        if self.get_room_by_id(room.room_id) is not room or getattr(room.session, "_closed", False):
            return False

        room.seq += 1
        seq = room.seq
        viewers = room.viewer_names()

        for client in live_clients:
            current_snap = (
                client.view_mode,
                client.focus_drone_id or room.session.focus_drone_id,
                client.orbit_azimuth,
                client.orbit_elevation,
                client.orbit_distance,
                client.jpeg_quality,
                client.render_width,
                client.render_height,
            )
            if current_snap == client_snapshots[client]:
                client.dirty = False
            client.last_sent_ts = now_mono

        async def _encode_and_dispatch() -> bool:
            rendered: Dict[Tuple[Any, ...], Optional[str]] = {}
            enc_keys = list(rgb_frames.keys())
            if enc_keys:
                encoded = await asyncio.gather(
                    *(self.run_in_encoder(encode_rgb_jpeg_b64, rgb_frames[k][0], rgb_frames[k][1]) for k in enc_keys)
                )
                for idx, k in enumerate(enc_keys):
                    rendered[k] = encoded[idx]

            if self.get_room_by_id(room.room_id) is not room or getattr(room.session, "_closed", False):
                return False

            sent_any = False
            for client in live_clients:
                if client._closed or client.ws.closed or client not in room.clients:
                    room.clients.discard(client)
                    continue
                vm, focus, az, el, dist, qual, rw, rh = client_snapshots[client]
                key = client_keys[client]
                payload = {
                    "type": "sim_frame",
                    "room_id": room.room_id,
                    "is_final_arena": room.is_final_arena,
                    "view_mode": vm,
                    "focus_drone_id": focus,
                    "render_width": rw,
                    "render_height": rh,
                    "frame_b64": rendered.get(key),
                    "telemetry": tel_host if client.role == "host" else tel_part,
                    "viewers": viewers,
                    "seq": seq,
                }
                client.enqueue_frame(payload)
                sent_any = True
            return sent_any

        if wait_encode:
            if room._encode_task is not None and not room._encode_task.done():
                try:
                    await room._encode_task
                except Exception:
                    pass
            return await _encode_and_dispatch()

        room._encode_task = asyncio.create_task(_encode_and_dispatch())
        return True
