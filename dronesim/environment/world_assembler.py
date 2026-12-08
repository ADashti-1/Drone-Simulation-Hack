"""Assembles the complete authoritative MuJoCo world (Lab + Track A/B + 1..N Drones)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

import mujoco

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
    xml_source: str = ""


def assemble_world(
    drone_configs: List[DroneConfig],
    track: str = "track_a",
    lab_config: Optional[LabConfig] = None,
    hoop_config: Optional[HoopConfig] = None,
    object_config: Optional[RetrievalObjectConfig] = None,
    timestep: float = 0.004,
) -> AssembledWorld:
    """Build one complete authoritative MuJoCo model & data for 1..N drones in the robotics lab."""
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
    drone_meta: List[Tuple[str, str, DroneConfig, int, Tuple[float, float, float]]] = []

    n_drones = len(drone_configs)
    sx0, sy0 = lab.spawn_zone_center
    for idx, dcfg in enumerate(drone_configs):
        prefix = f"d{idx}_"
        # Arrange multiple drones neatly side-by-side on launchpad
        y_offset = (idx - (n_drones - 1) * 0.5) * 0.85
        spawn = (sx0, sy0 + y_offset, 0.16)
        parts = build_drone_mjcf_parts(dcfg, prefix=prefix, spawn_pos=spawn, spawn_yaw_deg=0.0)
        drone_worldbody_parts.append(parts["worldbody"])
        if parts["actuator"]:
            drone_actuator_parts.append(parts["actuator"])
        drone_sensor_parts.append(parts["sensor"])
        drone_meta.append((dcfg.drone_id, prefix, dcfg, int(parts["num_cameras"]), spawn))

    xml = f"""
    <mujoco model="robotics_hackathon_{track}">
      <compiler angle="degree" coordinate="local"/>
      <option timestep="{timestep:.5f}" gravity="0 0 -9.81" integrator="RK4" iterations="40"/>
      <visual>
        <global offwidth="1280" offheight="720"/>
        <quality shadowsize="2048"/>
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

    # Resolve MuJoCo handles (strictly internal to engine!)
    drones: Dict[str, DroneHandle] = {}
    for did, prefix, dcfg, n_cams, spawn in drone_meta:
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

        gripper_geoms: List[int] = []
        drone_geoms: List[int] = []
        for gid in range(model.ngeom):
            gname = mujoco.mj_id2name(model, mujoco.mjtObj.mjOBJ_GEOM, gid) or ""
            if gname.startswith(prefix):
                drone_geoms.append(gid)
                if "grip_" in gname:
                    gripper_geoms.append(gid)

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
        )

    mujoco.mj_forward(model, data)

    obj_body_ids: Dict[str, int] = {}
    obj_geom_ids: Dict[str, int] = {}
    for obj in objects:
        bid = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_BODY, f"{obj.obj_id}_body")
        gid = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_GEOM, f"{obj.obj_id}_geom")
        obj_body_ids[obj.obj_id] = bid
        obj_geom_ids[obj.obj_id] = gid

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
        xml_source=xml,
    )
