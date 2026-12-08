"""Phase 1 Physics Tests: quadcopter takeoff, hover, translation, yaw, landing,
component differentiation (motors, batteries, frames, payload/gripper),
CoM torque physics, and unified OnboardStabilizer stability across 3"-12" frames.
"""

import math
import unittest

import mujoco
import numpy as np

from dronesim.autonomy.api import DroneControllerAPI, Observation
from dronesim.environment.lab_generator import LabConfig
from dronesim.environment.track_a_hoops import HoopConfig
from dronesim.environment.world_assembler import assemble_world
from dronesim.hardware.config import (
    DroneConfig,
    SensorInstall,
    build_standard_wiring,
    create_default_track_a_drone,
    create_default_track_b_drone,
    create_heavy_9inch_drone,
    create_micro_3inch_drone,
)
from dronesim.hardware.validator import compute_control_authority, validate_drone_config
from dronesim.physics.drone_builder_xml import build_drone_mjcf_parts
from dronesim.physics.flight_controller import CascadedFlightController
from dronesim.physics.propulsion import QuadcopterPropulsionModel
from dronesim.sensors.sensor_suite import DroneSensorSuite


def _build_minimal_test_world(config):
    parts = build_drone_mjcf_parts(config, prefix="d0_", spawn_pos=(0.0, 0.0, 0.12))
    xml = f"""
    <mujoco model="phase1_test">
      <option timestep="0.004" gravity="0 0 -9.81"/>
      <asset>
        <material name="mat_carbon" rgba="0.12 0.13 0.15 1" roughness="0.4" metallic="0.2"/>
        <material name="mat_rubber" rgba="0.08 0.08 0.09 1" roughness="0.9"/>
        <material name="mat_anodized" rgba="0.25 0.30 0.38 1" metallic="0.7" roughness="0.3"/>
        <material name="mat_dark_metal" rgba="0.18 0.20 0.23 1" metallic="0.6" roughness="0.4"/>
        <material name="mat_aluminum" rgba="0.72 0.75 0.78 1" metallic="0.8" roughness="0.3"/>
        <material name="mat_grip_rubber" rgba="0.18 0.19 0.21 1" roughness="0.95"/>
      </asset>
      <worldbody>
        <light pos="0 0 6" dir="0 0 -1"/>
        <geom name="floor" type="plane" size="20 20 0.1" rgba="0.3 0.3 0.32 1" friction="1.0 0.02 0.01"/>
        {parts['worldbody']}
      </worldbody>
      <actuator>{parts['actuator']}</actuator>
      <sensor>{parts['sensor']}</sensor>
    </mujoco>
    """
    model = mujoco.MjModel.from_xml_string(xml)
    data = mujoco.MjData(model)
    mujoco.mj_forward(model, data)
    return model, data


def _step_drone_sim(model, data, prop_model, motor_cmds, dt=0.004):
    body_id = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_BODY, "d0_body")
    rot = data.xmat[body_id].reshape(3, 3)
    vel_world = data.qvel[0:3]
    vel_body = rot.T @ vel_world
    angvel_body = data.qvel[3:6]
    alt_z = float(data.xpos[body_id][2])

    out = prop_model.step(motor_cmds, vel_body, angvel_body, alt_z, dt)
    data.xfrc_applied[body_id, 0:3] = rot @ out.force_body
    data.xfrc_applied[body_id, 3:6] = rot @ out.torque_body
    mujoco.mj_step(model, data)
    return out


