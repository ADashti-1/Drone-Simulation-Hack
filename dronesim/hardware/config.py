"""Drone hardware configuration, sensor mounts, wiring connections, and presets."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional, Tuple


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
        sensors = [
            SensorInstall(
                sensor_id=s["sensor_id"],
                mount_name=s.get("mount_name", "front"),
                offset_m=tuple(s.get("offset_m", (0.0, 0.0, 0.0))),
                pitch_deg=float(s.get("pitch_deg", 0.0)),
                yaw_deg=float(s.get("yaw_deg", 0.0)),
                custom_params=dict(s.get("custom_params", {})),
            )
            for s in data.get("sensors", [])
        ]
        wiring = [
            WiringConnection(
                source=w["source"],
                source_port=w["source_port"],
                target=w["target"],
                target_port=w["target_port"],
            )
            for w in data.get("wiring", [])
        ]
        return cls(
            drone_id=data.get("drone_id", "drone_1"),
            name=data.get("name", "Custom Drone"),
            frame_id=data.get("frame_id", "frame_5in"),
            motor_id=data.get("motor_id", "motor_2207_1850kv"),
            propeller_id=data.get("propeller_id", "prop_5x31"),
            esc_id=data.get("esc_id", "esc_45a"),
            fc_id=data.get("fc_id", "fc_f722"),
            battery_id=data.get("battery_id", "bat_4s_1550"),
            gripper_id=data.get("gripper_id") or None,
            sensors=sensors,
            wiring=wiring,
            battery_offset_m=tuple(data.get("battery_offset_m", (0.0, 0.0, 0.025))),
            color_hex=data.get("color_hex", "#00d4ff"),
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
        battery_offset_m=(0.0, 0.0, -0.015),
        color_hex="#00d4ff",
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
        battery_offset_m=(0.0, 0.0, 0.030),
        color_hex="#ff9f1c",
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
        battery_offset_m=(0.0, 0.0, -0.012),
        color_hex="#2ec4b6",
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
        battery_offset_m=(0.0, 0.0, 0.038),
        color_hex="#e71d36",
    )
