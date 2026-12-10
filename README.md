# Drone Simulation Hack

Multiplayer autonomous quadcopter simulator and hackathon platform built on MuJoCo, Python, and aiohttp.

Participants design modular quadcopters (frames, motors, props, ESCs, flight controllers, batteries, sensors, grippers), write sandboxed Python autonomy code in the browser IDE, and compete in isolated team rooms or a shared Final Arena across two tracks:

- **Track A — Hoop Navigation:** Take off in a procedurally generated robotics lab, locate randomized hoops using onboard camera and/or 360° LiDAR, and fly cleanly through each hoop while avoiding collisions.
- **Track B — Object Retrieval:** Equip a 2-finger servo gripper, discover target objects placed on floors/benches/shelves, physically grasp and lift them using MuJoCo contact friction, and deliver them into drop-off zones.

---

## Requirements & Installation

Python 3.10+ is recommended.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Core dependencies (see `requirements.txt`): `mujoco`, `aiohttp`, `numpy`, `scipy`, `opencv-python-headless`, `Pillow`, `psutil`.

### Headless Linux Rendering

`run_server.py` automatically sets `MUJOCO_GL=egl` on Linux when `DISPLAY` / `WAYLAND_DISPLAY` are unset. You can override this explicitly (`MUJOCO_GL=egl`, `glfw`, or `osmesa`) or run without camera rendering via `--no-render`.

---

## Running Locally

```bash
python run_server.py
```

By default the server listens on `http://127.0.0.1:8080` and stores state in `data/hackathon.db`.

- **Default host admin account:** username `host` (set a custom password via `--host-password` or `DRONESIM_HOST_PASSWORD`; the built-in local dev default is `host123`).
- **Participants:** register in the UI, create a team (or join via invite code), configure one or more drones, write autonomy code in the Python IDE, and run simulations in Simulation Lab.

### Multi-Drone Fleet Workflow

Teams can run between 1 and `max_drones_per_team` drones concurrently in their private Simulation Lab and in the Final Arena:

- **Adding and removing drones:** Add or remove drones directly from Simulation Lab, Drone Builder, Dashboard, Python IDE, or Team Room. Each new drone defaults to the active track's starter autonomy script.
- **Immediate pad spawn vs. active runs:** When the room is idle, stopped, completed, or in an error state, adding or removing a drone rebuilds the physics world and streams an updated frame to connected browsers immediately. When a simulation is running or paused, the active run continues uninterrupted and Simulation Lab shows a `Reset & spawn fleet` action to apply the updated fleet on demand.
- **Script synchronization:** Use `Apply script to all` in Simulation Lab or Python IDE (or `apply_to_all: true` on `POST /api/team/drones`) to update the autonomy script across every drone in the team fleet atomically.

---

## Web & Remote Deployment

The server supports LAN, cloud/PaaS, and reverse-proxy HTTPS/WSS deployments out of the box.

### Example: Public / Container Launch

```bash
export DRONESIM_HOST=0.0.0.0
export DRONESIM_PORT=8080
export DRONESIM_HOST_PASSWORD="change-me-to-a-strong-password"
export DRONESIM_CORS_ORIGINS="https://your-frontend.example.com"
export DRONESIM_TRUST_PROXY=true
python run_server.py
```

When `$PORT` is injected by a container/PaaS platform, `run_server.py` automatically binds `0.0.0.0:$PORT`.

### CLI Flags & Environment Variables

| CLI Flag | Environment Variable | Default | Description |
|---|---|---|---|
| `--host` | `DRONESIM_HOST` / `HOST` | `127.0.0.1` (`0.0.0.0` if `PORT` set) | Bind address |
| `--port` | `DRONESIM_PORT` / `PORT` | `8080` | HTTP/WebSocket port |
| `--db` | `DRONESIM_DB_PATH` / `DRONESIM_DB` | `data/hackathon.db` | SQLite database path |
| `--host-user` | `DRONESIM_HOST_USER` | `host` | Host admin username |
| `--host-password` | `DRONESIM_HOST_PASSWORD` | `host123` (dev default) | Host admin password |
| `--no-render` | `DRONESIM_ENABLE_RENDER=false` | `false` | Disable MuJoCo camera rendering |
| `--cors-origins` | `DRONESIM_CORS_ORIGINS` | `*` | Comma-separated allowed CORS origins |
| `--trust-proxy` | `DRONESIM_TRUST_PROXY` | `false` | Trust `X-Forwarded-For` / `X-Real-IP` behind a reverse proxy |
| `--fps` | `DRONESIM_FPS` | `30` | Maximum WebSocket stream FPS (`2`–`60`) |
| `--render-width` | `DRONESIM_RENDER_WIDTH` | `1920` | Default MuJoCo stream width in pixels (`320`–`2560`) |
| `--render-height` | `DRONESIM_RENDER_HEIGHT` | `1080` | Default MuJoCo stream height in pixels (`180`–`1440`) |
| `--jpeg-quality` | `DRONESIM_JPEG_QUALITY` | `88` | Default JPEG stream quality (`40`–`95`) |
| `--max-rooms` | `DRONESIM_MAX_ROOMS` | `32` | Maximum concurrent active team rooms |
| `--room-idle-ttl` | `DRONESIM_ROOM_IDLE_TTL_S` | `900` | Seconds before idle rooms with 0 viewers are closed |
| `--ssl-cert`, `--ssl-key` | `DRONESIM_SSL_CERT`, `DRONESIM_SSL_KEY` | unset | Optional direct TLS certificate and key (PEM) |
| `--public-url` | `DRONESIM_PUBLIC_URL` | unset | External URL displayed in startup logs |
| `--no-rate-limit` | `DRONESIM_RATE_LIMIT=false` | `false` | Disable per-IP HTTP rate limiting |
| `--log-level` | `DRONESIM_LOG_LEVEL` | `INFO` | Log verbosity (`DEBUG`, `INFO`, `WARNING`, `ERROR`) |
| `--access-log` | `DRONESIM_ACCESS_LOG` | `false` | Enable aiohttp access logging |

