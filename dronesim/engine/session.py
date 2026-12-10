"""Authoritative MuJoCo SimulationSession supporting 1..N drones, pause/resume/reset/replay,
decoupled physics/autonomy/render rates, multi-camera streaming, and competition scoring.
"""

from __future__ import annotations

import base64
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

import cv2
import mujoco
import numpy as np

try:
    import simplejpeg as _simplejpeg
except ImportError:
    _simplejpeg = None

from ..autonomy.runner import AutonomyProcessRunner, step_runners_parallel
from ..competition.scoring import CompetitionScorer
from ..competition.settings import CompetitionSettings
from ..environment.world_assembler import AssembledWorld, assemble_world
from ..hardware.catalog import GRIPPERS
from ..hardware.config import DroneConfig
from ..hardware.validator import compute_control_authority, validate_drone_config
from ..physics.propulsion import QuadcopterPropulsionModel
from ..sensors.sensor_suite import DroneSensorSuite


MAX_RENDER_WIDTH = 2560
MAX_RENDER_HEIGHT = 1440


def encode_rgb_jpeg_b64(rgb: Optional[np.ndarray], jpeg_quality: int = 88) -> Optional[str]:
    """Encode an RGB uint8 image directly to base64 JPEG (uses libjpeg-turbo SIMD when installed)."""
    if rgb is None:
        return None
    quality = max(30, min(95, int(jpeg_quality)))
    if _simplejpeg is not None:
        arr = np.ascontiguousarray(rgb, dtype=np.uint8)
        raw = _simplejpeg.encode_jpeg(
            arr,
            quality=quality,
            colorspace="RGB",
            colorsubsampling="422",
            fastdct=True,
        )
        return base64.b64encode(raw).decode("ascii")
    bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
    ok, enc = cv2.imencode(".jpg", bgr, [int(cv2.IMWRITE_JPEG_QUALITY), quality])
    return base64.b64encode(enc.tobytes()).decode("ascii") if ok else None


