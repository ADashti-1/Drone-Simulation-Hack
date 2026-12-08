# Architecture & Data Flow — Multiplayer MuJoCo Physical AI Drone Hackathon Simulator

## 1. System Decomposition

The platform cleanly separates privileged simulation & scoring from untrusted participant code and multiplayer clients:

| Subsystem | Module Path | Responsibility |
|---|---|---|
| **A. MuJoCo Physics Engine** | `dronesim/physics/drone_builder_xml.py`, `dronesim/engine/session.py` | Fixed-timestep (`dt = 4 ms` / 250 Hz, RK4) rigid-body dynamics, ground & prop collision geometry, physical 2-finger servo gripper contact joints. |
| **B. Lab Environment Generator** | `dronesim/environment/lab_generator.py`, `track_a_hoops.py`, `track_b_objects.py`, `world_assembler.py` | Procedural university robotics lab (benches, shelves, 3D printers, monitors, PCs, toolboxes, chairs, cables, lights), non-linear randomized Track A hoops, dynamic Track B retrieval objects & drop-off zones. |
| **C. Modular Hardware System** | `dronesim/hardware/catalog.py`, `config.py`, `validator.py` | Frames (3–12"), brushless motors, props, ESCs, FCs, 2S–4S LiPo batteries, 2-finger servo grippers, Pi cameras & sensors. Computes mass, CoM, inertia, TWR, flight time, physical clearances, electrical budgets, and wiring harness validity with Configuration Assistant explanations. |
| **D. Motor & Propulsion Model** | `dronesim/physics/propulsion.py` | First-order spin-up/down lag, voltage-coupled KV RPM ceiling, aerodynamic thrust/yaw reaction torque, ground effect, linear & quadratic body drag. |
| **E. Electrical & Battery Model** | `dronesim/physics/battery.py` | Piecewise 2S/3S/4S LiPo OCV curve, real-time internal-resistance voltage sag under motor + avionics load, mAh depletion, Wh consumption. |
| **F. Sensor Simulation** | `dronesim/sensors/sensor_suite.py` | Offscreen MuJoCo camera rendering (FOV, resolution, radial barrel distortion, velocity-coupled motion blur, CMOS read noise, exposure), 360° planar LiDAR via `mj_multiRay` (noise + dropouts, zero geom IDs), cone ultrasonic, biased/drifting IMU, drifting barometer, tactile gripper pads, per-sensor latency queues. |
| **G. Sandboxed Autonomy Runner** | `dronesim/autonomy/api.py`, `sandbox_worker.py`, `runner.py` | Separate subprocess per drone with static AST audit, restricted `__builtins__`, whitelisted scientific libraries (`numpy`, `cv2`, `scipy`, `sklearn`, `torch`), step execution timeout, and RSS memory limit. |
| **H. Independent Scoring Engine** | `dronesim/competition/scoring.py`, `settings.py` | Server-side ground-truth verifier for Track A plane-crossing hoop passes, centering accuracy, missed hoops, collisions, crashes, instability, OOB; and Track B visual discovery, dual-pad physical grasp + lift, transport, accidental drops, drop-off placement, and energy efficiency. |
| **I. Multiplayer Room Manager** | `dronesim/server/room_manager.py` | Isolated private team rooms sharing one authoritative `SimulationSession` per team, plus the host-controlled Main Competition Final Testing Laboratory (sequential or simultaneous multi-team runs), dedicated OpenGL render thread. |
| **J. Auth, Teams & Persistence** | `dronesim/competition/database.py` | SQLite storage for users, sessions, teams, invite codes, multi-drone fleets, shared Python code, competition settings, persistent leaderboard rankings, and audit logs. |
| **K. Host Control & REST/WS Server** | `dronesim/server/app.py` | Role-gated host endpoints (`403` to participants), live no-code competition configuration, multi-team monitoring, privileged ground-truth inspection, WebSocket frame + telemetry streaming. |
| **L. Dark Industrial Web UI** | `frontend/` | 10 engineering views + Host Control Panel, interactive 3D CAD drone & wiring preview (`drone3d.js`), live 360° LiDAR radar (`lidar_view.js`), 4 simulation viewport modes, replay scrubber, and integrated documentation. |

---

## 2. Security & Anti-Cheat Data Flow

```text
[MuJoCo MjModel / MjData (Trusted Engine)]
   │
   ├──► [CompetitionScorer] (Ground-truth hoop planes, object poses, contacts)
   │        └──► Verified Scores ──► SQLite Leaderboard & Audit Logs
   │
   └──► [DroneSensorSuite] (Strips ALL world coordinates & object IDs)
            │   Pixels (noisy/distorted), LiDAR ranges (noisy), IMU, Baro, Ultrasonic, Tactile Pads
            ▼  (JSON + base64 over stdin/stdout pipe)
        [Isolated Subprocess: sandbox_worker.py]
            │   AST-audited participant Python code (no os/sys/socket/open/mujoco)
            │   Outputs ONLY: motor_commands[4] in [0..1], gripper_open in [0..1]
            ▼
        [QuadcopterPropulsionModel + MuJoCo Actuators] ──► Physical Forces & Servo Torques
```

---

## 3. Running the Platform

```powershell
# Start the authoritative multiplayer server (default http://127.0.0.1:8080)
python run_server.py --host 0.0.0.0 --port 8080
```

- **Default Host Admin Login**: `host` / `host123`
- **Participants**: Register via the UI, create or join a team via invite code, build & validate drones, write Python autonomy code, and launch live MuJoCo simulations.
