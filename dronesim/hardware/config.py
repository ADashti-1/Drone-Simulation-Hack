"""Drone hardware configuration, sensor mounts, wiring connections, and presets."""

from __future__ import annotations

import math
import re
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional, Tuple

_HEX_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")


def _safe_vec3(val: Any, default: Tuple[float, float, float], bound: float = 1.0) -> Tuple[float, float, float]:
    if not isinstance(val, (list, tuple)) or len(val) != 3:
        return default
    out: List[float] = []
    for item, fallback in zip(val, default):
        try:
            f = float(item)
            if not math.isfinite(f):
                f = fallback
        except (TypeError, ValueError):
            f = fallback
        out.append(max(-bound, min(bound, f)))
    return (out[0], out[1], out[2])


def _safe_float(val: Any, default: float, lo: float, hi: float) -> float:
    try:
        f = float(val)
        if not math.isfinite(f):
            return default
        return max(lo, min(hi, f))
    except (TypeError, ValueError):
        return default


def _safe_color(val: Any, default: str = "#38bdf8") -> str:
    s = str(val or "").strip()
    return s if _HEX_COLOR_RE.match(s) else default


@dataclass
class SensorInstall:
    sensor_id: str
    mount_name: str = "front"  # front, top, bottom, rear, downward_cam
    offset_m: Tuple[float, float, float] = (0.0, 0.0, 0.0)
    pitch_deg: float = 0.0  # downward tilt negative
    yaw_deg: float = 0.0
    custom_params: Dict[str, Any] = field(default_factory=dict)


@dataclass
class WiringConnection:
    source: str  # e.g. "battery", "esc", "fc"
    source_port: str  # e.g. "VBAT_OUT", "BEC_5V", "PWM_1..4", "CSI_0", "UART_1", "I2C_0", "PWM_5"
    target: str  # e.g. "esc", "fc", "motors", "gripper", or sensor mount/id
    target_port: str  # e.g. "VBAT_IN", "POWER_IN", "MOTOR_PHASE", "SIGNAL", "CSI", "UART", "I2C"


@dataclass
class DroneConfig:
    drone_id: str = "drone_1"
    name: str = "Vortex-5 Autonomy"
    frame_id: str = "frame_5in"
    motor_id: str = "motor_2207_1850kv"
    propeller_id: str = "prop_5x31"
    esc_id: str = "esc_45a"
    fc_id: str = "fc_f722"
    battery_id: str = "bat_4s_1550"
    gripper_id: Optional[str] = None
    sensors: List[SensorInstall] = field(default_factory=list)
    wiring: List[WiringConnection] = field(default_factory=list)
    battery_offset_m: Tuple[float, float, float] = (0.0, 0.0, 0.025)
    color_hex: str = "#00d4ff"

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "DroneConfig":
        if not isinstance(data, dict):
            raise ValueError("DroneConfig payload must be an object.")
        raw_sensors = data.get("sensors", [])
        if not isinstance(raw_sensors, list):
            raw_sensors = []
        sensors: List[SensorInstall] = []
        for s in raw_sensors:
            if not isinstance(s, dict) or not s.get("sensor_id"):
                continue
            sensors.append(
                SensorInstall(
                    sensor_id=str(s["sensor_id"]).strip(),
                    mount_name=str(s.get("mount_name", "front")).strip() or "front",
                    offset_m=_safe_vec3(s.get("offset_m"), (0.0, 0.0, 0.0), bound=0.8),
                    pitch_deg=_safe_float(s.get("pitch_deg", 0.0), 0.0, -90.0, 90.0),
                    yaw_deg=_safe_float(s.get("yaw_deg", 0.0), 0.0, -180.0, 180.0),
                    custom_params=dict(s.get("custom_params")) if isinstance(s.get("custom_params"), dict) else {},
                )
            )
        raw_wiring = data.get("wiring", [])
        if not isinstance(raw_wiring, list):
            raw_wiring = []
        wiring: List[WiringConnection] = []
        for w in raw_wiring:
            if not isinstance(w, dict):
                continue
            if all(k in w for k in ("source", "source_port", "target", "target_port")):
                wiring.append(
                    WiringConnection(
                        source=str(w["source"]).strip(),
                        source_port=str(w["source_port"]).strip(),
                        target=str(w["target"]).strip(),
                        target_port=str(w["target_port"]).strip(),
                    )
                )
        return cls(
            drone_id=str(data.get("drone_id", "drone_1")).strip() or "drone_1",
            name=(str(data.get("name", "Custom Drone")).strip() or "Custom Drone")[:64],
            frame_id=str(data.get("frame_id", "frame_5in")).strip(),
            motor_id=str(data.get("motor_id", "motor_2207_1850kv")).strip(),
            propeller_id=str(data.get("propeller_id", "prop_5x31")).strip(),
            esc_id=str(data.get("esc_id", "esc_45a")).strip(),
            fc_id=str(data.get("fc_id", "fc_f722")).strip(),
            battery_id=str(data.get("battery_id", "bat_4s_1550")).strip(),
            gripper_id=str(data["gripper_id"]).strip() if data.get("gripper_id") else None,
            sensors=sensors,
            wiring=wiring,
            battery_offset_m=_safe_vec3(data.get("battery_offset_m"), (0.0, 0.0, 0.025), bound=0.5),
            color_hex=_safe_color(data.get("color_hex"), "#38bdf8"),
        )


