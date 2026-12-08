# Drone Simulation Hack

**A multiplayer autonomous drone robotics hackathon powered by MuJoCo.**

Build your drone. Write its intelligence. Discover an unknown environment. Compete.

Drone Simulation Hack is a physics-based robotics simulation platform where participants design custom autonomous drones, configure hardware and sensors, develop Python-based autonomy systems, and compete in realistic laboratory environments.

Built around MuJoCo, the platform aims to provide a realistic engineering environment where drone performance depends on hardware selection, sensor capabilities, control algorithms and autonomous decision-making.

Rather than controlling a pre-built drone, participants engineer their own solution.

---

## Competition Tracks

### Track A — Autonomous Hoop Navigation

Design an autonomous quadcopter capable of navigating through randomly positioned hoops inside a cluttered laboratory environment.

Drones must independently:

- Detect hoops using onboard cameras and LiDAR.
- Estimate the relative position and orientation of targets.
- Plan flight trajectories.
- Navigate through hoop centres.
- Avoid obstacles and collisions.
- Discover and navigate towards subsequent hoops.

Hoop positions, orientations and spacing are procedurally generated, ensuring that participants cannot simply memorise a predetermined route.

**Objective:** Successfully navigate through as many hoops as possible while maintaining stability, avoiding collisions and managing battery consumption.

### Track B — Autonomous Object Retrieval

Design a drone equipped with a physical gripper capable of locating, collecting and transporting objects.

Drones must independently:

- Search the laboratory environment.
- Detect and identify objects using onboard sensors.
- Estimate object positions.
- Approach and align with targets.
- Physically grasp objects using a simulated gripper.
- Transport objects to designated drop-off zones.
- Release objects and verify successful delivery.

Objects have different shapes, sizes, masses and positions.

**Objective:** Successfully retrieve and deliver as many objects as possible while maintaining control and minimising failures.

---

## Build Your Own Drone

Participants can configure their own drone using a modular hardware catalogue.

The selected components directly influence simulated physical performance.

### Hardware

| Component | Configurations |
|---|---|
| Frames | 3", 5", 7", 9", 12" |
| Motors | Different KV ratings, thrust and torque characteristics |
| Propellers | Multiple diameters and aerodynamic configurations |
| ESCs | Different voltage and current ratings |
| Batteries | 2S, 3S and 4S LiPo, multiple capacities |
| Flight controllers | Different processing and sensor capabilities |
| Grippers | Servo-operated and alternative gripping mechanisms |

### Sensors

Participants can select and configure:

- Raspberry Pi Camera Module configurations.
- Wide-angle and ultrawide cameras.
- Raspberry Pi HQ Camera with different lenses.
- 360-degree planar LiDAR.
- Ultrasonic distance sensors.
- IMU (accelerometer and gyroscope).
- Barometer.

Sensors simulate realistic noise, latency, measurement limitations and environmental effects.

Different hardware configurations create genuine engineering trade-offs between performance, weight, power consumption, cost and sensing capability.

---

## Python Autonomy

Participants supply their own Python code to control their drones.

The platform is designed to support autonomous robotics development using common libraries and approaches, including:

- NumPy
- OpenCV
- SciPy
- PyTorch
- Scikit-learn

Potential applications include:

- Computer vision.
- Object detection.
- Visual servoing.
- LiDAR processing.
- Sensor fusion.
- PID control.
- SLAM.
- Trajectory planning.
- Reinforcement learning.
- Autonomous grasping.

### Sensor-based control

Participant code receives observations from the sensors installed on its drone and sends motor commands through a controlled API.

The simulation must not expose privileged environment information such as hidden hoop coordinates, object positions or internal MuJoCo state.

All competition objectives must be discovered and solved through onboard perception.

---

## Realistic Simulation

The simulation uses MuJoCo to model drone dynamics and physical interactions.

The planned physics system includes:

- Multirotor thrust and torque.
- Motor response characteristics.
- Aerodynamic effects and drag.
- Rotational dynamics.
- Gravity and collisions.
- Battery discharge and voltage sag.
- Payload mass and centre of gravity.
- Physical gripper interactions.
- Sensor noise and latency.

### Laboratory environment

Challenges take place in realistic, procedurally populated robotics laboratories.

Environments can contain:

