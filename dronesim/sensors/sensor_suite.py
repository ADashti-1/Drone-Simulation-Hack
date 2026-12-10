"""Realistic noisy & latent sensor simulation (Camera, 360° LiDAR, Ultrasonic, IMU, Barometer, Gripper tactile).

CRITICAL FAIRNESS RULE:
Outputs strictly physical sensor observations (pixels, range arrays, IMU/baro numbers).
NEVER exposes ground-truth positions, object IDs, geom names, or hoop coordinates.
"""

from __future__ import annotations

import collections
import math
from typing import Any, Deque, Dict, List, Optional, Tuple

import cv2
import mujoco
import numpy as np

from ..environment.world_assembler import AssembledWorld, DroneHandle
from ..hardware.catalog import FLIGHT_CONTROLLERS, GRIPPERS, SENSORS, SensorSpec


class LatencyQueue:
    """Delays sensor measurements by latency_s so autonomy sees realistic sensor lag."""

    def __init__(self, latency_s: float) -> None:
        self.latency_s = max(0.0, float(latency_s))
        self._buf: Deque[Tuple[float, Any]] = collections.deque(maxlen=64)
        self._latest_delivered: Any = None

    def reset(self) -> None:
        self._buf.clear()
        self._latest_delivered = None

    def push(self, sim_time: float, value: Any) -> None:
        self._buf.append((sim_time + self.latency_s, value))

    def read(self, sim_time: float) -> Any:
        while self._buf and self._buf[0][0] <= sim_time + 1e-9:
            _, self._latest_delivered = self._buf.popleft()
        return self._latest_delivered


