"""Generates physically realistic MuJoCo XML subtrees for configured drones (including 2-finger servo grippers)."""

from __future__ import annotations

import math
from typing import Dict, List, Tuple

from ..hardware.catalog import BATTERIES, FRAMES, GRIPPERS, PROPELLERS, SENSORS
from ..hardware.config import DroneConfig
from ..hardware.validator import validate_drone_config


def _hex_to_rgba(hex_color: str, alpha: float = 1.0, max_sat: float = 0.42) -> str:
    """Convert hex color to RGBA string, softly muting saturation so peer drones
    never trigger false HSV target detections on Track A hoops or Track B objects.
    """
    h = hex_color.lstrip("#")
    if len(h) != 6:
        return f"0.36 0.44 0.52 {alpha:.2f}"
    r = int(h[0:2], 16) / 255.0
    g = int(h[2:4], 16) / 255.0
    b = int(h[4:6], 16) / 255.0
    cmax = max(r, g, b)
    cmin = min(r, g, b)
    if cmax > 1e-4:
        sat = (cmax - cmin) / cmax
        if sat > max_sat:
            scale = max_sat / sat
            r = cmax - (cmax - r) * scale
            g = cmax - (cmax - g) * scale
            b = cmax - (cmax - b) * scale
    return f"{r:.3f} {g:.3f} {b:.3f} {alpha:.2f}"


def _camera_xyaxes(pitch_deg: float, yaw_deg: float) -> str:
    """Compute MuJoCo camera xyaxes looking along body +X, rotated by yaw (Z) and pitch (Y).
    In MuJoCo camera coordinates: camera looks along -Z_cam, +X_cam is right, +Y_cam is up.
    For forward (+X_body), right is -Y_body, up is +Z_body.
    Negative pitch_deg tilts downward toward -Z_body.
    """
    p = math.radians(pitch_deg)
    y = math.radians(yaw_deg)
    # Forward direction in body frame
    fx = math.cos(p) * math.cos(y)
    fy = math.cos(p) * math.sin(y)
    fz = math.sin(p)
    # Right vector = forward x world_up (0,0,1) normalized; handle straight-down case
    rx = fy
    ry = -fx
    rz = 0.0
    rnorm = math.hypot(rx, ry)
    if rnorm < 1e-5:
        rx, ry, rz = math.sin(y), -math.cos(y), 0.0
    else:
        rx, ry = rx / rnorm, ry / rnorm
    # Up vector = right x forward
    ux = ry * fz - rz * fy
    uy = rz * fx - rx * fz
    uz = rx * fy - ry * fx
    return f"{rx:.5f} {ry:.5f} {rz:.5f} {ux:.5f} {uy:.5f} {uz:.5f}"