class TestPhase1Physics(unittest.TestCase):
    def test_takeoff_hover_forward_yaw_land(self):
        cfg = create_default_track_a_drone()
        report = validate_drone_config(cfg)
        self.assertTrue(report.valid, f"Default Track A drone should be valid: {report.errors}")

        model, data = _build_minimal_test_world(cfg)
        prop = QuadcopterPropulsionModel(cfg)
        auth = compute_control_authority(cfg, report.specs)
        ctrl = CascadedFlightController(
            hover_throttle=report.specs.hover_throttle_fraction,
            roll_authority=auth["roll_authority_rad_s2"],
            pitch_authority=auth["pitch_authority_rad_s2"],
            yaw_authority=auth["yaw_authority_rad_s2"],
            motor_time_constant=auth["motor_time_constant_s"],
            nominal_voltage_v=report.specs.nominal_voltage_v,
        )

        body_id = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_BODY, "d0_body")
        accel_id = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_SENSOR, "d0_accel")
        gyro_id = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_SENSOR, "d0_gyro")
        a_adr = model.sensor_adr[accel_id]
        g_adr = model.sensor_adr[gyro_id]

        dt = model.opt.timestep
        motor_cmds = (0.0, 0.0, 0.0, 0.0)

        # 1. Takeoff & Hover to z=1.5m (3.0 seconds)
        for step in range(int(3.0 / dt)):
            if step % 5 == 0:
                accel = data.sensordata[a_adr : a_adr + 3]
                gyro = data.sensordata[g_adr : g_adr + 3]
                alt = float(data.xpos[body_id][2])
                motor_cmds = ctrl.compute_motors(
                    accel, gyro, alt, target_altitude=1.5, dt=dt * 5, battery_voltage_v=prop.battery.terminal_v
                )
            _step_drone_sim(model, data, prop, motor_cmds, dt)

        z_hover = float(data.xpos[body_id][2])
        self.assertGreater(z_hover, 1.25, f"Drone failed to take off/hover: z={z_hover}")
        self.assertLess(z_hover, 1.75, f"Drone overshot hover wildly: z={z_hover}")

        # 2. Pitch forward (+pitch => move along +X) for 1.5s
        x_before = float(data.xpos[body_id][0])
        for step in range(int(1.5 / dt)):
            if step % 5 == 0:
                accel = data.sensordata[a_adr : a_adr + 3]
                gyro = data.sensordata[g_adr : g_adr + 3]
                alt = float(data.xpos[body_id][2])
                motor_cmds = ctrl.compute_motors(
                    accel, gyro, alt, target_altitude=1.5, target_pitch=0.14, dt=dt * 5, battery_voltage_v=prop.battery.terminal_v
                )
            _step_drone_sim(model, data, prop, motor_cmds, dt)
        x_after = float(data.xpos[body_id][0])
        self.assertGreater(x_after - x_before, 0.6, f"Drone did not fly forward: dx={x_after - x_before}")

        # 3. Rotate (yaw rate = +1.0 rad/s) for 1.2s
        yaw_accum = 0.0
        for step in range(int(1.2 / dt)):
            if step % 5 == 0:
                accel = data.sensordata[a_adr : a_adr + 3]
                gyro = data.sensordata[g_adr : g_adr + 3]
                alt = float(data.xpos[body_id][2])
                yaw_accum += float(gyro[2]) * (dt * 5)
                motor_cmds = ctrl.compute_motors(
                    accel, gyro, alt, target_altitude=1.5, target_pitch=0.0, target_yaw_rate=1.0, dt=dt * 5, battery_voltage_v=prop.battery.terminal_v
                )
            _step_drone_sim(model, data, prop, motor_cmds, dt)
        self.assertGreater(yaw_accum, 0.45, f"Drone did not rotate in yaw: dyaw={yaw_accum}")

        # 4. Land smoothly (target z=0.05m for 3.5s)
        for step in range(int(3.5 / dt)):
            if step % 5 == 0:
                accel = data.sensordata[a_adr : a_adr + 3]
                gyro = data.sensordata[g_adr : g_adr + 3]
                alt = float(data.xpos[body_id][2])
                motor_cmds = ctrl.compute_motors(
                    accel, gyro, alt, target_altitude=0.05, dt=dt * 5, battery_voltage_v=prop.battery.terminal_v
                )
                if alt < 0.14:
                    motor_cmds = (0.0, 0.0, 0.0, 0.0)
            _step_drone_sim(model, data, prop, motor_cmds, dt)
        z_landed = float(data.xpos[body_id][2])
        self.assertLess(z_landed, 0.25, f"Drone did not land cleanly: z={z_landed}")

    def test_onboard_stabilizer_all_frame_sizes_3in_to_12in(self):
        """All 5 frame sizes (3", 5", 7", 9", 12") must hover smoothly without limit-cycling or tipping."""
        s12 = [
            SensorInstall("cam_pi_hq_6mm", "front", (0.14, 0.0, 0.02)),
            SensorInstall("baro_bmp390", "top", (0.0, 0.0, 0.04)),
            SensorInstall("ultrasonic_down", "bottom", (0.04, 0.0, -0.04)),
        ]
        d12 = DroneConfig(
            drone_id="d12",
            name="Titan-12",
            frame_id="frame_12in",
            motor_id="motor_4008_480kv",
            propeller_id="prop_12x45",
            esc_id="esc_65a",
            fc_id="fc_h743",
            battery_id="bat_4s_6000",
            sensors=s12,
            wiring=build_standard_wiring(s12),
            battery_offset_m=(-0.015, 0.0, 0.04),
        )

        for label, cfg in (
            ("3in", create_micro_3inch_drone("d3")),
            ("5in", create_default_track_a_drone("d5")),
            ("7in", create_default_track_b_drone("d7")),
            ("9in", create_heavy_9inch_drone("d9")),
            ("12in", d12),
        ):
            rep = validate_drone_config(cfg)
            self.assertTrue(rep.valid, f"{label} invalid: {rep.errors}")
            auth = compute_control_authority(cfg, rep.specs)
            w = assemble_world(
                [cfg],
                track="track_a",
                lab_config=LabConfig(clutter_density=0.0),
                hoop_config=HoopConfig(num_hoops=0),
            )
            h = w.drones[cfg.drone_id]
            prop = QuadcopterPropulsionModel(cfg)
            suite = DroneSensorSuite(w, h, seed=42, enable_camera_render=False)
            api = DroneControllerAPI({
                "hover_throttle_fraction": rep.specs.hover_throttle_fraction,
                "nominal_voltage_v": rep.specs.nominal_voltage_v,
                **auth,
            })
            dt = w.model.opt.timestep
            suite.update(0.0, dt)
            cmds = np.zeros(4)
            t = 0.0
            max_rp_rate = 0.0
            for step_i in range(int(4.5 / dt)):
                if step_i % 6 == 0:
                    bat = prop.battery.get_state()
                    od = suite.get_observation(
                        t,
                        {"terminal_v": bat.terminal_v, "current_a": bat.current_a, "soc": bat.soc, "depleted": bat.depleted},
                        prop.motor_rpms,
                    )
                    api._set_observation(Observation.from_wire(od, None, None))
                    cmds = np.array(api.stabilize_motors(target_altitude=1.45))
                rot = w.data.xmat[h.body_id].reshape(3, 3)
                vel_b = rot.T @ w.data.qvel[h.freejoint_qvel_adr : h.freejoint_qvel_adr + 3]
                ang_b = w.data.qvel[h.freejoint_qvel_adr + 3 : h.freejoint_qvel_adr + 6]
                out = prop.step(cmds, vel_b, ang_b, float(w.data.xpos[h.body_id][2]), dt)
                w.data.xfrc_applied[h.body_id, 0:3] = rot @ out.force_body
                w.data.xfrc_applied[h.body_id, 3:6] = rot @ out.torque_body
                mujoco.mj_step(w.model, w.data)
                t += dt
                suite.update(t, dt)
                if t > 1.2:
                    max_rp_rate = max(max_rp_rate, math.hypot(float(ang_b[0]), float(ang_b[1])))

            z_end = float(w.data.xpos[h.body_id][2])
            up_z = float(w.data.xmat[h.body_id].reshape(3, 3)[2, 2])
            self.assertGreater(z_end, 1.15, f"{label} too low: z={z_end:.2f}")
            self.assertLess(z_end, 1.80, f"{label} overshot: z={z_end:.2f}")
            self.assertGreater(up_z, 0.96, f"{label} tilted/flipped: up_z={up_z:.3f}")
            self.assertLess(max_rp_rate, 0.85, f"{label} limit-cycling: max_rp_rate={max_rp_rate:.2f} rad/s")
            suite.close()

    def test_motor_battery_frame_payload_differentiation(self):
        c_sprint = create_default_track_a_drone()
        c_sprint.motor_id = "motor_2207_2400kv"
        c_prec = create_default_track_a_drone()
        c_prec.motor_id = "motor_2207_1850kv"
        r_sprint = validate_drone_config(c_sprint)
        r_prec = validate_drone_config(c_prec)
        self.assertGreater(r_sprint.specs.max_total_thrust_n, r_prec.specs.max_total_thrust_n)
        self.assertGreater(r_prec.specs.estimated_hover_flight_min, r_sprint.specs.estimated_hover_flight_min)

        c_bat_s = create_default_track_a_drone()
        c_bat_s.battery_id = "bat_3s_1300"
        c_bat_l = create_default_track_a_drone()
        c_bat_l.battery_id = "bat_4s_2600"
        r_s = validate_drone_config(c_bat_s)
        r_l = validate_drone_config(c_bat_l)
        self.assertGreater(r_l.specs.estimated_hover_flight_min, r_s.specs.estimated_hover_flight_min)
        self.assertGreater(r_l.specs.nominal_voltage_v, r_s.specs.nominal_voltage_v)

        r_3 = validate_drone_config(create_micro_3inch_drone())
        r_5 = validate_drone_config(create_default_track_a_drone())
        r_9 = validate_drone_config(create_heavy_9inch_drone())
        self.assertTrue(r_3.valid and r_5.valid and r_9.valid)
        self.assertLess(r_3.specs.total_mass_kg, r_5.specs.total_mass_kg)
        self.assertLess(r_5.specs.total_mass_kg, r_9.specs.total_mass_kg)
        self.assertLess(r_3.specs.inertia_diag_kg_m2[2], r_9.specs.inertia_diag_kg_m2[2])

        c_no_grip = create_default_track_b_drone()
        c_no_grip.gripper_id = None
        c_with_grip = create_default_track_b_drone()
        r_ng = validate_drone_config(c_no_grip)
        r_wg = validate_drone_config(c_with_grip)
        self.assertGreater(r_wg.specs.total_mass_kg, r_ng.specs.total_mass_kg)
        self.assertLess(r_wg.specs.center_of_mass_m[2], r_ng.specs.center_of_mass_m[2])
        self.assertGreater(r_wg.specs.hover_thrust_n, r_ng.specs.hover_thrust_n)

        # Off-center CoM must produce physical pitch torque under uniform motor commands
        c_nose_heavy = create_default_track_a_drone()
        c_nose_heavy.battery_offset_m = (0.04, 0.0, 0.0)
        prop_nh = QuadcopterPropulsionModel(c_nose_heavy)
        out = None
        for _ in range(40):
            out = prop_nh.step(np.array([0.5, 0.5, 0.5, 0.5]), np.zeros(3), np.zeros(3), 1.0, 0.004)
        self.assertIsNotNone(out)
        self.assertGreater(out.torque_body[1], 0.01, "Nose-heavy CoM should generate +Y (nose-down) pitch torque")


if __name__ == "__main__":
    unittest.main()
