/* Core Views: Dashboard, Competition Overview, Component Library, API & Docs */
window.ViewsCore = {
  renderDashboard(app) {
    const comp = app.competition || {};
    const team = app.team;
    const drones = app.teamDrones || [];
    const maxDrones = app.getMaxDrones();
    const atCap = drones.length >= maxDrones;
    const validCount = drones.filter((d) => d.validation && d.validation.valid).length;
    const lb = (app.leaderboard || []).slice(0, 6);
    const serverReachable = window.ApiClient.serverReachable;
    const serverUrl = window.ApiClient.getDisplayServerUrl();
    const serverVer = window.ApiClient.serverInfo && window.ApiClient.serverInfo.version;
    const isTrackB = comp.track === "track_b";
    const locked = app.isTeamSubmissionLocked();
    const globalFreeze = app.isGlobalFreeze();
    const ready = app.isTeamReadyForFinal();

    return `
      <div class="stack">
        ${app.renderSubmissionBanner()}
        <div class="grid-4">
          <div class="kpi">
            <div class="kpi-label">Active track</div>
            <div class="kpi-value kpi-md ${isTrackB ? "text-amber" : "text-cyan"}">
              ${app.esc(app.formatTrack(comp.track))}
            </div>
            <div class="kpi-sub mono">${comp.duration_s || 120} s · Seed ${comp.seed ?? 42}</div>
          </div>
          <div class="kpi">
            <div class="kpi-label">Team</div>
            <div class="kpi-value kpi-md">${team ? app.esc(team.name) : "No team"}</div>
            <div class="kpi-sub">${team ? `${app.plural(team.members.length, "member")} · Code <code>${app.esc(team.invite_code)}</code>` : "Create or join in Team Room"}</div>
          </div>
          <div class="kpi">
            <div class="kpi-label">Fleet status</div>
            <div class="kpi-value ${validCount === drones.length && drones.length > 0 ? "text-green" : "text-amber"}">${validCount}/${drones.length}</div>
            <div class="kpi-sub">${ready ? "Ready for Final · Locked" : globalFreeze ? "Frozen by host" : "Validated drone builds"}</div>
          </div>
          <div class="kpi">
            <div class="kpi-label">Server connection</div>
            <div class="kpi-value kpi-md ${serverReachable ? "text-green" : "text-red"}">${serverReachable ? "Connected" : "Offline"}</div>
            <div class="kpi-sub mono truncate" title="${app.esc(serverUrl)}">${app.esc(serverUrl)}${serverVer ? ` · v${app.esc(serverVer)}` : ""}</div>
          </div>
        </div>

        <div class="grid-dash">
          <div class="panel stack-sm">
            <div class="panel-header">
              <div class="row">
                <span class="panel-title">Team fleet</span>
                ${team ? `<span class="meta-text">${drones.length} / ${maxDrones}</span>` : ""}
              </div>
              <div class="row">
                ${team ? (
                  globalFreeze
                    ? `<span class="status-indicator"><span class="status-dot ${ready ? "dot-green" : "dot-amber"}"></span><span>${ready ? "Submitted" : "Frozen"}</span></span>`
                    : (ready
                        ? `<button type="button" class="btn btn-sm btn-outline" onclick="App.setTeamSubmission(false, false)">Unlock to edit</button>`
                        : `<button type="button" class="btn btn-sm btn-secondary" onclick="App.setTeamSubmission(true, true)">Submit for Final</button>`)
                ) : ""}
                ${team ? `<button type="button" class="btn btn-sm btn-secondary" ${atCap || locked ? "disabled" : ""} title="${locked ? "Unlock team submission before adding drones" : atCap ? `Fleet limit reached (${app.plural(maxDrones, "drone")})` : "Add a drone to your team fleet"}" onclick="App.addTeamDrone()">+ Add drone</button>` : ""}
                <button type="button" class="btn btn-sm btn-outline" onclick="App.navigate('team')">Manage fleet</button>
                <button type="button" class="btn btn-sm btn-primary" onclick="App.navigate('sim')">Open Simulation Lab</button>
              </div>
            </div>
            ${!team ? `
              <div class="empty-state">
                <p>Join or create a team to configure drones, write Python autonomy scripts, and run simulations</p>
                <button type="button" class="btn btn-primary" onclick="App.navigate('team')">Go to Team Room</button>
              </div>
            ` : `
              <div class="stack-xs">
                ${drones.map((d) => {
                  const lines = String(d.code || "").split("\n").length;
                  const valid = d.validation && d.validation.valid;
                  const frameName = app.getCatalogItemName("frames", d.config.frame_id);
                  const sensorCount = (d.config.sensors || []).length;
                  return `
                    <div class="list-row">
                      <div class="fleet-row-main">
                        <span class="drone-swatch" style="background:${app.esc(d.config.color_hex || "#38bdf8")}"></span>
                        <div class="min-w-0 flex-1">
                          <div class="truncate"><strong>${app.esc(d.config.name)}</strong></div>
                          <div class="text-muted-sm truncate">${app.esc(frameName)} · ${app.plural(sensorCount, "sensor")} · ${app.plural(lines, "line")}</div>
                        </div>
                      </div>
                      <div class="fleet-row-actions">
                        <span class="status-indicator">
                          <span class="status-dot ${valid ? "dot-green" : "dot-red"}"></span>
                          <span>${valid ? "Valid" : "Invalid"}</span>
                        </span>
                        <button type="button" class="btn btn-xs btn-outline" data-dash-build="${app.esc(d.drone_id)}">Build</button>
                        <button type="button" class="btn btn-xs btn-outline" data-dash-code="${app.esc(d.drone_id)}">Code</button>
                      </div>
                    </div>
                  `;
                }).join("")}
              </div>
            `}
          </div>

          <div class="panel stack-sm">
            <div class="panel-header">
              <div class="row">
                <span class="panel-title">Leaderboard</span>
                <span class="meta-text">Top 6</span>
              </div>
              <button type="button" class="btn btn-sm btn-outline" onclick="App.navigate('leaderboard')">Full standings</button>
            </div>
            ${lb.length === 0 ? `
              <div class="empty-state">No recorded competition runs yet — run a simulation and stop to record a score</div>
            ` : `
              <div class="table-scroll">
                <table class="data-table">
                  <thead>
                    <tr>
                      <th class="num-col">#</th>
                      <th>Team</th>
                      <th>Track</th>
                      <th class="num-col">Score</th>
                      <th class="num-col">Progress</th>
                    </tr>
                  </thead>
                  <tbody>
                    ${lb.map((r) => `
                      <tr>
                        <td class="mono num-col">${r.rank}</td>
                        <td><strong>${app.esc(r.team_name)}</strong></td>
                        <td>
                          <span class="status-indicator">
                            <span class="status-dot ${r.track === "track_b" ? "dot-amber" : "dot-accent"}"></span>
                            <span>${app.esc(app.formatTrack(r.track, true))}</span>
                          </span>
                        </td>
                        <td class="mono num-col text-green">${Number(r.score).toFixed(1)}</td>
                        <td class="mono num-col">${r.track === "track_b" ? `${r.objects_delivered}/${r.objects_total} deliv` : `${r.hoops_completed}/${r.hoops_total} hoops`}</td>
                      </tr>
                    `).join("")}
                  </tbody>
                </table>
              </div>
            `}
          </div>
        </div>

        <div class="panel stack-sm">
          <div class="panel-header">
            <span class="panel-title">Mission parameters</span>
            <button type="button" class="btn btn-sm btn-outline" onclick="App.navigate('competition')">Competition rules</button>
          </div>
          <div class="grid-4">
            <div class="kpi kpi-compact">
              <div class="kpi-label">Arena volume</div>
              <div class="kpi-value kpi-sm">${comp.lab_length_x ?? 14} &times; ${comp.lab_width_y ?? 10} &times; ${comp.lab_height_z ?? 4} m</div>
              <div class="kpi-sub">Clutter ${Math.round((comp.obstacle_density || 0.65) * 100)}%</div>
            </div>
            <div class="kpi kpi-compact">
              <div class="kpi-label">Track objective</div>
              <div class="kpi-value kpi-sm">${isTrackB ? `${app.plural(comp.num_objects ?? 4, "object")}` : `${app.plural(comp.num_hoops ?? 6, "hoop")}`}</div>
              <div class="kpi-sub">${isTrackB ? `${app.plural(comp.num_drop_zones ?? 2, "drop zone")}` : `Diameter ${comp.hoop_diameter_m ?? 1.2} m`}</div>
            </div>
            <div class="kpi kpi-compact">
              <div class="kpi-label">Hardware envelope</div>
              <div class="kpi-value kpi-sm">&le; ${comp.max_drone_weight_kg ?? 3.5} kg</div>
              <div class="kpi-sub">Max ${comp.max_frame_size_inch ?? 12}" · ${(comp.allowed_battery_cells || [2, 3, 4]).join("S/")}S</div>
            </div>
            <div class="kpi kpi-compact">
              <div class="kpi-label">Ranking method</div>
              <div class="kpi-value kpi-sm">${app.esc(app.formatRankingFormula(comp.ranking_formula))}</div>
              <div class="kpi-sub">Up to ${app.plural(maxDrones, "drone")} per team</div>
            </div>
          </div>
        </div>
      </div>
    `;
  },

  renderCompetition(app) {
    const c = app.competition || {};
    const wa = c.track_a_weights || {};
    const wb = c.track_b_weights || {};
    const isTrackB = c.track === "track_b";
    return `
      <div class="stack">
        <div class="panel">
          <div class="panel-header">
            <div class="row">
              <span class="panel-title">${app.esc(c.name || "Competition settings")}</span>
              <span class="status-indicator">
                <span class="status-dot ${isTrackB ? "dot-amber" : "dot-accent"}"></span>
                <span>Active · ${app.esc(app.formatTrack(c.track, true))}</span>
              </span>
            </div>
            <button type="button" class="btn btn-sm btn-primary" onclick="App.openFinalArenaSpectator()">Watch Final arena</button>
          </div>
          <div class="grid-4">
            <div class="kpi"><div class="kpi-label">Duration</div><div class="kpi-value">${c.duration_s ?? 120} s</div><div class="kpi-sub mono">Timestep ${((c.timestep_s || 0.004) * 1000).toFixed(1)} ms</div></div>
            <div class="kpi"><div class="kpi-label">Arena size</div><div class="kpi-value kpi-md">${c.lab_length_x ?? 14} &times; ${c.lab_width_y ?? 10} &times; ${c.lab_height_z ?? 4} m</div><div class="kpi-sub">Clutter ${Math.round((c.obstacle_density || 0.65) * 100)}%</div></div>
            <div class="kpi"><div class="kpi-label">Hardware limits</div><div class="kpi-value kpi-md">&le; ${c.max_drone_weight_kg ?? 3.5} kg</div><div class="kpi-sub">Max ${c.max_frame_size_inch ?? 12}" · ${(c.allowed_battery_cells || [2, 3, 4]).join("S/")}S</div></div>
            <div class="kpi"><div class="kpi-label">Ranking</div><div class="kpi-value kpi-md">${app.esc(app.formatRankingFormula(c.ranking_formula))}</div><div class="kpi-sub">Max ${app.plural(c.max_drones_per_team ?? 3, "drone")} per team</div></div>
          </div>
        </div>

        <div class="grid-2">
          <div class="panel stack-sm">
            <div class="panel-header">
              <span class="panel-title">Track A · Hoop navigation</span>
              <span class="meta-text">${app.plural(c.num_hoops ?? 6, "hoop")} · &Oslash; ${c.hoop_diameter_m ?? 1.2} m</span>
            </div>
            <p class="text-secondary text-sm">
              Locate orange hoops using onboard camera or 360° LiDAR, fly through each hoop cleanly, and avoid obstacles
            </p>
            <div class="table-scroll">
              <table class="data-table">
                <tbody>
                  <tr><td>Hoop pass / center bonus</td><td class="mono num-col text-green">+${wa.hoop_pass_points ?? 100} / +${wa.center_accuracy_bonus ?? 50}</td></tr>
                  <tr><td>Full sequence + time bonus</td><td class="mono num-col text-green">+${wa.sequence_completion_bonus ?? 200} (+${wa.time_bonus_per_sec_saved ?? 2}/s)</td></tr>
                  <tr><td>Collision / crash penalty</td><td class="mono num-col text-red">${wa.collision_penalty ?? -35} / ${wa.crash_penalty ?? -100}</td></tr>
                  <tr><td>Missed hoop / out of bounds</td><td class="mono num-col text-red">${wa.missed_hoop_penalty ?? -20} / ${wa.out_of_bounds_penalty ?? -50}</td></tr>
                </tbody>
              </table>
            </div>
          </div>

          <div class="panel stack-sm">
            <div class="panel-header">
              <span class="panel-title">Track B · Object retrieval</span>
              <span class="meta-text">${app.plural(c.num_objects ?? 4, "object")} · ${app.plural(c.num_drop_zones ?? 2, "drop zone")}</span>
            </div>
            <p class="text-secondary text-sm">
              Mount a 2-finger servo gripper, locate target objects across the lab, grasp via contact friction, and deliver to emerald drop zones
            </p>
            <div class="table-scroll">
              <table class="data-table">
                <tbody>
                  <tr><td>Discovery / physical pickup</td><td class="mono num-col text-green">+${wb.object_discovered_points ?? 40} / +${wb.object_pickup_points ?? 120}</td></tr>
                  <tr><td>Transport + delivery</td><td class="mono num-col text-green">+${wb.object_transport_points ?? 60} / +${wb.object_delivery_points ?? 250}</td></tr>
                  <tr><td>Accidental drop / failed grasp</td><td class="mono num-col text-red">${wb.accidental_drop_penalty ?? -30} / ${wb.failed_grasp_penalty ?? -10}</td></tr>
                  <tr><td>Collision / crash penalty</td><td class="mono num-col text-red">${wb.collision_penalty ?? -35} / ${wb.crash_penalty ?? -100}</td></tr>
                </tbody>
              </table>
            </div>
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
      ["flight_controllers", "Flight controllers"],
      ["batteries", "Batteries"],
      ["grippers", "Grippers"],
      ["sensors", "Sensors"],
    ];
    const items = cat[activeTab] || [];

    return `
      <div class="stack">
        <div class="panel panel-compact row">
          ${tabs.map(([k, lbl]) => `
            <button type="button" class="btn btn-sm ${activeTab === k ? "btn-active" : "btn-outline"}"
                    data-catalog-tab="${k}">${lbl} (${(cat[k] || []).length})</button>
          `).join("")}
        </div>
        <div class="grid-3">
          ${items.map((item) => {
            const specs = [];
            if (item.mass_kg !== undefined) specs.push(["Mass", `${(item.mass_kg * 1000).toFixed(1)} g`]);
            if (item.size_inch) specs.push(["Size / max prop", `${item.size_inch}" / ${item.max_prop_inch}"`]);
            if (item.arm_length_m) specs.push(["Arm length", `${(item.arm_length_m * 1000).toFixed(0)} mm`]);
            if (item.max_payload_kg) specs.push(["Max payload", `${item.max_payload_kg} kg`]);
            if (item.kv) specs.push(["KV / max thrust", `${item.kv} KV / ${item.max_thrust_n} N`]);
            if (item.max_current_a) specs.push(["Max current", `${item.max_current_a} A (${item.min_cells}S–${item.max_cells}S)`]);
            if (item.diameter_inch) specs.push(["Dia × pitch", `${item.diameter_inch}" × ${item.pitch_inch}" (${item.blades}B)`]);
            if (item.max_continuous_current_a) specs.push(["Cont / peak", `${item.max_continuous_current_a} A / ${item.peak_current_a} A`]);
            if (item.bec_5v_max_a) specs.push(["5 V BEC", `${item.bec_5v_max_a} A`]);
            if (item.control_rate_hz) specs.push(["Control rate", `${item.control_rate_hz} Hz · Load ${item.max_compute_load}`]);
            if (item.capacity_mah) specs.push(["Pack", `${item.cells}S ${item.capacity_mah} mAh ${item.c_rating}C (${item.nominal_voltage_v} V)`]);
            if (item.max_grip_force_n) specs.push(["Force / width", `${item.max_grip_force_n} N / ${(item.max_open_width_m * 1000).toFixed(0)} mm`]);
            if (item.finger_length_m) specs.push(["Finger length", `${(item.finger_length_m * 1000).toFixed(0)} mm`]);
            if (item.category) specs.push(["Interface", `${item.interface} · ${item.sample_rate_hz} Hz · ${item.power_w} W`]);
            if (item.params && item.params.hfov_deg) specs.push(["FOV / res", `${item.params.hfov_deg}° · ${item.params.width}×${item.params.height}`]);
            if (item.params && item.params.num_rays) specs.push(["Scan", `${item.params.num_rays} rays · ${item.params.max_range_m} m`]);

            return `
              <div class="panel stack-sm">
                <div class="row-between">
                  <strong>${app.esc(item.name)}</strong>
                  <span class="meta-text">${app.esc(item.id)}</span>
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
        <div class="panel stack-sm">
          <div class="panel-header">
            <span class="panel-title">Python autonomy API</span>
            <span class="meta-text">dronesim.autonomy.api</span>
          </div>
          <p class="text-secondary text-sm">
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
          <div class="panel-header mt-2"><span class="panel-title">Permitted libraries</span></div>
          <div class="chip-wrap">
            ${libs.map((l) => `<span class="pill pill-muted mono">${app.esc(l)}</span>`).join("")}
          </div>
          <p class="text-muted-sm">Blocked: filesystem, network, <code>os</code>, <code>sys</code>, <code>subprocess</code>, <code>mujoco</code>, private dunder escapes</p>
        </div>

        <div class="panel stack-sm">
          <div class="panel-header"><span class="panel-title">Engineering reference</span></div>
          <div class="diag-item">
            <div class="diag-title">Thrust-to-weight ratio (TWR)</div>
            <div class="text-secondary text-sm">Target TWR &ge; 1.8 for Track A agility and &ge; 2.0 when carrying Track B payloads. TWR &lt; 1.2 cannot safely take off.</div>
          </div>
          <div class="diag-item">
            <div class="diag-title">Propeller, motor &amp; battery matching</div>
            <div class="text-secondary text-sm">High-KV motors pair with 3–5" props. Larger 7–12" props require lower-KV motors to stay within ESC continuous current limits.</div>
          </div>
          <div class="diag-item">
            <div class="diag-title">Camera selection</div>
            <div class="text-secondary text-sm">Wide and ultrawide cameras locate off-axis hoops rapidly; HQ cameras with 16 mm or 25 mm lenses resolve small Track B targets at higher mass</div>
          </div>
          <div class="diag-item">
            <div class="diag-title">Gripper grasping (Track B)</div>
            <div class="text-secondary text-sm">Center the object with a downward camera (<code>obs.camera_secondary</code>), descend slowly, command <code>drone.set_gripper(0.0)</code>, verify <code>obs.gripper.object_grasped_sensor</code>, then lift</div>
          </div>
          <div class="diag-item">
            <div class="diag-title">Remote web server connection</div>
            <div class="text-secondary text-sm">Click the server indicator in the top bar (or pass <code>?server=https://your-host</code>) to point the UI at any remote simulator backend over HTTPS/WSS</div>
          </div>
        </div>
      </div>
    `;
  },
};
