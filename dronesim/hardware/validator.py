"""Automatic physical, propulsion, electrical, wiring, and competition validation + Configuration Assistant."""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from .catalog import (
    BATTERIES,
    ESCS,
    FLIGHT_CONTROLLERS,
    FRAMES,
    GRIPPERS,
    MOTORS,
    PROPELLERS,
    SENSORS,
)
from .config import DroneConfig

GRAVITY = 9.81
AIR_DENSITY = 1.225  # kg/m^3 at sea level


@dataclass
class DiagnosticItem:
    severity: str  # "error", "warning", "info"
    category: str  # "physical", "propulsion", "electrical", "wiring", "sensors", "stability", "competition"
    code: str
    title: str
    explanation: str
    suggestion: str


@dataclass
class DronePhysicsSpecs:
    total_mass_kg: float
    frame_mass_kg: float
    motors_mass_kg: float
    props_mass_kg: float
    esc_fc_mass_kg: float
    battery_mass_kg: float
    sensors_mass_kg: float
    gripper_mass_kg: float
    payload_mass_kg: float  # sensors + gripper + battery over base airframe
    center_of_mass_m: Tuple[float, float, float]
    inertia_diag_kg_m2: Tuple[float, float, float]
    motor_positions_m: List[Tuple[float, float, float]]
    max_thrust_per_motor_n: float
    max_total_thrust_n: float
    hover_thrust_n: float
    thrust_to_weight_ratio: float
    max_payload_remaining_kg: float
    nominal_voltage_v: float
    full_voltage_v: float
    hover_current_a: float
    max_burst_current_a: float
    avionics_current_5v_a: float
    estimated_hover_flight_min: float
    prop_tip_clearance_m: float
    compute_load_used: int
    compute_load_max: int
    hover_throttle_fraction: float


@dataclass
class ValidationReport:
    valid: bool
    competition_ready: bool
    specs: Optional[DronePhysicsSpecs]
    errors: List[DiagnosticItem] = field(default_factory=list)
    warnings: List[DiagnosticItem] = field(default_factory=list)
    wiring_status: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "valid": self.valid,
            "competition_ready": self.competition_ready,
            "specs": asdict(self.specs) if self.specs else None,
            "errors": [asdict(e) for e in self.errors],
            "warnings": [asdict(w) for w in self.warnings],
            "wiring_status": self.wiring_status,
        }


def compute_motor_prop_max_thrust(
    motor_id: str, prop_id: str, battery_id: str
) -> Tuple[float, float, float]:
    """Compute realistic max static thrust (N), max loaded RPM, and max current (A) per motor
    given motor KV/resistance, propeller diameter/pitch/Ct, and battery nominal voltage.
    """
    motor = MOTORS[motor_id]
    prop = PROPELLERS[prop_id]
    bat = BATTERIES[battery_id]

    v_nom = bat.nominal_voltage_v
    # Loaded RPM accounting for aerodynamic load & internal resistance drop
    # Higher prop diameter/pitch increases torque load, pulling RPM down from KV*V
    unloaded_rpm = min(motor.kv * v_nom, motor.max_rpm)
    d = prop.diameter_m
    pitch_factor = max(0.6, prop.pitch_inch / max(prop.diameter_inch, 1.0))

    # Aerodynamic thrust: T = rho * Ct * n^2 * D^4 (n in rev/s)
    # Solve steady-state electrical torque = aero torque approximately
    # Aero torque Q = rho * Cq * n^2 * D^5 / (2*pi) * pitch_boost
    k_q = AIR_DENSITY * prop.cq * (d ** 5) * (0.65 + 0.7 * pitch_factor)
    k_t = AIR_DENSITY * prop.ct * (d ** 4) * (0.75 + 0.5 * pitch_factor)

    # Motor torque: tau = Kt * I, back-EMF: V_bemf = rpm / KV
    # V = V_bemf + I * R_m => I = (V - n*60/KV) / R_m
    # Kt = 60 / (2*pi*KV) in N*m/A (SI exact relation)
    kt = 60.0 / (2.0 * math.pi * motor.kv)
    # 4 motors share the battery pack internal resistance in parallel (V_sag = 4 * I_motor * R_bat)
    r_eff = motor.resistance_ohm + bat.internal_resistance_ohm * 4.0

    # Solve k_q * n^2 = kt * (v_nom - 60*n/kv) / r_eff  (quadratic in n)
    a = k_q
    b = (kt * 60.0) / (motor.kv * r_eff)
    c = -(kt * v_nom) / r_eff
    disc = max(0.0, b * b - 4.0 * a * c)
    n_rps = (-b + math.sqrt(disc)) / (2.0 * a) if a > 1e-12 else unloaded_rpm / 60.0
    n_rps = min(n_rps, motor.max_rpm / 60.0)

    loaded_rpm = n_rps * 60.0
    current_a = max(motor.no_load_current_a, (v_nom - loaded_rpm / motor.kv) / r_eff)
    # Respect motor thermal/magnetic saturation ceiling gently
    if current_a > motor.max_current_a * 1.15:
        scale = (motor.max_current_a * 1.15) / current_a
        current_a = motor.max_current_a * 1.15
        n_rps *= math.sqrt(scale)
        loaded_rpm = n_rps * 60.0

    thrust_n = k_t * (n_rps ** 2)
    # Clamp to reasonable physical envelope relative to motor rated thrust
    thrust_n = min(thrust_n, motor.max_thrust_n * 1.35)
    return float(thrust_n), float(loaded_rpm), float(current_a)