class SimulationSession:
    """Single authoritative simulation instance shared by all clients in a room or final arena."""

    def __init__(
        self,
        session_id: str,
        team_id: str,
        drone_configs: List[DroneConfig],
        drone_scripts: Dict[str, str],
        settings: CompetitionSettings,
        is_final_arena: bool = False,
        enable_camera_render: bool = True,
    ) -> None:
        self.session_id = session_id
        self.team_id = team_id
        self.drone_configs = list(drone_configs)
        self.drone_scripts = dict(drone_scripts)
        self.settings = settings
        self.is_final_arena = is_final_arena
        self.enable_camera_render = enable_camera_render

        self._lock = threading.RLock()
        self.status: str = "idle"  # idle, running, paused, completed, stopped, error
        self.sim_time: float = 0.0
        self.step_count: int = 0
        self.error_message: Optional[str] = None
        self.audit_log: List[Dict[str, Any]] = []

        # Default orbit camera state for 3rd-person spectator viewport
        self.orbit_azimuth: float = 135.0
        self.orbit_elevation: float = -24.0
        self.orbit_distance: float = 4.2
        self.focus_drone_id: str = drone_configs[0].drone_id if drone_configs else "drone_1"

        # Replay buffer (stores MuJoCo qpos snapshots every 0.1s up to 1200 frames)
        self.replay_frames: List[Dict[str, Any]] = []
        self._last_replay_t: float = -1.0
        self.replay_mode: bool = False
        self.replay_index: int = 0
        self._live_snapshot: Optional[Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]] = None

        # Active components initialized in _build_world()
        self.world: Optional[AssembledWorld] = None
        self.propulsion: Dict[str, QuadcopterPropulsionModel] = {}
        self.sensors: Dict[str, DroneSensorSuite] = {}
        self.runners: Dict[str, AutonomyProcessRunner] = {}
        self.scorer: Optional[CompetitionScorer] = None
        self._motor_cmds: Dict[str, np.ndarray] = {}
        self._gripper_cmds: Dict[str, float] = {}
        self._last_observations: Dict[str, Dict[str, Any]] = {}
        self._main_renderers: Dict[Tuple[int, int], mujoco.Renderer] = {}
        self._cam_renderer: Optional[mujoco.Renderer] = None
        self._view_scene_option = mujoco.MjvOption()
        self._view_scene_option.sitegroup[:] = 0
        self._topdown_scene_option = mujoco.MjvOption()
        self._topdown_scene_option.sitegroup[:] = 0
        self._topdown_scene_option.geomgroup[2] = 0  # hide lab ceiling & LED strips in overhead view

        self._autonomy_interval_s = 0.024  # ~42 Hz autonomy loop (physics runs at 250 Hz)
        self._last_autonomy_t = -1.0
        self._closed: bool = False
        self._build_world()

    def _audit(self, event: str, detail: str) -> None:
        self.audit_log.append({
            "wall_time": round(time.time(), 2),
            "sim_time": round(self.sim_time, 3),
            "event": event,
            "detail": detail,
        })
        if len(self.audit_log) > 300:
            self.audit_log.pop(0)

    def _build_world(self) -> None:
        with self._lock:
            self._closed = False
            self._close_resources()
            self.world = assemble_world(
                drone_configs=self.drone_configs,
                track=self.settings.track,
                lab_config=self.settings.to_lab_config(is_final_arena=self.is_final_arena),
                hoop_config=self.settings.to_hoop_config(),
                object_config=self.settings.to_object_config(),
                timestep=self.settings.timestep_s,
            )
            self.propulsion = {}
            self.sensors = {}
            self._motor_cmds = {}
            self._gripper_cmds = {}
            self._last_observations = {}
            for idx, dcfg in enumerate(self.drone_configs):
                did = dcfg.drone_id
                self.propulsion[did] = QuadcopterPropulsionModel(dcfg)
                self.sensors[did] = DroneSensorSuite(
                    self.world,
                    self.world.drones[did],
                    seed=self.settings.seed + 1000 + idx * 37,
                    enable_camera_render=self.enable_camera_render,
                )
                self._motor_cmds[did] = np.zeros(4, dtype=np.float64)
                self._gripper_cmds[did] = 1.0
            self.scorer = CompetitionScorer(self.world, self.settings, team_id=self.team_id)
            self.sim_time = 0.0
            self.step_count = 0
            self._last_autonomy_t = -1.0
            self._last_replay_t = -1.0
            self.replay_frames.clear()
            self.replay_mode = False
            self.replay_index = 0
            self._live_snapshot = None
            self.error_message = None
            self.status = "idle"
            # Initial non-GL sensor warm-up (camera renderers initialize lazily on GL thread)
            for suite in self.sensors.values():
                prev_en = suite.enable_camera_render
                suite.enable_camera_render = False
                suite.update(0.0, self.settings.timestep_s)
                suite.enable_camera_render = prev_en
            self._audit("world_built", f"Track={self.settings.track}, drones={len(self.drone_configs)}, seed={self.settings.seed}")

    def _close_resources(self) -> None:
        for r in self.runners.values():
            r.stop()
        self.runners.clear()
        for s in self.sensors.values():
            s.close()
        self.sensors.clear()
        for rend in self._main_renderers.values():
            try:
                rend.close()
            except Exception:
                pass
        self._main_renderers.clear()
        if self._cam_renderer is not None:
            try:
                self._cam_renderer.close()
            except Exception:
                pass
            self._cam_renderer = None

    def close(self) -> None:
        with self._lock:
            self._closed = True
            self.status = "stopped"
            self._close_resources()

    def start(self, run_autonomy: bool = True) -> Tuple[bool, str]:
        """Validate all drones, launch isolated sandboxed autonomy workers, and begin simulation."""
        with self._lock:
            restrictions = self.settings.to_hardware_restrictions()
            for dcfg in self.drone_configs:
                rep = validate_drone_config(dcfg, restrictions=restrictions)
                if not rep.valid:
                    msg = f"Drone '{dcfg.name}' failed hardware/wiring validation: {rep.errors[0].title}"
                    self.error_message = msg
                    self.status = "error"
                    self._audit("start_blocked", msg)
                    return False, msg

            for r in self.runners.values():
                r.stop()
            self.runners.clear()

            if run_autonomy and self.world is not None:
                pending_runners: List[Tuple[str, AutonomyProcessRunner]] = []
                for idx, dcfg in enumerate(self.drone_configs):
                    did = dcfg.drone_id
                    code = self.drone_scripts.get(did) or self.drone_scripts.get("default") or ""
                    if not code.strip():
                        continue
                    rep = validate_drone_config(dcfg)
                    auth = compute_control_authority(dcfg, rep.specs) if rep.specs else {}
                    hw_info = {
                        "drone_id": did,
                        "name": dcfg.name,
                        "drone_index": idx,
                        "fleet_size": len(self.drone_configs),
                        "total_mass_kg": rep.specs.total_mass_kg if rep.specs else 0.6,
                        "hover_throttle_fraction": rep.specs.hover_throttle_fraction if rep.specs else 0.55,
                        "nominal_voltage_v": rep.specs.nominal_voltage_v if rep.specs else 14.8,
                        "has_gripper": bool(dcfg.gripper_id),
                        "installed_sensors": [s.sensor_id for s in dcfg.sensors],
                        **auth,
                    }
                    runner = AutonomyProcessRunner(
                        drone_id=did,
                        code=code,
                        hardware_info=hw_info,
                        permitted_libraries=self.settings.permitted_libraries,
                        step_timeout_s=0.60,
                    )
                    pending_runners.append((did, runner))

                # Boot all drone autonomy subprocesses in parallel so multi-drone Start stays fast
                started: Dict[str, AutonomyProcessRunner] = {}
                if len(pending_runners) > 1:
                    from concurrent.futures import ThreadPoolExecutor

                    with ThreadPoolExecutor(max_workers=len(pending_runners), thread_name_prefix="dronesim-boot") as pool:
                        futs = [(did, runner, pool.submit(runner.start)) for did, runner in pending_runners]
                        results = [(did, runner, fut.result()) for did, runner, fut in futs]
                else:
                    results = [(did, runner, runner.start()) for did, runner in pending_runners]

                failed_entry = next(((did, runner) for did, runner, ok in results if not ok), None)
                if failed_entry is not None:
                    f_did, f_runner = failed_entry
                    msg = f"Autonomy startup error ({f_did}): {f_runner.last_error}"
                    # Clean up all started workers so zero subprocesses leak
                    for did, runner, ok in results:
                        if ok:
                            runner.stop()
                    self.runners = {f_did: f_runner}  # preserve failed runner diagnostics for telemetry
                    self.error_message = msg
                    self.status = "error"
                    self._audit("autonomy_error", msg)
                    return False, msg

                for did, runner, _ok in results:
                    started[did] = runner
                self.runners = started

            self._restore_live_snapshot_if_needed()
            self.replay_mode = False
            self.error_message = None
            self.status = "running"
            self._audit("sim_started", f"Autonomy runners active: {len(self.runners)}")
            return True, "Simulation started"

    def pause(self) -> None:
        with self._lock:
            if self.status == "running":
                self.status = "paused"
                self._audit("sim_paused", f"Paused at t={self.sim_time:.2f}s")

    def _restore_live_snapshot_if_needed(self) -> None:
        if self._live_snapshot is not None and self.world is not None:
            qpos, qvel, ctrl, xfrc = self._live_snapshot
            self.world.data.qpos[:] = qpos
            self.world.data.qvel[:] = qvel
            self.world.data.ctrl[:] = ctrl
            self.world.data.xfrc_applied[:] = xfrc
            mujoco.mj_forward(self.world.model, self.world.data)
            self._live_snapshot = None

    def resume(self) -> None:
        with self._lock:
            if self.status == "paused":
                self._restore_live_snapshot_if_needed()
                self.replay_mode = False
                self.status = "running"
                self._audit("sim_resumed", f"Resumed at t={self.sim_time:.2f}s")

    def stop(self) -> None:
        with self._lock:
            for r in self.runners.values():
                r.stop()
            self.runners.clear()
            self.status = "stopped"
            self._audit("sim_stopped", f"Stopped at t={self.sim_time:.2f}s")

    def reset(self, new_settings: Optional[CompetitionSettings] = None) -> None:
        with self._lock:
            if new_settings is not None:
                self.settings = new_settings
            self._build_world()

    def set_manual_commands(
        self, drone_id: str, motors: Tuple[float, float, float, float], gripper_open: Optional[float] = None
    ) -> None:
        """Used for direct physics tests when running without a sandboxed script."""
        with self._lock:
            if drone_id in self._motor_cmds:
                self._motor_cmds[drone_id] = np.clip(np.asarray(motors, dtype=np.float64), 0.0, 1.0)
            if gripper_open is not None and drone_id in self._gripper_cmds:
                self._gripper_cmds[drone_id] = float(np.clip(gripper_open, 0.0, 1.0))

    def step_physics(self, num_substeps: int = 10) -> None:
        """Advance physics by num_substeps * dt, stepping autonomy (~42 Hz) in parallel and scoring every step."""
        with self._lock:
            if self.status != "running" or self.world is None or self.scorer is None:
                return
            m, d = self.world.model, self.world.data
            dt = float(m.opt.timestep)

            # Lazily initialize dedicated 4:3 onboard camera renderer sized to the largest installed camera
            shared_cam_r = None
            if self.enable_camera_render:
                if self._cam_renderer is None:
                    cam_w, cam_h = 160, 120
                    for suite in self.sensors.values():
                        for _, _, params in suite.installed_cameras:
                            cam_w = max(cam_w, int(params.get("width", 160)))
                            cam_h = max(cam_h, int(params.get("height", 120)))
                    self._cam_renderer = mujoco.Renderer(m, height=cam_h, width=cam_w)
                shared_cam_r = self._cam_renderer

            for _ in range(num_substeps):
                if self.status != "running":
                    break

                # Autonomy control tick (~42 Hz) with parallel scatter/gather across all drones
                if self.sim_time - self._last_autonomy_t >= self._autonomy_interval_s - 1e-6:
                    self._last_autonomy_t = self.sim_time
                    batch: List[Tuple[str, AutonomyProcessRunner, Dict[str, Any]]] = []
                    for did, suite in self.sensors.items():
                        bat = self.propulsion[did].battery.get_state()
                        obs = suite.get_observation(
                            self.sim_time,
                            {
                                "terminal_v": bat.terminal_v,
                                "current_a": bat.current_a,
                                "soc": bat.soc,
                                "depleted": bat.depleted,
                            },
                            self.propulsion[did].motor_rpms,
                        )
                        self._last_observations[did] = obs
                        runner = self.runners.get(did)
                        if runner is not None and runner.status in ("running", "error"):
                            batch.append((did, runner, obs))

                    if batch:
                        actions = step_runners_parallel(batch)
                        for did, runner, _ in batch:
                            action = actions.get(did)
                            if action is not None:
                                self._motor_cmds[did] = np.clip(
                                    np.asarray(action["motors"], dtype=np.float64), 0.0, 1.0
                                )
                                self._gripper_cmds[did] = float(np.clip(action.get("gripper_open", 1.0), 0.0, 1.0))
                            else:
                                # Cut motors safely if a worker timed out or threw an exception
                                self._motor_cmds[did] = np.zeros(4, dtype=np.float64)
                                if runner.last_error:
                                    self._audit("autonomy_step_warn", f"{did}: {runner.last_error}")

                # Apply propulsion wrenches & physical servo gripper positions for every drone
                total_energy_wh = 0.0
                energy_by_drone: Dict[str, float] = {}
                for did, handle in self.world.drones.items():
                    bid = handle.body_id
                    rot = d.xmat[bid].reshape(3, 3)
                    vel_world = d.qvel[handle.freejoint_qvel_adr : handle.freejoint_qvel_adr + 3]
                    vel_body = rot.T @ vel_world
                    angvel_body = d.qvel[handle.freejoint_qvel_adr + 3 : handle.freejoint_qvel_adr + 6]
                    alt_z = float(d.xpos[bid][2])

                    grip_active = False
                    if handle.gripper_left_act_id >= 0 and handle.config.gripper_id:
                        gspec = GRIPPERS[handle.config.gripper_id]
                        frac = self._gripper_cmds[did]
                        half_target = (
                            gspec.min_close_width_m * 0.5
                            + frac * (gspec.max_open_width_m - gspec.min_close_width_m) * 0.5
                        )
                        d.ctrl[handle.gripper_left_act_id] = half_target
                        d.ctrl[handle.gripper_right_act_id] = half_target
                        grip_active = frac < 0.85

                    p_out = self.propulsion[did].step(
                        self._motor_cmds[did], vel_body, angvel_body, alt_z, dt, gripper_active=grip_active
                    )
                    d.xfrc_applied[bid, 0:3] = rot @ p_out.force_body
                    d.xfrc_applied[bid, 3:6] = rot @ p_out.torque_body
                    e_wh = p_out.battery_state.energy_used_wh
                    energy_by_drone[did] = e_wh
                    total_energy_wh += e_wh

                mujoco.mj_step(m, d)
                self.sim_time += dt
                self.step_count += 1

                # Update sensors using the dedicated 4:3 onboard camera renderer (zero aspect squish)
                for suite in self.sensors.values():
                    suite.update(self.sim_time, dt, shared_renderer=shared_cam_r)

                # Update independent competition scorer
                self.scorer.update(self.sim_time, dt, total_energy_wh, energy_by_drone=energy_by_drone)

                # Record replay frame every 0.1s
                if self.sim_time - self._last_replay_t >= 0.10:
                    self._last_replay_t = self.sim_time
                    if len(self.replay_frames) < 1200:
                        self.replay_frames.append({
                            "sim_time": round(self.sim_time, 2),
                            "qpos": d.qpos.copy().tolist(),
                            "score": round(self.scorer.state.total_score, 2),
                        })

                # Stop when duration elapsed or course completed
                if self.sim_time >= self.settings.duration_s or self.scorer.state.completed:
                    self.status = "completed"
                    self._audit(
                        "sim_completed",
                        f"t={self.sim_time:.2f}s score={self.scorer.state.total_score:.1f}",
                    )
                    for r in self.runners.values():
                        r.stop()
                    self.runners.clear()
                    break

            self.scorer.ensure_synced()

    def seek_replay(self, frame_index: int) -> bool:
        with self._lock:
            if not self.replay_frames or self.world is None:
                return False
            if not self.replay_mode and self._live_snapshot is None:
                d = self.world.data
                self._live_snapshot = (
                    d.qpos.copy(),
                    d.qvel.copy(),
                    d.ctrl.copy(),
                    d.xfrc_applied.copy(),
                )
            idx = max(0, min(len(self.replay_frames) - 1, int(frame_index)))
            self.replay_mode = True
            self.replay_index = idx
            if self.status == "running":
                self.status = "paused"
            snap = self.replay_frames[idx]
            self.world.data.qpos[:] = np.array(snap["qpos"], dtype=np.float64)
            self.world.data.qvel[:] = 0.0
            self.world.data.xfrc_applied[:] = 0.0
            mujoco.mj_forward(self.world.model, self.world.data)
            return True

    def set_orbit_camera(self, azimuth: float, elevation: float, distance: float, focus_drone_id: Optional[str] = None) -> None:
        with self._lock:
            self.orbit_azimuth = float(azimuth) % 360.0
            self.orbit_elevation = float(np.clip(elevation, -85.0, -4.0))
            self.orbit_distance = float(np.clip(distance, 1.0, 18.0))
            if focus_drone_id and self.world and focus_drone_id in self.world.drones:
                self.focus_drone_id = focus_drone_id

    def _get_main_renderer(self, width: int, height: int) -> Tuple[mujoco.Renderer, int, int]:
        """Return a cached native-resolution MuJoCo renderer clamped to model offscreen buffer bounds."""
        assert self.world is not None
        max_w = max(320, int(self.world.model.vis.global_.offwidth) or 1920)
        max_h = max(180, int(self.world.model.vis.global_.offheight) or 1080)
        rw = max(320, min(max_w, int(width))) & ~1
        rh = max(180, min(max_h, int(height))) & ~1
        key = (rw, rh)
        rend = self._main_renderers.get(key)
        if rend is None:
            # Cap cached offscreen framebuffers to keep GPU/EGL memory bounded across client presets
            if len(self._main_renderers) >= 4:
                oldest_key = next(iter(self._main_renderers))
                old_rend = self._main_renderers.pop(oldest_key)
                try:
                    old_rend.close()
                except Exception:
                    pass
            rend = mujoco.Renderer(self.world.model, height=rh, width=rw)
            self._main_renderers[key] = rend
        return rend, rw, rh

    def render_view_rgb(
        self,
        view_mode: str = "third_person",
        width: int = 1920,
        height: int = 1080,
        focus_drone_id: Optional[str] = None,
        azimuth: Optional[float] = None,
        elevation: Optional[float] = None,
        distance: Optional[float] = None,
    ) -> Optional[np.ndarray]:
        """Render requested view mode on the GL thread and return an RGB uint8 ndarray copy."""
        with self._lock:
            if self._closed or self.world is None:
                return None

            target_did = (
                focus_drone_id
                if (focus_drone_id and focus_drone_id in self.world.drones)
                else self.focus_drone_id
            )
            req_w = max(320, min(MAX_RENDER_WIDTH, int(width)))
            req_h = max(180, min(MAX_RENDER_HEIGHT, int(height)))

            if view_mode == "drone_fpv_sensor":
                suite = self.sensors.get(target_did) or next(iter(self.sensors.values()), None)
                if suite is not None:
                    frame = suite.get_latest_camera_frame(0)
                    if frame is not None:
                        src_h, src_w = frame.shape[:2]
                        scale = min(req_w / float(src_w), req_h / float(src_h))
                        out_w = max(1, int(round(src_w * scale)))
                        out_h = max(1, int(round(src_h * scale)))
                        scaled = cv2.resize(frame, (out_w, out_h), interpolation=cv2.INTER_NEAREST)
                        canvas = np.zeros((req_h, req_w, 3), dtype=np.uint8)
                        y0 = (req_h - out_h) // 2
                        x0 = (req_w - out_w) // 2
                        canvas[y0 : y0 + out_h, x0 : x0 + out_w] = scaled
                        return canvas

            renderer, rw, rh = self._get_main_renderer(req_w, req_h)

            if view_mode == "top_down":
                renderer.update_scene(
                    self.world.data, camera="cam_topdown", scene_option=self._topdown_scene_option
                )
            elif view_mode in ("drone_fpv", "drone_fpv_secondary", "drone_fpv_sensor"):
                handle = self.world.drones.get(target_did) or next(iter(self.world.drones.values()))
                if view_mode == "drone_fpv_secondary" and len(handle.camera_names) > 1:
                    cam_name = handle.camera_names[1]
                elif handle.camera_names:
                    cam_name = handle.camera_names[0]
                else:
                    cam_name = f"{handle.prefix}chase_fpv"
                renderer.update_scene(
                    self.world.data, camera=cam_name, scene_option=self._view_scene_option
                )
            else:
                cam = mujoco.MjvCamera()
                cam.type = mujoco.mjtCamera.mjCAMERA_FREE
                handle = self.world.drones.get(target_did) or next(iter(self.world.drones.values()))
                pos = self.world.data.xpos[handle.body_id]
                cam.lookat[:] = [float(pos[0]), float(pos[1]), max(0.6, float(pos[2]))]
                cam.distance = float(np.clip(distance, 1.0, 18.0)) if distance is not None else self.orbit_distance
                cam.azimuth = (float(azimuth) % 360.0) if azimuth is not None else self.orbit_azimuth
                cam.elevation = float(np.clip(elevation, -85.0, -4.0)) if elevation is not None else self.orbit_elevation
                renderer.update_scene(
                    self.world.data, camera=cam, scene_option=self._view_scene_option
                )

            rgb = renderer.render()
            if rgb.shape[1] != req_w or rgb.shape[0] != req_h:
                return cv2.resize(rgb, (req_w, req_h), interpolation=cv2.INTER_AREA)
            return rgb.copy()

    def render_view_jpeg_b64(
        self,
        view_mode: str = "third_person",
        width: int = 1920,
        height: int = 1080,
        focus_drone_id: Optional[str] = None,
        azimuth: Optional[float] = None,
        elevation: Optional[float] = None,
        distance: Optional[float] = None,
        jpeg_quality: int = 88,
    ) -> Optional[str]:
        """Render requested view mode at native resolution as base64 JPEG without mutating shared camera state."""
        rgb = self.render_view_rgb(
            view_mode=view_mode,
            width=width,
            height=height,
            focus_drone_id=focus_drone_id,
            azimuth=azimuth,
            elevation=elevation,
            distance=distance,
        )
        return encode_rgb_jpeg_b64(rgb, jpeg_quality=jpeg_quality)

    def get_telemetry(self, include_privileged_host_info: bool = False) -> Dict[str, Any]:
        """Build telemetry snapshot for UI clients.
        CRITICAL: Participant clients NEVER receive ground-truth hoop/object coordinates!
        Only host-privileged inspection receives ground-truth target locations.
        """
        with self._lock:
            if self.scorer is not None:
                self.scorer.ensure_synced()
            drones_info: Dict[str, Any] = {}
            for dcfg in self.drone_configs:
                did = dcfg.drone_id
                bat = self.propulsion[did].battery.get_state()
                obs = self._last_observations.get(did) or {}
                runner = self.runners.get(did)
                crashed = bool(self.scorer and self.scorer.is_drone_crashed(did))

                if crashed:
                    drone_status = "crashed"
                elif runner is not None:
                    drone_status = runner.status
                elif self.status == "running":
                    drone_status = "running"
                else:
                    drone_status = "idle"

                handle = self.world.drones.get(did) if self.world else None
                d_entry: Dict[str, Any] = {
                    "drone_id": did,
                    "name": dcfg.name,
                    "color_hex": dcfg.color_hex,
                    "status": drone_status,
                    "num_cameras": len(handle.camera_names) if handle else 0,
                    "battery_pct": round(bat.soc * 100.0, 1),
                    "battery_v": round(bat.terminal_v, 2),
                    "current_a": round(bat.current_a, 1),
                    "energy_wh": round(bat.energy_used_wh, 4),
                    "depleted": bat.depleted,
                    "motor_rpms": [round(float(r), 0) for r in self.propulsion[did].motor_rpms],
                    "motor_cmds": [round(float(c), 3) for c in self._motor_cmds[did]],
                    "imu": obs.get("imu"),
                    "barometer": obs.get("barometer"),
                    "ultrasonic": obs.get("ultrasonic"),
                    "lidar": obs.get("lidar"),
                    "gripper": obs.get("gripper"),
                    "logs": list(runner.logs[-15:]) if runner else [],
                    "last_error": runner.last_error if runner else None,
                    "error_line": runner.last_error_line if runner else None,
                    "traceback": runner.last_traceback if runner else None,
                    "score": self.scorer.get_drone_score_dict(did) if self.scorer else {},
                }
                if include_privileged_host_info and handle is not None and self.world is not None:
                    pos = self.world.data.xpos[handle.body_id]
                    d_entry["true_pos_m"] = [round(float(pos[0]), 3), round(float(pos[1]), 3), round(float(pos[2]), 3)]
                drones_info[did] = d_entry

            out: Dict[str, Any] = {
                "session_id": self.session_id,
                "team_id": self.team_id,
                "status": self.status,
                "track": self.settings.track,
                "sim_time": round(self.sim_time, 2),
                "duration_s": self.settings.duration_s,
                "error_message": self.error_message,
                "focus_drone_id": self.focus_drone_id,
                "score": self.scorer.state.to_dict() if self.scorer else {},
                "drones": drones_info,
                "replay_length": len(self.replay_frames),
                "replay_mode": self.replay_mode,
                "replay_index": self.replay_index,
                "audit_log": self.audit_log[-20:],
            }
            if include_privileged_host_info and self.world:
                out["host_ground_truth"] = {
                    "hoops": [{"index": h.index, "center": h.center, "radius_m": h.radius_m} for h in self.world.hoops],
                    "objects": [
                        {
                            "obj_id": o.obj_id,
                            "type": o.obj_type,
                            "pos": [round(float(v), 3) for v in self.world.data.xpos[self.world.object_body_ids[o.obj_id]]],
                        }
                        for o in self.world.objects
                    ],
                    "drop_zones": [{"zone_id": dz.zone_id, "center": dz.center, "radius_m": dz.radius_m} for dz in self.world.drop_zones],
                }
            return out