def build_drone_mjcf_parts(
    config: DroneConfig,
    prefix: str = "d0_",
    spawn_pos: Tuple[float, float, float] = (0.0, 0.0, 0.14),
    spawn_yaw_deg: float = 0.0,
) -> Dict[str, str]:
    """Return {'worldbody': xml, 'actuator': xml, 'sensor': xml} for a single drone."""
    frame = FRAMES[config.frame_id]
    prop = PROPELLERS[config.propeller_id]
    bat = BATTERIES[config.battery_id]
    gripper = GRIPPERS[config.gripper_id] if config.gripper_id else None

    report = validate_drone_config(config)
    specs = report.specs
    assert specs is not None, f"Cannot build XML for drone with unknown components: {report.errors}"

    # Base body mass excludes moving gripper fingers so total mass equals specs.total_mass_kg
    finger_mass_each = (gripper.mass_kg * 0.25) if gripper else 0.0
    body_mass = max(0.05, specs.total_mass_kg - 2.0 * finger_mass_each)
    com = specs.center_of_mass_m
    ixx, iyy, izz = specs.inertia_diag_kg_m2

    bx, by, bz = frame.body_size_m
    hx, hy, hz = bx * 0.5, by * 0.5, bz * 0.5
    prop_r = prop.diameter_m * 0.5
    accent_rgba = _hex_to_rgba(config.color_hex, 1.0, max_sat=0.42)
    prop_rgba = "0.22 0.25 0.30 0.26"

    # Landing skids extend beneath battery or gripper so drone sits stably on ground
    skid_drop = hz + 0.032
    if gripper:
        skid_drop = max(skid_drop, hz + 0.032 + gripper.finger_length_m + 0.025)
    skid_z = -skid_drop
    skid_span_y = max(hy * 1.15, (gripper.max_open_width_m * 0.72 if gripper else 0.0))
    skid_len_x = max(hx * 1.25, 0.09)

    # Ensure spawn_z places skids gently on floor
    spawn_z = max(spawn_pos[2], skid_drop + 0.015)
    yaw_rad = math.radians(spawn_yaw_deg)
    qw = math.cos(yaw_rad * 0.5)
    qz = math.sin(yaw_rad * 0.5)

    lines: List[str] = []
    lines.append(
        f'<body name="{prefix}body" pos="{spawn_pos[0]:.4f} {spawn_pos[1]:.4f} {spawn_z:.4f}" '
        f'quat="{qw:.5f} 0 0 {qz:.5f}">'
    )
    lines.append(f'  <freejoint name="{prefix}freejoint"/>')
    lines.append(
        f'  <inertial pos="{com[0]:.4f} {com[1]:.4f} {com[2]:.4f}" '
        f'mass="{body_mass:.4f}" diaginertia="{ixx:.6f} {iyy:.6f} {izz:.6f}"/>'
    )

    # Central carbon-fibre chassis (collision + visual)
    lines.append(
        f'  <geom name="{prefix}chassis_col" type="box" size="{hx:.4f} {hy:.4f} {hz:.4f}" '
        f'material="mat_carbon" mass="0" friction="0.8 0.02 0.01"/>'
    )
    # Accent canopy plate + forward orientation LED strip
    lines.append(
        f'  <geom name="{prefix}canopy" type="box" pos="0 0 {hz + 0.004:.4f}" '
        f'size="{hx * 0.85:.4f} {hy * 0.78:.4f} 0.004" rgba="{accent_rgba}" '
        f'contype="0" conaffinity="0" mass="0"/>'
    )
    lines.append(
        f'  <geom name="{prefix}front_led" type="box" pos="{hx + 0.004:.4f} 0 0" '
        f'size="0.005 {hy * 0.55:.4f} 0.005" rgba="0.82 0.90 0.98 1" '
        f'contype="0" conaffinity="0" mass="0"/>'
    )

    # Battery visual pack
    bl, bw, bh = bat.dimensions_m
    bo = config.battery_offset_m
    lines.append(
        f'  <geom name="{prefix}battery_vis" type="box" pos="{bo[0]:.4f} {bo[1]:.4f} {bo[2]:.4f}" '
        f'size="{bl*0.5:.4f} {bw*0.5:.4f} {bh*0.5:.4f}" rgba="0.14 0.16 0.22 1" '
        f'contype="0" conaffinity="0" mass="0"/>'
    )

    # Landing skids (left & right rails + vertical struts)
    for side_idx, sy in enumerate([-skid_span_y, skid_span_y]):
        lines.append(
            f'  <geom name="{prefix}skid_{side_idx}" type="capsule" '
            f'fromto="{-skid_len_x:.4f} {sy:.4f} {skid_z:.4f} {skid_len_x:.4f} {sy:.4f} {skid_z:.4f}" '
            f'size="0.006" material="mat_rubber" mass="0" friction="1.1 0.02 0.01"/>'
        )
        for strut_x in (-skid_len_x * 0.55, skid_len_x * 0.55):
            lines.append(
                f'  <geom name="{prefix}strut_{side_idx}_{"f" if strut_x > 0 else "r"}" type="capsule" '
                f'fromto="{strut_x:.4f} {sy*0.5:.4f} {-hz:.4f} {strut_x:.4f} {sy:.4f} {skid_z:.4f}" '
                f'size="0.0045" material="mat_carbon" contype="0" conaffinity="0" mass="0"/>'
            )

    # 4 carbon arms, motor bells, and propeller collision/visual disks
    motor_positions = frame.motor_positions()
    for idx, (mx, my, mz) in enumerate(motor_positions):
        lines.append(
            f'  <geom name="{prefix}arm_{idx}" type="capsule" '
            f'fromto="0 0 0 {mx:.4f} {my:.4f} {mz:.4f}" size="0.0075" '
            f'material="mat_carbon" mass="0"/>'
        )
        lines.append(
            f'  <geom name="{prefix}motor_{idx}" type="cylinder" pos="{mx:.4f} {my:.4f} {mz + 0.008:.4f}" '
            f'size="0.014 0.010" material="mat_anodized" mass="0"/>'
        )
        # Propeller collision guard cylinder (realistic propeller strike collision geometry)
        lines.append(
            f'  <geom name="{prefix}prop_col_{idx}" type="cylinder" pos="{mx:.4f} {my:.4f} {mz + 0.020:.4f}" '
            f'size="{prop_r:.4f} 0.004" rgba="{prop_rgba}" mass="0" friction="0.4 0.01 0.01"/>'
        )
        lines.append(
            f'  <site name="{prefix}motor_site_{idx}" group="3" pos="{mx:.4f} {my:.4f} {mz + 0.020:.4f}" size="0.006" rgba="0.5 0.5 0.55 0.5"/>'
        )

    # Installed sensors (cameras + LiDAR + ultrasonic visual housings & sites)
    cam_index = 0
    lidar_site_emitted = False
    for s_idx, s_inst in enumerate(config.sensors):
        spec = SENSORS.get(s_inst.sensor_id)
        if spec is None:
            continue
        ox, oy, oz = s_inst.offset_m
        if spec.category == "camera":
            fovy = float(s_inst.custom_params.get("vfov_deg", spec.params.get("vfov_deg", 55.0)))
            xyaxes = _camera_xyaxes(s_inst.pitch_deg, s_inst.yaw_deg)
            cam_name = f"{prefix}cam_{cam_index}"
            lines.append(
                f'  <camera name="{cam_name}" pos="{ox:.4f} {oy:.4f} {oz:.4f}" '
                f'xyaxes="{xyaxes}" fovy="{fovy:.2f}"/>'
            )
            lines.append(
                f'  <geom name="{prefix}cam_housing_{cam_index}" type="box" pos="{ox:.4f} {oy:.4f} {oz:.4f}" '
                f'size="0.012 0.014 0.011" material="mat_dark_metal" contype="0" conaffinity="0" mass="0"/>'
            )
            cam_index += 1
        elif spec.category == "lidar":
            lines.append(
                f'  <geom name="{prefix}lidar_turret_{s_idx}" type="cylinder" pos="{ox:.4f} {oy:.4f} {oz:.4f}" '
                f'size="0.028 0.018" material="mat_dark_metal" contype="0" conaffinity="0" mass="0"/>'
            )
            lines.append(
                f'  <geom name="{prefix}lidar_ring_{s_idx}" type="cylinder" pos="{ox:.4f} {oy:.4f} {oz + 0.008:.4f}" '
                f'size="0.029 0.004" rgba="0.32 0.42 0.50 0.9" contype="0" conaffinity="0" mass="0"/>'
            )
            site_name = f"{prefix}lidar_site" if not lidar_site_emitted else f"{prefix}lidar_site_{s_idx}"
            lidar_site_emitted = True
            lines.append(
                f'  <site name="{site_name}" group="3" pos="{ox:.4f} {oy:.4f} {oz + 0.008:.4f}" size="0.005" rgba="0.4 0.5 0.6 0.6"/>'
            )
        elif spec.category == "ultrasonic":
            lines.append(
                f'  <geom name="{prefix}ultra_{s_idx}" type="box" pos="{ox:.4f} {oy:.4f} {oz:.4f}" '
                f'size="0.008 0.018 0.006" material="mat_aluminum" contype="0" conaffinity="0" mass="0"/>'
            )

    # IMU site at body origin (group 3 keeps physics sites invisible in cameras)
    lines.append(f'  <site name="{prefix}imu_site" group="3" pos="0 0 0" size="0.005" rgba="0.6 0.6 0.6 0.4"/>')
    # Third-person chase camera attached loosely in world later, plus onboard backup FPV cam if no camera installed
    if cam_index == 0:
        lines.append(
            f'  <camera name="{prefix}chase_fpv" pos="{hx + 0.02:.4f} 0 0.02" '
            f'xyaxes="0 -1 0 0 0 1" fovy="65"/>'
        )

    # -----------------------------------------------------------------------
    # PHYSICAL TWO-FINGER SERVO GRIPPER (Track B)
    # -----------------------------------------------------------------------
    actuator_lines: List[str] = []
    if gripper:
        g_mount_z = -(hz + 0.014)
        f_len = gripper.finger_length_m
        half_open = gripper.max_open_width_m * 0.5
        half_close = gripper.min_close_width_m * 0.5
        pad_thick = 0.008
        pad_width = 0.022

        # Gripper palm / servo housing
        lines.append(
            f'  <geom name="{prefix}gripper_palm" type="box" pos="0 0 {g_mount_z:.4f}" '
            f'size="0.024 {half_open + 0.015:.4f} 0.012" material="mat_dark_metal" mass="0"/>'
        )
        lines.append(
            f'  <site name="{prefix}gripper_center" group="3" pos="0 0 {g_mount_z - f_len * 0.65:.4f}" '
            f'size="0.008" rgba="0.5 0.5 0.55 0.5"/>'
        )

        # Left finger (+Y) and Right finger (-Y) with sliding prismatic servo joints
        # Joint value q in [half_close, half_open]: positive = distance from center
        for side, sign in (("left", 1.0), ("right", -1.0)):
            jname = f"{prefix}grip_{side}_joint"
            bname = f"{prefix}grip_{side}_body"
            gname = f"{prefix}grip_{side}_pad"
            lines.append(f'  <body name="{bname}" pos="0 0 {g_mount_z - 0.012:.4f}">')
            lines.append(
                f'    <inertial pos="0 {sign * 0.005:.4f} {-f_len * 0.5:.4f}" '
                f'mass="{max(0.01, finger_mass_each):.4f}" diaginertia="1e-5 1e-5 1e-5"/>'
            )
            lines.append(
                f'    <joint name="{jname}" type="slide" axis="0 {sign:.1f} 0" '
                f'limited="true" range="{half_close:.4f} {half_open:.4f}" damping="1.8" armature="0.02"/>'
            )
            # Upper rigid finger arm
            lines.append(
                f'    <geom name="{prefix}grip_{side}_arm" type="box" pos="0 {sign * pad_thick:.4f} {-f_len * 0.45:.4f}" '
                f'size="{pad_width * 0.5:.4f} {pad_thick * 0.5:.4f} {f_len * 0.45:.4f}" '
                f'material="mat_aluminum" mass="0"/>'
            )
            # High-friction rubber grip pad + inward bottom lip for reliable physical transport
            lines.append(
                f'    <geom name="{gname}" type="box" pos="0 {sign * (pad_thick * 0.35):.4f} {-f_len * 0.68:.4f}" '
                f'size="{pad_width * 0.62:.4f} {pad_thick * 0.45:.4f} {f_len * 0.30:.4f}" '
                f'material="mat_grip_rubber" friction="2.2 0.05 0.02" solref="0.005 1.0" solimp="0.95 0.99 0.001" condim="4" mass="0"/>'
            )
            # Small inward tip lip so lifted objects sit securely under real contact friction
            lines.append(
                f'    <geom name="{prefix}grip_{side}_lip" type="box" pos="0 {-sign * 0.003:.4f} {-f_len * 0.94:.4f}" '
                f'size="{pad_width * 0.55:.4f} 0.006 0.004" '
                f'material="mat_grip_rubber" friction="2.2 0.05 0.02" condim="4" mass="0"/>'
            )
            lines.append("  </body>")

            kp = max(120.0, gripper.max_grip_force_n * 22.0)
            kv = max(8.0, kp * 0.08)
            fmax = gripper.max_grip_force_n
            actuator_lines.append(
                f'  <position name="{prefix}act_grip_{side}" joint="{jname}" '
                f'kp="{kp:.1f}" kv="{kv:.1f}" ctrlrange="{half_close:.4f} {half_open:.4f}" '
                f'forcerange="{-fmax:.2f} {fmax:.2f}"/>'
            )

    lines.append("</body>")

    # MuJoCo native IMU sensors for physical acceleration & gyro (fed into noisy sensor simulation)
    sensor_lines = [
        f'  <accelerometer name="{prefix}accel" site="{prefix}imu_site"/>',
        f'  <gyro name="{prefix}gyro" site="{prefix}imu_site"/>',
    ]

    return {
        "worldbody": "\n".join(lines),
        "actuator": "\n".join(actuator_lines),
        "sensor": "\n".join(sensor_lines),
        "num_cameras": str(cam_index),
        "skid_drop": f"{skid_drop:.4f}",
    }