def compute_control_authority(config: DroneConfig, specs: DronePhysicsSpecs) -> Dict[str, float]:
    """Compute linearized hover angular control authority (rad/s^2 per unit command)
    and effective motor time constant for physics-normalized attitude/rate PID scaling.
    """
    frame = FRAMES[config.frame_id]
    motor = MOTORS[config.motor_id]
    prop = PROPELLERS[config.propeller_id]

    d_xy = frame.arm_length_m / math.sqrt(2.0)
    u_hov = max(0.15, min(0.95, specs.hover_throttle_fraction))
    t_max_1 = max(0.1, specs.max_thrust_per_motor_n)
    ixx, iyy, izz = specs.inertia_diag_kg_m2

    # dT/du = 2 * T_max * u_hov per motor; 4 motors contribute differential torque on roll/pitch
    tau_rp_slope = 8.0 * d_xy * t_max_1 * u_hov
    roll_auth = tau_rp_slope / max(ixx, 1e-4)
    pitch_auth = tau_rp_slope / max(iyy, 1e-4)

    # Yaw reaction torque slope from drag/thrust ratio k_q / k_t
    _, max_rpm_nom, _ = compute_motor_prop_max_thrust(config.motor_id, config.propeller_id, config.battery_id)
    n_max = max(max_rpm_nom / 60.0, 1.0)
    k_t = t_max_1 / (n_max ** 2)
    d = prop.diameter_m
    pitch_factor = max(0.6, prop.pitch_inch / max(prop.diameter_inch, 1.0))
    k_q = AIR_DENSITY * prop.cq * (d ** 5) * (0.65 + 0.7 * pitch_factor)
    tau_yaw_slope = 8.0 * (k_q / max(k_t, 1e-9)) * t_max_1 * u_hov
    yaw_auth = tau_yaw_slope / max(izz, 2e-4)

    inertia_scale = max(0.7, min(1.8, (prop.inertia_kg_m2 / 8.0e-6) ** 0.25))
    motor_tau = motor.time_constant_s * inertia_scale

    return {
        "roll_authority_rad_s2": round(roll_auth, 2),
        "pitch_authority_rad_s2": round(pitch_auth, 2),
        "yaw_authority_rad_s2": round(yaw_auth, 2),
        "motor_time_constant_s": round(motor_tau, 4),
    }