### Reverse Proxy (Nginx / Caddy)

Forward HTTP and WebSocket upgrades (`Upgrade` / `Connection: upgrade`) to the backend port and start the server with `--trust-proxy`. The frontend also supports connecting to a remote server via the topbar/login server selector or `?server=https://sim.example.com`.

### Firebase Hosting PWA + Cloud / Docker Deployment

DroneSim ships as an installable Progressive Web App (`manifest.json`, `sw.js`, icons, deep-link routing, and shareable `?join=CODE#team` links) that can be hosted on **Firebase Hosting** while connecting to any HTTPS/WSS MuJoCo backend:

- **One-command Local Backend + Tunnel + Firebase Hosting (recommended for GPU laptops):**
  ```bash
  ./launch.sh
  ```
  Starts the Full HD (`1920x1080`, up to `2560x1440` QHD via `--res 1440p`) MuJoCo backend, opens a Cloudflare HTTPS/WSS tunnel, updates Firebase Hosting (`https://dronesim-flight-lab.web.app`) to point to it, and stops both cleanly on `Ctrl+C`. Use `./launch.sh --local-only` to run offline without a tunnel.
- **Firebase Hosting + Permanent Cloud Backend (Cloud Run / Render / Fly.io / VPS):**
  ```bash
  ./scripts/deploy_firebase.sh https://your-backend.example.com
  ```
- **Docker + Automatic HTTPS (Caddy):**
  ```bash
  DRONESIM_HOST_PASSWORD="strong-password" DRONESIM_DOMAIN="sim.example.com" docker compose up -d --build
  ```
- **Render / Fly.io:** One-click blueprints are included in `render.yaml` and `fly.toml` backed by `Dockerfile` (headless Mesa OSMesa/EGL).

---

## Python Autonomy API

Each drone runs its participant Python script in an isolated subprocess (`dronesim/autonomy/sandbox_worker.py`) with AST validation, restricted builtins, whitelisted libraries (`math`, `random`, `collections`, `numpy`, `cv2`, `scipy`, etc.), sanitized environment, memory/resource limits, and per-step timeouts. Scripts never receive ground-truth hoop or object positions.

Define `def step(drone):` or `class AutonomousDrone` with `def step(self, drone):`:

```python
def step(drone):
    obs = drone.get_observation()
    # Available onboard sensors (None if not mounted on this drone):
    # obs.camera, obs.camera_secondary   -> uint8 RGB ndarray (H, W, 3)
    # obs.lidar                          -> .angles, .ranges, .min_range_m, .max_range_m
    # obs.imu                            -> .accel, .gyro
    # obs.barometer                      -> .altitude_m, .pressure_pa
    # obs.ultrasonic / obs.ultrasonics   -> .distance_m, .mount
    # obs.gripper                        -> .opening_width_m, .object_grasped_sensor, .grip_force_n
    # obs.battery                        -> .voltage_v, .current_a, .percentage, .depleted
    cmds = drone.stabilize_motors(target_altitude=1.45, target_pitch=0.05)
    drone.set_motor_commands(*cmds)
    drone.set_gripper(1.0)  # 1.0 = open, 0.0 = close
```

Starter scripts live in `examples/` (`01_basic_stabilization.py` through `06_track_b_autonomous_retrieval.py`).

---

## Running Tests

```bash
python tests/run_all_tests.py
```

Run an individual test module:

```bash
PYTHONPATH=. MUJOCO_GL=egl python tests/test_phase7_8_9_multiplayer_host.py
```
