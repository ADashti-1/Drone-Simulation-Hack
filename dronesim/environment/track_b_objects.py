"""Procedural Track B physical retrieval object and drop-off zone generator."""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from typing import List, Tuple

from .lab_generator import LabLayout

OBJECT_TYPE_CATALOG = {
    "cube": {"shape": "box", "aspect": (1.0, 1.0, 1.0), "rgba": (0.95, 0.22, 0.22, 1.0)},
    "cylinder": {"shape": "cylinder", "aspect": (0.85, 0.85, 1.25), "rgba": (0.15, 0.82, 0.42, 1.0)},
    "sphere": {"shape": "sphere", "aspect": (0.92, 0.92, 0.92), "rgba": (0.98, 0.78, 0.12, 1.0)},
    "lab_component": {"shape": "box", "aspect": (1.15, 0.85, 0.80), "rgba": (0.18, 0.68, 0.98, 1.0)},
    "plastic_container": {"shape": "cylinder", "aspect": (0.95, 0.95, 1.15), "rgba": (0.88, 0.25, 0.85, 1.0)},
    "electronics_module": {"shape": "box", "aspect": (1.10, 0.90, 0.65), "rgba": (0.12, 0.72, 0.32, 1.0)},
    "small_box": {"shape": "box", "aspect": (1.05, 0.95, 0.90), "rgba": (0.96, 0.50, 0.14, 1.0)},
}


@dataclass
class RetrievalObjectConfig:
    num_objects: int = 6
    object_types: List[str] = field(
        default_factory=lambda: [
            "cube",
            "cylinder",
            "sphere",
            "lab_component",
            "plastic_container",
            "electronics_module",
            "small_box",
        ]
    )
    min_size_m: float = 0.055  # fits comfortably inside standard 2-finger gripper (0.125m max open)
    max_size_m: float = 0.088
    min_mass_kg: float = 0.035
    max_mass_kg: float = 0.120
    place_on_floor: bool = True
    place_on_tables: bool = True
    place_on_shelves: bool = True
    place_under_tables: bool = True
    grouped_cluster: bool = False
    partially_obscured: bool = False
    num_drop_zones: int = 2
    seed: int = 202


@dataclass
class RetrievalObjectSpec:
    obj_id: str
    index: int
    obj_type: str
    shape: str
    size_m: Tuple[float, float, float]  # full L, W, H
    mass_kg: float
    rgba: Tuple[float, float, float, float]
    spawn_pos: Tuple[float, float, float]
    placement_surface: str  # "floor", "table", "shelf", "under_table"
    target_drop_zone_id: str


@dataclass
class DropOffZone:
    zone_id: str
    center: Tuple[float, float, float]
    radius_m: float
    rgba: Tuple[float, float, float, float]


