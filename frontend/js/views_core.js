/* Core UI Views: Dashboard, Competition Overview, Component Library, Help & Documentation */
window.ViewsCore = {
  renderDashboard(app) {
    const comp = app.competition || {};
    const team = app.team;
    const drones = app.teamDrones || [];
    const validCount = drones.filter((d) => d.validation && d.validation.valid).length;
    const lb = (app.leaderboard || []).slice(0, 5);

    return `
      <div class="stack">
        <div class="grid-4">
          <div class="kpi">
            <div class="kpi-label">Active Track</div>
            <div class="kpi-value" style="font-size:16px;color:var(--accent-cyan)">
              ${comp.track === "track_b" ? "TRACK B: RETRIEVAL" : "TRACK A: HOOPS"}
            </div>
            <div class="kpi-sub">Duration: ${comp.duration_s || 120}s · Seed: ${comp.seed || 42}</div>
          </div>
          <div class="kpi">
            <div class="kpi-label">Your Team</div>
            <div class="kpi-value" style="font-size:16px">${team ? app.esc(team.name) : "Unassigned"}</div>
            <div class="kpi-sub">${team ? `${team.members.length} member(s) · Invite: <code>${team.invite_code}</code>` : "Create or join a team"}</div>
          </div>
          <div class="kpi">
            <div class="kpi-label">Fleet Readiness</div>
            <div class="kpi-value" style="color:${validCount === drones.length && drones.length > 0 ? "var(--accent-green)" : "var(--accent-amber)"}">${validCount}/${drones.length}</div>
            <div class="kpi-sub">Validated &amp; competition-ready drones</div>
          </div>
          <div class="kpi">
            <div class="kpi-label">Sandbox Policy</div>
            <div class="kpi-value" style="font-size:16px;color:var(--accent-green)">STRICT ISOLATION</div>
            <div class="kpi-sub">Zero ground-truth · Separate worker process</div>
          </div>
        </div>

        <div class="grid-2">
          <div class="glass-panel stack">
            <div class="panel-header">
              <span class="panel-title">Engineering Workflow</span>
              <span class="pill pill-cyan">Quick Start</span>
            </div>
            <div class="stack" style="gap:9px">
              <div class="row-between">
                <div><strong>1. Team &amp; Fleet</strong><div style="color:var(--text-secondary);font-size:12px">Create or join a private team room with shared authoritative MuJoCo simulation.</div></div>
                <button class="btn btn-sm" onclick="App.navigate('team')">Team Room</button>
              </div>
              <div class="row-between">
                <div><strong>2. Design &amp; Wire Drone</strong><div style="color:var(--text-secondary);font-size:12px">Select frame (3–12"), motors, props, ESC, FC, battery, gripper, and verify wiring harness.</div></div>
                <button class="btn btn-sm" onclick="App.navigate('builder')">Drone Builder</button>
              </div>
              <div class="row-between">
                <div><strong>3. Configure Sensors</strong><div style="color:var(--text-secondary);font-size:12px">Mount Raspberry Pi cameras, 360° planar LiDAR, ultrasonic, IMU &amp; barometer.</div></div>
                <button class="btn btn-sm" onclick="App.navigate('sensors')">Sensors</button>
              </div>
              <div class="row-between">
                <div><strong>4. Program Autonomy</strong><div style="color:var(--text-secondary);font-size:12px">Write Python vision, SLAM, PID &amp; grasp code using NumPy / OpenCV / SciPy / PyTorch.</div></div>
                <button class="btn btn-sm" onclick="App.navigate('ide')">Python IDE</button>
              </div>
              <div class="row-between">
                <div><strong>5. Launch Physics Lab</strong><div style="color:var(--text-secondary);font-size:12px">Run live MuJoCo physics, view noisy FPV camera + LiDAR, inspect telemetry &amp; replay.</div></div>
                <button class="btn btn-sm btn-primary" onclick="App.navigate('sim')">Simulation Lab</button>
              </div>
            </div>
          </div>

          <div class="glass-panel stack">
            <div class="panel-header">
              <span class="panel-title">Live Standings (Top 5)</span>
              <button class="btn btn-sm btn-outline" onclick="App.navigate('leaderboard')">Full Leaderboard</button>
            </div>
            ${lb.length === 0 ? `<div style="color:var(--text-muted);padding:18px 0">No recorded competition runs yet. Launch a run in Simulation Lab to post a verified score.</div>` : `
              <table class="data-table">
                <thead><tr><th>#</th><th>Team</th><th>Track</th><th>Score</th><th>Progress</th></tr></thead>
                <tbody>
                  ${lb.map((r) => `
                    <tr>
                      <td class="mono">#${r.rank}</td>
                      <td><strong>${app.esc(r.team_name)}</strong></td>
                      <td><span class="pill ${r.track === "track_b" ? "pill-amber" : "pill-cyan"}">${r.track.toUpperCase()}</span></td>
                      <td class="mono" style="color:var(--accent-green)">${Number(r.score).toFixed(1)}</td>
                      <td class="mono">${r.track === "track_b" ? `${r.objects_delivered}/${r.objects_total} deliv` : `${r.hoops_completed}/${r.hoops_total} hoops`}</td>
                    </tr>
                  `).join("")}
                </tbody>
              </table>
            `}
          </div>
        </div>
      </div>
    `;
  },

  renderCompetition(app) {
    const c = app.competition || {};
    const wa = c.track_a_weights || {};
    const wb = c.track_b_weights || {};
    return `
      <div class="stack">
        <div class="glass-panel">
          <div class="panel-header">
            <span class="panel-title">Active Competition Configuration — ${app.esc(c.name || "Physical AI Drone Hackathon")}</span>
            <div class="row">
              <span class="pill ${c.track === "track_b" ? "pill-amber" : "pill-cyan"}">ACTIVE: ${(c.track || "track_a").toUpperCase()}</span>
              <button class="btn btn-sm btn-primary" onclick="App.openFinalArenaSpectator()">Watch Main Final Arena</button>
            </div>
          </div>
          <div class="grid-4">
            <div class="kpi"><div class="kpi-label">Duration</div><div class="kpi-value">${c.duration_s}s</div><div class="kpi-sub">Timestep: ${(c.timestep_s * 1000).toFixed(1)} ms</div></div>
            <div class="kpi"><div class="kpi-label">Lab Dimensions</div><div class="kpi-value" style="font-size:16px">${c.lab_length_x}×${c.lab_width_y}×${c.lab_height_z}m</div><div class="kpi-sub">Clutter density: ${Math.round((c.obstacle_density || 0.65) * 100)}%</div></div>
            <div class="kpi"><div class="kpi-label">Hardware Limits</div><div class="kpi-value" style="font-size:16px">≤ ${c.max_drone_weight_kg} kg</div><div class="kpi-sub">Max ${c.max_frame_size_inch}" frame · ${(c.allowed_battery_cells || [2,3,4]).join("S/")}S</div></div>
            <div class="kpi"><div class="kpi-label">Ranking Formula</div><div class="kpi-value" style="font-size:15px">${c.ranking_formula || "score_primary"}</div><div class="kpi-sub">Max ${c.max_drones_per_team} drones/team</div></div>
          </div>
        </div>

        <div class="grid-2">
          <div class="glass-panel stack">
            <div class="panel-header">
              <span class="panel-title">Track A — Autonomous Drone Hoop Navigation</span>
              <span class="pill pill-cyan">${c.num_hoops} Hoops · Ø ${c.hoop_diameter_m}m</span>
            </div>
            <p style="color:var(--text-secondary)">
              Take off autonomously inside a realistic cluttered robotics laboratory, discover randomly positioned non-linear hoops strictly via onboard camera and/or 360° LiDAR, fly cleanly through the center of each hoop, and avoid collisions.
            </p>
            <table class="data-table">
              <tbody>
                <tr><td>Hoop Pass / Center Bonus</td><td class="mono" style="color:var(--accent-green)">+${wa.hoop_pass_points} / +${wa.center_accuracy_bonus}</td></tr>
                <tr><td>Full Sequence + Time Bonus</td><td class="mono" style="color:var(--accent-green)">+${wa.sequence_completion_bonus} (+${wa.time_bonus_per_sec_saved}/s)</td></tr>
                <tr><td>Collision / Crash Penalty</td><td class="mono" style="color:var(--accent-red)">${wa.collision_penalty} / ${wa.crash_penalty}</td></tr>
                <tr><td>Missed Hoop / Out of Bounds</td><td class="mono" style="color:var(--accent-red)">${wa.missed_hoop_penalty} / ${wa.out_of_bounds_penalty}</td></tr>
              </tbody>
            </table>
          </div>

          <div class="glass-panel stack">
            <div class="panel-header">
              <span class="panel-title">Track B — Autonomous Object Retrieval &amp; Placement</span>
              <span class="pill pill-amber">${c.num_objects} Objects · ${c.num_drop_zones} Drop Zones</span>
            </div>
            <p style="color:var(--text-secondary)">
              Equip a physically simulated 2-finger servo gripper, explore the laboratory to locate objects on floors, benches, shelves, or under tables, physically grasp and lift them using MuJoCo contact friction (no teleporting), and deliver them to drop-off zones.
            </p>
            <table class="data-table">
              <tbody>
                <tr><td>Discovery / Physical Pickup</td><td class="mono" style="color:var(--accent-green)">+${wb.object_discovered_points} / +${wb.object_pickup_points}</td></tr>
                <tr><td>Transport + Accurate Delivery</td><td class="mono" style="color:var(--accent-green)">+${wb.object_transport_points} / +${wb.object_delivery_points}</td></tr>
                <tr><td>Accidental Drop / Failed Grasp</td><td class="mono" style="color:var(--accent-red)">${wb.accidental_drop_penalty} / ${wb.failed_grasp_penalty}</td></tr>
                <tr><td>Collision / Crash Penalty</td><td class="mono" style="color:var(--accent-red)">${wb.collision_penalty} / ${wb.crash_penalty}</td></tr>
              </tbody>
            </table>
          </div>
        </div>
      </div>
    `;
  },

  renderCatalog(app) {
    const cat = app.catalog;
    if (!cat) return `<div class="glass-panel">Loading hardware catalog...</div>`;
    const activeTab = app.uiState.catalogTab || "frames";
    const tabs = [
      ["frames", "Frames (3–12\")"],
      ["motors", "Brushless Motors"],
      ["propellers", "Propellers"],
      ["escs", "ESCs"],
      ["flight_controllers", "Flight Controllers"],
      ["batteries", "LiPo Batteries"],
      ["grippers", "Grippers"],
      ["sensors", "Sensors"],
    ];
    const items = cat[activeTab] || [];

    return `
      <div class="stack">
        <div class="glass-panel row">
          ${tabs.map(([k, lbl]) => `
            <button class="btn btn-sm ${activeTab === k ? "btn-primary" : "btn-outline"}"
                    onclick="App.uiState.catalogTab='${k}'; App.render()">${lbl} (${(cat[k] || []).length})</button>
          `).join("")}
        </div>
        <div class="grid-3">
          ${items.map((item) => {
            const specs = [];
            if (item.mass_kg !== undefined) specs.push(["Mass", `${(item.mass_kg * 1000).toFixed(1)} g`]);
            if (item.size_inch) specs.push(["Size / Max Prop", `${item.size_inch}" / ${item.max_prop_inch}"`]);
            if (item.arm_length_m) specs.push(["Arm Length", `${(item.arm_length_m * 1000).toFixed(0)} mm`]);
            if (item.max_payload_kg) specs.push(["Max Payload", `${item.max_payload_kg} kg`]);
            if (item.kv) specs.push(["KV / Max Thrust", `${item.kv} KV / ${item.max_thrust_n} N`]);
            if (item.max_current_a) specs.push(["Max Current", `${item.max_current_a} A (${item.min_cells}S–${item.max_cells}S)`]);
            if (item.diameter_inch) specs.push(["Diameter × Pitch", `${item.diameter_inch}" × ${item.pitch_inch}" (${item.blades}B)`]);
            if (item.max_continuous_current_a) specs.push(["Cont / Peak", `${item.max_continuous_current_a}A / ${item.peak_current_a}A`]);
            if (item.bec_5v_max_a) specs.push(["5V BEC", `${item.bec_5v_max_a} A`]);
            if (item.control_rate_hz) specs.push(["Control Rate", `${item.control_rate_hz} Hz · Load ${item.max_compute_load}`]);
            if (item.capacity_mah) specs.push(["Pack", `${item.cells}S ${item.capacity_mah}mAh ${item.c_rating}C (${item.nominal_voltage_v}V)`]);
            if (item.max_grip_force_n) specs.push(["Force / Width", `${item.max_grip_force_n} N / ${(item.max_open_width_m*1000).toFixed(0)} mm`]);
            if (item.finger_length_m) specs.push(["Finger Length", `${(item.finger_length_m*1000).toFixed(0)} mm`]);
            if (item.category) specs.push(["Interface / Rate", `${item.interface} · ${item.sample_rate_hz} Hz · ${item.power_w} W`]);
            if (item.params && item.params.hfov_deg) specs.push(["FOV / Res", `${item.params.hfov_deg}° · ${item.params.width}×${item.params.height}`]);
            if (item.params && item.params.num_rays) specs.push(["Scan", `${item.params.num_rays} rays · ${item.params.max_range_m}m max`]);

            return `
              <div class="glass-panel stack" style="gap:7px">
                <div class="row-between">
                  <strong style="font-size:13px">${app.esc(item.name)}</strong>
                  <span class="pill pill-muted">${item.id}</span>
                </div>
                <p style="font-size:12px;color:var(--text-secondary)">${app.esc(item.description || "")}</p>
                <div style="border-top:1px solid var(--border);padding-top:7px;display:grid;grid-template-columns:1fr 1fr;gap:4px;font-size:11.5px">
                  ${specs.map(([k, v]) => `<div><span style="color:var(--text-muted)">${k}:</span> <span class="mono">${v}</span></div>`).join("")}
                </div>
              </div>
            `;
          }).join("")}
        </div>
      </div>
    `;
  },

  renderHelp(app) {
    return `
      <div class="grid-2">
        <div class="glass-panel stack">
          <div class="panel-header"><span class="panel-title">Python Autonomy API Reference</span><span class="pill pill-green">Zero Ground Truth</span></div>
          <p style="color:var(--text-secondary)">Your Python script executes inside an isolated sandboxed subprocess. Define <code>def step(drone):</code> or <code>class AutonomousDrone: def step(self, drone):</code>.</p>
          <pre class="log-console" style="max-height:none;color:#e2e8f0">import numpy as np, cv2

def step(drone):
    obs = drone.get_observation()
    img = obs.camera            # (H,W,3) uint8 RGB or None
    down = obs.camera_secondary # Secondary camera if mounted
    lidar = obs.lidar           # .angles (rad), .ranges (m)
    imu = obs.imu               # .accel (3,), .gyro (3,)
    baro = obs.barometer        # .altitude_m, .pressure_pa
    ultra = obs.ultrasonic      # .distance_m, .mount
    grip = obs.gripper          # .object_grasped_sensor, .opening_width_m
    bat = obs.battery           # .voltage_v, .percentage

    # Option A: Compute raw 4-motor commands directly [0..1]
    # drone.set_motor_commands(m_fl, m_fr, m_rl, m_rr)

    # Option B: Use onboard IMU/baro stabilizer helper
    m = drone.stabilize_motors(target_altitude=1.5, target_pitch=0.08,
                               target_roll=0.0, target_yaw_rate=0.0)
    drone.set_motor_commands(*m)
    drone.set_gripper(1.0)      # 1.0=open, 0.0=close</pre>
          <div class="panel-header" style="margin-top:8px"><span class="panel-title">Permitted Libraries &amp; Anti-Cheat</span></div>
          <p style="color:var(--text-secondary)">Allowed: <code>numpy</code>, <code>cv2</code>, <code>scipy</code>, <code>sklearn</code>, <code>torch</code>, <code>math</code>, <code>collections</code>. Blocked: filesystem, network, <code>os</code>, <code>sys</code>, <code>subprocess</code>, <code>mujoco</code>, ground-truth queries.</p>
        </div>

        <div class="glass-panel stack">
          <div class="panel-header"><span class="panel-title">Hardware &amp; Flight Engineering Guide</span><span class="pill pill-cyan">Configuration Assistant</span></div>
          <div class="diag-item">
            <div class="diag-title">Thrust-to-Weight Ratio (TWR)</div>
            Target TWR ≥ 1.8 for Track A agility and ≥ 2.0 before lifting Track B objects. TWR &lt; 1.2 cannot safely take off.
          </div>
          <div class="diag-item">
            <div class="diag-title">Propeller, Motor &amp; Voltage Matching</div>
            High-KV motors spin fast for small props (3–5"). Large props (7–12") need lower-KV high-torque motors to avoid ESC overcurrent and rapid battery drain.
          </div>
          <div class="diag-item">
            <div class="diag-title">Camera Selection Tradeoffs</div>
            <strong>Pi Cam 3 Wide/Ultrawide</strong> finds off-axis hoops easily with mild barrel distortion. <strong>Pi HQ + 16mm/25mm</strong> resolves small distant Track B objects at higher mass and narrower FOV.
          </div>
          <div class="diag-item">
            <div class="diag-title">Physical Gripper Grasping (Track B)</div>
            Objects are physically gripped via MuJoCo contact friction—never teleported. Center the object between fingers using a downward camera, descend gently, close gripper (<code>0.0</code>), wait for <code>obs.gripper.object_grasped_sensor</code>, then lift smoothly.
          </div>
          <div class="diag-item">
            <div class="diag-title">Troubleshooting Common Errors</div>
            <strong>Wiring Invalid:</strong> Check Battery→ESC, ESC→FC, FC→ESC, ESC→Motors, plus signal + 5V power for every sensor/gripper.<br/>
            <strong>BEC Overload:</strong> Upgrade to 65A ESC (4.5A 5V BEC) when combining HQ cameras, LiDAR, and heavy grippers.
          </div>
        </div>
      </div>
    `;
  },
};