class DroneSensorSuite:
    """Simulates ONLY the sensors physically installed on a given DroneHandle."""

    def __init__(
        self,
        world: AssembledWorld,
        handle: DroneHandle,
        seed: int = 1234,
        enable_camera_render: bool = True,
    ) -> None:
        self.world = world
        self.handle = handle
        self.config = handle.config
        self.rng = np.random.default_rng(seed)
        self.enable_camera_render = enable_camera_render

        fc_spec = FLIGHT_CONTROLLERS[self.config.fc_id]
        self.installed_cameras: List[Tuple[str, SensorSpec, Dict[str, Any]]] = []
        self.lidar_spec: Optional[SensorSpec] = None
        self.lidar_params: Dict[str, Any] = {}
        self.ultrasonics: List[Tuple[str, SensorSpec, Dict[str, Any], Tuple[float, float, float]]] = []
        self.baro_spec: Optional[SensorSpec] = None
        self.baro_params: Dict[str, Any] = {}
        self.imu_spec: Optional[SensorSpec] = None

        cam_i = 0
        for s_inst in self.config.sensors:
            spec = SENSORS.get(s_inst.sensor_id)
            if spec is None:
                continue
            merged_params = dict(spec.params)
            merged_params.update(s_inst.custom_params)
            if spec.category == "camera":
                cam_name = f"{handle.prefix}cam_{cam_i}"
                self.installed_cameras.append((cam_name, spec, merged_params))
                cam_i += 1
            elif spec.category == "lidar" and self.lidar_spec is None:
                self.lidar_spec = spec
                self.lidar_params = merged_params
            elif spec.category == "ultrasonic":
                self.ultrasonics.append((s_inst.mount_name, spec, merged_params, s_inst.offset_m))
            elif spec.category == "barometer" and self.baro_spec is None:
                self.baro_spec = spec
                self.baro_params = merged_params
            elif spec.category == "imu":
                self.imu_spec = spec

        # IMU noise parameters (external tactical IMU overrides FC onboard IMU if installed)
        if self.imu_spec is not None:
            p = self.imu_spec.params
            self.accel_noise = float(p.get("accel_noise_std", 0.02))
            self.gyro_noise = float(p.get("gyro_noise_std", 0.003))
            self.accel_bias_std = float(p.get("accel_bias_std", self.accel_noise * 0.35))
            self.gyro_bias_std = float(p.get("gyro_bias_std", self.gyro_noise * 0.35))
            self.imu_drift_rate = float(p.get("drift_rate", 0.00015))
            self.imu_rate_hz = self.imu_spec.sample_rate_hz
            imu_lat = self.imu_spec.latency_s
        else:
            self.accel_noise = fc_spec.imu_accel_noise
            self.gyro_noise = fc_spec.imu_gyro_noise
            self.accel_bias_std = self.accel_noise * 0.35
            self.gyro_bias_std = self.gyro_noise * 0.35
            self.imu_drift_rate = fc_spec.imu_bias_drift
            self.imu_rate_hz = min(200.0, float(fc_spec.control_rate_hz))
            imu_lat = 0.004

        self.accel_bias = self.rng.normal(0.0, self.accel_bias_std, size=3)
        self.gyro_bias = self.rng.normal(0.0, self.gyro_bias_std, size=3)

        # Barometer drift state
        if self.baro_spec is not None:
            self.baro_offset = float(self.rng.normal(0.0, self.baro_params.get("initial_offset_std_m", 0.12)))
            self.baro_noise = float(self.baro_params.get("altitude_noise_std_m", 0.08))
            self.baro_drift_rate = float(self.baro_params.get("pressure_drift_m_per_s", 0.004))
            self.baro_q = LatencyQueue(self.baro_spec.latency_s)
        else:
            self.baro_offset = 0.0
            self.baro_noise = 0.0
            self.baro_drift_rate = 0.0
            self.baro_q = LatencyQueue(0.0)

        self.imu_q = LatencyQueue(imu_lat)
        self.lidar_q = LatencyQueue(self.lidar_spec.latency_s if self.lidar_spec else 0.0)
        self.ultra_qs = [LatencyQueue(spec.latency_s) for _, spec, _, _ in self.ultrasonics]
        self.cam_qs = [LatencyQueue(spec.latency_s) for _, spec, _ in self.installed_cameras]

        # Sample timers
        self._last_imu_t = -1e9
        self._last_baro_t = -1e9
        self._last_lidar_t = -1e9
        self._last_ultra_ts = [-1e9] * len(self.ultrasonics)
        self._last_cam_ts = [-1e9] * len(self.installed_cameras)

        # Offscreen renderers + distortion lookup maps per camera
        self._cam_renderers: List[Optional[mujoco.Renderer]] = []
        self._cam_distort_maps: List[Optional[Tuple[np.ndarray, np.ndarray]]] = []
        for _, _, params in self.installed_cameras:
            w = int(params.get("width", 160))
            h = int(params.get("height", 120))
            k1 = float(params.get("distortion_k1", 0.0))
            if abs(k1) > 1e-4:
                self._cam_distort_maps.append(self._make_barrel_maps(w, h, k1))
            else:
                self._cam_distort_maps.append(None)
            self._cam_renderers.append(None)  # lazily initialized on first render

        # Precompute LiDAR unit ray directions in body XY plane
        if self.lidar_spec is not None:
            n_rays = int(self.lidar_params.get("num_rays", 180))
            self.lidar_angles = np.linspace(0.0, 2.0 * math.pi, n_rays, endpoint=False)
            self._lidar_angles_list = self.lidar_angles.tolist()
            self._lidar_local_dirs = np.column_stack(
                [np.cos(self.lidar_angles), np.sin(self.lidar_angles), np.zeros(n_rays)]
            )
            self._lidar_gids = np.zeros(n_rays, dtype=np.int32)
            self._lidar_dists = np.zeros(n_rays, dtype=np.float64)
        else:
            self.lidar_angles = np.zeros(0)
            self._lidar_angles_list = []
            self._lidar_local_dirs = np.zeros((0, 3))
            self._lidar_gids = np.zeros(0, dtype=np.int32)
            self._lidar_dists = np.zeros(0, dtype=np.float64)

        self._latest_cam_rgb: List[Optional[np.ndarray]] = [None] * len(self.installed_cameras)
        # Hide internal MuJoCo debug sites in onboard sensor camera renders
        self._cam_scene_option = mujoco.MjvOption()
        self._cam_scene_option.sitegroup[:] = 0

    @staticmethod
    def _make_barrel_maps(w: int, h: int, k1: float) -> Tuple[np.ndarray, np.ndarray]:
        """Precompute OpenCV remap grids for realistic radial barrel lens distortion."""
        cx, cy = (w - 1) * 0.5, (h - 1) * 0.5
        xx, yy = np.meshgrid(np.arange(w, dtype=np.float32), np.arange(h, dtype=np.float32))
        nx = (xx - cx) / max(cx, 1.0)
        ny = (yy - cy) / max(cy, 1.0)
        r2 = nx * nx + ny * ny
        # Inverse radial distortion factor
        scale = 1.0 - k1 * r2
        map_x = (nx * scale * cx + cx).astype(np.float32)
        map_y = (ny * scale * cy + cy).astype(np.float32)
        return map_x, map_y

    def close(self) -> None:
        for r in self._cam_renderers:
            if r is not None:
                try:
                    r.close()
                except Exception:
                    pass
        self._cam_renderers = [None] * len(self._cam_renderers)

    def reset(self, seed: Optional[int] = None) -> None:
        if seed is not None:
            self.rng = np.random.default_rng(seed)
        self.accel_bias = self.rng.normal(0.0, self.accel_bias_std, size=3)
        self.gyro_bias = self.rng.normal(0.0, self.gyro_bias_std, size=3)
        if self.baro_spec is not None:
            self.baro_offset = float(self.rng.normal(0.0, self.baro_params.get("initial_offset_std_m", 0.12)))
        self.imu_q.reset()
        self.baro_q.reset()
        self.lidar_q.reset()
        for q in self.ultra_qs:
            q.reset()
        for q in self.cam_qs:
            q.reset()
        self._last_imu_t = -1e9
        self._last_baro_t = -1e9
        self._last_lidar_t = -1e9
        self._last_ultra_ts = [-1e9] * len(self.ultrasonics)
        self._last_cam_ts = [-1e9] * len(self.installed_cameras)
        self._latest_cam_rgb = [None] * len(self.installed_cameras)

    def update(self, sim_time: float, dt: float, shared_renderer: Optional[mujoco.Renderer] = None) -> None:
        """Sample sensors whose update period has elapsed and push into latency queues."""
        m, d = self.world.model, self.world.data
        h = self.handle
        rot = d.xmat[h.body_id].reshape(3, 3)
        pos = d.xpos[h.body_id]

        # 1. IMU (always present on FC)
        if sim_time - self._last_imu_t >= (1.0 / self.imu_rate_hz) - 1e-6:
            self._last_imu_t = sim_time
            # Drift random walk
            self.accel_bias += self.rng.normal(0.0, self.imu_drift_rate * math.sqrt(max(dt, 1e-4)), size=3)
            self.gyro_bias += self.rng.normal(0.0, self.imu_drift_rate * 0.5 * math.sqrt(max(dt, 1e-4)), size=3)
            raw_acc = d.sensordata[h.accel_adr : h.accel_adr + 3]
            raw_gyr = d.sensordata[h.gyro_adr : h.gyro_adr + 3]
            acc_meas = raw_acc + self.accel_bias + self.rng.normal(0.0, self.accel_noise, size=3)
            gyr_meas = raw_gyr + self.gyro_bias + self.rng.normal(0.0, self.gyro_noise, size=3)
            self.imu_q.push(
                sim_time,
                {
                    "accel": acc_meas.astype(np.float64).tolist(),
                    "gyro": gyr_meas.astype(np.float64).tolist(),
                    "timestamp": sim_time,
                },
            )

        # 2. Barometer
        if self.baro_spec is not None and (sim_time - self._last_baro_t >= (1.0 / self.baro_spec.sample_rate_hz) - 1e-6):
            elapsed = max(dt, sim_time - self._last_baro_t) if self._last_baro_t > -1e8 else dt
            self._last_baro_t = sim_time
            self.baro_offset += float(self.rng.normal(0.0, self.baro_drift_rate * math.sqrt(elapsed)))
            alt_est = float(pos[2]) + self.baro_offset + float(self.rng.normal(0.0, self.baro_noise))
            # Convert to realistic pressure in Pa (~101325 Pa at z=0, -12 Pa/m)
            pressure_pa = 101325.0 - 12.01 * alt_est
            self.baro_q.push(
                sim_time,
                {
                    "altitude_m": alt_est,
                    "pressure_pa": pressure_pa,
                    "timestamp": sim_time,
                },
            )

        # 3. 360-degree Planar LiDAR (uses mj_multiRay against real geometry, zero object IDs)
        if self.lidar_spec is not None and (sim_time - self._last_lidar_t >= (1.0 / self.lidar_spec.sample_rate_hz) - 1e-6):
            self._last_lidar_t = sim_time
            origin = d.site_xpos[h.lidar_site_id].copy() if h.lidar_site_id >= 0 else (pos + rot @ np.array([0.0, 0.0, 0.06]))
            world_dirs = (rot @ self._lidar_local_dirs.T).T.astype(np.float64)
            n_rays = len(self.lidar_angles)
            max_r = float(self.lidar_params.get("max_range_m", 12.0))
            min_r = float(self.lidar_params.get("min_range_m", 0.15))
            noise_std = float(self.lidar_params.get("range_noise_std_m", 0.02))
            dropout_p = float(self.lidar_params.get("dropout_prob", 0.02))

            mujoco.mj_multiRay(
                m,
                d,
                origin.astype(np.float64),
                world_dirs.flatten(),
                None,
                1,
                h.body_id,
                self._lidar_gids,
                self._lidar_dists,
                None,
                n_rays,
                max_r,
            )
            ranges = self._lidar_dists.copy()
            # Re-trace any ray that clipped a child body (e.g. gripper finger) of this drone
            if h.drone_geom_set:
                gid_out = np.zeros(1, dtype=np.int32)
                for r_i in range(n_rays):
                    if int(self._lidar_gids[r_i]) in h.drone_geom_set and ranges[r_i] >= 0.0:
                        ranges[r_i] = self._raycast_excluding_self(
                            m, d, origin, world_dirs[r_i], max_r, h.body_id, h.drone_geom_set, gid_out
                        )
            # Filter misses (<0) or out-of-bounds
            invalid = (ranges < min_r) | (ranges > max_r)
            ranges = np.where(invalid, max_r, ranges + self.rng.normal(0.0, noise_std, size=n_rays))
            # Random sensor dropouts
            if dropout_p > 0.0:
                drops = self.rng.random(n_rays) < dropout_p
                ranges = np.where(drops, max_r, ranges)
            ranges = np.clip(ranges, min_r, max_r)
            self.lidar_q.push(
                sim_time,
                {
                    "angles_rad": self._lidar_angles_list,
                    "ranges_m": np.round(ranges, 4).tolist(),
                    "min_range_m": min_r,
                    "max_range_m": max_r,
                    "timestamp": sim_time,
                },
            )

        # 4. Ultrasonic distance sensors (cone raycast)
        for idx, (mount_name, spec, params, offset) in enumerate(self.ultrasonics):
            if sim_time - self._last_ultra_ts[idx] >= (1.0 / spec.sample_rate_hz) - 1e-6:
                self._last_ultra_ts[idx] = sim_time
                origin = pos + rot @ np.array(offset, dtype=np.float64)
                base_dir = np.array(params.get("direction", [0.0, 0.0, -1.0]), dtype=np.float64)
                base_dir /= max(np.linalg.norm(base_dir), 1e-6)
                fov_half = math.radians(float(params.get("fov_deg", 18.0)) * 0.5)
                max_r = float(params.get("max_range_m", 4.0))
                min_r = float(params.get("min_range_m", 0.05))
                noise_std = float(params.get("noise_std_m", 0.015))

                # Build 5 rays (center + 4 cone edges)
                ref = np.array([1.0, 0.0, 0.0]) if abs(base_dir[0]) < 0.8 else np.array([0.0, 1.0, 0.0])
                u = np.cross(base_dir, ref)
                u /= np.linalg.norm(u)
                v = np.cross(base_dir, u)
                cone_dirs_local = [base_dir]
                for ang in (0.0, 0.5 * math.pi, math.pi, 1.5 * math.pi):
                    cdir = base_dir * math.cos(fov_half) + (u * math.cos(ang) + v * math.sin(ang)) * math.sin(fov_half)
                    cone_dirs_local.append(cdir / np.linalg.norm(cdir))

                best_dist = max_r
                gid_out = np.zeros(1, dtype=np.int32)
                for ldir in cone_dirs_local:
                    wdir = rot @ ldir
                    dist = self._raycast_excluding_self(
                        m, d, origin, wdir, max_r, h.body_id, h.drone_geom_set, gid_out
                    )
                    if 0.0 <= dist < best_dist:
                        best_dist = dist

                if best_dist < max_r:
                    best_dist = float(np.clip(best_dist + self.rng.normal(0.0, noise_std), min_r, max_r))
                self.ultra_qs[idx].push(
                    sim_time,
                    {
                        "mount": mount_name,
                        "distance_m": round(best_dist, 4),
                        "min_range_m": min_r,
                        "max_range_m": max_r,
                        "timestamp": sim_time,
                    },
                )

        # 5. Onboard Cameras (real MuJoCo rendered geometry + distortion + motion blur + noise)
        if self.enable_camera_render:
            lin_speed = float(np.linalg.norm(d.qvel[h.freejoint_qvel_adr : h.freejoint_qvel_adr + 3]))
            ang_speed = float(np.linalg.norm(d.qvel[h.freejoint_qvel_adr + 3 : h.freejoint_qvel_adr + 6]))
            for idx, (cam_name, spec, params) in enumerate(self.installed_cameras):
                if sim_time - self._last_cam_ts[idx] >= (1.0 / spec.sample_rate_hz) - 1e-6:
                    self._last_cam_ts[idx] = sim_time
                    w = int(params.get("width", 160))
                    h_px = int(params.get("height", 120))
                    if shared_renderer is not None:
                        shared_renderer.update_scene(d, camera=cam_name, scene_option=self._cam_scene_option)
                        shared_renderer.scene.flags[mujoco.mjtRndFlag.mjRND_SHADOW] = 0
                        shared_renderer.scene.flags[mujoco.mjtRndFlag.mjRND_REFLECTION] = 0
                        raw_frame = shared_renderer.render()
                        frame = self._crop_and_resize(raw_frame, w, h_px)
                    else:
                        renderer = self._cam_renderers[idx]
                        if renderer is None:
                            renderer = mujoco.Renderer(m, height=h_px, width=w)
                            self._cam_renderers[idx] = renderer
                        renderer.update_scene(d, camera=cam_name, scene_option=self._cam_scene_option)
                        renderer.scene.flags[mujoco.mjtRndFlag.mjRND_SHADOW] = 0
                        renderer.scene.flags[mujoco.mjtRndFlag.mjRND_REFLECTION] = 0
                        frame = renderer.render().copy()  # uint8 (H, W, 3)

                    # Exposure adjustment
                    exposure = float(params.get("exposure", 1.0))
                    if abs(exposure - 1.0) > 1e-3:
                        frame = np.clip(frame.astype(np.float32) * exposure, 0, 255).astype(np.uint8)

                    # Radial barrel lens distortion (especially visible on Wide / Ultrawide Pi Cam 3)
                    dmap = self._cam_distort_maps[idx]
                    if dmap is not None:
                        frame = cv2.remap(frame, dmap[0], dmap[1], interpolation=cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT)

                    # Velocity-coupled motion blur
                    blur_coeff = float(params.get("motion_blur", 0.15))
                    blur_px = int(round((lin_speed * 0.8 + ang_speed * 1.4) * blur_coeff * 3.0))
                    if blur_px >= 2:
                        ksize = min(9, blur_px | 1)
                        frame = cv2.GaussianBlur(frame, (ksize, 1), 0)

                    # Realistic CMOS read noise
                    noise_std = float(params.get("noise_std", 3.5))
                    if noise_std > 0.1:
                        noise = self.rng.normal(0.0, noise_std, size=frame.shape).astype(np.float32)
                        frame = np.clip(frame.astype(np.float32) + noise, 0.0, 255.0).astype(np.uint8)

                    self._latest_cam_rgb[idx] = frame
                    self.cam_qs[idx].push(sim_time, frame)

    @staticmethod
    def _raycast_excluding_self(
        m: mujoco.MjModel,
        d: mujoco.MjData,
        origin: np.ndarray,
        direction: np.ndarray,
        max_range: float,
        body_id: int,
        self_geoms: Any,
        gid_out: np.ndarray,
    ) -> float:
        """Trace a ray past any child-body geoms belonging to this drone (e.g. gripper fingers)."""
        cur_origin = np.asarray(origin, dtype=np.float64)
        wdir = np.asarray(direction, dtype=np.float64)
        accum = 0.0
        for _ in range(4):
            dist = float(mujoco.mj_ray(m, d, cur_origin, wdir, None, 1, body_id, gid_out))
            if dist < 0.0:
                return -1.0
            total = accum + dist
            if total > max_range:
                return -1.0
            if int(gid_out[0]) not in self_geoms:
                return total
            step_fwd = dist + 0.004
            accum += step_fwd
            cur_origin = cur_origin + wdir * step_fwd
        return -1.0

    @staticmethod
    def _crop_and_resize(raw_frame: np.ndarray, target_w: int, target_h: int) -> np.ndarray:
        """Preserve exact vertical FOV / aspect ratio when resizing from a shared renderer."""
        src_h, src_w = raw_frame.shape[:2]
        if src_w == target_w and src_h == target_h:
            return raw_frame.copy()
        target_aspect = target_w / float(target_h)
        src_aspect = src_w / float(src_h)
        cropped = raw_frame
        if abs(src_aspect - target_aspect) > 0.02:
            if src_aspect > target_aspect:
                new_w = max(1, int(round(src_h * target_aspect)))
                x0 = (src_w - new_w) // 2
                cropped = raw_frame[:, x0 : x0 + new_w]
            else:
                new_h = max(1, int(round(src_w / target_aspect)))
                y0 = (src_h - new_h) // 2
                cropped = raw_frame[y0 : y0 + new_h, :]
        return cv2.resize(cropped, (target_w, target_h), interpolation=cv2.INTER_AREA)

    def _read_gripper_feedback(self) -> Optional[Dict[str, Any]]:
        """Return ONLY permitted hardware-level tactile/servo gripper feedback (zero object IDs)."""
        h = self.handle
        if h.gripper_left_joint_qpos_adr < 0 or not self.config.gripper_id:
            return None
        d = self.world.data
        half_l = float(d.qpos[h.gripper_left_joint_qpos_adr])
        half_r = float(d.qpos[h.gripper_right_joint_qpos_adr])
        width_m = half_l + half_r

        # Check tactile contact on left and right finger pads (never reveal what geom was touched!)
        left_pad = h.grip_left_pad_id
        right_pad = h.grip_right_pad_id
        left_hit = False
        right_hit = False
        drone_set = h.drone_geom_set
        for ci in range(d.ncon):
            con = d.contact[ci]
            g1, g2 = int(con.geom1), int(con.geom2)
            if g1 == left_pad and g2 not in drone_set:
                left_hit = True
            elif g2 == left_pad and g1 not in drone_set:
                left_hit = True
            if g1 == right_pad and g2 not in drone_set:
                right_hit = True
            elif g2 == right_pad and g1 not in drone_set:
                right_hit = True

        spec = GRIPPERS[self.config.gripper_id]
        grip_force_proxy = float(abs(d.actuator_force[h.gripper_left_act_id]) + abs(d.actuator_force[h.gripper_right_act_id])) * 0.5
        return {
            "opening_width_m": round(width_m, 4),
            "max_width_m": spec.max_open_width_m,
            "left_pad_contact": left_hit,
            "right_pad_contact": right_hit,
            "object_grasped_sensor": bool(left_hit and right_hit and width_m > spec.min_close_width_m * 1.15),
            "grip_force_n": round(grip_force_proxy, 2),
        }

    def get_observation(
        self,
        sim_time: float,
        battery_info: Dict[str, Any],
        motor_rpms: np.ndarray,
    ) -> Dict[str, Any]:
        """Build the strictly sanitized observation packet delivered to participant Python code.
        ONLY includes sensors physically installed on this drone. ZERO ground truth.
        """
        imu = self.imu_q.read(sim_time)
        baro = self.baro_q.read(sim_time) if self.baro_spec is not None else None
        lidar = self.lidar_q.read(sim_time) if self.lidar_spec is not None else None

        ultras: Dict[str, Any] = {}
        for idx, (mount_name, _, _, _) in enumerate(self.ultrasonics):
            val = self.ultra_qs[idx].read(sim_time)
            if val is not None:
                ultras[mount_name] = val

        # Primary ultrasonic convenience value (downward preferred, else first)
        primary_ultra = ultras.get("bottom") or (next(iter(ultras.values())) if ultras else None)

        cameras_list: List[Optional[np.ndarray]] = []
        for idx in range(len(self.installed_cameras)):
            cameras_list.append(self.cam_qs[idx].read(sim_time))

        primary_cam = cameras_list[0] if cameras_list else None
        secondary_cam = cameras_list[1] if len(cameras_list) > 1 else None

        return {
            "sim_time": round(sim_time, 4),
            "camera": primary_cam,
            "camera_secondary": secondary_cam,
            "lidar": lidar,
            "imu": imu,
            "barometer": baro,
            "ultrasonic": primary_ultra,
            "ultrasonics": ultras,
            "gripper": self._read_gripper_feedback(),
            "battery": {
                "voltage_v": round(float(battery_info.get("terminal_v", 0.0)), 3),
                "current_a": round(float(battery_info.get("current_a", 0.0)), 2),
                "percentage": round(float(battery_info.get("soc", 0.0)) * 100.0, 2),
                "depleted": bool(battery_info.get("depleted", False)),
            },
            "motor_rpms": [round(float(r), 1) for r in motor_rpms],
            "installed_sensors": [s.sensor_id for s in self.config.sensors],
            "has_gripper": bool(self.config.gripper_id),
        }

    def get_latest_camera_frame(self, index: int = 0) -> Optional[np.ndarray]:
        """Return latest noisy camera frame (for UI drone FPV view)."""
        if 0 <= index < len(self._latest_cam_rgb):
            return self._latest_cam_rgb[index]
        return None
