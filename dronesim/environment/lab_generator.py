"""Procedural realistic university/industrial robotics laboratory MuJoCo environment generator."""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from typing import Dict, List, Tuple


@dataclass
class BoxVolume:
    """Axis-aligned 3D bounding box (min_xyz, max_xyz) used for obstacle clearance & placement."""
    name: str
    cx: float
    cy: float
    cz: float
    hx: float
    hy: float
    hz: float
    kind: str = "furniture"  # furniture, bench_top, shelf_surface, clutter

    @property
    def top_z(self) -> float:
        return self.cz + self.hz

    def intersects_sphere(self, x: float, y: float, z: float, r: float) -> bool:
        dx = max(0.0, abs(x - self.cx) - self.hx)
        dy = max(0.0, abs(y - self.cy) - self.hy)
        dz = max(0.0, abs(z - self.cz) - self.hz)
        return (dx * dx + dy * dy + dz * dz) < (r * r)


@dataclass
class LabConfig:
    length_x: float = 16.0  # meters (-L/2 .. +L/2)
    width_y: float = 12.0   # meters (-W/2 .. +W/2)
    height_z: float = 4.6   # meters (0 .. H)
    clutter_density: float = 0.65  # 0.0 to 1.0
    seed: int = 42
    is_final_arena: bool = False


@dataclass
class LabLayout:
    xml_assets: str
    xml_worldbody: str
    obstacles: List[BoxVolume] = field(default_factory=list)
    surfaces: List[BoxVolume] = field(default_factory=list)  # tables, benches, shelves for Track B objects
    under_table_spots: List[Tuple[float, float, float]] = field(default_factory=list)
    spawn_zone_center: Tuple[float, float] = (-5.5, 0.0)
    flight_bounds: Tuple[Tuple[float, float, float], Tuple[float, float, float]] = (
        (-7.5, -5.5, 0.0),
        (7.5, 5.5, 4.3),
    )