def build_standard_wiring(
    sensors: List[SensorInstall],
    gripper_id: Optional[str] = None,
) -> List[WiringConnection]:
    """Generate a valid standard wiring harness for a given sensor/gripper set.
    Used for starter presets and wiring guide examples (never silently auto-applied during validation).
    """
    from .catalog import SENSORS

    conns = [
        WiringConnection("battery", "VBAT_OUT", "esc", "VBAT_IN"),
        WiringConnection("esc", "BEC_5V", "fc", "POWER_5V"),
        WiringConnection("fc", "MOTOR_SIG_1_4", "esc", "SIGNAL_1_4"),
        WiringConnection("esc", "MOTOR_PHASE_1_4", "motors", "PHASE_IN"),
    ]
    csi_idx = 0
    uart_idx = 0
    i2c_idx = 0
    gpio_idx = 0
    for idx, s in enumerate(sensors):
        spec = SENSORS.get(s.sensor_id)
        if spec is None:
            continue
        node = f"sensor:{idx}:{s.sensor_id}"
        iface = spec.interface
        if iface == "CSI":
            port = f"CSI_{csi_idx}"
            csi_idx += 1
        elif iface == "UART":
            port = f"UART_{uart_idx}"
            uart_idx += 1
        elif iface == "I2C":
            port = f"I2C_{i2c_idx}"
            i2c_idx += 1
        else:
            port = f"GPIO_{gpio_idx}"
            gpio_idx += 1
        conns.append(WiringConnection("fc", port, node, iface))
        conns.append(WiringConnection("esc", "BEC_5V", node, "POWER_5V"))
    if gripper_id:
        conns.append(WiringConnection("fc", "PWM_5", "gripper", "SERVO_SIG"))
        conns.append(WiringConnection("esc", "BEC_5V", "gripper", "POWER_5V"))
    return conns


def create_default_track_a_drone(drone_id: str = "drone_1", name: str = "Vortex-5 Track A") -> DroneConfig:
    sensors = [
        SensorInstall("cam_pi3_wide", "front", (0.075, 0.0, 0.01), pitch_deg=0.0),
        SensorInstall("lidar_360_std", "top", (0.0, 0.0, 0.055)),
        SensorInstall("baro_bmp390", "top", (-0.02, 0.0, 0.02)),
        SensorInstall("ultrasonic_down", "bottom", (0.02, 0.0, -0.025)),
    ]
    return DroneConfig(
        drone_id=drone_id,
        name=name,
        frame_id="frame_5in",
        motor_id="motor_2207_1850kv",
        propeller_id="prop_5x31",
        esc_id="esc_45a",
        fc_id="fc_f722",
        battery_id="bat_4s_1550",
        gripper_id=None,
        sensors=sensors,
        wiring=build_standard_wiring(sensors, None),
        battery_offset_m=(-0.002, 0.0, -0.015),
        color_hex="#64748b",
    )