def generate_retrieval_objects(
    lab: LabLayout,
    config: RetrievalObjectConfig,
) -> Tuple[List[RetrievalObjectSpec], List[DropOffZone], str]:
    """Generate physically manipulable Track B objects and drop-off zones."""
    rng = random.Random(config.seed)
    (min_x, min_y, _), (max_x, max_y, _) = lab.flight_bounds

    # 1. Create Drop-off Zones (clear open floor pads with distinct high-contrast visuals)
    drop_zones: List[DropOffZone] = []
    zone_colors = [
        (0.05, 0.85, 0.55, 1.0),  # Emerald drop pad
        (0.15, 0.60, 1.00, 1.0),  # Cyan-blue drop pad
        (0.95, 0.80, 0.10, 1.0),  # Gold drop pad
    ]
    zone_candidates = [
        (lab.spawn_zone_center[0] + 2.4, -2.2),
        (lab.spawn_zone_center[0] + 2.4, 2.2),
        (0.0, 0.0),
        (2.5, -2.0),
    ]
    for z_idx in range(max(1, min(config.num_drop_zones, len(zone_candidates)))):
        zx, zy = zone_candidates[z_idx]
        # Shift slightly if colliding with an obstacle
        for _ in range(30):
            if not any(ob.intersects_sphere(zx, zy, 0.4, 0.78) for ob in lab.obstacles):
                break
            zx = rng.uniform(min_x + 2.2, max_x - 2.2)
            zy = rng.uniform(min_y + 1.8, max_y - 1.8)
        drop_zones.append(
            DropOffZone(
                zone_id=f"drop_zone_{z_idx}",
                center=(round(zx, 3), round(zy, 3), 0.01),
                radius_m=0.65,
                rgba=zone_colors[z_idx % len(zone_colors)],
            )
        )

    # 2. Generate Retrieval Objects scattered naturally across tables, floors, shelves, under tables
    allowed_types = [t for t in config.object_types if t in OBJECT_TYPE_CATALOG] or ["cube"]
    table_surfaces = [s for s in lab.surfaces if s.kind == "bench_top"]
    shelf_surfaces = [s for s in lab.surfaces if s.kind == "shelf_surface"]

    objects: List[RetrievalObjectSpec] = []
    cluster_anchor = None

    for i in range(config.num_objects):
        obj_type = allowed_types[i % len(allowed_types)]
        meta = OBJECT_TYPE_CATALOG[obj_type]
        base_size = rng.uniform(config.min_size_m, config.max_size_m)
        ax, ay, az = meta["aspect"]
        sx = round(base_size * ax, 4)
        sy = round(base_size * ay, 4)
        sz = round(base_size * az, 4)
        mass = round(rng.uniform(config.min_mass_kg, config.max_mass_kg), 4)

        # Choose placement surface
        modes = []
        if config.place_on_floor:
            modes.extend(["floor", "floor"])
        if config.place_on_tables and table_surfaces:
            modes.extend(["table", "table"])
        if config.place_on_shelves and shelf_surfaces:
            modes.append("shelf")
        if config.place_under_tables and lab.under_table_spots:
            modes.append("under_table")
        if not modes:
            modes = ["floor"]

        # Ensure first 2 objects are accessible on open floor or table for reliable entry-level perception
        if i == 0:
            mode = "floor"
        elif i == 1 and table_surfaces and config.place_on_tables:
            mode = "table"
        else:
            mode = rng.choice(modes)

        ox, oy, oz = 0.0, 0.0, sz * 0.5 + 0.004
        clutter_obs = [ob for ob in lab.obstacles if ob.kind == "clutter"]
        placed_on_surface = False

        if config.grouped_cluster and cluster_anchor is not None and i < 3:
            ox = cluster_anchor[0] + rng.uniform(-0.32, 0.32)
            oy = cluster_anchor[1] + rng.uniform(-0.32, 0.32)
            oz = cluster_anchor[2]
            mode = "floor"
            placed_on_surface = True
        elif mode == "table" and table_surfaces:
            for _ in range(25):
                surf = rng.choice(table_surfaces)
                cx = surf.cx + rng.uniform(-max(0.05, surf.hx * 0.55), max(0.05, surf.hx * 0.55))
                cy = surf.cy + rng.uniform(-max(0.05, surf.hy * 0.45), max(0.05, surf.hy * 0.45))
                cz = surf.cz + sz * 0.5 + 0.006
                if any(ob.intersects_sphere(cx, cy, cz, max(sx, sy) * 0.8 + 0.06) for ob in clutter_obs):
                    continue
                if any(math.dist((cx, cy, cz), o.spawn_pos) < 0.25 for o in objects):
                    continue
                ox, oy, oz = cx, cy, cz
                placed_on_surface = True
                break
        elif mode == "shelf" and shelf_surfaces:
            for _ in range(25):
                surf = rng.choice(shelf_surfaces)
                cx = surf.cx + rng.uniform(-max(0.03, surf.hx * 0.4), max(0.03, surf.hx * 0.4))
                cy = surf.cy + rng.uniform(-max(0.05, surf.hy * 0.5), max(0.05, surf.hy * 0.5))
                cz = surf.cz + sz * 0.5 + 0.006
                if any(ob.intersects_sphere(cx, cy, cz, max(sx, sy) * 0.8 + 0.05) for ob in clutter_obs):
                    continue
                if any(math.dist((cx, cy, cz), o.spawn_pos) < 0.22 for o in objects):
                    continue
                ox, oy, oz = cx, cy, cz
                placed_on_surface = True
                break
        elif mode == "under_table" and lab.under_table_spots:
            ux, uy, _ = rng.choice(lab.under_table_spots)
            ox, oy, oz = ux, uy, sz * 0.5 + 0.004
            placed_on_surface = True

        if not placed_on_surface:
            mode = "floor"
            placed_floor = False
            for attempt in range(90):
                if i == 0 and attempt < 45:
                    # First floor object placed visibly ahead of multi-drone spawnpad
                    cx = lab.spawn_zone_center[0] + rng.uniform(2.0, 3.6)
                    cy = lab.spawn_zone_center[1] + rng.uniform(-1.2, 1.2)
                else:
                    cx = rng.uniform(min_x + 2.0, max_x - 1.8)
                    cy = rng.uniform(min_y + 1.6, max_y - 1.6)
                if cx < lab.spawn_zone_center[0] + 1.5 and abs(cy - lab.spawn_zone_center[1]) < 2.5:
                    continue
                if any(ob.intersects_sphere(cx, cy, 0.25, 0.45) for ob in lab.obstacles):
                    continue
                if any(math.hypot(cx - dz.center[0], cy - dz.center[1]) < dz.radius_m + 0.65 for dz in drop_zones):
                    continue
                if any(math.hypot(cx - o.spawn_pos[0], cy - o.spawn_pos[1]) < 0.38 for o in objects):
                    continue
                ox, oy = cx, cy
                placed_floor = True
                break
            if not placed_floor:
                # Deterministic obstacle-clear fallback in front of launchpad
                ox = min(max_x - 1.8, lab.spawn_zone_center[0] + 2.4 + 0.45 * (i % 4))
                oy = max(min_y + 1.8, min(max_y - 1.8, (i - 2) * 0.65))
            oz = sz * 0.5 + 0.004

        if cluster_anchor is None and mode == "floor":
            cluster_anchor = (ox, oy, oz)

        target_zone = drop_zones[i % len(drop_zones)].zone_id
        objects.append(
            RetrievalObjectSpec(
                obj_id=f"obj_{i}",
                index=i,
                obj_type=obj_type,
                shape=meta["shape"],
                size_m=(sx, sy, sz),
                mass_kg=mass,
                rgba=meta["rgba"],
                spawn_pos=(round(ox, 3), round(oy, 3), round(oz, 4)),
                placement_surface=mode,
                target_drop_zone_id=target_zone,
            )
        )

    # 3. Build MJCF XML for drop zones & dynamic retrieval objects
    xml_lines: List[str] = []

    for dz in drop_zones:
        zx, zy, zz = dz.center
        r = dz.radius_m
        cr, cg, cb, _ = dz.rgba
        xml_lines.append(
            f'<geom name="{dz.zone_id}_outer" type="cylinder" pos="{zx:.3f} {zy:.3f} 0.005" '
            f'size="{r:.3f} 0.005" rgba="{cr:.2f} {cg:.2f} {cb:.2f} 0.85" contype="0" conaffinity="0"/>'
        )
        xml_lines.append(
            f'<geom name="{dz.zone_id}_inner" type="cylinder" pos="{zx:.3f} {zy:.3f} 0.007" '
            f'size="{r * 0.62:.3f} 0.004" rgba="0.10 0.12 0.15 0.95" contype="0" conaffinity="0"/>'
        )
        xml_lines.append(
            f'<geom name="{dz.zone_id}_bull" type="cylinder" pos="{zx:.3f} {zy:.3f} 0.009" '
            f'size="{r * 0.22:.3f} 0.003" rgba="{cr:.2f} {cg:.2f} {cb:.2f} 1.0" contype="0" conaffinity="0"/>'
        )

    for obj in objects:
        ox, oy, oz = obj.spawn_pos
        sx, sy, sz = obj.size_m
        cr, cg, cb, ca = obj.rgba
        rgba_str = f"{cr:.3f} {cg:.3f} {cb:.3f} {ca:.2f}"
        xml_lines.append(f'<body name="{obj.obj_id}_body" pos="{ox:.4f} {oy:.4f} {oz:.4f}">')
        xml_lines.append(f'  <freejoint name="{obj.obj_id}_joint"/>')
        if obj.shape == "box":
            geom_tag = f'type="box" size="{sx*0.5:.4f} {sy*0.5:.4f} {sz*0.5:.4f}"'
        elif obj.shape == "cylinder":
            geom_tag = f'type="cylinder" size="{sx*0.5:.4f} {sz*0.5:.4f}"'
        else:
            geom_tag = f'type="sphere" size="{sx*0.5:.4f}"'
        xml_lines.append(
            f'  <geom name="{obj.obj_id}_geom" {geom_tag} mass="{obj.mass_kg:.4f}" '
            f'rgba="{rgba_str}" friction="1.8 0.05 0.02" solref="0.006 1.0" solimp="0.92 0.98 0.001" condim="4"/>'
        )
        xml_lines.append("</body>")

        if config.partially_obscured and obj.placement_surface == "floor" and obj.index % 2 == 1:
            xml_lines.append(
                f'<geom name="{obj.obj_id}_obscurer" type="box" pos="{ox - 0.30:.3f} {oy + 0.12:.3f} 0.14" '
                f'size="0.04 0.18 0.14" material="mat_cardboard"/>'
            )

    return objects, drop_zones, "\n".join(xml_lines)
