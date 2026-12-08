"""Assembles the complete authoritative MuJoCo world (Lab + Track A/B + 1..N Drones)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, FrozenSet, List, Optional, Tuple

import mujoco

from ..hardware.catalog import FRAMES, PROPELLERS
from ..hardware.config import DroneConfig
from ..physics.drone_builder_xml import build_drone_mjcf_parts
from .lab_generator import LabConfig, LabLayout, generate_lab_mjcf
from .track_a_hoops import HoopConfig, HoopSpec, generate_hoops
from .track_b_objects import (
    DropOffZone,
    RetrievalObjectConfig,
    RetrievalObjectSpec,
    generate_retrieval_objects,
)


@dataclass
class DroneHandle:
    drone_id: str
    prefix: str
    config: DroneConfig
    body_id: int
    freejoint_qpos_adr: int
    freejoint_qvel_adr: int
    accel_adr: int
    gyro_adr: int
    camera_names: List[str]
    lidar_site_id: int
    gripper_left_act_id: int
    gripper_right_act_id: int
    gripper_left_joint_qpos_adr: int
    gripper_right_joint_qpos_adr: int
    gripper_geom_ids: List[int]
    drone_geom_ids: List[int]
    spawn_pos: Tuple[float, float, float]
    spawn_index: int = 0
    fleet_size: int = 1
    # Cached geom/body sets so hot physics/scoring/sensor loops avoid repeated mj_name2id lookups
    drone_geom_set: FrozenSet[int] = field(default_factory=frozenset)
    gripper_geom_set: FrozenSet[int] = field(default_factory=frozenset)
    skid_geom_set: FrozenSet[int] = field(default_factory=frozenset)
    grip_left_pad_id: int = -1
    grip_right_pad_id: int = -1
    grip_left_contact_set: FrozenSet[int] = field(default_factory=frozenset)
    grip_right_contact_set: FrozenSet[int] = field(default_factory=frozenset)
    drone_body_ids: FrozenSet[int] = field(default_factory=frozenset)


@dataclass
class AssembledWorld:
    model: mujoco.MjModel
    data: mujoco.MjData
    track: str  # "track_a" or "track_b"
    lab: LabLayout
    drones: Dict[str, DroneHandle]
    hoops: List[HoopSpec] = field(default_factory=list)
    objects: List[RetrievalObjectSpec] = field(default_factory=list)
    drop_zones: List[DropOffZone] = field(default_factory=list)
    object_body_ids: Dict[str, int] = field(default_factory=dict)
    object_geom_ids: Dict[str, int] = field(default_factory=dict)
    geom_to_object_id: Dict[int, str] = field(default_factory=dict)
    xml_source: str = ""


def _compute_spawn_positions(
    drone_configs: List[DroneConfig],
    lab: LabLayout,
) -> List[Tuple[float, float, float]]:
    """Compute collision-free, frame-aware staggered spawn positions on the launchpad.

    Guarantees generous rotor-tip clearance even for 12-inch frames and avoids
    tight lateral packing that triggers immediate inter-drone LiDAR safety brakes.
    """
    n = len(drone_configs)
    if n == 0:
        return []

    max_radius = 0.22
    for dcfg in drone_configs:
        frame = FRAMES.get(dcfg.frame_id)
        prop = PROPELLERS.get(dcfg.propeller_id)
        if frame and prop:
            max_radius = max(max_radius, frame.arm_length_m + prop.diameter_m * 0.5)

    # Rotor-tip clearance >= 0.55m and center-to-center >= 1.30m (outside LiDAR brake zone)
    lat_step = max(1.30, 2.0 * max_radius + 0.55)
    row_step = max(1.35, 2.0 * max_radius + 0.55)

    (min_x, min_y, _), (max_x, max_y, _) = lab.flight_bounds
    sx0, sy0 = lab.spawn_zone_center
    usable_y_half = max(1.0, min(max_y - sy0 - 1.5, sy0 - min_y - 1.5))
    max_per_row = max(1, min(4, int((2.0 * usable_y_half) // lat_step) + 1))

    positions: List[Tuple[float, float, float]] = []
    for idx in range(n):
        row = idx // max_per_row
        col = idx % max_per_row
        row_count = min(max_per_row, n - row * max_per_row)
        y_off = (col - (row_count - 1) * 0.5) * lat_step
        # Mild chevron stagger in X so adjacent drones don't immediately block each other's front LiDAR
        x_stagger = -0.30 * abs(col - (row_count - 1) * 0.5) if row_count > 1 else 0.0
        sx = max(min_x + max_radius + 0.55, min(max_x - 2.0, sx0 - row * row_step + x_stagger))
        sy = max(min_y + max_radius + 0.85, min(max_y - max_radius - 0.85, sy0 + y_off))

        # Shift slightly forward/inward if an obstacle overlaps this slot
        for _ in range(12):
            if not any(ob.intersects_sphere(sx, sy, 0.25, max_radius + 0.18) for ob in lab.obstacles):
                break
            sx = min(max_x - 2.0, sx + 0.35)
        positions.append((round(sx, 3), round(sy, 3), 0.16))

    return positions


def assemble_world(
    drone_configs: List[DroneConfig],
    track: str = "track_a",
    lab_config: Optional[LabConfig] = None,
    hoop_config: Optional[HoopConfig] = None,
    object_config: Optional[RetrievalObjectConfig] = None,
    timestep: float = 0.004,
) -> AssembledWorld:
    """Build one complete authoritative MuJoCo model & data for 1..N drones in the robotics lab."""
    seen_ids = set()
    for dcfg in drone_configs:
        if dcfg.drone_id in seen_ids:
            raise ValueError(f"Duplicate drone_id '{dcfg.drone_id}' in drone_configs.")
        seen_ids.add(dcfg.drone_id)

    lab_cfg = lab_config or LabConfig()
    lab = generate_lab_mjcf(lab_cfg)

    hoops: List[HoopSpec] = []
    objects: List[RetrievalObjectSpec] = []
    drop_zones: List[DropOffZone] = []
    track_xml = ""

    if track == "track_a":
        hoops, track_xml = generate_hoops(lab, hoop_config or HoopConfig(seed=lab_cfg.seed + 11))
    else:
        objects, drop_zones, track_xml = generate_retrieval_objects(
            lab, object_config or RetrievalObjectConfig(seed=lab_cfg.seed + 29)
        )

    drone_worldbody_parts: List[str] = []
    drone_actuator_parts: List[str] = []
    drone_sensor_parts: List[str] = []
    drone_meta: List[Tuple[str, str, DroneConfig, int, Tuple[float, float, float], int]] = []

    spawns = _compute_spawn_positions(drone_configs, lab)
    fleet_size = len(drone_configs)
    for idx, (dcfg, spawn) in enumerate(zip(drone_configs, spawns)):
        prefix = f"d{idx}_"
        parts = build_drone_mjcf_parts(dcfg, prefix=prefix, spawn_pos=spawn, spawn_yaw_deg=0.0)
        drone_worldbody_parts.append(parts["worldbody"])
        if parts["actuator"]:
            drone_actuator_parts.append(parts["actuator"])
        drone_sensor_parts.append(parts["sensor"])
        drone_meta.append((dcfg.drone_id, prefix, dcfg, int(parts["num_cameras"]), spawn, idx))

    xml = f"""
    <mujoco model="robotics_hackathon_{track}">
      <compiler angle="degree" coordinate="local"/>
      <option timestep="{timestep:.5f}" gravity="0 0 -9.81" integrator="RK4" iterations="40"/>
      <visual>
        <global offwidth="1920" offheight="1080"/>
        <quality shadowsize="2048" offsamples="4"/>
        <headlight ambient="0.30 0.32 0.36" diffuse="0.45 0.46 0.48" specular="0.15 0.15 0.15"/>
        <rgba haze="0.10 0.12 0.15 1"/>
      </visual>
      <asset>
        {lab.xml_assets}
      </asset>
      <worldbody>
        {lab.xml_worldbody}
        {track_xml}
        {"".join(drone_worldbody_parts)}
      </worldbody>
      <actuator>
        {"".join(drone_actuator_parts)}
      </actuator>
      <sensor>
        {"".join(drone_sensor_parts)}
      </sensor>
    </mujoco>
    """

    model = mujoco.MjModel.from_xml_string(xml)
    data = mujoco.MjData(model)
    mujoco.mj_forward(model, data)

    # Resolve and cache MuJoCo handles (strictly internal to engine!)
    drones: Dict[str, DroneHandle] = {}
    for did, prefix, dcfg, n_cams, spawn, spawn_idx in drone_meta:
        body_id = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_BODY, f"{prefix}body")
        fj_id = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_JOINT, f"{prefix}freejoint")
        qpos_adr = int(model.jnt_qposadr[fj_id])
        qvel_adr = int(model.jnt_dofadr[fj_id])
        acc_id = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_SENSOR, f"{prefix}accel")
        gyr_id = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_SENSOR, f"{prefix}gyro")
        cam_names = [f"{prefix}cam_{c}" for c in range(n_cams)]
        lidar_site = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_SITE, f"{prefix}lidar_site")

        g_l_act = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_ACTUATOR, f"{prefix}act_grip_left")
        g_r_act = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_ACTUATOR, f"{prefix}act_grip_right")
        g_l_jnt = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_JOINT, f"{prefix}grip_left_joint")
        g_r_jnt = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_JOINT, f"{prefix}grip_right_joint")
        g_l_qadr = int(model.jnt_qposadr[g_l_jnt]) if g_l_jnt >= 0 else -1
        g_r_qadr = int(model.jnt_qposadr[g_r_jnt]) if g_r_jnt >= 0 else -1

        g_l_body = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_BODY, f"{prefix}grip_left_body")
        g_r_body = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_BODY, f"{prefix}grip_right_body")
        body_ids = frozenset(b for b in (body_id, g_l_body, g_r_body) if b >= 0)

        g_l_pad = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_GEOM, f"{prefix}grip_left_pad")
        g_r_pad = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_GEOM, f"{prefix}grip_right_pad")
        g_l_lip = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_GEOM, f"{prefix}grip_left_lip")
        g_r_lip = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_GEOM, f"{prefix}grip_right_lip")

        gripper_geoms: List[int] = []
        drone_geoms: List[int] = []
        skid_geoms: List[int] = []
        for gid in range(model.ngeom):
            gname = mujoco.mj_id2name(model, mujoco.mjtObj.mjOBJ_GEOM, gid) or ""
            if gname.startswith(prefix):
                drone_geoms.append(gid)
                if "grip_" in gname:
                    gripper_geoms.append(gid)
                if "skid_" in gname:
                    skid_geoms.append(gid)

        # Open gripper initially if equipped
        if g_l_act >= 0 and g_r_act >= 0:
            open_pos = float(model.actuator_ctrlrange[g_l_act][1])
            data.ctrl[g_l_act] = open_pos
            data.ctrl[g_r_act] = open_pos
            if g_l_qadr >= 0:
                data.qpos[g_l_qadr] = open_pos
                data.qpos[g_r_qadr] = open_pos

        drones[did] = DroneHandle(
            drone_id=did,
            prefix=prefix,
            config=dcfg,
            body_id=body_id,
            freejoint_qpos_adr=qpos_adr,
            freejoint_qvel_adr=qvel_adr,
            accel_adr=int(model.sensor_adr[acc_id]),
            gyro_adr=int(model.sensor_adr[gyr_id]),
            camera_names=cam_names,
            lidar_site_id=lidar_site,
            gripper_left_act_id=g_l_act,
            gripper_right_act_id=g_r_act,
            gripper_left_joint_qpos_adr=g_l_qadr,
            gripper_right_joint_qpos_adr=g_r_qadr,
            gripper_geom_ids=gripper_geoms,
            drone_geom_ids=drone_geoms,
            spawn_pos=spawn,
            spawn_index=spawn_idx,
            fleet_size=fleet_size,
            drone_geom_set=frozenset(drone_geoms),
            gripper_geom_set=frozenset(gripper_geoms),
            skid_geom_set=frozenset(skid_geoms),
            grip_left_pad_id=g_l_pad,
            grip_right_pad_id=g_r_pad,
            grip_left_contact_set=frozenset(g for g in (g_l_pad, g_l_lip) if g >= 0),
            grip_right_contact_set=frozenset(g for g in (g_r_pad, g_r_lip) if g >= 0),
            drone_body_ids=body_ids,
        )

    mujoco.mj_forward(model, data)

    obj_body_ids: Dict[str, int] = {}
    obj_geom_ids: Dict[str, int] = {}
    geom_to_obj: Dict[int, str] = {}
    for obj in objects:
        bid = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_BODY, f"{obj.obj_id}_body")
        gid = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_GEOM, f"{obj.obj_id}_geom")
        obj_body_ids[obj.obj_id] = bid
        obj_geom_ids[obj.obj_id] = gid
        if gid >= 0:
            geom_to_obj[gid] = obj.obj_id

    return AssembledWorld(
        model=model,
        data=data,
        track=track,
        lab=lab,
        drones=drones,
        hoops=hoops,
        objects=objects,
        drop_zones=drop_zones,
        object_body_ids=obj_body_ids,
        object_geom_ids=obj_geom_ids,
        geom_to_object_id=geom_to_obj,
        xml_source=xml,
    )
