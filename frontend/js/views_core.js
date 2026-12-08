/* Core Views: Dashboard, Competition Overview, Component Library, Help & API Docs */
window.ViewsCore = {
  renderDashboard(app) {
    const comp = app.competition || {};
    const team = app.team;
    const drones = app.teamDrones || [];
    const validCount = drones.filter((d) => d.validation && d.validation.valid).length;
    const lb = (app.leaderboard || []).slice(0, 6);
    const serverReachable = window.ApiClient.serverReachable;
    const serverUrl = window.ApiClient.getDisplayServerUrl();
    const serverVer = window.ApiClient.serverInfo && window.ApiClient.serverInfo.version;

    return `
      <div class="stack">
        <div class="grid-4">
          <div class="kpi">
            <div class="kpi-label">Active Track</div>
            <div class="kpi-value kpi-md ${comp.track === "track_b" ? "text-amber" : "text-cyan"}">
              ${comp.track === "track_b" ? "Track B · Retrieval" : "Track A · Hoops"}
            </div>
            <div class="kpi-sub">${comp.duration_s || 120}s · Seed ${comp.seed ?? 42}</div>
          </div>
          <div class="kpi">
            <div class="kpi-label">Team</div>
            <div class="kpi-value kpi-md">${team ? app.esc(team.name) : "No Team"}</div>
            <div class="kpi-sub">${team ? `${team.members.length} member(s) · Code <code>${app.esc(team.invite_code)}</code>` : "Create or join in Team Room"}</div>
          </div>
          <div class="kpi">
            <div class="kpi-label">Fleet Status</div>
            <div class="kpi-value ${validCount === drones.length && drones.length > 0 ? "text-green" : "text-amber"}">${validCount}/${drones.length}</div>
            <div class="kpi-sub">Validated drone builds</div>
          </div>
          <div class="kpi">
            <div class="kpi-label">Server Connection</div>
            <div class="kpi-value kpi-md ${serverReachable ? "text-green" : "text-red"}">${serverReachable ? "Connected" : "Offline"}</div>
            <div class="kpi-sub mono truncate" title="${app.esc(serverUrl)}">${app.esc(serverUrl)}${serverVer ? ` · v${app.esc(serverVer)}` : ""}</div>
          </div>
        </div>

        <div class="grid-2">
          <div class="panel stack">
            <div class="panel-header">
              <span class="panel-title">Team Fleet</span>
              <div class="row">
                <button type="button" class="btn btn-sm btn-outline" onclick="App.navigate('team')">Manage Fleet</button>
                <button type="button" class="btn btn-sm btn-primary" onclick="App.navigate('sim')">Open Simulation Lab</button>
              </div>
            </div>
            ${!team ? `
              <div class="empty-state">
                <p>Join or create a team to configure drones, write Python autonomy scripts, and run simulations.</p>
                <button type="button" class="btn btn-primary" onclick="App.navigate('team')">Go to Team Room</button>
              </div>
            ` : `
              <div class="stack-sm">
                ${drones.map((d) => {
                  const lines = String(d.code || "").split("\n").length;
                  const valid = d.validation && d.validation.valid;
                  return `
                    <div class="list-row">
                      <div class="row" style="min-width:0">
                        <span class="drone-swatch" style="background:${app.esc(d.config.color_hex || "#3b82f6")}"></span>
                        <div class="min-w-0">
                          <div class="row" style="gap:6px">
                            <strong>${app.esc(d.config.name)}</strong>
                            <span class="pill ${valid ? "pill-green" : "pill-red"}">${valid ? "VALID" : "INVALID"}</span>
                          </div>
                          <div class="mono text-muted-xs">${app.esc(d.config.frame_id)} · ${(d.config.sensors || []).length} sensors · ${lines} lines</div>
                        </div>
                      </div>
                      <div class="row">
                        <button type="button" class="btn btn-xs btn-outline" data-dash-build="${app.esc(d.drone_id)}">Build</button>
                        <button type="button" class="btn btn-xs btn-outline" data-dash-code="${app.esc(d.drone_id)}">Code</button>
                      </div>
                    </div>
                  `;
                }).join("")}
              </div>
            `}
          </div>

          <div class="panel stack">
            <div class="panel-header">
              <span class="panel-title">Leaderboard (Top 6)</span>
              <button type="button" class="btn btn-sm btn-outline" onclick="App.navigate('leaderboard')">Full Standings</button>
            </div>
            ${lb.length === 0 ? `
              <div class="empty-state">No recorded competition runs yet. Run a simulation and stop to record a score.</div>
            ` : `
              <table class="data-table">
                <thead><tr><th>#</th><th>Team</th><th>Track</th><th>Score</th><th>Progress</th></tr></thead>
                <tbody>
                  ${lb.map((r) => `
                    <tr>
                      <td class="mono">#${r.rank}</td>
                      <td><strong>${app.esc(r.team_name)}</strong></td>
                      <td><span class="pill ${r.track === "track_b" ? "pill-amber" : "pill-cyan"}">${app.esc(String(r.track || "").toUpperCase())}</span></td>
                      <td class="mono text-green">${Number(r.score).toFixed(1)}</td>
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
        <div class="panel">
          <div class="panel-header">
            <span class="panel-title">${app.esc(c.name || "Competition Settings")}</span>
            <div class="row">
              <span class="pill ${c.track === "track_b" ? "pill-amber" : "pill-cyan"}">ACTIVE: ${app.esc((c.track || "track_a").toUpperCase())}</span>
              <button type="button" class="btn btn-sm btn-primary" onclick="App.openFinalArenaSpectator()">Watch Final Arena</button>
            </div>
          </div>
          <div class="grid-4">
            <div class="kpi"><div class="kpi-label">Duration</div><div class="kpi-value">${c.duration_s ?? 120}s</div><div class="kpi-sub">Timestep: ${((c.timestep_s || 0.004) * 1000).toFixed(1)} ms</div></div>
            <div class="kpi"><div class="kpi-label">Arena Size</div><div class="kpi-value kpi-md">${c.lab_length_x ?? 14}×${c.lab_width_y ?? 10}×${c.lab_height_z ?? 4}m</div><div class="kpi-sub">Clutter: ${Math.round((c.obstacle_density || 0.65) * 100)}%</div></div>
            <div class="kpi"><div class="kpi-label">Hardware Limits</div><div class="kpi-value kpi-md">&le; ${c.max_drone_weight_kg ?? 3.5} kg</div><div class="kpi-sub">Max ${c.max_frame_size_inch ?? 12}" · ${(c.allowed_battery_cells || [2, 3, 4]).join("S/")}S</div></div>
            <div class="kpi"><div class="kpi-label">Ranking</div><div class="kpi-value kpi-md">${app.esc(c.ranking_formula || "score_primary")}</div><div class="kpi-sub">Max ${c.max_drones_per_team ?? 3} drones/team</div></div>
          </div>
        </div>

        <div class="grid-2">
          <div class="panel stack">
            <div class="panel-header">
              <span class="panel-title">Track A — Hoop Navigation</span>
              <span class="pill pill-cyan">${c.num_hoops ?? 6} Hoops · &Oslash; ${c.hoop_diameter_m ?? 1.2}m</span>
            </div>
            <p class="text-secondary">
              Locate orange hoops using onboard camera and/or 360° LiDAR, fly through each hoop cleanly, and avoid obstacles.
            </p>
            <table class="data-table">
              <tbody>
                <tr><td>Hoop Pass / Center Bonus</td><td class="mono text-green">+${wa.hoop_pass_points ?? 100} / +${wa.center_accuracy_bonus ?? 50}</td></tr>
                <tr><td>Full Sequence + Time Bonus</td><td class="mono text-green">+${wa.sequence_completion_bonus ?? 200} (+${wa.time_bonus_per_sec_saved ?? 2}/s)</td></tr>
                <tr><td>Collision / Crash Penalty</td><td class="mono text-red">${wa.collision_penalty ?? -35} / ${wa.crash_penalty ?? -100}</td></tr>
                <tr><td>Missed Hoop / Out of Bounds</td><td class="mono text-red">${wa.missed_hoop_penalty ?? -20} / ${wa.out_of_bounds_penalty ?? -50}</td></tr>
              </tbody>
            </table>
          </div>

          <div class="panel stack">
            <div class="panel-header">
              <span class="panel-title">Track B — Object Retrieval</span>
              <span class="pill pill-amber">${c.num_objects ?? 4} Objects · ${c.num_drop_zones ?? 2} Drop Zones</span>
            </div>
            <p class="text-secondary">
              Mount a 2-finger servo gripper, find target objects across the lab, grasp via contact friction, and deliver them to emerald drop zones.
            </p>
            <table class="data-table">
              <tbody>
                <tr><td>Discovery / Physical Pickup</td><td class="mono text-green">+${wb.object_discovered_points ?? 40} / +${wb.object_pickup_points ?? 120}</td></tr>
                <tr><td>Transport + Delivery</td><td class="mono text-green">+${wb.object_transport_points ?? 60} / +${wb.object_delivery_points ?? 250}</td></tr>
                <tr><td>Accidental Drop / Failed Grasp</td><td class="mono text-red">${wb.accidental_drop_penalty ?? -30} / ${wb.failed_grasp_penalty ?? -10}</td></tr>
                <tr><td>Collision / Crash Penalty</td><td class="mono text-red">${wb.collision_penalty ?? -35} / ${wb.crash_penalty ?? -100}</td></tr>
              </tbody>
            </table>
          </div>
        </div>
      </div>
    `;
  },

  renderCatalog(app) {
    const cat = app.catalog;
    if (!cat) return `<div class="panel">Loading hardware catalog...</div>`;
    const activeTab = app.uiState.catalogTab || "frames";
    const tabs = [
      ["frames", "Frames"],
      ["motors", "Motors"],
      ["propellers", "Propellers"],
      ["escs", "ESCs"],
      ["flight_controllers", "Flight Controllers"],
      ["batteries", "Batteries"],
      ["grippers", "Grippers"],
      ["sensors", "Sensors"],
    ];
    const items = cat[activeTab] || [];

    return `
      <div class="stack">
        <div class="panel row">
          ${tabs.map(([k, lbl]) => `
            <button type="button" class="btn btn-sm ${activeTab === k ? "btn-primary" : "btn-outline"}"
                    data-catalog-tab="${k}">${lbl} (${(cat[k] || []).length})</button>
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
            if (item.diameter_inch) specs.push(["Dia × Pitch", `${item.diameter_inch}" × ${item.pitch_inch}" (${item.blades}B)`]);
            if (item.max_continuous_current_a) specs.push(["Cont / Peak", `${item.max_continuous_current_a}A / ${item.peak_current_a}A`]);
            if (item.bec_5v_max_a) specs.push(["5V BEC", `${item.bec_5v_max_a} A`]);
            if (item.control_rate_hz) specs.push(["Control Rate", `${item.control_rate_hz} Hz · Load ${item.max_compute_load}`]);
            if (item.capacity_mah) specs.push(["Pack", `${item.cells}S ${item.capacity_mah}mAh ${item.c_rating}C (${item.nominal_voltage_v}V)`]);
            if (item.max_grip_force_n) specs.push(["Force / Width", `${item.max_grip_force_n} N / ${(item.max_open_width_m * 1000).toFixed(0)} mm`]);
            if (item.finger_length_m) specs.push(["Finger Length", `${(item.finger_length_m * 1000).toFixed(0)} mm`]);
            if (item.category) specs.push(["Interface", `${item.interface} · ${item.sample_rate_hz} Hz · ${item.power_w} W`]);
            if (item.params && item.params.hfov_deg) specs.push(["FOV / Res", `${item.params.hfov_deg}° · ${item.params.width}×${item.params.height}`]);
            if (item.params && item.params.num_rays) specs.push(["Scan", `${item.params.num_rays} rays · ${item.params.max_range_m}m`]);

            return `
              <div class="panel stack-sm">
                <div class="row-between">
                  <strong>${app.esc(item.name)}</strong>
                  <span class="pill pill-muted">${app.esc(item.id)}</span>
                </div>
                <p class="text-secondary text-sm">${app.esc(item.description || "")}</p>
                <div class="spec-grid">
                  ${specs.map(([k, v]) => `<div><span class="text-muted-xs">${k}:</span> <span class="mono">${app.esc(v)}</span></div>`).join("")}
                </div>
              </div>
            `;
          }).join("")}
        </div>
      </div>
    `;
  },

  renderHelp(app) {
    const libs = window.IdeWorkspace ? window.IdeWorkspace.getPermittedLibraries(app) : [];
    return `
      <div class="grid-2">
        <div class="panel stack">
          <div class="panel-header"><span class="panel-title">Python Autonomy API</span><span class="pill pill-cyan">dronesim.autonomy.api</span></div>
          <p class="text-secondary">
            Define <code>def step(drone):</code>, <code>def on_step(drone):</code>, or <code>class AutonomousDrone: def step(self, drone):</code>.
            Scripts run in an isolated subprocess with onboard sensors only.
          </p>
          <pre class="code-block">import numpy as np, cv2

def step(drone):
    obs = drone.get_observation()
    t = obs.sim_time                 # float (seconds)
    cam = obs.camera                 # (H,W,3) uint8 RGB | None
    cam2 = obs.camera_secondary      # (H,W,3) uint8 RGB | None
    lidar = obs.lidar                # .angles, .ranges, .min_range_m, .max_range_m
    imu = obs.imu                    # .accel (3,), .gyro (3,), .timestamp
    baro = obs.barometer             # .altitude_m, .pressure_pa
    ultra = obs.ultrasonic           # .distance_m, .mount, .min/max_range_m
    ultras = obs.ultrasonics         # dict[mount_name, UltrasonicReading]
    grip = obs.gripper               # .opening_width_m, .max_width_m,
                                     # .left_pad_contact, .right_pad_contact,
                                     # .object_grasped_sensor, .grip_force_n
    bat = obs.battery                # .voltage_v, .current_a, .percentage, .depleted
    rpms = obs.motor_rpms            # ndarray (4,)
    hw = drone.hardware_info         # dict (mass, hover_throttle_fraction, ...)

    # Compute stabilized 4-motor commands [0..1] (FL, FR, RL, RR)
    cmds = drone.stabilize_motors(
        target_altitude=1.5, target_pitch=0.06,
        target_roll=0.0, target_yaw_rate=0.0
    )
    drone.set_motor_commands(*cmds)
    drone.set_gripper(1.0)           # 1.0=open, 0.0=close
    drone.log(f"t={t:.1f}s")</pre>
          <div class="panel-header"><span class="panel-title">Permitted Libraries</span></div>
          <div class="chip-wrap">
            ${libs.map((l) => `<span class="pill pill-muted">${app.esc(l)}</span>`).join("")}
          </div>
          <p class="text-muted-sm">Blocked: filesystem, network, <code>os</code>, <code>sys</code>, <code>subprocess</code>, <code>mujoco</code>, private dunder escapes.</p>
        </div>

        <div class="panel stack">
          <div class="panel-header"><span class="panel-title">Engineering Reference</span></div>
          <div class="diag-item">
            <div class="diag-title">Thrust-to-Weight Ratio (TWR)</div>
            Target TWR &ge; 1.8 for Track A agility and &ge; 2.0 when carrying Track B payloads. TWR &lt; 1.2 cannot safely take off.
          </div>
          <div class="diag-item">
            <div class="diag-title">Propeller, Motor &amp; Battery Matching</div>
            High-KV motors pair with 3–5" props. Larger 7–12" props require lower-KV motors to stay within ESC continuous current limits.
          </div>
          <div class="diag-item">
            <div class="diag-title">Camera Selection</div>
            Wide/Ultrawide cameras locate off-axis hoops rapidly; HQ cameras with 16mm/25mm lenses resolve small Track B targets at higher mass.
          </div>
          <div class="diag-item">
            <div class="diag-title">Gripper Grasping (Track B)</div>
            Center the object with a downward camera (<code>obs.camera_secondary</code>), descend slowly, command <code>drone.set_gripper(0.0)</code>, verify <code>obs.gripper.object_grasped_sensor</code>, then lift.
          </div>
          <div class="diag-item">
            <div class="diag-title">Remote Web Server Connection</div>
            Click the server indicator in the top bar (or pass <code>?server=https://your-host</code>) to point the UI at any remote simulator backend over HTTPS/WSS.
          </div>
        </div>
      </div>
    `;
  },
};