def _add_workbench(
    lines: List[str],
    obstacles: List[BoxVolume],
    surfaces: List[BoxVolume],
    under_spots: List[Tuple[float, float, float]],
    idx: int,
    cx: float,
    cy: float,
    length: float,
    depth: float,
    height: float,
    yaw_90: bool,
    rng: random.Random,
    add_props: bool = True,
) -> None:
    hx = (depth * 0.5) if yaw_90 else (length * 0.5)
    hy = (length * 0.5) if yaw_90 else (depth * 0.5)
    top_thick = 0.045
    top_z = height - top_thick * 0.5

    # Simplified collision geom for tabletop
    lines.append(
        f'<geom name="lab_bench_{idx}_top_col" type="box" pos="{cx:.3f} {cy:.3f} {top_z:.3f}" '
        f'size="{hx:.3f} {hy:.3f} {top_thick*0.5:.3f}" material="mat_bench_wood" friction="1.0 0.02 0.01"/>'
    )
    # 4 steel legs (collision + visual)
    leg_h = (height - top_thick) * 0.5
    for sx in (-1.0, 1.0):
        for sy in (-1.0, 1.0):
            lx = cx + sx * (hx - 0.05)
            ly = cy + sy * (hy - 0.05)
            lines.append(
                f'<geom name="lab_bench_{idx}_leg_{sx:+.0f}_{sy:+.0f}" type="box" '
                f'pos="{lx:.3f} {ly:.3f} {leg_h:.3f}" size="0.03 0.03 {leg_h:.3f}" material="mat_steel"/>'
            )

    obstacles.append(BoxVolume(f"bench_{idx}", cx, cy, height * 0.5, hx + 0.04, hy + 0.04, height * 0.5, "furniture"))
    surfaces.append(BoxVolume(f"bench_top_{idx}", cx, cy, height, hx - 0.10, hy - 0.10, 0.02, "bench_top"))
    under_spots.append((cx + rng.uniform(-hx * 0.35, hx * 0.35), cy + rng.uniform(-hy * 0.35, hy * 0.35), 0.0))

    if not add_props:
        return

    # Realistic laboratory equipment on benchtop (visual + simplified collision)
    prop_choice = idx % 4
    if prop_choice == 0:
        # Workstation: Monitor + PC tower + keyboard
        mx = cx + (0.0 if not yaw_90 else -hx * 0.35)
        my = cy + (hy * 0.35 if not yaw_90 else 0.0)
        lines.append(
            f'<geom name="lab_mon_{idx}_stand" type="box" pos="{mx:.3f} {my:.3f} {height + 0.08:.3f}" '
            f'size="0.06 0.06 0.08" material="mat_dark_metal" contype="0" conaffinity="0"/>'
        )
        m_sx, m_sy = (0.02, 0.24) if yaw_90 else (0.24, 0.02)
        lines.append(
            f'<geom name="lab_mon_{idx}_screen" type="box" pos="{mx:.3f} {my:.3f} {height + 0.28:.3f}" '
            f'size="{m_sx:.3f} {m_sy:.3f} 0.16" material="mat_screen"/>'
        )
        # Desktop PC case beside monitor
        pc_x = cx + (hx * 0.55 if not yaw_90 else -hx * 0.25)
        pc_y = cy + (hy * 0.20 if not yaw_90 else hy * 0.55)
        lines.append(
            f'<geom name="lab_pc_{idx}" type="box" pos="{pc_x:.3f} {pc_y:.3f} {height + 0.21:.3f}" '
            f'size="0.11 0.21 0.21" material="mat_dark_metal"/>'
        )
        obstacles.append(BoxVolume(f"mon_pc_{idx}", cx, cy, height + 0.22, hx, hy, 0.25, "clutter"))
    elif prop_choice == 1:
        # 3D Printer (aluminum gantry frame + print bed + filament spool)
        px = cx + rng.uniform(-0.15, 0.15)
        py = cy + rng.uniform(-0.1, 0.1)
        lines.append(
            f'<geom name="lab_3dp_{idx}_base" type="box" pos="{px:.3f} {py:.3f} {height + 0.04:.3f}" '
            f'size="0.22 0.22 0.04" material="mat_dark_metal"/>'
        )
        lines.append(
            f'<geom name="lab_3dp_{idx}_gantry_l" type="box" pos="{px - 0.19:.3f} {py:.3f} {height + 0.26:.3f}" '
            f'size="0.02 0.025 0.22" material="mat_aluminum"/>'
        )
        lines.append(
            f'<geom name="lab_3dp_{idx}_gantry_r" type="box" pos="{px + 0.19:.3f} {py:.3f} {height + 0.26:.3f}" '
            f'size="0.02 0.025 0.22" material="mat_aluminum"/>'
        )
        lines.append(
            f'<geom name="lab_3dp_{idx}_gantry_top" type="box" pos="{px:.3f} {py:.3f} {height + 0.47:.3f}" '
            f'size="0.21 0.025 0.02" material="mat_aluminum"/>'
        )
        lines.append(
            f'<geom name="lab_3dp_{idx}_spool" type="cylinder" pos="{px + 0.12:.3f} {py:.3f} {height + 0.56:.3f}" '
            f'euler="0 90 0" size="0.08 0.03" rgba="0.30 0.38 0.46 1" contype="0" conaffinity="0"/>'
        )
        obstacles.append(BoxVolume(f"printer_{idx}", px, py, height + 0.30, 0.25, 0.25, 0.32, "clutter"))
    elif prop_choice == 2:
        # Oscilloscope + benchtop PSU + red metal toolbox
        ox = cx - (hx * 0.40 if not yaw_90 else 0.0)
        oy = cy - (0.0 if not yaw_90 else hy * 0.40)
        lines.append(
            f'<geom name="lab_scope_{idx}" type="box" pos="{ox:.3f} {oy:.3f} {height + 0.12:.3f}" '
            f'size="0.16 0.11 0.12" material="mat_equipment"/>'
        )
        lines.append(
            f'<geom name="lab_scope_{idx}_crt" type="box" pos="{ox:.3f} {oy - 0.112:.3f} {height + 0.13:.3f}" '
            f'size="0.09 0.005 0.07" rgba="0.18 0.34 0.32 1" contype="0" conaffinity="0"/>'
        )
        tx = cx + (hx * 0.42 if not yaw_90 else 0.0)
        ty = cy + (0.0 if not yaw_90 else hy * 0.42)
        lines.append(
            f'<geom name="lab_toolbox_{idx}" type="box" pos="{tx:.3f} {ty:.3f} {height + 0.11:.3f}" '
            f'size="0.22 0.12 0.11" material="mat_toolbox_red"/>'
        )
        obstacles.append(BoxVolume(f"equip_{idx}", cx, cy, height + 0.14, hx, hy, 0.16, "clutter"))
    else:
        # Stacked component bins & cardboard boxes
        bx = cx + rng.uniform(-hx * 0.3, hx * 0.3)
        by = cy + rng.uniform(-hy * 0.2, hy * 0.2)
        lines.append(
            f'<geom name="lab_bin_{idx}_a" type="box" pos="{bx:.3f} {by:.3f} {height + 0.09:.3f}" '
            f'size="0.18 0.14 0.09" material="mat_cardboard"/>'
        )
        lines.append(
            f'<geom name="lab_bin_{idx}_b" type="box" pos="{bx + 0.28:.3f} {by:.3f} {height + 0.07:.3f}" '
            f'size="0.12 0.11 0.07" rgba="0.28 0.36 0.46 1"/>'
        )
        obstacles.append(BoxVolume(f"bins_{idx}", cx, cy, height + 0.11, hx, hy, 0.13, "clutter"))


