"""Independent server-side competition scoring and verification for Track A & Track B.

STRICT INTEGRITY: Only the trusted simulation server runs this verifier.
Participant code can never read ground truth or self-report scores.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional, Set, Tuple

import mujoco
import numpy as np

from ..environment.world_assembler import AssembledWorld, DroneHandle
from .settings import CompetitionSettings


@dataclass
class ScoreEvent:
    sim_time: float
    drone_id: str
    event_type: str
    points: float
    detail: str


@dataclass
class CompetitionScoreState:
    track: str
    total_score: float = 0.0
    hoops_completed: int = 0
    hoops_total: int = 0
    hoops_missed: int = 0
    objects_discovered: int = 0
    objects_picked_up: int = 0
    objects_delivered: int = 0
    objects_total: int = 0
    accidental_drops: int = 0
    failed_grasps: int = 0
    collisions: int = 0
    crashes: int = 0
    out_of_bounds_count: int = 0
    instability_events: int = 0
    energy_used_wh: float = 0.0
    completion_time_s: Optional[float] = None
    completed: bool = False
    events: List[ScoreEvent] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["total_score"] = round(self.total_score, 2)
        d["energy_used_wh"] = round(self.energy_used_wh, 4)
        d["events"] = [asdict(e) for e in self.events[-40:]]
        return d


class CompetitionScorer:
    """Independently verifies Track A hoop crossings and Track B physical grasps/deliveries."""

    def __init__(self, world: AssembledWorld, settings: CompetitionSettings) -> None:
        self.world = world
        self.settings = settings
        self.state = CompetitionScoreState(
            track=world.track,
            hoops_total=len(world.hoops),
            objects_total=len(world.objects),
        )
        # Per-drone previous positions & cooldowns
        self._prev_pos: Dict[str, np.ndarray] = {}
        self._last_collision_t: Dict[str, float] = {}
        self._crashed_drones: Set[str] = set()
        self._last_oob_t: Dict[str, float] = {}
        self._instability_accum: Dict[str, float] = {}
        self._stability_good_time: float = 0.0
        self._total_flight_time: float = 0.0

        # Track A state
        self._completed_hoops: Set[int] = set()
        self._missed_hoops: Set[int] = set()
        self._hoop_prev_signed: Dict[Tuple[str, int], float] = {}

        # Track B state
        self._discovered_objs: Set[str] = set()
        self._picked_objs: Set[str] = set()
        self._delivered_objs: Set[str] = set()
        self._currently_held: Dict[str, Optional[str]] = {}  # drone_id -> obj_id
        self._prev_gripper_closed: Dict[str, bool] = {}
        self._obj_start_z: Dict[str, float] = {o.obj_id: o.spawn_pos[2] for o in world.objects}
        self._floor_geom_id = mujoco.mj_name2id(world.model, mujoco.mjtObj.mjOBJ_GEOM, "lab_floor")

        for did, handle in world.drones.items():
            self._prev_pos[did] = world.data.xpos[handle.body_id].copy()
            self._last_collision_t[did] = -10.0
            self._last_oob_t[did] = -10.0
            self._instability_accum[did] = 0.0
            self._currently_held[did] = None
            self._prev_gripper_closed[did] = False

    def _add_event(self, sim_time: float, drone_id: str, etype: str, pts: float, detail: str) -> None:
        self.state.total_score += pts
        self.state.events.append(
            ScoreEvent(
                sim_time=round(sim_time, 2),
                drone_id=drone_id,
                event_type=etype,
                points=round(pts, 2),
                detail=detail,
            )
        )

    def update(self, sim_time: float, dt: float, energy_used_wh: float) -> None:
        self.state.energy_used_wh = energy_used_wh
        m, d = self.world.model, self.world.data
        (min_x, min_y, _), (max_x, max_y, max_z) = self.world.lab.flight_bounds

        for did, handle in self.world.drones.items():
            pos = d.xpos[handle.body_id].copy()
            rot = d.xmat[handle.body_id].reshape(3, 3)
            angvel = d.qvel[handle.freejoint_qvel_adr + 3 : handle.freejoint_qvel_adr + 6]
            up_z = float(rot[2, 2])  # 1.0 when upright, < 0.25 when flipped

            if pos[2] > 0.25:
                self._total_flight_time += dt
                if up_z > 0.85 and float(np.linalg.norm(angvel)) < 2.2:
                    self._stability_good_time += dt

            # 1. Out-of-bounds check
            oob = (pos[0] < min_x or pos[0] > max_x or pos[1] < min_y or pos[1] > max_y or pos[2] > max_z)
            if oob and (sim_time - self._last_oob_t[did] > 2.5):
                self._last_oob_t[did] = sim_time
                self.state.out_of_bounds_count += 1
                pen = self.settings.track_a_weights.out_of_bounds_penalty if self.world.track == "track_a" else -35.0
                self._add_event(sim_time, did, "out_of_bounds", pen, "Drone left permitted laboratory flight volume")

            # 2. Excessive instability check
            if pos[2] > 0.35 and (up_z < 0.45 or float(np.linalg.norm(angvel)) > 8.5):
                self._instability_accum[did] += dt
                if self._instability_accum[did] > 0.65:
                    self._instability_accum[did] = 0.0
                    self.state.instability_events += 1
                    pen = self.settings.track_a_weights.instability_penalty if self.world.track == "track_a" else -15.0
                    self._add_event(sim_time, did, "instability", pen, "Excessive attitude/angular rate instability")
            else:
                self._instability_accum[did] = max(0.0, self._instability_accum[did] - dt * 0.5)

            # 3. Collision & crash detection (ignoring gentle skid landing on floor & gripper-object contact)
            drone_geoms = set(handle.drone_geom_ids)
            grip_geoms = set(handle.gripper_geom_ids)
            obj_geoms = set(self.world.object_geom_ids.values())
            skid_geoms = {
                gid for gid in drone_geoms
                if "skid_" in (mujoco.mj_id2name(m, mujoco.mjtObj.mjOBJ_GEOM, gid) or "")
            }

            hit_obstacle = False
            hit_name = ""
            for ci in range(d.ncon):
                con = d.contact[ci]
                g1, g2 = int(con.geom1), int(con.geom2)
                if (g1 in drone_geoms) == (g2 in drone_geoms):
                    continue
                d_gid = g1 if g1 in drone_geoms else g2
                o_gid = g2 if g1 in drone_geoms else g1
                # Ignore intentional gripper pad contacting Track B retrieval object
                if d_gid in grip_geoms and o_gid in obj_geoms:
                    continue
                # Ignore normal upright landing skid contact on floor at low vertical impact speed
                if d_gid in skid_geoms and o_gid == self._floor_geom_id:
                    vz = float(d.qvel[handle.freejoint_qvel_adr + 2])
                    if up_z > 0.75 and abs(vz) < 1.8:
                        continue
                hit_obstacle = True
                hit_name = mujoco.mj_id2name(m, mujoco.mjtObj.mjOBJ_GEOM, o_gid) or "obstacle"
                break

            if hit_obstacle and (sim_time - self._last_collision_t[did] > 1.2):
                self._last_collision_t[did] = sim_time
                self.state.collisions += 1
                pen = (
                    self.settings.track_a_weights.collision_penalty
                    if self.world.track == "track_a"
                    else self.settings.track_b_weights.collision_penalty
                )
                self._add_event(sim_time, did, "collision", pen, f"Collision with {hit_name}")

            # Crash: inverted near ground or violent flip impact
            if did not in self._crashed_drones and pos[2] < 0.30 and up_z < 0.25 and sim_time > 0.5:
                self._crashed_drones.add(did)
                self.state.crashes += 1
                pen = (
                    self.settings.track_a_weights.crash_penalty
                    if self.world.track == "track_a"
                    else self.settings.track_b_weights.crash_penalty
                )
                self._add_event(sim_time, did, "crash", pen, "Drone crashed / inverted")

            # 4. Track-specific independent verification
            if self.world.track == "track_a":
                self._verify_track_a(sim_time, did, pos)
            else:
                self._verify_track_b(sim_time, did, handle, pos, rot)

            self._prev_pos[did] = pos

    def _verify_track_a(self, sim_time: float, drone_id: str, pos: np.ndarray) -> None:
        w = self.settings.track_a_weights
        for hoop in self.world.hoops:
            if hoop.index in self._completed_hoops:
                continue
            center = np.array(hoop.center, dtype=np.float64)
            normal = np.array(hoop.normal, dtype=np.float64)
            rel = pos - center
            signed_dist = float(np.dot(rel, normal))
            radial_vec = rel - signed_dist * normal
            radial_dist = float(np.linalg.norm(radial_vec))

            key = (drone_id, hoop.index)
            prev_signed = self._hoop_prev_signed.get(key)
            self._hoop_prev_signed[key] = signed_dist

            if prev_signed is None:
                continue

            # Detect plane crossing (from either approach side, though forward is standard)
            crossed = (prev_signed < 0.0 <= signed_dist) or (prev_signed > 0.0 >= signed_dist)
            if crossed:
                # Interpolate exact crossing radial distance
                denom = abs(signed_dist - prev_signed)
                alpha = abs(prev_signed) / denom if denom > 1e-6 else 0.5
                prev_pos = self._prev_pos[drone_id]
                cross_pos = prev_pos + alpha * (pos - prev_pos)
                cross_rel = cross_pos - center
                cross_rad = float(np.linalg.norm(cross_rel - np.dot(cross_rel, normal) * normal))

                if cross_rad < hoop.radius_m * 0.96:
                    # Successful hoop pass!
                    self._completed_hoops.add(hoop.index)
                    self.state.hoops_completed = len(self._completed_hoops)
                    center_acc = max(0.0, 1.0 - cross_rad / hoop.radius_m)
                    pts = w.hoop_pass_points + w.center_accuracy_bonus * center_acc
                    self._add_event(
                        sim_time,
                        drone_id,
                        "hoop_passed",
                        pts,
                        f"Passed Hoop #{hoop.index + 1} (center accuracy {center_acc*100:.0f}%)",
                    )
                    if self.state.hoops_completed == self.state.hoops_total and not self.state.completed:
                        self.state.completed = True
                        self.state.completion_time_s = round(sim_time, 2)
                        saved_s = max(0.0, self.settings.duration_s - sim_time)
                        stab_ratio = self._stability_good_time / max(self._total_flight_time, 0.1)
                        bonus = (
                            w.sequence_completion_bonus
                            + saved_s * w.time_bonus_per_sec_saved
                            + stab_ratio * w.stability_bonus_max
                        )
                        self._add_event(
                            sim_time,
                            drone_id,
                            "course_completed",
                            bonus,
                            f"Completed all {self.state.hoops_total} hoops in {sim_time:.1f}s!",
                        )
                elif cross_rad < hoop.radius_m * 2.2 and hoop.index not in self._missed_hoops:
                    # Missed hoop: passed beside hoop plane without going through center
                    self._missed_hoops.add(hoop.index)
                    self.state.hoops_missed = len(self._missed_hoops)
                    self._add_event(
                        sim_time,
                        drone_id,
                        "hoop_missed",
                        w.missed_hoop_penalty,
                        f"Missed Hoop #{hoop.index + 1} by {cross_rad - hoop.radius_m:.2f}m",
                    )

    def _verify_track_b(
        self,
        sim_time: float,
        drone_id: str,
        handle: DroneHandle,
        pos: np.ndarray,
        rot: np.ndarray,
    ) -> None:
        w = self.settings.track_b_weights
        m, d = self.world.model, self.world.data
        forward_dir = rot[:, 0]

        # 1. Independent discovery check (object within camera range & forward cone of drone)
        for obj in self.world.objects:
            if obj.obj_id in self._discovered_objs:
                continue
            bid = self.world.object_body_ids[obj.obj_id]
            opos = d.xpos[bid]
            vec = opos - pos
            dist = float(np.linalg.norm(vec))
            if 0.15 < dist < 3.5:
                cos_ang = float(np.dot(vec / dist, forward_dir))
                down_ang = float(np.dot(vec / dist, -rot[:, 2]))
                if cos_ang > 0.45 or down_ang > 0.65:
                    self._discovered_objs.add(obj.obj_id)
                    self.state.objects_discovered = len(self._discovered_objs)
                    self._add_event(
                        sim_time,
                        drone_id,
                        "object_discovered",
                        w.object_discovered_points,
                        f"Discovered {obj.obj_type} ({obj.obj_id})",
                    )

        # 2. Physical grasp verification (BOTH gripper pads touching the same object + physical lift)
        left_pad = mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_GEOM, f"{handle.prefix}grip_left_pad")
        right_pad = mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_GEOM, f"{handle.prefix}grip_right_pad")
        left_lip = mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_GEOM, f"{handle.prefix}grip_left_lip")
        right_lip = mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_GEOM, f"{handle.prefix}grip_right_lip")
        left_set = {g for g in (left_pad, left_lip) if g >= 0}
        right_set = {g for g in (right_pad, right_lip) if g >= 0}

        grasped_obj_now: Optional[str] = None
        if left_set and right_set:
            left_objs: Set[str] = set()
            right_objs: Set[str] = set()
            gid_to_oid = {gid: oid for oid, gid in self.world.object_geom_ids.items()}
            for ci in range(d.ncon):
                con = d.contact[ci]
                g1, g2 = int(con.geom1), int(con.geom2)
                if g1 in left_set and g2 in gid_to_oid:
                    left_objs.add(gid_to_oid[g2])
                elif g2 in left_set and g1 in gid_to_oid:
                    left_objs.add(gid_to_oid[g1])
                if g1 in right_set and g2 in gid_to_oid:
                    right_objs.add(gid_to_oid[g2])
                elif g2 in right_set and g1 in gid_to_oid:
                    right_objs.add(gid_to_oid[g1])
            both = left_objs & right_objs
            if both:
                grasped_obj_now = next(iter(both))

        # Check failed grasp attempt (gripper fully closed on empty air)
        if handle.gripper_left_joint_qpos_adr >= 0:
            grip_w = float(d.qpos[handle.gripper_left_joint_qpos_adr] + d.qpos[handle.gripper_right_joint_qpos_adr])
            is_closed = grip_w < 0.022
            if is_closed and not self._prev_gripper_closed[drone_id] and grasped_obj_now is None:
                self.state.failed_grasps += 1
                self._add_event(sim_time, drone_id, "failed_grasp", w.failed_grasp_penalty, "Gripper closed without grasping an object")
            self._prev_gripper_closed[drone_id] = is_closed

        prev_held = self._currently_held[drone_id]
        if grasped_obj_now is not None:
            bid = self.world.object_body_ids[grasped_obj_now]
            obj_z = float(d.xpos[bid][2])
            lifted = (obj_z - self._obj_start_z[grasped_obj_now]) > 0.10
            if lifted:
                self._currently_held[drone_id] = grasped_obj_now
                if grasped_obj_now not in self._picked_objs:
                    self._picked_objs.add(grasped_obj_now)
                    self.state.objects_picked_up = len(self._picked_objs)
                    self._add_event(
                        sim_time,
                        drone_id,
                        "object_picked_up",
                        w.object_pickup_points,
                        f"Physically grasped and lifted {grasped_obj_now}",
                    )
        elif prev_held is not None:
            # Object was released — verify whether inside a drop-off zone or accidentally dropped
            bid = self.world.object_body_ids[prev_held]
            opos = d.xpos[bid]
            in_zone = False
            for dz in self.world.drop_zones:
                if math.hypot(float(opos[0]) - dz.center[0], float(opos[1]) - dz.center[1]) <= dz.radius_m * 1.05:
                    in_zone = True
                    break
            if not in_zone and float(opos[2]) > 0.28:
                # Still falling outside drop zone => accidental mid-air drop
                self.state.accidental_drops += 1
                self._add_event(
                    sim_time,
                    drone_id,
                    "accidental_drop",
                    w.accidental_drop_penalty,
                    f"Dropped {prev_held} outside drop-off zone",
                )
            self._currently_held[drone_id] = None

        # 3. Delivery verification: picked-up object resting inside a drop-off zone (not held)
        held_all = set(v for v in self._currently_held.values() if v is not None)
        for obj in self.world.objects:
            if obj.obj_id in self._delivered_objs or obj.obj_id in held_all:
                continue
            if obj.obj_id not in self._picked_objs:
                continue
            bid = self.world.object_body_ids[obj.obj_id]
            opos = d.xpos[bid]
            if float(opos[2]) < 0.25:
                for dz in self.world.drop_zones:
                    dist_xy = math.hypot(float(opos[0]) - dz.center[0], float(opos[1]) - dz.center[1])
                    if dist_xy <= dz.radius_m:
                        self._delivered_objs.add(obj.obj_id)
                        self.state.objects_delivered = len(self._delivered_objs)
                        pts = w.object_delivery_points + w.object_transport_points
                        if self.state.objects_delivered > 1:
                            pts += w.multi_retrieval_bonus
                        self._add_event(
                            sim_time,
                            drone_id,
                            "object_delivered",
                            pts,
                            f"Delivered {obj.obj_id} to {dz.zone_id} (error {dist_xy:.2f}m)",
                        )
                        if self.state.objects_delivered == self.state.objects_total and not self.state.completed:
                            self.state.completed = True
                            self.state.completion_time_s = round(sim_time, 2)
                            eff_bonus = max(0.0, w.energy_efficiency_bonus_max * (1.0 - self.state.energy_used_wh / 25.0))
                            self._add_event(
                                sim_time,
                                drone_id,
                                "all_objects_delivered",
                                eff_bonus,
                                f"All {self.state.objects_total} objects retrieved! Energy bonus +{eff_bonus:.1f}",
                            )
                        break

    def compute_rank_metric(self) -> float:
        formula = self.settings.ranking_formula
        if formula == "time_weighted":
            t_bonus = max(0.0, self.settings.duration_s - (self.state.completion_time_s or self.settings.duration_s)) * 3.0
            return round(self.state.total_score + t_bonus, 2)
        if formula == "efficiency_weighted":
            eff = max(0.0, 100.0 - self.state.energy_used_wh * 4.0)
            return round(self.state.total_score + eff, 2)
        return round(self.state.total_score, 2)
