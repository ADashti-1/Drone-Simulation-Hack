"""Host-configurable competition settings, track rules, restrictions, and scoring weights."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from ..environment.lab_generator import LabConfig
from ..environment.track_a_hoops import HoopConfig
from ..environment.track_b_objects import RetrievalObjectConfig


@dataclass
class TrackAScoringWeights:
    hoop_pass_points: float = 150.0
    center_accuracy_bonus: float = 50.0
    sequence_completion_bonus: float = 250.0
    time_bonus_per_sec_saved: float = 2.0
    stability_bonus_max: float = 60.0
    collision_penalty: float = -35.0
    crash_penalty: float = -120.0
    instability_penalty: float = -15.0
    missed_hoop_penalty: float = -25.0
    out_of_bounds_penalty: float = -40.0


@dataclass
class TrackBScoringWeights:
    object_discovered_points: float = 30.0
    object_pickup_points: float = 120.0
    object_transport_points: float = 40.0
    object_delivery_points: float = 220.0
    multi_retrieval_bonus: float = 75.0
    energy_efficiency_bonus_max: float = 80.0
    accidental_drop_penalty: float = -45.0
    collision_penalty: float = -30.0
    crash_penalty: float = -120.0
    failed_grasp_penalty: float = -10.0
    equipment_displaced_penalty: float = -20.0
    excessive_time_penalty_per_sec: float = -0.25


@dataclass
class CompetitionSettings:
    competition_id: str = "comp_default"
    name: str = "Physical AI Autonomous Drone Hackathon"
    track: str = "track_a"  # "track_a" or "track_b"
    duration_s: float = 120.0
    timestep_s: float = 0.004
    max_teams: int = 32
    max_team_size: int = 5
    max_drones_per_team: int = 3
    seed: int = 42

    # Lab dimensions & clutter
    lab_length_x: float = 16.0
    lab_width_y: float = 12.0
    lab_height_z: float = 4.6
    obstacle_density: float = 0.65

    # Track A hoop settings
    num_hoops: int = 6
    hoop_min_dist_m: float = 2.1
    hoop_max_dist_m: float = 3.8
    hoop_max_horiz_disp_m: float = 3.2
    hoop_max_vert_disp_m: float = 1.15
    hoop_diameter_m: float = 1.25
    hoop_orient_var_deg: float = 38.0
    hoop_color_rgb: Tuple[float, float, float] = (1.0, 0.38, 0.05)
    hoop_vary_heights: bool = True
    hoop_partial_occlusion: bool = True

    # Track B object settings
    num_objects: int = 6
    object_types: List[str] = field(
        default_factory=lambda: [
            "cube", "cylinder", "sphere", "lab_component",
            "plastic_container", "electronics_module", "small_box",
        ]
    )
    object_min_size_m: float = 0.055
    object_max_size_m: float = 0.088
    object_min_mass_kg: float = 0.035
    object_max_mass_kg: float = 0.120
    object_place_floor: bool = True
    object_place_tables: bool = True
    object_place_shelves: bool = True
    object_place_under_tables: bool = True
    object_grouped: bool = False
    object_partially_obscured: bool = False
    num_drop_zones: int = 2

    # Hardware & Software restrictions
    max_drone_weight_kg: float = 4.5
    max_frame_size_inch: int = 12
    allowed_battery_cells: List[int] = field(default_factory=lambda: [2, 3, 4])
    blocked_sensor_categories: List[str] = field(default_factory=list)
    permitted_libraries: List[str] = field(
        default_factory=lambda: [
            "math", "random", "time", "collections", "itertools",
            "functools", "dataclasses", "typing", "numpy", "cv2",
            "scipy", "sklearn", "torch",
        ]
    )

    # Scoring & Ranking
    track_a_weights: TrackAScoringWeights = field(default_factory=TrackAScoringWeights)
    track_b_weights: TrackBScoringWeights = field(default_factory=TrackBScoringWeights)
    ranking_formula: str = "score_primary"  # "score_primary", "time_weighted", "efficiency_weighted"

    # Final submission freeze (host-controlled global lock)
    submissions_locked: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "CompetitionSettings":
        kw = dict(data)
        if isinstance(kw.get("track_a_weights"), dict):
            valid_a = TrackAScoringWeights.__dataclass_fields__.keys()
            kw["track_a_weights"] = TrackAScoringWeights(
                **{k: v for k, v in kw["track_a_weights"].items() if k in valid_a}
            )
        if isinstance(kw.get("track_b_weights"), dict):
            valid_b = TrackBScoringWeights.__dataclass_fields__.keys()
            kw["track_b_weights"] = TrackBScoringWeights(
                **{k: v for k, v in kw["track_b_weights"].items() if k in valid_b}
            )
        if isinstance(kw.get("hoop_color_rgb"), list):
            kw["hoop_color_rgb"] = tuple(kw["hoop_color_rgb"])
        valid_fields = cls.__dataclass_fields__.keys()
        filtered = {k: v for k, v in kw.items() if k in valid_fields}
        return cls(**filtered)

    def to_lab_config(self, is_final_arena: bool = False) -> LabConfig:
        if is_final_arena:
            return LabConfig(
                length_x=max(22.0, self.lab_length_x + 4.0),
                width_y=max(14.0, self.lab_width_y + 2.0),
                height_z=max(5.0, self.lab_height_z),
                clutter_density=self.obstacle_density,
                seed=self.seed + 777,
                is_final_arena=True,
            )
        return LabConfig(
            length_x=self.lab_length_x,
            width_y=self.lab_width_y,
            height_z=self.lab_height_z,
            clutter_density=self.obstacle_density,
            seed=self.seed,
            is_final_arena=False,
        )

    def to_hoop_config(self) -> HoopConfig:
        return HoopConfig(
            num_hoops=self.num_hoops,
            min_distance_m=self.hoop_min_dist_m,
            max_distance_m=self.hoop_max_dist_m,
            max_horizontal_disp_m=self.hoop_max_horiz_disp_m,
            max_vertical_disp_m=self.hoop_max_vert_disp_m,
            hoop_diameter_m=self.hoop_diameter_m,
            orient_variation_deg=self.hoop_orient_var_deg,
            color_rgb=tuple(self.hoop_color_rgb),
            vary_heights=self.hoop_vary_heights,
            allow_partial_occlusion=self.hoop_partial_occlusion,
            seed=self.seed + 101,
        )

    def to_object_config(self) -> RetrievalObjectConfig:
        return RetrievalObjectConfig(
            num_objects=self.num_objects,
            object_types=list(self.object_types),
            min_size_m=self.object_min_size_m,
            max_size_m=self.object_max_size_m,
            min_mass_kg=self.object_min_mass_kg,
            max_mass_kg=self.object_max_mass_kg,
            place_on_floor=self.object_place_floor,
            place_on_tables=self.object_place_tables,
            place_on_shelves=self.object_place_shelves,
            place_under_tables=self.object_place_under_tables,
            grouped_cluster=self.object_grouped,
            partially_obscured=self.object_partially_obscured,
            num_drop_zones=self.num_drop_zones,
            seed=self.seed + 202,
        )

    def to_hardware_restrictions(self) -> Dict[str, Any]:
        return {
            "max_drone_weight_kg": self.max_drone_weight_kg,
            "max_frame_size_inch": self.max_frame_size_inch,
            "allowed_battery_cells": list(self.allowed_battery_cells),
            "blocked_sensor_categories": list(self.blocked_sensor_categories),
            "require_gripper": self.track == "track_b",
        }