def _add_shelving_unit(
    lines: List[str],
    obstacles: List[BoxVolume],
    surfaces: List[BoxVolume],
    idx: int,
    cx: float,
    cy: float,
    width: float,
    depth: float,
    height: float,
    yaw_90: bool,
    rng: random.Random,
) -> None:
    hx = (depth * 0.5) if yaw_90 else (width * 0.5)
    hy = (width * 0.5) if yaw_90 else (depth * 0.5)

    # 4 vertical steel uprights
    for sx in (-1.0, 1.0):
        for sy in (-1.0, 1.0):
            lines.append(
                f'<geom name="lab_shelf_{idx}_post_{sx:+.0f}_{sy:+.0f}" type="box" '
                f'pos="{cx + sx*(hx-0.025):.3f} {cy + sy*(hy-0.025):.3f} {height*0.5:.3f}" '
                f'size="0.022 0.022 {height*0.5:.3f}" material="mat_steel"/>'
            )

    # 4 horizontal shelf tiers
    tiers = [0.35, 0.90, 1.45, height - 0.05]
    for t_idx, tz in enumerate(tiers):
        lines.append(
            f'<geom name="lab_shelf_{idx}_tier_{t_idx}" type="box" '
            f'pos="{cx:.3f} {cy:.3f} {tz:.3f}" size="{hx:.3f} {hy:.3f} 0.018" material="mat_shelf_metal"/>'
        )
        if t_idx in (1, 2):
            surfaces.append(BoxVolume(f"shelf_{idx}_t{t_idx}", cx, cy, tz + 0.018, hx - 0.06, hy - 0.06, 0.02, "shelf_surface"))
        # Add realistic storage crates on non-target shelf zones
        if t_idx in (0, 3) or (t_idx == 2 and rng.random() < 0.5):
            bx = cx + rng.uniform(-hx * 0.45, hx * 0.45)
            by = cy + rng.uniform(-hy * 0.25, hy * 0.25)
            mat = "mat_cardboard" if rng.random() < 0.55 else "mat_plastic_bin"
            lines.append(
                f'<geom name="lab_shelf_{idx}_box_{t_idx}" type="box" '
                f'pos="{bx:.3f} {by:.3f} {tz + 0.14:.3f}" size="0.16 0.14 0.12" material="{mat}"/>'
            )
            obstacles.append(BoxVolume(f"shelf_{idx}_box_{t_idx}", bx, by, tz + 0.14, 0.18, 0.16, 0.13, "clutter"))

    obstacles.append(BoxVolume(f"shelf_{idx}", cx, cy, height * 0.5, hx + 0.05, hy + 0.05, height * 0.5, "furniture"))


