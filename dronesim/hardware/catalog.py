"""Real-world-inspired modular drone hardware component catalog."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional, Tuple


@dataclass(frozen=True)
class FrameSpec:
    id: str
    name: str
    size_inch: int
    mass_kg: float
    arm_length_m: float  # center to motor shaft
    body_size_m: Tuple[float, float, float]  # half-extents or full L, W, H
    max_prop_inch: float
    min_prop_inch: float
    motor_mount_mm: Tuple[int, ...]  # supported bolt patterns
    max_payload_kg: float
    max_total_mass_kg: float
    sensor_slots: int
    battery_bay_m: Tuple[float, float, float]  # L, W, H
    gripper_clearance_m: float  # vertical clearance below frame
    material: str = "3K Twill Carbon Fibre"
    description: str = ""

    def motor_positions(self) -> List[Tuple[float, float, float]]:
        """X-configuration quadcopter motor positions (FL, FR, RL, RR) in body frame.
        Body frame: +X forward, +Y left, +Z up.
        Motor 0 (FL): +X, +Y (CW)
        Motor 1 (FR): +X, -Y (CCW)
        Motor 2 (RL): -X, +Y (CCW)
        Motor 3 (RR): -X, -Y (CW)
        """
        d = self.arm_length_m / (2.0 ** 0.5)
        z = self.body_size_m[2] * 0.35
        return [
            (d, d, z),
            (d, -d, z),
            (-d, d, z),
            (-d, -d, z),
        ]


@dataclass(frozen=True)
class MotorSpec:
    id: str
    name: str
    kv: float  # RPM per Volt (unloaded)
    max_rpm: float
    max_thrust_n: float  # nominal max static thrust per motor at rated prop/voltage
    torque_constant_nm_per_a: float
    mass_kg: float
    resistance_ohm: float
    no_load_current_a: float
    max_current_a: float
    min_cells: int
    max_cells: int
    mount_pattern_mm: int
    min_prop_inch: float
    max_prop_inch: float
    time_constant_s: float  # first-order motor spinup lag
    description: str = ""


@dataclass(frozen=True)
class PropellerSpec:
    id: str
    name: str
    diameter_inch: float
    pitch_inch: float
    blades: int
    mass_kg: float
    inertia_kg_m2: float
    ct: float  # dimensionless thrust coefficient
    cq: float  # dimensionless torque coefficient
    description: str = ""

    @property
    def diameter_m(self) -> float:
        return self.diameter_inch * 0.0254


@dataclass(frozen=True)
class ESCSpec:
    id: str
    name: str
    max_continuous_current_a: float  # per motor channel
    peak_current_a: float
    min_cells: int
    max_cells: int
    mass_kg: float
    efficiency: float
    protocol: str
    bec_5v_max_a: float
    description: str = ""


@dataclass(frozen=True)
class FlightControllerSpec:
    id: str
    name: str
    tier: str
    mass_kg: float
    control_rate_hz: int
    max_compute_load: int  # arbitrary compute units for sensor processing
    uart_ports: int
    i2c_ports: int
    csi_ports: int
    pwm_outputs: int  # 4 used by motors, extra can drive gripper servo
    imu_accel_noise: float  # m/s^2 std
    imu_gyro_noise: float  # rad/s std
    imu_bias_drift: float  # drift rate
    power_w: float
    min_cells: int
    max_cells: int
    description: str = ""


@dataclass(frozen=True)
class BatterySpec:
    id: str
    name: str
    cells: int
    nominal_voltage_v: float
    full_voltage_v: float
    cutoff_voltage_v: float
    capacity_mah: float
    internal_resistance_ohm: float
    c_rating: float
    mass_kg: float
    dimensions_m: Tuple[float, float, float]  # L, W, H
    connector: str = "XT60"
    description: str = ""

    @property
    def max_discharge_a(self) -> float:
        return (self.capacity_mah / 1000.0) * self.c_rating

    @property
    def energy_wh(self) -> float:
        return (self.capacity_mah / 1000.0) * self.nominal_voltage_v


@dataclass(frozen=True)
class GripperSpec:
    id: str
    name: str
    gripper_type: str  # "two_finger_servo"
    finger_length_m: float
    max_open_width_m: float
    min_close_width_m: float
    max_grip_force_n: float
    servo_speed_m_s: float
    mass_kg: float
    max_payload_kg: float
    current_draw_a: float
    voltage_v: float
    interface: str = "PWM"
    description: str = ""


@dataclass(frozen=True)
class SensorSpec:
    id: str
    name: str
    category: str  # "camera", "lidar", "ultrasonic", "imu", "barometer"
    mass_kg: float
    power_w: float
    compute_load: int
    interface: str  # "CSI", "UART", "I2C", "GPIO"
    sample_rate_hz: float
    latency_s: float
    params: Dict[str, Any] = field(default_factory=dict)
    description: str = ""


# ---------------------------------------------------------------------------
# MODULAR COMPONENT CATALOG
# ---------------------------------------------------------------------------

FRAMES: Dict[str, FrameSpec] = {
    "frame_3in": FrameSpec(
        id="frame_3in",
        name="Apex-3 Carbon Cine/Micro Frame (3-inch)",
        size_inch=3,
        mass_kg=0.068,
        arm_length_m=0.088,
        body_size_m=(0.095, 0.065, 0.028),
        max_prop_inch=3.2,
        min_prop_inch=2.5,
        motor_mount_mm=(9, 12),
        max_payload_kg=0.18,
        max_total_mass_kg=0.45,
        sensor_slots=3,
        battery_bay_m=(0.075, 0.036, 0.030),
        gripper_clearance_m=0.045,
        description="Agile 3-inch carbon frame for tight lab corridors; limited payload.",
    ),
    "frame_5in": FrameSpec(
        id="frame_5in",
        name="Vortex-5 Competition Carbon Frame (5-inch)",
        size_inch=5,
        mass_kg=0.125,
        arm_length_m=0.145,
        body_size_m=(0.145, 0.085, 0.036),
        max_prop_inch=5.2,
        min_prop_inch=4.5,
        motor_mount_mm=(16,),
        max_payload_kg=0.55,
        max_total_mass_kg=1.25,
        sensor_slots=5,
        battery_bay_m=(0.115, 0.045, 0.042),
        gripper_clearance_m=0.080,
        description="Balanced 5-inch competition quad frame ideal for Track A hoops and light Track B payloads.",
    ),
    "frame_7in": FrameSpec(
        id="frame_7in",
        name="Strider-7 Long-Range Carbon Frame (7-inch)",
        size_inch=7,
        mass_kg=0.210,
        arm_length_m=0.205,
        body_size_m=(0.195, 0.105, 0.044),
        max_prop_inch=7.2,
        min_prop_inch=6.0,
        motor_mount_mm=(16, 19),
        max_payload_kg=1.10,
        max_total_mass_kg=2.30,
        sensor_slots=6,
        battery_bay_m=(0.145, 0.055, 0.052),
        gripper_clearance_m=0.120,
        description="Stable 7-inch frame with generous sensor deck and payload margin for grippers + LiDAR.",
    ),
    "frame_9in": FrameSpec(
        id="frame_9in",
        name="Atlas-9 Research Carbon Frame (9-inch)",
        size_inch=9,
        mass_kg=0.340,
        arm_length_m=0.265,
        body_size_m=(0.240, 0.130, 0.054),
        max_prop_inch=9.5,
        min_prop_inch=8.0,
        motor_mount_mm=(19, 25),
        max_payload_kg=2.00,
        max_total_mass_kg=3.80,
        sensor_slots=8,
        battery_bay_m=(0.175, 0.068, 0.065),
        gripper_clearance_m=0.155,
        description="Heavy-lift 9-inch robotics platform suited for multi-sensor suites and heavy Track B grippers.",
    ),
    "frame_12in": FrameSpec(
        id="frame_12in",
        name="Titan-12 Industrial Carbon Frame (12-inch)",
        size_inch=12,
        mass_kg=0.560,
        arm_length_m=0.355,
        body_size_m=(0.300, 0.165, 0.068),
        max_prop_inch=12.5,
        min_prop_inch=10.0,
        motor_mount_mm=(25,),
        max_payload_kg=3.50,
        max_total_mass_kg=6.50,
        sensor_slots=10,
        battery_bay_m=(0.210, 0.085, 0.078),
        gripper_clearance_m=0.195,
        description="Large 12-inch heavy-payload quadcopter; high stability and endurance, wide turning radius.",
    ),
}

MOTORS: Dict[str, MotorSpec] = {
    "motor_1404_3800kv": MotorSpec(
        id="motor_1404_3800kv",
        name="T-Motor F1404 3800KV Micro",
        kv=3800,
        max_rpm=42000,
        max_thrust_n=2.8,
        torque_constant_nm_per_a=0.0025,
        mass_kg=0.009,
        resistance_ohm=0.22,
        no_load_current_a=0.45,
        max_current_a=14.0,
        min_cells=2,
        max_cells=3,
        mount_pattern_mm=9,
        min_prop_inch=2.5,
        max_prop_inch=3.5,
        time_constant_s=0.022,
        description="High-KV ultralight brushless motor engineered for 3-inch frames on 2S-3S.",
    ),
    "motor_2207_2400kv": MotorSpec(
        id="motor_2207_2400kv",
        name="Xing2 2207 2400KV Sprint",
        kv=2400,
        max_rpm=36000,
        max_thrust_n=9.5,
        torque_constant_nm_per_a=0.0040,
        mass_kg=0.031,
        resistance_ohm=0.068,
        no_load_current_a=1.1,
        max_current_a=38.0,
        min_cells=3,
        max_cells=4,
        mount_pattern_mm=16,
        min_prop_inch=4.5,
        max_prop_inch=5.5,
        time_constant_s=0.028,
        description="High-KV 5-inch racing motor: explosive thrust, higher current draw and shorter flight time.",
    ),
    "motor_2207_1850kv": MotorSpec(
        id="motor_2207_1850kv",
        name="Xing2 2207 1850KV Precision",
        kv=1850,
        max_rpm=30000,
        max_thrust_n=8.4,
        torque_constant_nm_per_a=0.0052,
        mass_kg=0.032,
        resistance_ohm=0.085,
        no_load_current_a=0.85,
        max_current_a=30.0,
        min_cells=3,
        max_cells=4,
        mount_pattern_mm=16,
        min_prop_inch=5.0,
        max_prop_inch=5.5,
        time_constant_s=0.030,
        description="Efficient mid-KV 5-inch motor with smooth throttle response and longer hover endurance.",
    ),
    "motor_2806_1300kv": MotorSpec(
        id="motor_2806_1300kv",
        name="BrotherHobby 2806.5 1300KV Endurance",
        kv=1300,
        max_rpm=22000,
        max_thrust_n=14.5,
        torque_constant_nm_per_a=0.0073,
        mass_kg=0.047,
        resistance_ohm=0.075,
        no_load_current_a=0.9,
        max_current_a=35.0,
        min_cells=3,
        max_cells=4,
        mount_pattern_mm=19,
        min_prop_inch=6.0,
        max_prop_inch=7.5,
        time_constant_s=0.038,
        description="High-torque 7-inch motor balancing lift capacity and battery efficiency.",
    ),
    "motor_3115_900kv": MotorSpec(
        id="motor_3115_900kv",
        name="T-Motor Velox 3115 900KV Heavy",
        kv=900,
        max_rpm=16500,
        max_thrust_n=22.0,
        torque_constant_nm_per_a=0.0106,
        mass_kg=0.112,
        resistance_ohm=0.062,
        no_load_current_a=1.1,
        max_current_a=45.0,
        min_cells=3,
        max_cells=4,
        mount_pattern_mm=19,
        min_prop_inch=8.0,
        max_prop_inch=10.0,
        time_constant_s=0.048,
        description="Low-KV, high-torque motor for 9-inch research platforms and payload transport.",
    ),
    "motor_4008_480kv": MotorSpec(
        id="motor_4008_480kv",
        name="MN4008 Antigravity 480KV Industrial",
        kv=480,
        max_rpm=10000,
        max_thrust_n=28.0,
        torque_constant_nm_per_a=0.0198,
        mass_kg=0.145,
        resistance_ohm=0.105,
        no_load_current_a=0.75,
        max_current_a=32.0,
        min_cells=4,
        max_cells=4,
        mount_pattern_mm=25,
        min_prop_inch=10.0,
        max_prop_inch=13.0,
        time_constant_s=0.060,
        description="Ultra-efficient 12-inch heavy-lift motor with high rotational inertia and steady hover.",
    ),
}

PROPELLERS: Dict[str, PropellerSpec] = {
    "prop_3x25": PropellerSpec(
        id="prop_3x25",
        name="HQProp 3x2.5x3 Tri-Blade (3-inch)",
        diameter_inch=3.0,
        pitch_inch=2.5,
        blades=3,
        mass_kg=0.0018,
        inertia_kg_m2=1.4e-6,
        ct=0.105,
        cq=0.012,
        description="Lightweight 3-inch tri-blade propeller for responsive indoor micro navigation.",
    ),
    "prop_5x31": PropellerSpec(
        id="prop_5x31",
        name="Gemfan 5131 Efficiency Tri-Blade (5-inch)",
        diameter_inch=5.0,
        pitch_inch=3.1,
        blades=3,
        mass_kg=0.0038,
        inertia_kg_m2=7.2e-6,
        ct=0.102,
        cq=0.011,
        description="Low-pitch 5-inch prop for precise indoor hovering and lower amp draw.",
    ),
    "prop_5x45": PropellerSpec(
        id="prop_5x45",
        name="HQProp 5x4.5x3 Aggressive (5-inch)",
        diameter_inch=5.0,
        pitch_inch=4.5,
        blades=3,
        mass_kg=0.0046,
        inertia_kg_m2=9.1e-6,
        ct=0.128,
        cq=0.016,
        description="High-pitch 5-inch prop: higher peak thrust, higher current draw and torque.",
    ),
    "prop_7x35": PropellerSpec(
        id="prop_7x35",
        name="HQProp 7x3.5x3 Long-Range (7-inch)",
        diameter_inch=7.0,
        pitch_inch=3.5,
        blades=3,
        mass_kg=0.0085,
        inertia_kg_m2=2.9e-5,
        ct=0.112,
        cq=0.013,
        description="Efficient 7-inch cruising propeller with good payload thrust margin.",
    ),
    "prop_9x45": PropellerSpec(
        id="prop_9x45",
        name="APC 9x4.5 MR Multirotor (9-inch)",
        diameter_inch=9.0,
        pitch_inch=4.5,
        blades=2,
        mass_kg=0.0145,
        inertia_kg_m2=8.4e-5,
        ct=0.118,
        cq=0.014,
        description="Stiff 9-inch multirotor prop engineered for heavy payloads and smooth hover.",
    ),
    "prop_12x45": PropellerSpec(
        id="prop_12x45",
        name="T-Motor Carbon 12x4.5 (12-inch)",
        diameter_inch=12.0,
        pitch_inch=4.5,
        blades=2,
        mass_kg=0.0220,
        inertia_kg_m2=2.2e-4,
        ct=0.125,
        cq=0.015,
        description="Carbon-fibre 12-inch industrial prop for maximum lift efficiency.",
    ),
}

ESCS: Dict[str, ESCSpec] = {
    "esc_20a": ESCSpec(
        id="esc_20a",
        name="MicroTek 20A 4-in-1 BLHeli_S ESC",
        max_continuous_current_a=20.0,
        peak_current_a=25.0,
        min_cells=2,
        max_cells=4,
        mass_kg=0.008,
        efficiency=0.92,
        protocol="DShot300",
        bec_5v_max_a=2.0,
        description="Lightweight 20A ESC suitable for 3-inch micro builds.",
    ),
    "esc_45a": ESCSpec(
        id="esc_45a",
        name="SpeedyBee BLS 45A 4-in-1 ESC",
        max_continuous_current_a=45.0,
        peak_current_a=55.0,
        min_cells=3,
        max_cells=4,
        mass_kg=0.016,
        efficiency=0.95,
        protocol="DShot600",
        bec_5v_max_a=3.0,
        description="Reliable 45A 4-in-1 ESC for 5-inch and 7-inch competition quads.",
    ),
    "esc_65a": ESCSpec(
        id="esc_65a",
        name="T-Motor F65A Pro 4-in-1 Industrial ESC",
        max_continuous_current_a=65.0,
        peak_current_a=80.0,
        min_cells=3,
        max_cells=4,
        mass_kg=0.024,
        efficiency=0.96,
        protocol="DShot1200",
        bec_5v_max_a=4.5,
        description="High-current 65A ESC with reinforced MOSFETs and high-current 5V BEC for servos/sensors.",
    ),
}

FLIGHT_CONTROLLERS: Dict[str, FlightControllerSpec] = {
    "fc_f405": FlightControllerSpec(
        id="fc_f405",
        name="Basic F405 Flight Controller",
        tier="basic",
        mass_kg=0.010,
        control_rate_hz=250,
        max_compute_load=12,
        uart_ports=3,
        i2c_ports=1,
        csi_ports=1,
        pwm_outputs=5,
        imu_accel_noise=0.09,
        imu_gyro_noise=0.018,
        imu_bias_drift=0.0012,
        power_w=1.8,
        min_cells=2,
        max_cells=4,
        description="Entry-level STM32F405 FC with standard MEMS IMU and limited sensor bandwidth.",
    ),
    "fc_f722": FlightControllerSpec(
        id="fc_f722",
        name="Pro F722 + RPi Zero2W Autonomy Stack",
        tier="standard",
        mass_kg=0.028,
        control_rate_hz=400,
        max_compute_load=28,
        uart_ports=5,
        i2c_ports=2,
        csi_ports=1,
        pwm_outputs=6,
        imu_accel_noise=0.045,
        imu_gyro_noise=0.009,
        imu_bias_drift=0.0005,
        power_w=4.2,
        min_cells=3,
        max_cells=4,
        description="Balanced F722 flight controller paired with onboard companion compute for CV + LiDAR.",
    ),
    "fc_h743": FlightControllerSpec(
        id="fc_h743",
        name="Apex H743 + RPi CM5 Autonomy Stack",
        tier="advanced",
        mass_kg=0.048,
        control_rate_hz=500,
        max_compute_load=50,
        uart_ports=6,
        i2c_ports=3,
        csi_ports=2,
        pwm_outputs=8,
        imu_accel_noise=0.022,
        imu_gyro_noise=0.004,
        imu_bias_drift=0.0002,
        power_w=6.8,
        min_cells=3,
        max_cells=4,
        description="Flagship dual-IMU H743 + CM5 compute module supporting HQ cameras, high-res LiDAR and grippers.",
    ),
}

BATTERIES: Dict[str, BatterySpec] = {
    "bat_2s_850": BatterySpec(
        id="bat_2s_850",
        name="GNB 2S 850mAh 60C LiPo (7.4V)",
        cells=2,
        nominal_voltage_v=7.4,
        full_voltage_v=8.4,
        cutoff_voltage_v=6.6,
        capacity_mah=850,
        internal_resistance_ohm=0.028,
        c_rating=60,
        mass_kg=0.048,
        dimensions_m=(0.062, 0.030, 0.016),
        connector="XT30",
        description="Compact 2S LiPo tailored for 3-inch lightweight micro drones.",
    ),
    "bat_3s_1300": BatterySpec(
        id="bat_3s_1300",
        name="Tattu 3S 1300mAh 75C LiPo (11.1V)",
        cells=3,
        nominal_voltage_v=11.1,
        full_voltage_v=12.6,
        cutoff_voltage_v=9.9,
        capacity_mah=1300,
        internal_resistance_ohm=0.022,
        c_rating=75,
        mass_kg=0.112,
        dimensions_m=(0.074, 0.035, 0.023),
        connector="XT60",
        description="Light 3S battery offering moderate voltage and nimble handling.",
    ),
    "bat_3s_2200": BatterySpec(
        id="bat_3s_2200",
        name="Tattu 3S 2200mAh 45C LiPo (11.1V)",
        cells=3,
        nominal_voltage_v=11.1,
        full_voltage_v=12.6,
        cutoff_voltage_v=9.9,
        capacity_mah=2200,
        internal_resistance_ohm=0.020,
        c_rating=45,
        mass_kg=0.178,
        dimensions_m=(0.105, 0.035, 0.026),
        connector="XT60",
        description="High-capacity 3S endurance pack for extended laboratory flights.",
    ),
    "bat_4s_1550": BatterySpec(
        id="bat_4s_1550",
        name="Tattu R-Line 4S 1550mAh 100C LiPo (14.8V)",
        cells=4,
        nominal_voltage_v=14.8,
        full_voltage_v=16.8,
        cutoff_voltage_v=13.2,
        capacity_mah=1550,
        internal_resistance_ohm=0.016,
        c_rating=100,
        mass_kg=0.182,
        dimensions_m=(0.078, 0.039, 0.034),
        connector="XT60",
        description="Competition 4S pack with low internal resistance and minimal voltage sag.",
    ),
    "bat_4s_2600": BatterySpec(
        id="bat_4s_2600",
        name="CNHL 4S 2600mAh 65C LiPo (14.8V)",
        cells=4,
        nominal_voltage_v=14.8,
        full_voltage_v=16.8,
        cutoff_voltage_v=13.2,
        capacity_mah=2600,
        internal_resistance_ohm=0.014,
        c_rating=65,
        mass_kg=0.285,
        dimensions_m=(0.115, 0.042, 0.036),
        connector="XT60",
        description="Mid-high capacity 4S pack suited for 5-inch and 7-inch endurance runs.",
    ),
    "bat_4s_4500": BatterySpec(
        id="bat_4s_4500",
        name="Tattu Pro 4S 4500mAh 50C LiPo (14.8V)",
        cells=4,
        nominal_voltage_v=14.8,
        full_voltage_v=16.8,
        cutoff_voltage_v=13.2,
        capacity_mah=4500,
        internal_resistance_ohm=0.012,
        c_rating=50,
        mass_kg=0.460,
        dimensions_m=(0.140, 0.048, 0.044),
        connector="XT60",
        description="Heavy-duty 4S endurance battery for 7-inch, 9-inch, and 12-inch payload drones.",
    ),
    "bat_4s_6000": BatterySpec(
        id="bat_4s_6000",
        name="GensAce 4S 6000mAh 45C LiPo (14.8V)",
        cells=4,
        nominal_voltage_v=14.8,
        full_voltage_v=16.8,
        cutoff_voltage_v=13.2,
        capacity_mah=6000,
        internal_resistance_ohm=0.011,
        c_rating=45,
        mass_kg=0.595,
        dimensions_m=(0.160, 0.052, 0.048),
        connector="XT60",
        description="Maximum-endurance 4S battery pack for 9-inch and 12-inch industrial quads.",
    ),
}

GRIPPERS: Dict[str, GripperSpec] = {
    "gripper_micro": GripperSpec(
        id="gripper_micro",
        name="MicroGrip MG90S 2-Finger Servo Gripper",
        gripper_type="two_finger_servo",
        finger_length_m=0.055,
        max_open_width_m=0.085,
        min_close_width_m=0.012,
        max_grip_force_n=6.0,
        servo_speed_m_s=0.12,
        mass_kg=0.048,
        max_payload_kg=0.18,
        current_draw_a=0.65,
        voltage_v=5.0,
        description="Compact lightweight two-finger gripper for small cubes and electronic parts.",
    ),
    "gripper_standard": GripperSpec(
        id="gripper_standard",
        name="RoboClaw-2F Standard Parallel Servo Gripper",
        gripper_type="two_finger_servo",
        finger_length_m=0.080,
        max_open_width_m=0.125,
        min_close_width_m=0.014,
        max_grip_force_n=14.0,
        servo_speed_m_s=0.15,
        mass_kg=0.095,
        max_payload_kg=0.45,
        current_draw_a=1.1,
        voltage_v=5.0,
        description="Rubber-padded two-finger parallel gripper with high friction for reliable Track B grasps.",
    ),
    "gripper_heavy": GripperSpec(
        id="gripper_heavy",
        name="TitanClaw-2F Heavy-Duty Servo Gripper",
        gripper_type="two_finger_servo",
        finger_length_m=0.105,
        max_open_width_m=0.160,
        min_close_width_m=0.018,
        max_grip_force_n=24.0,
        servo_speed_m_s=0.10,
        mass_kg=0.175,
        max_payload_kg=1.10,
        current_draw_a=1.8,
        voltage_v=5.0,
        description="High-torque metal-gear servo gripper for heavy containers and boxes (requires 7\"+ frame).",
    ),
    "gripper_wide": GripperSpec(
        id="gripper_wide",
        name="ReachGrip-2F Extended Finger Gripper",
        gripper_type="two_finger_servo",
        finger_length_m=0.120,
        max_open_width_m=0.180,
        min_close_width_m=0.020,
        max_grip_force_n=16.0,
        servo_speed_m_s=0.12,
        mass_kg=0.135,
        max_payload_kg=0.75,
        current_draw_a=1.4,
        voltage_v=5.0,
        description="Long-finger two-finger gripper for reaching objects near shelves or obstacles.",
    ),
}

SENSORS: Dict[str, SensorSpec] = {
    # --- Cameras (Raspberry Pi Camera inspired) ---
    "cam_pi3_std": SensorSpec(
        id="cam_pi3_std",
        name="Raspberry Pi Camera Module 3 (Standard)",
        category="camera",
        mass_kg=0.004,
        power_w=0.9,
        compute_load=8,
        interface="CSI",
        sample_rate_hz=20.0,
        latency_s=0.035,
        params={
            "hfov_deg": 66.0,
            "vfov_deg": 41.0,
            "width": 160,
            "height": 120,
            "noise_std": 3.5,
            "motion_blur": 0.15,
            "distortion_k1": -0.04,
            "exposure": 1.0,
            "lens": "4.74mm f/1.8",
        },
        description="Standard 66° HFOV camera with clean rectilinear geometry and balanced spatial detail.",
    ),
    "cam_pi3_wide": SensorSpec(
        id="cam_pi3_wide",
        name="Raspberry Pi Camera Module 3 (Wide)",
        category="camera",
        mass_kg=0.005,
        power_w=0.95,
        compute_load=9,
        interface="CSI",
        sample_rate_hz=20.0,
        latency_s=0.035,
        params={
            "hfov_deg": 102.0,
            "vfov_deg": 67.0,
            "width": 160,
            "height": 120,
            "noise_std": 4.2,
            "motion_blur": 0.18,
            "distortion_k1": -0.14,
            "exposure": 1.0,
            "lens": "2.75mm f/2.2 Wide",
        },
        description="102° wide-angle lens great for locating off-axis hoops and objects with mild barrel distortion.",
    ),
    "cam_pi3_ultrawide": SensorSpec(
        id="cam_pi3_ultrawide",
        name="Raspberry Pi Camera Module 3 (Ultrawide 130°)",
        category="camera",
        mass_kg=0.006,
        power_w=1.0,
        compute_load=10,
        interface="CSI",
        sample_rate_hz=20.0,
        latency_s=0.040,
        params={
            "hfov_deg": 130.0,
            "vfov_deg": 88.0,
            "width": 160,
            "height": 120,
            "noise_std": 5.2,
            "motion_blur": 0.22,
            "distortion_k1": -0.28,
            "exposure": 0.96,
            "lens": "1.9mm Ultrawide Fisheye-Inspired",
        },
        description="130° ultrawide situational awareness at the cost of barrel distortion and lower distant angular resolution.",
    ),
    "cam_pi_hq_6mm": SensorSpec(
        id="cam_pi_hq_6mm",
        name="Raspberry Pi HQ Camera + 6mm Wide Lens",
        category="camera",
        mass_kg=0.068,
        power_w=1.6,
        compute_load=14,
        interface="CSI",
        sample_rate_hz=15.0,
        latency_s=0.045,
        params={
            "hfov_deg": 63.0,
            "vfov_deg": 48.0,
            "width": 240,
            "height": 180,
            "noise_std": 1.8,
            "motion_blur": 0.10,
            "distortion_k1": -0.02,
            "exposure": 1.05,
            "lens": "CS-Mount 6mm Wide",
        },
        description="High-sensitivity 1/2.3\" IMX477 sensor with crisp 6mm lens; heavier and higher compute cost.",
    ),
    "cam_pi_hq_16mm": SensorSpec(
        id="cam_pi_hq_16mm",
        name="Raspberry Pi HQ Camera + 16mm Telephoto Lens",
        category="camera",
        mass_kg=0.145,
        power_w=1.6,
        compute_load=15,
        interface="CSI",
        sample_rate_hz=15.0,
        latency_s=0.045,
        params={
            "hfov_deg": 28.0,
            "vfov_deg": 21.0,
            "width": 240,
            "height": 180,
            "noise_std": 1.5,
            "motion_blur": 0.12,
            "distortion_k1": -0.005,
            "exposure": 1.05,
            "lens": "C-Mount 16mm Telephoto",
        },
        description="Narrow-FOV high-detail telephoto camera for identifying small distant objects.",
    ),
    "cam_pi_hq_25mm": SensorSpec(
        id="cam_pi_hq_25mm",
        name="Raspberry Pi HQ Camera + 25mm Precision Lens",
        category="camera",
        mass_kg=0.165,
        power_w=1.6,
        compute_load=15,
        interface="CSI",
        sample_rate_hz=15.0,
        latency_s=0.045,
        params={
            "hfov_deg": 18.0,
            "vfov_deg": 13.5,
            "width": 240,
            "height": 180,
            "noise_std": 1.4,
            "motion_blur": 0.14,
            "distortion_k1": -0.002,
            "exposure": 1.05,
            "lens": "C-Mount 25mm Precision",
        },
        description="Ultra-narrow precision lens for long-range inspection; requires active scanning.",
    ),
    # --- 360-degree Planar LiDAR ---
    "lidar_360_std": SensorSpec(
        id="lidar_360_std",
        name="RPLiDAR-A1 Class 360° Planar LiDAR",
        category="lidar",
        mass_kg=0.090,
        power_w=2.4,
        compute_load=8,
        interface="UART",
        sample_rate_hz=10.0,
        latency_s=0.040,
        params={
            "num_rays": 180,
            "min_range_m": 0.15,
            "max_range_m": 12.0,
            "range_noise_std_m": 0.025,
            "dropout_prob": 0.02,
            "angular_res_deg": 2.0,
        },
        description="Compact 360° planar scanning LiDAR (180 rays, 12m range) for SLAM and obstacle avoidance.",
    ),
    "lidar_360_pro": SensorSpec(
        id="lidar_360_pro",
        name="RPLiDAR-S2 Class High-Res 360° LiDAR",
        category="lidar",
        mass_kg=0.145,
        power_w=3.2,
        compute_load=12,
        interface="UART",
        sample_rate_hz=15.0,
        latency_s=0.025,
        params={
            "num_rays": 360,
            "min_range_m": 0.12,
            "max_range_m": 20.0,
            "range_noise_std_m": 0.012,
            "dropout_prob": 0.01,
            "angular_res_deg": 1.0,
        },
        description="High-precision 360-ray 1° resolution planar LiDAR with 20m range and low noise.",
    ),
    # --- Ultrasonic ---
    "ultrasonic_down": SensorSpec(
        id="ultrasonic_down",
        name="MaxBotix MB1242 Ultrasonic Rangefinder",
        category="ultrasonic",
        mass_kg=0.012,
        power_w=0.15,
        compute_load=1,
        interface="I2C",
        sample_rate_hz=25.0,
        latency_s=0.015,
        params={
            "min_range_m": 0.05,
            "max_range_m": 4.5,
            "fov_deg": 20.0,
            "noise_std_m": 0.015,
            "direction": [0.0, 0.0, -1.0],
        },
        description="Downward-facing ultrasonic altitude/clearance sonar (0.05–4.5m, 20° cone).",
    ),
    "ultrasonic_front": SensorSpec(
        id="ultrasonic_front",
        name="HC-SR04 Pro Forward Ultrasonic Sensor",
        category="ultrasonic",
        mass_kg=0.010,
        power_w=0.10,
        compute_load=1,
        interface="GPIO",
        sample_rate_hz=20.0,
        latency_s=0.020,
        params={
            "min_range_m": 0.04,
            "max_range_m": 4.0,
            "fov_deg": 15.0,
            "noise_std_m": 0.02,
            "direction": [1.0, 0.0, 0.0],
        },
        description="Forward-facing ultrasonic proximity sensor for short-range collision avoidance.",
    ),
    # --- IMU (External High-Grade) ---
    "imu_icm42688": SensorSpec(
        id="imu_icm42688",
        name="ICM-42688-P Tactical-Grade External IMU",
        category="imu",
        mass_kg=0.008,
        power_w=0.12,
        compute_load=2,
        interface="I2C",
        sample_rate_hz=200.0,
        latency_s=0.004,
        params={
            "accel_noise_std": 0.018,
            "gyro_noise_std": 0.003,
            "accel_bias_std": 0.015,
            "gyro_bias_std": 0.002,
            "drift_rate": 0.00015,
        },
        description="Low-noise external 6-DOF IMU upgrading onboard FC accelerometer & gyroscope.",
    ),
    # --- Barometer ---
    "baro_bmp390": SensorSpec(
        id="baro_bmp390",
        name="Bosch BMP390 Precision Barometer",
        category="barometer",
        mass_kg=0.004,
        power_w=0.05,
        compute_load=1,
        interface="I2C",
        sample_rate_hz=25.0,
        latency_s=0.020,
        params={
            "altitude_noise_std_m": 0.08,
            "pressure_drift_m_per_s": 0.004,
            "initial_offset_std_m": 0.12,
        },
        description="High-resolution barometric altimeter with realistic thermal pressure drift.",
    ),
    "baro_ms5611": SensorSpec(
        id="baro_ms5611",
        name="TE MS5611 Standard Barometer",
        category="barometer",
        mass_kg=0.004,
        power_w=0.05,
        compute_load=1,
        interface="I2C",
        sample_rate_hz=20.0,
        latency_s=0.025,
        params={
            "altitude_noise_std_m": 0.18,
            "pressure_drift_m_per_s": 0.008,
            "initial_offset_std_m": 0.25,
        },
        description="Standard flight-controller barometer with moderate altitude noise and drift.",
    ),
}

CATALOG: Dict[str, Dict[str, Any]] = {
    "frames": FRAMES,
    "motors": MOTORS,
    "propellers": PROPELLERS,
    "escs": ESCS,
    "flight_controllers": FLIGHT_CONTROLLERS,
    "batteries": BATTERIES,
    "grippers": GRIPPERS,
    "sensors": SENSORS,
}


def get_component(category: str, component_id: str) -> Any:
    cat = CATALOG.get(category)
    if cat is None or component_id not in cat:
        raise KeyError(f"Unknown component {category}/{component_id}")
    return cat[component_id]


def serialize_catalog() -> Dict[str, List[Dict[str, Any]]]:
    """Return JSON-serializable full catalog for frontend & API."""
    out: Dict[str, List[Dict[str, Any]]] = {}
    for cat_name, items in CATALOG.items():
        cat_list = []
        for item in items.values():
            d = asdict(item)
            if isinstance(item, BatterySpec):
                d["max_discharge_a"] = round(item.max_discharge_a, 1)
                d["energy_wh"] = round(item.energy_wh, 2)
            elif isinstance(item, FrameSpec):
                d["motor_positions"] = item.motor_positions()
            cat_list.append(d)
        out[cat_name] = cat_list
    return out