def validate_drone_config(
    config: DroneConfig,
    restrictions: Optional[Dict[str, Any]] = None,
) -> ValidationReport:
    """Validate physical, electrical, wiring, propulsion, and competition constraints.
    Never modifies the config; returns clear diagnostics for the Configuration Assistant.
    """
    errors: List[DiagnosticItem] = []
    warnings: List[DiagnosticItem] = []

    # 1. Verify all component IDs exist
    missing = []
    if config.frame_id not in FRAMES:
        missing.append(("frame", config.frame_id))
    if config.motor_id not in MOTORS:
        missing.append(("motor", config.motor_id))
    if config.propeller_id not in PROPELLERS:
        missing.append(("propeller", config.propeller_id))
    if config.esc_id not in ESCS:
        missing.append(("esc", config.esc_id))
    if config.fc_id not in FLIGHT_CONTROLLERS:
        missing.append(("flight_controller", config.fc_id))
    if config.battery_id not in BATTERIES:
        missing.append(("battery", config.battery_id))
    if config.gripper_id and config.gripper_id not in GRIPPERS:
        missing.append(("gripper", config.gripper_id))
    for s in config.sensors:
        if s.sensor_id not in SENSORS:
            missing.append(("sensor", s.sensor_id))

    if missing:
        for cat, cid in missing:
            errors.append(
                DiagnosticItem(
                    severity="error",
                    category="physical",
                    code="UNKNOWN_COMPONENT",
                    title=f"Unknown {cat}: {cid}",
                    explanation=f"Component ID '{cid}' does not exist in the hardware catalog.",
                    suggestion=f"Select a valid {cat} from the Component Library.",
                )
            )
        return ValidationReport(valid=False, competition_ready=False, specs=None, errors=errors)

    frame = FRAMES[config.frame_id]
    motor = MOTORS[config.motor_id]
    prop = PROPELLERS[config.propeller_id]
    esc = ESCS[config.esc_id]
    fc = FLIGHT_CONTROLLERS[config.fc_id]
    bat = BATTERIES[config.battery_id]
    gripper = GRIPPERS[config.gripper_id] if config.gripper_id else None

    # 2. Mass, Center of Mass, and Moment of Inertia calculation
    motor_positions = frame.motor_positions()
    point_masses: List[Tuple[float, Tuple[float, float, float]]] = []
    # Core frame + ESC + FC at origin
    point_masses.append((frame.mass_kg * 0.55, (0.0, 0.0, 0.0)))
    point_masses.append((esc.mass_kg, (0.0, 0.0, -0.005)))
    point_masses.append((fc.mass_kg, (0.0, 0.0, 0.010)))
    # Frame arms + 4 motors + 4 props at arm tips
    arm_mass_each = (frame.mass_kg * 0.45) / 4.0
    for mp in motor_positions:
        point_masses.append((arm_mass_each, (mp[0] * 0.5, mp[1] * 0.5, mp[2])))
        point_masses.append((motor.mass_kg, mp))
        point_masses.append((prop.mass_kg, (mp[0], mp[1], mp[2] + 0.018)))

    # Battery
    point_masses.append((bat.mass_kg, config.battery_offset_m))

    # Sensors
    sensors_mass = 0.0
    sensors_power_w = 0.0
    compute_used = 0
    for s in config.sensors:
        spec = SENSORS[s.sensor_id]
        sensors_mass += spec.mass_kg
        sensors_power_w += spec.power_w
        compute_used += spec.compute_load
        point_masses.append((spec.mass_kg, s.offset_m))

    # Gripper mounted underneath body center
    gripper_mass = 0.0
    gripper_z = -(frame.body_size_m[2] * 0.5 + 0.025 + (gripper.finger_length_m * 0.4 if gripper else 0.0))
    if gripper:
        gripper_mass = gripper.mass_kg
        point_masses.append((gripper.mass_kg, (0.0, 0.0, gripper_z)))

    total_mass = sum(m for m, _ in point_masses)
    com_x = sum(m * p[0] for m, p in point_masses) / total_mass
    com_y = sum(m * p[1] for m, p in point_masses) / total_mass
    com_z = sum(m * p[2] for m, p in point_masses) / total_mass

    # Parallel-axis inertia approximation + solid central chassis inertia
    bx, by, bz = frame.body_size_m
    ixx = (1.0 / 12.0) * (frame.mass_kg * 0.55) * (by ** 2 + bz ** 2)
    iyy = (1.0 / 12.0) * (frame.mass_kg * 0.55) * (bx ** 2 + bz ** 2)
    izz = (1.0 / 12.0) * (frame.mass_kg * 0.55) * (bx ** 2 + by ** 2)
    for m, (px, py, pz) in point_masses:
        dx, dy, dz = px - com_x, py - com_y, pz - com_z
        ixx += m * (dy * dy + dz * dz)
        iyy += m * (dx * dx + dz * dz)
        izz += m * (dx * dx + dy * dy)
    # Enforce safe numerical minimum
    ixx = max(ixx, 1e-4)
    iyy = max(iyy, 1e-4)
    izz = max(izz, 2e-4)

    # 3. Propulsion & Endurance estimates
    max_thrust_1, max_rpm_1, max_curr_1 = compute_motor_prop_max_thrust(
        config.motor_id, config.propeller_id, config.battery_id
    )
    max_total_thrust = max_thrust_1 * 4.0
    hover_thrust = total_mass * GRAVITY
    twr = max_total_thrust / hover_thrust if hover_thrust > 0 else 0.0
    hover_throttle = math.sqrt(hover_thrust / max_total_thrust) if max_total_thrust > 0 else 9.9

    # Hover current per motor scales roughly as (thrust_hover / thrust_max)^1.45
    hover_ratio = min(1.5, hover_thrust / max(max_total_thrust, 1e-3))
    hover_motor_current = 4.0 * (
        motor.no_load_current_a + (max_curr_1 - motor.no_load_current_a) * (hover_ratio ** 1.45)
    ) / max(esc.efficiency, 0.5)

    avionics_power_w = fc.power_w + sensors_power_w + (gripper.current_draw_a * gripper.voltage_v * 0.35 if gripper else 0.0)
    avionics_5v_peak_a = (fc.power_w + sensors_power_w) / 5.0 + (gripper.current_draw_a if gripper else 0.0)
    avionics_bat_a = avionics_power_w / max(bat.nominal_voltage_v * 0.88, 1.0)
    total_hover_current_a = hover_motor_current + avionics_bat_a
    max_burst_current_a = 4.0 * max_curr_1 / max(esc.efficiency, 0.5) + avionics_bat_a

    # Usable LiPo capacity (~82% down to 3.3V/cell cutoff)
    usable_ah = (bat.capacity_mah / 1000.0) * 0.82
    est_flight_min = (usable_ah / max(total_hover_current_a, 0.1)) * 60.0

    # Prop tip-to-tip clearance between adjacent motors
    adj_motor_dist = frame.arm_length_m * math.sqrt(2.0)
    prop_tip_clearance = adj_motor_dist - prop.diameter_m

    payload_mass = sensors_mass + gripper_mass
    max_payload_remaining = max(0.0, min(frame.max_total_mass_kg - total_mass, (max_total_thrust / 1.5) / GRAVITY - total_mass))

    specs = DronePhysicsSpecs(
        total_mass_kg=round(total_mass, 4),
        frame_mass_kg=round(frame.mass_kg, 4),
        motors_mass_kg=round(motor.mass_kg * 4.0, 4),
        props_mass_kg=round(prop.mass_kg * 4.0, 4),
        esc_fc_mass_kg=round(esc.mass_kg + fc.mass_kg, 4),
        battery_mass_kg=round(bat.mass_kg, 4),
        sensors_mass_kg=round(sensors_mass, 4),
        gripper_mass_kg=round(gripper_mass, 4),
        payload_mass_kg=round(payload_mass, 4),
        center_of_mass_m=(round(com_x, 4), round(com_y, 4), round(com_z, 4)),
        inertia_diag_kg_m2=(round(ixx, 6), round(iyy, 6), round(izz, 6)),
        motor_positions_m=[(round(p[0], 4), round(p[1], 4), round(p[2], 4)) for p in motor_positions],
        max_thrust_per_motor_n=round(max_thrust_1, 3),
        max_total_thrust_n=round(max_total_thrust, 3),
        hover_thrust_n=round(hover_thrust, 3),
        thrust_to_weight_ratio=round(twr, 2),
        max_payload_remaining_kg=round(max_payload_remaining, 3),
        nominal_voltage_v=bat.nominal_voltage_v,
        full_voltage_v=bat.full_voltage_v,
        hover_current_a=round(total_hover_current_a, 2),
        max_burst_current_a=round(max_burst_current_a, 2),
        avionics_current_5v_a=round(avionics_5v_peak_a, 2),
        estimated_hover_flight_min=round(est_flight_min, 2),
        prop_tip_clearance_m=round(prop_tip_clearance, 4),
        compute_load_used=compute_used,
        compute_load_max=fc.max_compute_load,
        hover_throttle_fraction=round(hover_throttle, 3),
    )

    # -----------------------------------------------------------------------
    # PHYSICAL COMPATIBILITY CHECKS
    # -----------------------------------------------------------------------
    if prop.diameter_inch > frame.max_prop_inch:
        errors.append(DiagnosticItem(
            "error", "physical", "PROP_EXCEEDS_FRAME",
            f"Propeller ({prop.diameter_inch}\") exceeds frame limit ({frame.max_prop_inch}\")",
            f"The {prop.name} has diameter {prop.diameter_inch}\" which exceeds the {frame.name}'s maximum propeller size of {frame.max_prop_inch}\". Adjacent blades will collide with the frame or each other.",
            f"Choose a propeller <= {frame.max_prop_inch}\" or upgrade to a larger carbon frame.",
        ))
    elif prop.diameter_inch < frame.min_prop_inch:
        warnings.append(DiagnosticItem(
            "warning", "physical", "PROP_UNDERSIZED_FOR_FRAME",
            f"Propeller ({prop.diameter_inch}\") is undersized for {frame.size_inch}\" frame",
            f"Small {prop.diameter_inch}\" propellers on a {frame.size_inch}\" frame waste arm mass and yield poor disk loading efficiency.",
            f"Consider propellers between {frame.min_prop_inch}\" and {frame.max_prop_inch}\".",
        ))

    if prop_tip_clearance < 0.008:
        errors.append(DiagnosticItem(
            "error", "physical", "PROP_COLLISION_CLEARANCE",
            f"Insufficient propeller tip clearance ({prop_tip_clearance*1000:.1f} mm)",
            "Propeller tips come within 8 mm (or overlap) of neighboring rotors, causing catastrophic blade strike.",
            "Reduce propeller diameter or select a frame with longer arms.",
        ))

    if motor.mount_pattern_mm not in frame.motor_mount_mm:
        errors.append(DiagnosticItem(
            "error", "physical", "MOTOR_MOUNT_MISMATCH",
            f"Motor bolt pattern ({motor.mount_pattern_mm}mm) does not fit frame ({frame.motor_mount_mm}mm)",
            f"The {motor.name} requires a {motor.mount_pattern_mm}x{motor.mount_pattern_mm} mm mounting pattern, but {frame.name} only supports {frame.motor_mount_mm} mm.",
            f"Select a motor with a {frame.motor_mount_mm} mm mount pattern or change frame.",
        ))

    if prop.diameter_inch > motor.max_prop_inch or prop.diameter_inch < motor.min_prop_inch:
        errors.append(DiagnosticItem(
            "error", "propulsion", "MOTOR_PROP_MISMATCH",
            f"Propeller ({prop.diameter_inch}\") incompatible with motor ({motor.min_prop_inch}\"–{motor.max_prop_inch}\")",
            f"{motor.name} ({motor.kv}KV) is designed for {motor.min_prop_inch}\"–{motor.max_prop_inch}\" props. Running a {prop.diameter_inch}\" prop causes either overheating/desync (too large) or inadequate thrust (too small).",
            f"Match motor KV to your {prop.diameter_inch}\" propeller.",
        ))

    if total_mass > frame.max_total_mass_kg:
        errors.append(DiagnosticItem(
            "error", "physical", "OVER_MAX_WEIGHT",
            f"Total mass ({total_mass:.2f} kg) exceeds frame structural limit ({frame.max_total_mass_kg:.2f} kg)",
            f"Your build weighs {total_mass:.3f} kg, exceeding {frame.name}'s structural limit of {frame.max_total_mass_kg:.2f} kg. Arms may flex or fracture under manoeuvres.",
            "Use a lighter battery/sensors, remove heavy gripper, or upgrade to a larger frame.",
        ))

    if payload_mass > frame.max_payload_kg:
        errors.append(DiagnosticItem(
            "error", "physical", "PAYLOAD_OVERLOAD",
            f"Payload mass ({payload_mass:.2f} kg) exceeds frame payload rating ({frame.max_payload_kg:.2f} kg)",
            f"Installed sensors ({sensors_mass:.3f} kg) + gripper ({gripper_mass:.3f} kg) = {payload_mass:.3f} kg > {frame.max_payload_kg:.2f} kg.",
            "Reduce sensor/gripper mass or select a frame with higher payload capacity.",
        ))

    # Battery bay physical fit
    bl, bw, bh = bat.dimensions_m
    fl, fw, fh = frame.battery_bay_m
    if bl > fl * 1.12 or bw > fw * 1.15 or bh > fh * 1.25:
        errors.append(DiagnosticItem(
            "error", "physical", "BATTERY_TOO_LARGE",
            f"Battery ({bl*1000:.0f}x{bw*1000:.0f}x{bh*1000:.0f}mm) does not fit frame battery bay ({fl*1000:.0f}x{fw*1000:.0f}x{fh*1000:.0f}mm)",
            f"{bat.name} physically exceeds the battery bay on {frame.name} and risks interfering with propellers or landing clearance.",
            "Choose a smaller-capacity battery pack or a larger frame.",
        ))

    # Sensor mounting slots
    if len(config.sensors) > frame.sensor_slots:
        errors.append(DiagnosticItem(
            "error", "sensors", "TOO_MANY_SENSORS",
            f"{len(config.sensors)} sensors installed, frame supports max {frame.sensor_slots}",
            f"{frame.name} only provides {frame.sensor_slots} physical sensor mounting slots.",
            "Remove non-essential sensors or move to a frame with more mounting slots.",
        ))

    # Gripper clearance vs frame & propellers
    if gripper:
        if gripper.finger_length_m > frame.gripper_clearance_m * 1.35:
            errors.append(DiagnosticItem(
                "error", "physical", "GRIPPER_CLEARANCE_ERROR",
                f"Gripper ({gripper.name}) too large for {frame.name}",
                f"Gripper finger length ({gripper.finger_length_m*1000:.0f}mm) exceeds safe under-belly clearance ({frame.gripper_clearance_m*1000:.0f}mm) on {frame.name}.",
                "Use a more compact gripper (e.g. MicroGrip) or upgrade to a 7\"+ frame.",
            ))
        if gripper.max_open_width_m * 0.5 > frame.arm_length_m * 0.72:
            errors.append(DiagnosticItem(
                "error", "physical", "GRIPPER_PROP_INTERFERENCE",
                "Gripper jaws may interfere with rotor downwash/propeller plane",
                "Wide gripper arms approach the propeller sweep envelope.",
                "Select a narrower gripper or a frame with longer arms.",
            ))

    # Center of mass check
    com_radial = math.hypot(com_x, com_y)
    if com_radial > frame.arm_length_m * 0.18:
        errors.append(DiagnosticItem(
            "error", "stability", "COM_OFFSET_CRITICAL",
            f"Center of Mass dangerously off-center ({com_radial*1000:.1f} mm radial offset)",
            f"CoM at ({com_x*1000:.1f}, {com_y*1000:.1f}) mm forces motors on one side to saturate during hover, causing uncontrolled flipping.",
            "Re-center battery offset and balance heavy cameras/sensors symmetrically around the frame center.",
        ))
    elif com_radial > frame.arm_length_m * 0.09:
        warnings.append(DiagnosticItem(
            "warning", "stability", "COM_OFFSET_WARN",
            f"Center of Mass slightly off-center ({com_radial*1000:.1f} mm)",
            "Mild CoM offset requires continuous trim differential across motors and increases hover power draw.",
            "Adjust battery or front camera offset closer to (0, 0) in XY.",
        ))

    # -----------------------------------------------------------------------
    # PROPULSION & FLIGHT ENVELOPE CHECKS
    # -----------------------------------------------------------------------
    if twr < 1.20:
        errors.append(DiagnosticItem(
            "error", "propulsion", "INSUFFICIENT_THRUST",
            f"Insufficient Thrust-to-Weight Ratio (TWR = {twr:.2f})",
            f"Max thrust is {max_total_thrust:.2f} N vs drone weight {hover_thrust:.2f} N. A quadcopter needs TWR >= 1.20 to lift off safely and >= 1.60 for agile autonomous control.",
            "Reduce total mass (smaller battery/gripper), increase battery voltage (e.g. 3S -> 4S), or choose higher-thrust motors/props.",
        ))
    elif twr < 1.60:
        warnings.append(DiagnosticItem(
            "warning", "propulsion", "LOW_TWR",
            f"Marginal Thrust-to-Weight Ratio (TWR = {twr:.2f})",
            "Drone can hover but will feel sluggish during rapid altitude changes, braking, or when carrying a Track B object.",
            "Target TWR >= 1.8 for Track A agility or >= 2.0 before picking up Track B payloads.",
        ))

    if est_flight_min < 2.0:
        warnings.append(DiagnosticItem(
            "warning", "electrical", "LOW_FLIGHT_TIME",
            f"Short estimated flight duration ({est_flight_min:.1f} min)",
            f"At {total_hover_current_a:.1f} A hover draw on a {bat.capacity_mah:.0f} mAh pack, flight time is under 2 minutes.",
            "Select a higher-capacity battery or lower-KV / lower-pitch efficiency motors and propellers.",
        ))

    # -----------------------------------------------------------------------
    # ELECTRICAL COMPATIBILITY CHECKS
    # -----------------------------------------------------------------------
    if not (motor.min_cells <= bat.cells <= motor.max_cells):
        errors.append(DiagnosticItem(
            "error", "electrical", "BATTERY_MOTOR_VOLTAGE",
            f"Battery ({bat.cells}S) incompatible with motor ({motor.min_cells}S–{motor.max_cells}S)",
            f"{motor.name} is rated for {motor.min_cells}S–{motor.max_cells}S LiPo. Connecting a {bat.cells}S battery risks winding burnout or insufficient RPM.",
            f"Use a {motor.min_cells}S–{motor.max_cells}S LiPo battery.",
        ))

    if not (esc.min_cells <= bat.cells <= esc.max_cells):
        errors.append(DiagnosticItem(
            "error", "electrical", "BATTERY_ESC_VOLTAGE",
            f"Battery ({bat.cells}S) outside ESC voltage range ({esc.min_cells}S–{esc.max_cells}S)",
            f"{esc.name} supports {esc.min_cells}S–{esc.max_cells}S packs only.",
            "Match ESC voltage rating to your LiPo cell count.",
        ))

    if not (fc.min_cells <= bat.cells <= fc.max_cells):
        errors.append(DiagnosticItem(
            "error", "electrical", "BATTERY_FC_VOLTAGE",
            f"Battery ({bat.cells}S) outside Flight Controller rating ({fc.min_cells}S–{fc.max_cells}S)",
            f"{fc.name} expects {fc.min_cells}S–{fc.max_cells}S power stage.",
            "Select a compatible Flight Controller or battery cell count.",
        ))

    if max_curr_1 > esc.peak_current_a:
        errors.append(DiagnosticItem(
            "error", "electrical", "ESC_OVERCURRENT",
            f"Motor peak draw ({max_curr_1:.1f}A/ch) exceeds ESC peak rating ({esc.peak_current_a:.0f}A/ch)",
            f"Under full throttle, {motor.name} + {prop.name} pulls {max_curr_1:.1f} A per motor, exceeding {esc.name}'s {esc.peak_current_a:.0f} A limit.",
            "Upgrade to a higher-amp ESC (45A or 65A) or use lower-pitch props.",
        ))
    elif max_curr_1 > esc.max_continuous_current_a:
        warnings.append(DiagnosticItem(
            "warning", "electrical", "ESC_CONTINUOUS_WARN",
            f"Motor full-throttle draw ({max_curr_1:.1f}A) exceeds ESC continuous rating ({esc.max_continuous_current_a:.0f}A)",
            "Sustained high throttle may cause ESC thermal throttling.",
            "Consider upgrading ESC current rating for extra thermal headroom.",
        ))

    if max_burst_current_a > bat.max_discharge_a:
        errors.append(DiagnosticItem(
            "error", "electrical", "BATTERY_C_RATING_EXCEEDED",
            f"Peak current ({max_burst_current_a:.1f}A) exceeds battery max discharge ({bat.max_discharge_a:.1f}A)",
            f"{bat.name} ({bat.c_rating}C) can deliver at most {bat.max_discharge_a:.1f} A safely; severe voltage sag or brownout will occur.",
            "Select a higher-C or higher-capacity battery pack.",
        ))

    if avionics_5v_peak_a > esc.bec_5v_max_a:
        errors.append(DiagnosticItem(
            "error", "electrical", "BEC_5V_OVERLOAD",
            f"5V avionics/servo draw ({avionics_5v_peak_a:.2f}A) exceeds ESC 5V BEC capacity ({esc.bec_5v_max_a:.1f}A)",
            "Flight controller, sensors, and gripper servo together draw more 5V current than the ESC's onboard regulator can supply, causing flight controller brownout.",
            "Upgrade to an ESC with a higher-current 5V BEC (e.g. 65A ESC with 4.5A BEC) or reduce active sensor/gripper power.",
        ))

    if compute_used > fc.max_compute_load:
        errors.append(DiagnosticItem(
            "error", "sensors", "FC_COMPUTE_EXCEEDED",
            f"Sensor compute load ({compute_used}) exceeds Flight Controller capacity ({fc.max_compute_load})",
            f"{fc.name} cannot process the combined bandwidth of the selected cameras and LiDARs without dropping frames.",
            "Upgrade to Pro F722 or Apex H743 stack, or reduce high-bandwidth sensors.",
        ))

    # Check FC port availability
    csi_needed = sum(1 for s in config.sensors if SENSORS[s.sensor_id].interface == "CSI")
    uart_needed = sum(1 for s in config.sensors if SENSORS[s.sensor_id].interface == "UART")
    i2c_needed = sum(1 for s in config.sensors if SENSORS[s.sensor_id].interface == "I2C")
    pwm_needed = 4 + (1 if gripper else 0)

    if csi_needed > fc.csi_ports:
        errors.append(DiagnosticItem(
            "error", "sensors", "CSI_PORTS_EXCEEDED",
            f"{csi_needed} CSI camera(s) require {csi_needed} CSI ports (FC has {fc.csi_ports})",
            f"{fc.name} only provides {fc.csi_ports} CSI camera connector(s).",
            "Remove extra CSI cameras or upgrade to Apex H743 (2 CSI ports).",
        ))
    if uart_needed > fc.uart_ports:
        errors.append(DiagnosticItem(
            "error", "sensors", "UART_PORTS_EXCEEDED",
            f"{uart_needed} UART sensors exceed FC UART ports ({fc.uart_ports})",
            f"{fc.name} has {fc.uart_ports} UART ports.",
            "Upgrade Flight Controller or remove a UART sensor.",
        ))
    if i2c_needed > fc.i2c_ports + 2:  # I2C bus allows sharing up to 3 devices per bus
        errors.append(DiagnosticItem(
            "error", "sensors", "I2C_BUS_SATURATED",
            f"Too many I2C devices ({i2c_needed}) for FC ({fc.i2c_ports} buses)",
            "Excessive I2C devices cause bus contention.",
            "Upgrade Flight Controller or remove redundant I2C sensors.",
        ))
    if pwm_needed > fc.pwm_outputs:
        errors.append(DiagnosticItem(
            "error", "electrical", "PWM_PORTS_EXCEEDED",
            f"Requires {pwm_needed} PWM outputs (4 motors + gripper), FC has {fc.pwm_outputs}",
            f"{fc.name} lacks a spare PWM channel for the gripper servo.",
            "Upgrade Flight Controller to one with >= 5 PWM outputs.",
        ))

    # -----------------------------------------------------------------------
    # WIRING GRAPH VALIDATION
    # -----------------------------------------------------------------------
    wiring_src_dst = {(w.source, w.target) for w in config.wiring}
    used_fc_ports: Dict[str, List[str]] = {}
    for w in config.wiring:
        if w.source == "fc":
            used_fc_ports.setdefault(w.source_port, []).append(w.target)

    required_links = [
        ("battery", "esc", "Battery -> ESC main power (VBAT)"),
        ("esc", "fc", "ESC 5V BEC -> Flight Controller power"),
        ("fc", "esc", "Flight Controller -> ESC motor control signals"),
        ("esc", "motors", "ESC 3-phase outputs -> 4 Brushless Motors"),
    ]
    missing_links: List[str] = []
    for src, dst, label in required_links:
        if (src, dst) not in wiring_src_dst:
            missing_links.append(label)
            errors.append(DiagnosticItem(
                "error", "wiring", "MISSING_CRITICAL_WIRE",
                f"Missing wiring connection: {label}",
                f"Required electrical link from '{src}' to '{dst}' is not connected in your wiring harness.",
                f"Connect {src} to {dst} in the Drone Builder Wiring tab.",
            ))

    # Validate each sensor has signal + power wired
    wired_sensors: List[str] = []
    unwired_sensors: List[str] = []
    for idx, s in enumerate(config.sensors):
        spec = SENSORS[s.sensor_id]
        node_exact = f"sensor:{idx}:{s.sensor_id}"
        node_alt = s.sensor_id
        has_sig = any(
            w.source == "fc" and w.target in (node_exact, node_alt)
            for w in config.wiring
        )
        has_pwr = any(
            w.source in ("esc", "fc", "battery") and w.target in (node_exact, node_alt) and "POWER" in w.target_port.upper()
            for w in config.wiring
        )
        if has_sig and has_pwr:
            wired_sensors.append(node_exact)
        else:
            unwired_sensors.append(f"{spec.name} ({'no signal' if not has_sig else ''}{'/' if (not has_sig and not has_pwr) else ''}{'no 5V power' if not has_pwr else ''})")
            errors.append(DiagnosticItem(
                "error", "wiring", "SENSOR_UNWIRED",
                f"Sensor not fully wired: {spec.name}",
                f"Sensor '{spec.name}' requires both a {spec.interface} data link from the Flight Controller and a 5V power connection.",
                f"Wire {spec.interface} (FC -> {node_exact}) and 5V power (ESC BEC -> {node_exact}).",
            ))

    if gripper:
        has_g_sig = ("fc", "gripper") in wiring_src_dst
        has_g_pwr = any(w.target == "gripper" and "POWER" in w.target_port.upper() for w in config.wiring)
        if not (has_g_sig and has_g_pwr):
            errors.append(DiagnosticItem(
                "error", "wiring", "GRIPPER_UNWIRED",
                "Gripper servo not fully wired",
                f"{gripper.name} requires a PWM signal wire from the Flight Controller and a 5V power feed from the ESC BEC.",
                "Connect FC PWM_5 -> gripper SERVO_SIG and ESC BEC_5V -> gripper POWER_5V.",
            ))

    # Port conflict detection (non-I2C FC ports cannot be shared)
    for port, targets in used_fc_ports.items():
        if len(targets) > 1 and not port.startswith("I2C"):
            errors.append(DiagnosticItem(
                "error", "wiring", "PORT_CONFLICT",
                f"Flight Controller port conflict on {port}",
                f"Port {port} is wired to multiple destinations: {', '.join(targets)}. Only I2C buses may be shared.",
                f"Reassign one of the connections to an unused FC port.",
            ))

    # -----------------------------------------------------------------------
    # COMPETITION RESTRICTIONS (HOST-CONFIGURED)
    # -----------------------------------------------------------------------
    if restrictions:
        max_w = restrictions.get("max_drone_weight_kg")
        if max_w is not None and total_mass > float(max_w):
            errors.append(DiagnosticItem(
                "error", "competition", "COMP_MAX_WEIGHT",
                f"Drone exceeds competition weight limit ({total_mass:.2f} kg > {float(max_w):.2f} kg)",
                "Host competition rules cap maximum takeoff mass.",
                "Lighten your build to meet competition regulations.",
            ))
        max_frame_in = restrictions.get("max_frame_size_inch")
        if max_frame_in is not None and frame.size_inch > int(max_frame_in):
            errors.append(DiagnosticItem(
                "error", "competition", "COMP_MAX_FRAME",
                f"Frame size ({frame.size_inch}\") exceeds competition limit ({max_frame_in}\")",
                "Host competition rules restrict maximum frame size.",
                f"Select a frame <= {max_frame_in}\".",
            ))
        allowed_cells = restrictions.get("allowed_battery_cells")
        if allowed_cells and bat.cells not in allowed_cells:
            errors.append(DiagnosticItem(
                "error", "competition", "COMP_BATTERY_RULE",
                f"{bat.cells}S battery not permitted in this competition (allowed: {allowed_cells})",
                "Host competition settings restrict battery cell count.",
                f"Select one of the allowed LiPo configurations: {allowed_cells}S.",
            ))
        blocked_sensors = set(restrictions.get("blocked_sensor_categories", []))
        for s in config.sensors:
            cat = SENSORS[s.sensor_id].category
            if cat in blocked_sensors:
                errors.append(DiagnosticItem(
                    "error", "competition", "COMP_SENSOR_BLOCKED",
                    f"Sensor category '{cat}' is disabled by competition rules",
                    f"{SENSORS[s.sensor_id].name} cannot be used under current host sensor restrictions.",
                    f"Remove all '{cat}' sensors for this competition.",
                ))
        if restrictions.get("require_gripper") and not gripper:
            warnings.append(DiagnosticItem(
                "warning", "competition", "TRACK_B_NEEDS_GRIPPER",
                "No gripper installed for Track B (Object Retrieval)",
                "Track B requires physically grasping and transporting laboratory objects.",
                "Install and wire a 2-finger servo gripper in the Drone Builder.",
            ))

    wiring_status = {
        "total_connections": len(config.wiring),
        "missing_critical_links": missing_links,
        "wired_sensors": wired_sensors,
        "unwired_sensors": unwired_sensors,
        "valid": len([e for e in errors if e.category == "wiring"]) == 0,
    }

    is_valid = len(errors) == 0
    return ValidationReport(
        valid=is_valid,
        competition_ready=is_valid,
        specs=specs,
        errors=errors,
        warnings=warnings,
        wiring_status=wiring_status,
    )