def _add_lab_chair(lines: List[str], obstacles: List[BoxVolume], idx: int, cx: float, cy: float, yaw_deg: float) -> None:
    rad = math.radians(yaw_deg)
    c, s = math.cos(rad), math.sin(rad)
    # Seat cushion
    lines.append(
        f'<geom name="lab_chair_{idx}_seat" type="cylinder" pos="{cx:.3f} {cy:.3f} 0.46" '
        f'size="0.22 0.035" material="mat_chair_fabric"/>'
    )
    # Central piston + base star
    lines.append(
        f'<geom name="lab_chair_{idx}_stem" type="cylinder" pos="{cx:.3f} {cy:.3f} 0.23" '
        f'size="0.03 0.22" material="mat_steel" contype="0" conaffinity="0"/>'
    )
    lines.append(
        f'<geom name="lab_chair_{idx}_base" type="cylinder" pos="{cx:.3f} {cy:.3f} 0.04" '
        f'size="0.25 0.03" material="mat_dark_metal"/>'
    )
    # Backrest offset behind seat
    bx = cx - 0.20 * c
    by = cy - 0.20 * s
    lines.append(
        f'<geom name="lab_chair_{idx}_back" type="box" pos="{bx:.3f} {by:.3f} 0.72" '
        f'euler="0 0 {yaw_deg:.1f}" size="0.03 0.20 0.22" material="mat_chair_fabric"/>'
    )
    obstacles.append(BoxVolume(f"chair_{idx}", cx, cy, 0.48, 0.28, 0.28, 0.48, "clutter"))