- Workbenches and tables.
- Shelving and storage cabinets.
- Computers and electronics.
- 3D printers.
- Laboratory equipment.
- Boxes and miscellaneous objects.
- Obstacles and clutter.

Hoops and retrieval objects are distributed throughout the environment, creating varied perception and navigation challenges.

---

## Multiplayer Competition

The platform is designed to support collaborative teams and simultaneous development.

### Team laboratories

Each team receives an isolated simulation environment where members can:

- Configure drones collaboratively.
- Share Python autonomy code.
- Run simulations together.
- Inspect sensor observations.
- Debug autonomous behaviour.
- Compare hardware configurations.

Multiple participants can join the same team simulation session.

### Multi-drone support

Teams can experiment with either individual drones or multiple drones operating within the same environment.

Each drone maintains its own hardware configuration, sensor observations and autonomy process.

### Final competition environment

A separate, larger laboratory environment will support final competition testing and demonstrations.

---

## Host Dashboard

A dedicated host interface is planned for competition administration.

The host will be able to:

- Create and configure competitions.
- Manage teams and participants.
- Configure challenge parameters.
- Generate randomised environments.
- Monitor team simulations.
- Inspect drone configurations.
- Observe sensor outputs and telemetry.
- Start, pause and reset simulations.
- Manage the final competition environment.
- View live scores and results.

The host interface will provide access to all team rooms while keeping participant environments and code isolated.

---

## Scoring and Leaderboards

Competition scoring will reward successful autonomous performance.

**Track A metrics:**
- Successfully completed hoops.
- Navigation accuracy.
- Flight stability.
- Completion time.
- Collision avoidance.
- Energy efficiency.

**Track B metrics:**
- Objects discovered.
- Successful pickups.
- Successful deliveries.
- Placement accuracy.
- Completion time.
- Energy efficiency.

Penalties can be applied for crashes, collisions, failed pickups and dropped objects.

The platform will support configurable scoring weights, team rankings and final competition results.

---

## Technology Stack

The intended technology stack includes:

| Technology | Purpose |
|---|---|
| MuJoCo | Physics simulation and physical interactions |
| Python | Autonomous control and robotics algorithms |
| NumPy | Numerical computation |
| OpenCV | Computer vision |
| PyTorch | Machine learning and perception |
| SciPy | Scientific computing and optimisation |
| Frontend framework | User interface and simulation visualisation |
| Backend services | Teams, sessions and competition management |
| Multiplayer networking | Shared team simulation sessions |

The final architecture and specific framework choices will be determined during implementation.

---

## Development Roadmap

The project is being developed incrementally.

- [ ] **Phase 1:** Core quadcopter physics and flight dynamics.
- [ ] **Phase 2:** Procedural laboratory and challenge environment generation.
- [ ] **Phase 3:** Camera, LiDAR, IMU, barometer and ultrasonic simulation.
- [ ] **Phase 4:** Python autonomy API and isolated code execution.
- [ ] **Phase 5:** Autonomous hoop navigation.
- [ ] **Phase 6:** Physical gripper and autonomous object retrieval.
- [ ] **Phase 7:** Modular drone builder and component compatibility.
- [ ] **Phase 8:** Electrical, wiring and physical validation.
- [ ] **Phase 9:** Multiplayer teams and shared simulation rooms.
- [ ] **Phase 10:** Host dashboard and competition management.
- [ ] **Phase 11:** Scoring, leaderboards and final competition environment.
- [ ] **Phase 12:** Performance optimisation, documentation and testing.

*Development status will be updated as individual systems become functional.*

---

## Competition Philosophy

The goal is to create an environment where participants are genuinely engineering autonomous robotic systems.

Success should depend on:

1. Hardware engineering and component selection.
2. Understanding drone dynamics and control.
3. Sensor selection and perception.
4. Autonomous navigation and planning.
5. Software development and optimisation.
6. Teamwork and experimentation.

A more expensive drone should not automatically win. Good engineering, intelligent algorithms and effective use of available hardware should determine competition performance.

---

## Project Status

**Early development / Architecture and implementation.**

This repository contains the development of the Drone Simulation Hack platform. Features described above represent the intended project scope and are not necessarily implemented yet.

More documentation, installation instructions, API references and example autonomy programs will be added as development progresses.

---

**Drone Simulation Hack — Build it. Program it. Fly it.**
