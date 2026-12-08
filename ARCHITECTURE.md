# Architecture & Protocol Reference

## 1. System Modules

| Subsystem | Module Path | Responsibility |
|---|---|---|
| **Physics & Airframe** | `dronesim/physics/{drone_builder_xml,propulsion,battery,flight_controller}.py` | MJCF drone & 2-finger servo gripper generation, 4 ms (250 Hz) RK4 physics, motor lag & aerodynamic thrust/torque, 2S–4S LiPo discharge/voltage sag, attitude/altitude control. |
| **Environment** | `dronesim/environment/{lab_generator,track_a_hoops,track_b_objects,world_assembler}.py` | Procedural robotics laboratory, randomized Track A hoops, Track B objects & drop-off zones, multi-drone MJCF world assembly. |
| **Hardware Catalog & Validator** | `dronesim/hardware/{catalog,config,validator}.py` | Component definitions (3"–12" frames, motors, props, ESCs, FCs, batteries, grippers, sensors), mass/CoM/inertia/TWR calculations, wiring harness validation. |
| **Sensors** | `dronesim/sensors/sensor_suite.py` | Offscreen MuJoCo cameras (lens distortion, motion blur, CMOS noise), 360° planar LiDAR via `mj_multiRay`, ultrasonic cone raycasts, biased/drifting IMU & barometer, tactile gripper pads, per-sensor latency queues. |
| **Autonomy Sandbox** | `dronesim/autonomy/{api,runner,sandbox_worker}.py` | Per-drone isolated subprocesses over newline-delimited JSON stdin/stdout, AST policy audit, restricted builtins, whitelisted imports, timeouts, and memory/resource limits. |
| **Simulation Engine** | `dronesim/engine/session.py` | Authoritative `SimulationSession` coordinating 1..N drones, physics stepping, parallel autonomy ticks, replay capture/seek, camera rendering, and sanitized telemetry. |
| **Scoring & Persistence** | `dronesim/competition/{scoring,settings,database}.py` | Ground-truth Track A/B verification (per-drone & per-team breakdown), host-configurable rules, SQLite storage (WAL mode, salted `scrypt` passwords, expiring sessions, teams, fleets, results, audit logs). |
| **Server & Networking** | `dronesim/server/{config,middleware,room_manager,app}.py`, `run_server.py` | aiohttp REST + WebSocket server, CORS/security/JSON-error/rate-limit middleware, single-thread GL/physics worker executor, per-client camera/focus streaming with drop-oldest backpressure, idle room eviction. |
| **Web Frontend** | `frontend/` | Engineering dashboard, 3D drone builder & wiring UI, Python IDE, Simulation Lab (multi-drone fleet controls, live video/LiDAR, replay), Team Room, Leaderboard, Host Control Panel. |

---

## 2. Anti-Cheat & Isolation Boundary

```text
[Trusted MuJoCo World (MjModel / MjData)]
   ├──> [CompetitionScorer]  --> Verified scores -> SQLite leaderboard & audit log
   └──> [DroneSensorSuite]   --> Pixels, LiDAR ranges, IMU, Baro, Ultrasonic, Tactile pads
            │                    (zero world coordinates, hoop positions, or geom IDs)
            ▼  newline-delimited JSON over stdin/stdout pipe
        [sandbox_worker.py subprocess (1 per drone)]
            │  AST audit + restricted builtins + whitelisted libraries + timeouts/limits
            │  Returns ONLY: motor_commands[4] in [0..1], gripper_open in [0..1], logs
            ▼
        [QuadcopterPropulsionModel + MuJoCo Actuators]
```

---

## 3. Concurrency & Streaming Model

- **Dedicated GL/Physics Thread (`RoomManager._gl_executor`):** All MuJoCo world construction, physics stepping, and OpenGL rendering execute on a single dedicated worker thread (`ThreadPoolExecutor(max_workers=1)`), preserving OpenGL context thread affinity while keeping the aiohttp asyncio event loop non-blocking.
- **On-Demand & Running-Only Broadcasts:** Rooms only render and broadcast at the configured FPS while `status == "running"`. Idle or paused rooms render on demand when a client connects, changes view/orbit/focus, seeks replay, or triggers a room state change.
- **Per-Client Camera State & Backpressure:** Each `ConnectedClient` owns independent `view_mode`, `focus_drone_id`, orbit angles/distance, `stream_fps`, and `jpeg_quality`. Identical views are rendered once per tick and fanned out via per-client sender tasks with a reliable control queue (`pong`, `room_event`, `error`) and a single-slot drop-oldest frame buffer so slow clients never stall physics.
- **Lifecycle Hygiene:** Idle rooms with zero clients are evicted after `room_idle_ttl_s`; expired auth tokens are pruned periodically; logout and team-leave immediately close active WebSockets for revoked sessions.

---

## 4. REST & WebSocket API Summary

### Discovery & Auth
- `GET /api/health` — Server status, version, active track, render flag, `max_drones_per_team`, `permitted_libraries`, `active_rooms`, `uptime_s`.
- `GET /api/server/info` — WebSocket path, CORS status, `max_code_bytes`, `default_stream_fps`.
- `POST /api/auth/register`, `POST /api/auth/login`, `POST /api/auth/logout`, `GET /api/auth/me` — Bearer token auth (`Authorization: Bearer <token>`).

### Teams, Hardware, Code & Simulation
- `POST /api/teams/{create,join,leave}`, `GET /api/teams/mine`
- `GET /api/catalog`, `GET /api/examples`
- `POST /api/drones/{validate,standard-wiring}`
- `GET /api/team/drones`, `POST /api/team/drones` (supports `apply_to_all: true`; blank code on new drones defaults to the active track's starter script), `DELETE /api/team/drones/{drone_id}`
- `POST /api/code/validate` — Returns `{valid, violations, diagnostics: [{line, col, message}]}`.
- `POST /api/sim/{start,pause,resume,stop,reset}`, `POST /api/sim/replay/seek`, `GET /api/sim/state`
- `GET /api/leaderboard`

### Host Administration (`role == "host"`, returns `403` to participants)
- `GET /api/host/overview`, `GET/POST /api/host/settings`
- `POST /api/host/room/{team_id}/control`, `GET /api/host/room/{team_id}/inspect`
- `POST /api/host/final-arena/{load,control}`, `POST /api/host/reset-leaderboard`

### WebSocket Room Stream (`GET /ws/room/{room_id}`)
- **Authentication:** Connect without a query token and send `{"type": "auth", "token": "<token>", "view_mode": "third_person"}` as the first message (server replies `{"type": "auth_ok", ...}` followed by initial `sim_frame`). Query `?token=` and `Authorization: Bearer` are also accepted.
- **Client → Server:** `ping`, `set_view` (`third_person | drone_fpv | drone_fpv_secondary | top_down | lidar`), `focus_drone`, `orbit`, `set_stream` (`fps`, `quality`), `sim_control`, `seek_replay`.
- **Server → Client:** `auth_ok`, `sim_frame`, `room_event` (`fleet_updated`, `settings_updated`, `status_changed`, `viewers_changed`, `team_updated`), `pong`, `error`.
