"""Procedural randomized non-linear Track A hoop generator."""

from __future__ import annotations

import math
import random
from dataclasses import dataclass
from typing import List, Tuple

from .lab_generator import LabLayout


@dataclass
class HoopConfig:
    num_hoops: int = 6
    min_distance_m: float = 2.1
    max_distance_m: float = 3.8
    max_horizontal_disp_m: float = 3.2
    max_vertical_disp_m: float = 1.15
    hoop_diameter_m: float = 1.25
    orient_variation_deg: float = 38.0
    color_rgb: Tuple[float, float, float] = (1.0, 0.38, 0.05)  # high-vis safety orange default
    vary_heights: bool = True
    allow_partial_occlusion: bool = True
    min_height_m: float = 1.15
    max_height_m: float = 3.05
    seed: int = 101


@dataclass
class HoopSpec:
    index: int
    center: Tuple[float, float, float]
    normal: Tuple[float, float, float]  # unit forward direction through hoop
    yaw_deg: float
    pitch_deg: float
    radius_m: float
    color_rgb: Tuple[float, float, float]


def generate_hoops(
    lab: LabLayout,
    config: HoopConfig,
) -> Tuple[List[HoopSpec], str]:
    """Procedurally generate a non-linear, collision-free, achievable sequence of hoops.
    Returns (ground_truth_hoops, mjcf_xml). Ground truth is kept strictly server-side.
    """
    rng = random.Random(config.seed)
    (min_x, min_y, _), (max_x, max_y, max_z) = lab.flight_bounds
    radius = config.hoop_diameter_m * 0.5
    tube_r = 0.032

    margin_xy = radius + 0.65
    z_lo = max(config.min_height_m, radius + 0.38)
    z_hi = min(config.max_height_m, max_z - radius - 0.35)

    hoops: List[HoopSpec] = []
    prev_x, prev_y = lab.spawn_zone_center
    prev_z = 1.45
    prev_heading = 0.0  # initially facing +X from west launchpad
    turn_bias = 1.0 if rng.random() < 0.5 else -1.0

    for i in range(config.num_hoops):
        placed = False
        best_candidate = None

        for attempt in range(180):
            dist = rng.uniform(config.min_distance_m, config.max_distance_m)
            # Enforce varied non-linear trajectories (alternate left/right turns, never straight line)
            if i == 0:
                # First hoop is roughly ahead of launchpad so drone camera discovers it smoothly
                rel_angle = rng.uniform(-0.42, 0.42)
                dist = rng.uniform(max(2.0, config.min_distance_m), min(3.4, config.max_distance_m))
            else:
                # Deliberately swing left or right to avoid straight lines
                if attempt < 110:
                    turn_sign = turn_bias if (i % 2 == 1) else -turn_bias
                    rel_angle = turn_sign * rng.uniform(0.32, 1.08)
                else:
                    rel_angle = rng.uniform(-1.75, 1.75)

            cand_heading = prev_heading + rel_angle
            dx = dist * math.cos(cand_heading)
            dy = dist * math.sin(cand_heading)
            if abs(dy) > config.max_horizontal_disp_m and attempt < 120:
                dy = math.copysign(config.max_horizontal_disp_m, dy)

            cx = prev_x + dx
            cy = prev_y + dy
            if config.vary_heights:
                dz = rng.uniform(-config.max_vertical_disp_m, config.max_vertical_disp_m)
                cz = max(z_lo, min(z_hi, prev_z + dz))
            else:
                cz = min(z_hi, max(z_lo, 1.55))

            # Check lab flight boundaries
            if not (min_x + margin_xy <= cx <= max_x - margin_xy):
                continue
            if not (min_y + margin_xy <= cy <= max_y - margin_xy):
                continue

            # Keep clear of existing hoops
            if any(math.dist((cx, cy, cz), h.center) < max(1.65, config.hoop_diameter_m * 1.4) for h in hoops):
                continue

            # Keep clear of full multi-drone launchpad corridor
            if (
                math.hypot(cx - lab.spawn_zone_center[0], cy - lab.spawn_zone_center[1]) < 1.9
                or (cx < lab.spawn_zone_center[0] + 1.8 and abs(cy - lab.spawn_zone_center[1]) < 2.6)
            ):
                continue

            # Check clearance against lab furniture obstacles
            clear_r = radius + 0.30
            if any(ob.intersects_sphere(cx, cy, cz, clear_r) for ob in lab.obstacles):
                continue

            # Approach vector from previous position to this hoop + configurable orientation variation
            approach_yaw = math.atan2(cy - prev_y, cx - prev_x)
            yaw_offset = math.radians(rng.uniform(-config.orient_variation_deg, config.orient_variation_deg))
            hoop_yaw = approach_yaw + yaw_offset
            hoop_pitch = math.radians(rng.uniform(-8.0, 8.0)) if config.vary_heights else 0.0

            nx = math.cos(hoop_pitch) * math.cos(hoop_yaw)
            ny = math.cos(hoop_pitch) * math.sin(hoop_yaw)
            nz = math.sin(hoop_pitch)

            best_candidate = HoopSpec(
                index=i,
                center=(round(cx, 3), round(cy, 3), round(cz, 3)),
                normal=(round(nx, 4), round(ny, 4), round(nz, 4)),
                yaw_deg=round(math.degrees(hoop_yaw), 2),
                pitch_deg=round(math.degrees(hoop_pitch), 2),
                radius_m=radius,
                color_rgb=config.color_rgb,
            )
            prev_heading = approach_yaw
            placed = True
            break

        if not placed:
            # Guaranteed fallback inside safe central corridor
            angle = i * 1.15
            cx = max(min_x + margin_xy, min(max_x - margin_xy, prev_x + 2.0 * math.cos(angle)))
            cy = max(min_y + margin_xy, min(max_y - margin_xy, prev_y + 2.0 * math.sin(angle)))
            cz = min(z_hi, max(z_lo, 1.85 + 0.35 * math.sin(i)))
            approach_yaw = math.atan2(cy - prev_y, cx - prev_x)
            best_candidate = HoopSpec(
                index=i,
                center=(round(cx, 3), round(cy, 3), round(cz, 3)),
                normal=(round(math.cos(approach_yaw), 4), round(math.sin(approach_yaw), 4), 0.0),
                yaw_deg=round(math.degrees(approach_yaw), 2),
                pitch_deg=0.0,
                radius_m=radius,
                color_rgb=config.color_rgb,
            )
            prev_heading = approach_yaw

        assert best_candidate is not None
        hoops.append(best_candidate)
        prev_x, prev_y, prev_z = best_candidate.center

    # Build MJCF geometry: 16-segment ring per hoop (open interior, collidable rim) + slender floor stand
    xml_lines: List[str] = []
    n_seg = 16
    for h in hoops:
        cx, cy, cz = h.center
        r = h.radius_m
        cr, cg, cb = h.color_rgb
        # Slightly differentiate first/active visual glow subtly while keeping consistent visual class
        rgba = f"{cr:.3f} {cg:.3f} {cb:.3f} 1.0"
        xml_lines.append(
            f'<body name="track_a_hoop_{h.index}" pos="{cx:.3f} {cy:.3f} {cz:.3f}" '
            f'euler="0 {h.pitch_deg:.2f} {h.yaw_deg:.2f}">'
        )
        # Ring lies in the local YZ plane so local +X is the pass-through normal
        for s in range(n_seg):
            a0 = (2.0 * math.pi * s) / n_seg
            a1 = (2.0 * math.pi * (s + 1)) / n_seg
            y0, z0 = r * math.cos(a0), r * math.sin(a0)
            y1, z1 = r * math.cos(a1), r * math.sin(a1)
            xml_lines.append(
                f'  <geom name="hoop_{h.index}_seg_{s}" type="capsule" '
                f'fromto="0 {y0:.4f} {z0:.4f} 0 {y1:.4f} {z1:.4f}" size="{tube_r:.4f}" '
                f'rgba="{rgba}" friction="0.6 0.01 0.01"/>'
            )
        # Small top-center visual indicator chevron on outer rim (neutral white)
        xml_lines.append(
            f'  <geom name="hoop_{h.index}_top_beacon" type="box" pos="0 0 {r + tube_r + 0.03:.4f}" '
            f'size="0.035 0.09 0.025" rgba="0.90 0.92 0.96 1" contype="0" conaffinity="0"/>'
        )
        xml_lines.append("</body>")

        # Grounded telescopic pole beneath hoop bottom (realistic lab stand)
        bottom_z = cz - r - tube_r
        if bottom_z > 0.08:
            pole_h = bottom_z * 0.5
            xml_lines.append(
                f'<geom name="hoop_{h.index}_stand" type="cylinder" pos="{cx:.3f} {cy:.3f} {pole_h:.3f}" '
                f'size="0.022 {pole_h:.3f}" material="mat_steel"/>'
            )
            xml_lines.append(
                f'<geom name="hoop_{h.index}_base" type="cylinder" pos="{cx:.3f} {cy:.3f} 0.015" '
                f'size="0.18 0.015" material="mat_dark_metal"/>'
            )

        # Optional partial visual occlusion panel near some hoops when enabled
        if config.allow_partial_occlusion and h.index >= 2 and h.index % 3 == 2:
            # Place a slim vertical laboratory divider offset to one side (never blocking hoop center)
            perp_yaw = math.radians(h.yaw_deg + 90.0)
            occ_x = cx - 0.85 * h.normal[0] + (r + 0.48) * math.cos(perp_yaw)
            occ_y = cy - 0.85 * h.normal[1] + (r + 0.48) * math.sin(perp_yaw)
            if (min_x + 0.6 < occ_x < max_x - 0.6) and (min_y + 0.6 < occ_y < max_y - 0.6):
                xml_lines.append(
                    f'<geom name="hoop_{h.index}_occluder" type="box" pos="{occ_x:.3f} {occ_y:.3f} 0.95" '
                    f'euler="0 0 {h.yaw_deg:.1f}" size="0.04 0.36 0.95" material="mat_cabinet"/>'
                )

    return hoops, "\n".join(xml_lines)
