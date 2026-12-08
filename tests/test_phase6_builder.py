"""Phase 6 Drone Builder Tests: component compatibility, electrical/wiring validation,
Configuration Assistant diagnostics, and simulation launch blocking on invalid builds.
"""

import copy
import unittest

from dronesim.competition.settings import CompetitionSettings
from dronesim.engine.session import SimulationSession
from dronesim.hardware.config import (
    SensorInstall,
    WiringConnection,
    create_default_track_a_drone,
    create_default_track_b_drone,
    create_micro_3inch_drone,
)
from dronesim.hardware.validator import validate_drone_config


class TestPhase6DroneBuilder(unittest.TestCase):
    def test_incompatible_prop_motor_battery_detected_without_mutating(self):
        cfg = create_micro_3inch_drone()
        cfg.propeller_id = "prop_7x35"  # 7-inch prop on 3-inch frame!
        cfg.battery_id = "bat_4s_4500"  # 4S heavy battery on 2S-3S micro motor & tiny bay!
        before = copy.deepcopy(cfg.to_dict())

        rep = validate_drone_config(cfg)
        self.assertFalse(rep.valid)
        self.assertEqual(cfg.to_dict(), before, "Validator must NEVER silently auto-fix config")
        codes = {e.code for e in rep.errors}
        self.assertIn("PROP_EXCEEDS_FRAME", codes)
        self.assertIn("BATTERY_MOTOR_VOLTAGE", codes)
        self.assertIn("BATTERY_TOO_LARGE", codes)
        # Every diagnostic has an explanation and suggestion
        for err in rep.errors:
            self.assertTrue(len(err.explanation) > 15)
            self.assertTrue(len(err.suggestion) > 10)

    def test_wiring_validation_and_sim_launch_block(self):
        cfg = create_default_track_a_drone()
        # Remove critical battery -> ESC wire
        cfg.wiring = [w for w in cfg.wiring if not (w.source == "battery" and w.target == "esc")]
        rep = validate_drone_config(cfg)
        self.assertFalse(rep.valid)
        self.assertFalse(rep.wiring_status["valid"])
        self.assertIn("MISSING_CRITICAL_WIRE", {e.code for e in rep.errors})

        # Verify SimulationSession refuses to launch invalidly wired drone
        sess = SimulationSession(
            "s_bad", "t1", [cfg], {}, CompetitionSettings(), enable_camera_render=False
        )
        try:
            ok, msg = sess.start(run_autonomy=False)
            self.assertFalse(ok)
            self.assertIn("validation", msg.lower())
        finally:
            sess.close()

    def test_port_conflict_and_com_offset_and_compute_budget(self):
        cfg = create_micro_3inch_drone()
        # Add heavy HQ camera + pro LiDAR on basic F405 FC (exceeds compute load & CSI/slots)
        cfg.sensors.append(SensorInstall("cam_pi_hq_16mm", "front", (0.12, 0.0, 0.01)))
        cfg.sensors.append(SensorInstall("lidar_360_pro", "top", (0.0, 0.0, 0.05)))
        cfg.battery_offset_m = (0.08, 0.05, 0.0)  # severe CoM offset
        # Add duplicate UART_0 port conflict
        cfg.wiring.append(WiringConnection("fc", "UART_0", "sensor:3:cam_pi_hq_16mm", "UART"))
        cfg.wiring.append(WiringConnection("fc", "UART_0", "sensor:4:lidar_360_pro", "UART"))

        rep = validate_drone_config(cfg)
        self.assertFalse(rep.valid)
        codes = {e.code for e in rep.errors}
        self.assertIn("FC_COMPUTE_EXCEEDED", codes)
        self.assertIn("COM_OFFSET_CRITICAL", codes)
        self.assertIn("PORT_CONFLICT", codes)

    def test_host_competition_restrictions_enforced(self):
        cfg = create_default_track_b_drone()
        restrictions = {
            "max_frame_size_inch": 5,
            "allowed_battery_cells": [3],
            "blocked_sensor_categories": ["lidar"],
        }
        rep = validate_drone_config(cfg, restrictions=restrictions)
        self.assertFalse(rep.valid)
        codes = {e.code for e in rep.errors}
        self.assertIn("COMP_MAX_FRAME", codes)
        self.assertIn("COMP_BATTERY_RULE", codes)
        self.assertIn("COMP_SENSOR_BLOCKED", codes)

    def test_drone_config_from_dict_sanitizes_malformed_inputs(self):
        from dronesim.hardware.config import DroneConfig

        cfg = DroneConfig.from_dict({
            "drone_id": "d_safe",
            "name": "   Test   ",
            "battery_offset_m": [float("nan"), 99.0, "bad"],
            "color_hex": "not-a-color",
            "sensors": [
                {"sensor_id": "cam_pi3_std", "offset_m": [1, 2], "pitch_deg": -999, "yaw_deg": float("inf")},
                "garbage_entry",
            ],
            "wiring": [{"bad": "wire"}],
        })
        self.assertEqual(cfg.name, "Test")
        self.assertEqual(cfg.color_hex, "#38bdf8")
        self.assertEqual(cfg.battery_offset_m, (0.0, 0.5, 0.025))
        self.assertEqual(len(cfg.sensors), 1)
        self.assertEqual(cfg.sensors[0].pitch_deg, -90.0)
        self.assertEqual(cfg.sensors[0].yaw_deg, 0.0)
        self.assertEqual(cfg.wiring, [])


if __name__ == "__main__":
    unittest.main()