def create_default_track_b_drone(drone_id: str = "drone_1", name: str = "Strider-7 Track B") -> DroneConfig:
    sensors = [
        SensorInstall("cam_pi3_wide", "front", (0.095, 0.0, 0.015), pitch_deg=-18.0),
        SensorInstall("cam_pi3_std", "downward_cam", (0.035, 0.0, -0.035), pitch_deg=-85.0),
        SensorInstall("lidar_360_std", "top", (0.0, 0.0, 0.068)),
        SensorInstall("baro_bmp390", "top", (-0.02, 0.0, 0.025)),
        SensorInstall("ultrasonic_down", "bottom", (0.03, 0.0, -0.030)),
    ]
    return DroneConfig(
        drone_id=drone_id,
        name=name,
        frame_id="frame_7in",
        motor_id="motor_2806_1300kv",
        propeller_id="prop_7x35",
        esc_id="esc_65a",
        fc_id="fc_h743",
        battery_id="bat_4s_2600",
        gripper_id="gripper_standard",
        sensors=sensors,
        wiring=build_standard_wiring(sensors, "gripper_standard"),
        battery_offset_m=(-0.002, 0.0, 0.030),
        color_hex="#475569",
    )


def create_micro_3inch_drone(drone_id: str = "drone_micro", name: str = "Apex-3 Micro") -> DroneConfig:
    sensors = [
        SensorInstall("cam_pi3_std", "front", (0.050, 0.0, 0.008)),
        SensorInstall("baro_ms5611", "top", (0.0, 0.0, 0.015)),
        SensorInstall("ultrasonic_down", "bottom", (0.0, 0.0, -0.018)),
    ]
    return DroneConfig(
        drone_id=drone_id,
        name=name,
        frame_id="frame_3in",
        motor_id="motor_1404_3800kv",
        propeller_id="prop_3x25",
        esc_id="esc_20a",
        fc_id="fc_f405",
        battery_id="bat_2s_850",
        gripper_id=None,
        sensors=sensors,
        wiring=build_standard_wiring(sensors, None),
        battery_offset_m=(-0.004, 0.0, -0.012),
        color_hex="#5b7c99",
    )


def create_heavy_9inch_drone(drone_id: str = "drone_heavy", name: str = "Atlas-9 Heavy") -> DroneConfig:
    sensors = [
        SensorInstall("cam_pi_hq_6mm", "front", (0.120, 0.0, 0.020), pitch_deg=-10.0),
        SensorInstall("lidar_360_pro", "top", (0.0, 0.0, 0.085)),
        SensorInstall("imu_icm42688", "top", (0.0, 0.0, 0.030)),
        SensorInstall("baro_bmp390", "top", (-0.03, 0.0, 0.030)),
        SensorInstall("ultrasonic_down", "bottom", (0.04, 0.0, -0.035)),
    ]
    return DroneConfig(
        drone_id=drone_id,
        name=name,
        frame_id="frame_9in",
        motor_id="motor_3115_900kv",
        propeller_id="prop_9x45",
        esc_id="esc_65a",
        fc_id="fc_h743",
        battery_id="bat_4s_4500",
        gripper_id="gripper_heavy",
        sensors=sensors,
        wiring=build_standard_wiring(sensors, "gripper_heavy"),
        battery_offset_m=(-0.018, 0.0, 0.038),
        color_hex="#71717a",
    )