def generate_lab_mjcf(config: LabConfig) -> LabLayout:
    """Generate a realistic, naturally cluttered robotics laboratory MJCF fragment."""
    rng = random.Random(config.seed)
    L = config.length_x
    W = config.width_y
    H = config.height_z
    hx, hy = L * 0.5, W * 0.5

    assets = """
    <texture name="tex_floor" type="2d" builtin="checker" width="1024" height="1024"
             rgb1="0.28 0.30 0.33" rgb2="0.23 0.25 0.28" mark="edge" markrgb="0.36 0.39 0.43"/>
    <texture name="tex_wall" type="2d" builtin="flat" width="256" height="256" rgb1="0.34 0.36 0.40"/>
    <texture name="tex_wood" type="2d" builtin="gradient" width="256" height="256"
             rgb1="0.48 0.35 0.23" rgb2="0.41 0.29 0.19"/>
    <material name="mat_floor" texture="tex_floor" texrepeat="16 12" roughness="0.45" reflectance="0.08"/>
    <material name="mat_wall" texture="tex_wall" roughness="0.82"/>
    <material name="mat_wall_trim" rgba="0.16 0.18 0.21 1" roughness="0.5" metallic="0.3"/>
    <material name="mat_ceiling" rgba="0.14 0.15 0.18 1" roughness="0.9"/>
    <material name="mat_carbon" rgba="0.11 0.12 0.14 1" roughness="0.38" metallic="0.25"/>
    <material name="mat_rubber" rgba="0.07 0.07 0.08 1" roughness="0.95"/>
    <material name="mat_grip_rubber" rgba="0.18 0.19 0.21 1" roughness="0.95"/>
    <material name="mat_anodized" rgba="0.22 0.28 0.36 1" metallic="0.75" roughness="0.28"/>
    <material name="mat_dark_metal" rgba="0.15 0.17 0.20 1" metallic="0.65" roughness="0.38"/>
    <material name="mat_aluminum" rgba="0.72 0.75 0.79 1" metallic="0.82" roughness="0.28"/>
    <material name="mat_steel" rgba="0.32 0.35 0.39 1" metallic="0.72" roughness="0.35"/>
    <material name="mat_shelf_metal" rgba="0.38 0.41 0.45 1" metallic="0.55" roughness="0.42"/>
    <material name="mat_bench_wood" texture="tex_wood" roughness="0.52"/>
    <material name="mat_screen" rgba="0.08 0.14 0.22 1" roughness="0.15" reflectance="0.25"/>
    <material name="mat_equipment" rgba="0.68 0.70 0.72 1" roughness="0.48" metallic="0.2"/>
    <material name="mat_toolbox_red" rgba="0.46 0.24 0.24 1" roughness="0.38" metallic="0.35"/>
    <material name="mat_cardboard" rgba="0.56 0.46 0.35 1" roughness="0.92"/>
    <material name="mat_plastic_bin" rgba="0.26 0.34 0.44 1" roughness="0.48"/>
    <material name="mat_chair_fabric" rgba="0.14 0.16 0.20 1" roughness="0.95"/>
    <material name="mat_cabinet" rgba="0.24 0.27 0.31 1" metallic="0.50" roughness="0.40"/>
    <material name="mat_cable" rgba="0.08 0.08 0.09 1" roughness="0.8"/>
    <material name="mat_safety_yellow" rgba="0.54 0.48 0.28 1" roughness="0.55"/>
    <material name="mat_led_strip" rgba="0.92 0.96 1.0 1" emission="0.85"/>
    """

    lines: List[str] = []
    obstacles: List[BoxVolume] = []
    surfaces: List[BoxVolume] = []
    under_spots: List[Tuple[float, float, float]] = []

    # Overhead industrial laboratory lighting (multiple soft directional + overhead lights)
    lines.append(f'<light name="lab_light_main" pos="0 0 {H - 0.2:.2f}" dir="0 0 -1" diffuse="0.92 0.94 0.96" specular="0.32 0.32 0.34" directional="false" castshadow="true"/>')
    lines.append(f'<light name="lab_light_west" pos="{-hx*0.5:.2f} {-hy*0.35:.2f} {H - 0.3:.2f}" dir="0.15 0.1 -1" diffuse="0.58 0.60 0.63" specular="0.20 0.20 0.22" castshadow="false"/>')
    lines.append(f'<light name="lab_light_east" pos="{hx*0.5:.2f} {hy*0.35:.2f} {H - 0.3:.2f}" dir="-0.15 -0.1 -1" diffuse="0.58 0.60 0.63" specular="0.20 0.20 0.22" castshadow="false"/>')

    # Floor & Ceiling (ceiling + overhead LEDs placed in group 2 so top-down camera hides them cleanly)
    lines.append(f'<geom name="lab_floor" type="plane" size="{hx + 2:.2f} {hy + 2:.2f} 0.1" material="mat_floor" friction="1.0 0.02 0.01"/>')
    lines.append(f'<geom name="lab_ceiling" type="box" group="2" pos="0 0 {H + 0.06:.2f}" size="{hx + 0.2:.2f} {hy + 0.2:.2f} 0.06" material="mat_ceiling"/>')

    # Overhead LED fixture bars (visual only)
    for lx in (-hx * 0.55, 0.0, hx * 0.55):
        for ly in (-hy * 0.42, hy * 0.42):
            lines.append(
                f'<geom name="lab_led_{lx:.1f}_{ly:.1f}" type="box" group="2" pos="{lx:.2f} {ly:.2f} {H - 0.04:.2f}" '
                f'size="1.4 0.12 0.025" material="mat_led_strip" contype="0" conaffinity="0"/>'
            )

    # 4 Perimeter Walls + Safety floor border stripes
    wall_t = 0.12
    lines.append(f'<geom name="lab_wall_north" type="box" pos="0 {hy + wall_t:.2f} {H*0.5:.2f}" size="{hx + wall_t*2:.2f} {wall_t:.2f} {H*0.5:.2f}" material="mat_wall"/>')
    lines.append(f'<geom name="lab_wall_south" type="box" pos="0 {-hy - wall_t:.2f} {H*0.5:.2f}" size="{hx + wall_t*2:.2f} {wall_t:.2f} {H*0.5:.2f}" material="mat_wall"/>')
    lines.append(f'<geom name="lab_wall_east" type="box" pos="{hx + wall_t:.2f} 0 {H*0.5:.2f}" size="{wall_t:.2f} {hy:.2f} {H*0.5:.2f}" material="mat_wall"/>')
    lines.append(f'<geom name="lab_wall_west" type="box" pos="{-hx - wall_t:.2f} 0 {H*0.5:.2f}" size="{wall_t:.2f} {hy:.2f} {H*0.5:.2f}" material="mat_wall"/>')

    # Wall industrial wainscot trim & glass window frame on north wall (visual)
    lines.append(f'<geom name="lab_trim_n" type="box" pos="0 {hy - 0.01:.2f} 0.95" size="{hx:.2f} 0.015 0.04" material="mat_wall_trim" contype="0" conaffinity="0"/>')
    lines.append(f'<geom name="lab_trim_s" type="box" pos="0 {-hy + 0.01:.2f} 0.95" size="{hx:.2f} 0.015 0.04" material="mat_wall_trim" contype="0" conaffinity="0"/>')
    lines.append(f'<geom name="lab_window_n" type="box" pos="0 {hy - 0.015:.2f} 2.35" size="{hx*0.48:.2f} 0.015 0.72" rgba="0.14 0.22 0.30 0.7" contype="0" conaffinity="0"/>')

    # Launchpad visual mat on West side of lab (vertically separated layers to avoid Z-fighting)
    spawn_x = -hx + 2.3
    spawn_y = 0.0
    lines.append(
        f'<geom name="lab_launchpad" type="box" pos="{spawn_x:.2f} {spawn_y:.2f} 0.002" '
        f'size="1.48 2.48 0.002" rgba="0.15 0.17 0.21 1" contype="0" conaffinity="0"/>'
    )
    lines.append(
        f'<geom name="lab_launchpad_border" type="box" pos="{spawn_x:.2f} {spawn_y:.2f} 0.006" '
        f'size="1.36 2.36 0.0015" rgba="0.23 0.27 0.33 1" contype="0" conaffinity="0"/>'
    )

    # Perimeter Workbenches along North & South walls
    bench_idx = 0
    num_wall_benches = max(2, int((L - 4.0) / 3.4))
    for side_y in (hy - 0.60, -hy + 0.60):
        for i in range(num_wall_benches):
            bx = -hx + 2.6 + i * ((L - 4.8) / max(1, num_wall_benches - 1)) if num_wall_benches > 1 else 0.0
            bx += rng.uniform(-0.18, 0.18)
            _add_workbench(
                lines, obstacles, surfaces, under_spots, bench_idx,
                cx=bx, cy=side_y, length=2.05, depth=0.82, height=0.84,
                yaw_90=False, rng=rng, add_props=(rng.random() < 0.85),
            )
            # Naturally positioned chair near some workbenches
            if rng.random() < 0.65 * config.clutter_density + 0.2:
                chair_y = side_y + (-0.68 if side_y > 0 else 0.68) + rng.uniform(-0.12, 0.12)
                chair_x = bx + rng.uniform(-0.45, 0.45)
                chair_yaw = (90.0 if side_y > 0 else -90.0) + rng.uniform(-38.0, 38.0)
                _add_lab_chair(lines, obstacles, bench_idx, chair_x, chair_y, chair_yaw)
            bench_idx += 1

    # East wall shelving units & storage cabinets
    shelf_idx = 0
    for sy in (-hy * 0.55, 0.0, hy * 0.55):
        if abs(sy) < hy - 1.2:
            _add_shelving_unit(
                lines, obstacles, surfaces, shelf_idx,
                cx=hx - 0.45, cy=sy + rng.uniform(-0.15, 0.15),
                width=1.45, depth=0.58, height=2.10, yaw_90=True, rng=rng,
            )
            shelf_idx += 1

    # Storage cabinets near West-North / West-South corners
    for cab_i, cy in enumerate((hy - 1.5, -hy + 1.5)):
        cab_x = -hx + 0.42
        lines.append(
            f'<geom name="lab_cabinet_{cab_i}" type="box" pos="{cab_x:.3f} {cy:.3f} 0.95" '
            f'size="0.34 0.55 0.95" material="mat_cabinet"/>'
        )
        obstacles.append(BoxVolume(f"cabinet_{cab_i}", cab_x, cy, 0.95, 0.38, 0.59, 0.96, "furniture"))

    # Interior lab island tables / robotics equipment pedestals (kept clear of launchpad)
    if config.clutter_density > 0.15:
        island_specs = [
            (-hx * 0.12 + rng.uniform(-0.4, 0.4), hy * 0.30 + rng.uniform(-0.3, 0.3), 1.65, 0.85, 0.80),
            (hx * 0.26 + rng.uniform(-0.4, 0.4), -hy * 0.28 + rng.uniform(-0.3, 0.3), 1.65, 0.85, 0.80),
        ]
        if config.is_final_arena or config.clutter_density > 0.55:
            island_specs.append(
                (hx * 0.05 + rng.uniform(-0.4, 0.4), -hy * 0.05 + rng.uniform(-0.4, 0.4), 1.15, 0.78, 0.76)
            )
        for ix, iy, ilen, idep, ih in island_specs:
            _add_workbench(
                lines, obstacles, surfaces, under_spots, bench_idx,
                cx=ix, cy=iy, length=ilen, depth=idep, height=ih,
                yaw_90=(rng.random() < 0.35), rng=rng, add_props=(rng.random() < 0.55),
            )
            bench_idx += 1

    # Robotics arm test pedestal in one corner-interior
    rob_x, rob_y = hx * 0.52, hy * 0.48
    lines.append(f'<geom name="lab_rob_base" type="cylinder" pos="{rob_x:.2f} {rob_y:.2f} 0.42" size="0.28 0.42" material="mat_steel"/>')
    lines.append(f'<geom name="lab_rob_arm1" type="capsule" fromto="{rob_x:.2f} {rob_y:.2f} 0.84 {rob_x-0.22:.2f} {rob_y-0.18:.2f} 1.38" size="0.055" material="mat_safety_yellow"/>')
    lines.append(f'<geom name="lab_rob_arm2" type="capsule" fromto="{rob_x-0.22:.2f} {rob_y-0.18:.2f} 1.38 {rob_x-0.52:.2f} {rob_y-0.25:.2f} 1.16" size="0.045" material="mat_dark_metal"/>')
    obstacles.append(BoxVolume("robot_pedestal", rob_x - 0.15, rob_y - 0.1, 0.75, 0.50, 0.42, 0.78, "furniture"))

    # Floor clutter: cable runs, floor crates, rolling toolbox, safety cones (kept out of spawn)
    n_clutter = int(6 + 10 * config.clutter_density)
    for c_idx in range(n_clutter):
        cx = rng.uniform(-hx + 4.0, hx - 1.4)
        cy = rng.uniform(-hy + 1.4, hy - 1.4)
        if any(ob.intersects_sphere(cx, cy, 0.25, 0.55) for ob in obstacles):
            continue
        kind = c_idx % 3
        if kind == 0:
            # Cable bundle on floor (low obstacle, realistic lab detail)
            ang = rng.uniform(0, math.pi)
            dx, dy = 0.55 * math.cos(ang), 0.55 * math.sin(ang)
            lines.append(
                f'<geom name="lab_cable_{c_idx}" type="capsule" '
                f'fromto="{cx-dx:.3f} {cy-dy:.3f} 0.014 {cx+dx:.3f} {cy+dy:.3f} 0.014" '
                f'size="0.014" material="mat_cable" contype="0" conaffinity="0"/>'
            )
        elif kind == 1:
            # Stacked cardboard/plastic floor crate
            h_box = rng.uniform(0.14, 0.28)
            mat = "mat_cardboard" if rng.random() < 0.6 else "mat_plastic_bin"
            lines.append(
                f'<geom name="lab_crate_{c_idx}" type="box" pos="{cx:.3f} {cy:.3f} {h_box:.3f}" '
                f'euler="0 0 {rng.uniform(-25, 25):.1f}" size="0.22 0.18 {h_box:.3f}" material="{mat}"/>'
            )
            obstacles.append(BoxVolume(f"crate_{c_idx}", cx, cy, h_box, 0.26, 0.22, h_box + 0.02, "clutter"))
        else:
            # Safety cone / tripod stand
            lines.append(
                f'<geom name="lab_cone_{c_idx}_b" type="box" pos="{cx:.3f} {cy:.3f} 0.02" '
                f'size="0.14 0.14 0.02" material="mat_dark_metal"/>'
            )
            lines.append(
                f'<geom name="lab_cone_{c_idx}_t" type="cylinder" pos="{cx:.3f} {cy:.3f} 0.24" '
                f'size="0.06 0.22" rgba="0.44 0.38 0.30 1"/>'
            )
            obstacles.append(BoxVolume(f"cone_{c_idx}", cx, cy, 0.24, 0.16, 0.16, 0.26, "clutter"))

    # Top-down overview camera sized to frame the entire lab floor in 16:9 (ceiling group 2 hidden in top-down renders)
    top_fovy = 54.0
    tan_half = math.tan(math.radians(top_fovy * 0.5))
    top_z = max(W / (2.0 * tan_half), (L / (16.0 / 9.0)) / (2.0 * tan_half)) * 1.08 + 0.45
    lines.append(f'<camera name="cam_topdown" pos="0 0 {top_z:.2f}" xyaxes="1 0 0 0 1 0" fovy="{top_fovy:.1f}"/>')
    lines.append(f'<camera name="cam_spectator" pos="{-hx + 0.8:.2f} {-hy + 0.9:.2f} {H - 0.9:.2f}" xyaxes="0.72 -0.69 0 0.28 0.30 0.91" fovy="62"/>')

    bounds = (
        (-hx + 0.35, -hy + 0.35, 0.0),
        (hx - 0.35, hy - 0.35, H - 0.35),
    )

    return LabLayout(
        xml_assets=assets,
        xml_worldbody="\n".join(lines),
        obstacles=obstacles,
        surfaces=surfaces,
        under_table_spots=under_spots,
        spawn_zone_center=(spawn_x, spawn_y),
        flight_bounds=bounds,
    )
