/* Simulation Lab, Python Autonomy IDE, and Collaborative Team Room Views */
window.ViewsSim = {
  renderIDE(app) {
    const drones = app.teamDrones || [];
    if (!drones.length) return `<div class="glass-panel">Join or create a team in Team Room first to edit Python autonomy code.</div>`;
    const activeId = app.uiState.ideDroneId || drones[0].drone_id;
    const active = drones.find((d) => d.drone_id === activeId) || drones[0];
    const examples = app.examples || {};
    const codeCheck = app.uiState.codeCheck;

    return `
      <div class="stack">
        <div class="glass-panel row-between">
          <div class="row">
            <span class="panel-title">Target Drone:</span>
            <select class="input" style="width:210px" onchange="App.selectIdeDrone(this.value)">
              ${drones.map((d) => `<option value="${d.drone_id}" ${d.drone_id === active.drone_id ? "selected" : ""}>${app.esc(d.config.name)} (${d.drone_id})</option>`).join("")}
            </select>
            <select id="example-picker" class="input" style="width:255px" onchange="App.loadExampleIntoIde(this.value)">
              <option value="">— Load Executable Starter Script —</option>
              ${Object.keys(examples).map((fname) => `<option value="${fname}">${fname}</option>`).join("")}
            </select>
          </div>
          <div class="row">
            <button class="btn btn-sm btn-outline" onclick="App.checkIdeCode()">Validate Sandbox Policy</button>
            <button class="btn btn-sm btn-primary" onclick="App.saveIdeCode()">Save to Team Room</button>
            <button class="btn btn-sm btn-success" onclick="App.saveIdeCode().then(() => App.navigate('sim'))">Save &amp; Run in Lab</button>
          </div>
        </div>

        ${codeCheck ? `
          <div class="diag-item ${codeCheck.valid ? "diag-ok" : "diag-error"}">
            <div class="diag-title">${codeCheck.valid ? "✓ Sandbox AST Security Check Passed" : "✕ Sandbox Security Violations Detected"}</div>
            ${codeCheck.valid ? "Zero restricted imports or privileged accesses found. Ready for isolated subprocess execution." : codeCheck.violations.map((v) => `<div>• ${app.esc(v)}</div>`).join("")}
          </div>
        ` : ""}

        <div class="grid-sim">
          <div class="glass-panel stack">
            <div class="panel-header">
              <span class="panel-title">autonomy_${app.esc(active.drone_id)}.py</span>
              <span class="pill pill-muted">Shared Team Code · Sandboxed Subprocess</span>
            </div>
            <textarea id="ide-textarea" class="code-editor" spellcheck="false">${app.esc(app.uiState.ideCode ?? active.code)}</textarea>
          </div>

          <div class="glass-panel stack">
            <div class="panel-header"><span class="panel-title">Available Onboard Sensors</span></div>
            <div style="font-size:12px;color:var(--text-secondary)">
              Your script receives <strong>only</strong> the sensors physically mounted on <code>${app.esc(active.config.name)}</code>:
            </div>
            <div class="stack" style="gap:5px">
              <div class="wiring-node">IMU (Onboard Accel + Gyro)</div>
              ${(active.config.sensors || []).map((s) => `<div class="wiring-node">${app.esc(s.sensor_id)} @ ${app.esc(s.mount_name)}</div>`).join("")}
              ${active.config.gripper_id ? `<div class="wiring-node" style="border-color:var(--accent-amber)">Gripper: ${app.esc(active.config.gripper_id)}</div>` : ""}
            </div>
            <div class="panel-header" style="margin-top:8px"><span class="panel-title">Quick API Cheat Sheet</span></div>
            <pre class="log-console" style="max-height:none">obs = drone.get_observation()
obs.camera          # RGB ndarray
obs.lidar.ranges    # 360° meters
obs.imu.accel/.gyro # noisy IMU
obs.barometer.altitude_m
obs.ultrasonic.distance_m
obs.gripper.object_grasped_sensor
drone.set_motor_commands(m1,m2,m3,m4)
drone.set_gripper(0.0)  # close</pre>
          </div>
        </div>
      </div>
    `;
  },

  renderSim(app) {
    const roomId = app.activeSimRoomId || (app.team && app.team.team_id);
    if (!roomId) {
      return `
        <div class="glass-panel stack">
          <div class="panel-header"><span class="panel-title">No Active Simulation Room</span></div>
          <p style="color:var(--text-secondary)">Create or join a team in <strong>Team Room</strong> to open your private MuJoCo laboratory, or use the Host Control Panel to inspect rooms.</p>
          <div><button class="btn btn-primary" onclick="App.navigate('team')">Go to Team Room</button></div>
        </div>
      `;
    }

    const tel = app.simTelemetry || {};
    const score = tel.score || {};
    const dronesObj = tel.drones || {};
    const droneIds = Object.keys(dronesObj);
    const focusId = tel.focus_drone_id || droneIds[0];
    const d = dronesObj[focusId] || {};
    const vm = app.simViewMode || "third_person";
    const isFinal = roomId === "final_arena";
    const isHost = app.user && app.user.role === "host";
    const canControl = !isFinal || isHost;

    return `
      <div class="stack">
        <!-- Control Bar -->
        <div class="glass-panel row-between">
          <div class="row">
            <span class="pill ${isFinal ? "pill-amber" : "pill-cyan"}">${isFinal ? "MAIN FINAL ARENA" : `ROOM: ${app.esc(roomId)}`}</span>
            <span class="pill ${tel.status === "running" ? "pill-green" : tel.status === "error" ? "pill-red" : "pill-muted"}">STATUS: ${(tel.status || "idle").toUpperCase()}</span>
            <span class="mono" style="font-size:12px;color:var(--text-secondary)">t = ${(tel.sim_time || 0).toFixed(2)}s / ${tel.duration_s || 120}s</span>
            ${droneIds.length > 1 ? `
              <select class="input" style="width:165px" onchange="App.setSimFocusDrone(this.value)">
                ${droneIds.map((id) => `<option value="${id}" ${id === focusId ? "selected" : ""}>Focus: ${app.esc(dronesObj[id].name || id)}</option>`).join("")}
              </select>
            ` : ""}
          </div>
          <div class="row">
            ${canControl ? `
              <button class="btn btn-sm btn-success" onclick="App.simAction('start')">▶ Start</button>
              <button class="btn btn-sm btn-amber" onclick="App.simAction('${tel.status === "paused" ? "resume" : "pause"}')">${tel.status === "paused" ? "▶ Resume" : "❚❚ Pause"}</button>
              <button class="btn btn-sm btn-danger" onclick="App.simAction('stop')">■ Stop &amp; Record</button>
              <button class="btn btn-sm btn-outline" onclick="App.simAction('reset')">↺ Reset</button>
            ` : `<span class="pill pill-muted">Spectator View (Host Controlled)</span>`}
          </div>
        </div>

        ${tel.error_message ? `<div class="error-banner"><strong>Simulation Error:</strong> ${app.esc(tel.error_message)}</div>` : ""}

        <div class="grid-sim">
          <!-- Left: Viewport + View Switcher + Replay -->
          <div class="glass-panel stack" style="gap:10px">
            <div class="row-between">
              <div class="row">
                ${[
                  ["third_person", "3rd-Person Orbit"],
                  ["drone_fpv", "Drone Camera (Noisy Sensor)"],
                  ["lidar", "360° LiDAR Scan"],
                  ["top_down", "Top-Down Lab"],
                ].map(([k, lbl]) => `
                  <button class="btn btn-sm ${vm === k ? "btn-primary" : "btn-outline"}" onclick="App.setSimViewMode('${k}')">${lbl}</button>
                `).join("")}
              </div>
              <span class="mono" style="font-size:11px;color:var(--text-muted)">Viewers: ${(app.simViewers || []).join(", ") || "—"}</span>
            </div>

            <div class="sim-viewport-wrap" id="sim-viewport">
              <img id="sim-video-img" class="${vm === "lidar" ? "hidden" : ""}" src="${app.lastSimFrameB64 ? `data:image/jpeg;base64,${app.lastSimFrameB64}` : ""}" alt="MuJoCo Live Simulation" />
              <canvas id="sim-lidar-canvas" class="${vm === "lidar" ? "" : "hidden"}"></canvas>
              <div class="sim-hud-overlay">
                <span class="hud-chip" id="hud-score">SCORE: ${Number(score.total_score || 0).toFixed(1)}</span>
                <span class="hud-chip" id="hud-progress">
                  ${tel.track === "track_b"
                    ? `DISCOVERED ${score.objects_discovered || 0}/${score.objects_total || 0} · PICKED ${score.objects_picked_up || 0} · DELIVERED ${score.objects_delivered || 0}`
                    : `HOOPS ${score.hoops_completed || 0}/${score.hoops_total || 0} · COLLISIONS ${score.collisions || 0}`}
                </span>
              </div>
            </div>

            <div class="row" style="gap:10px">
              <span class="mono" style="font-size:11px;color:var(--text-muted)">REPLAY (${tel.replay_length || 0} frames):</span>
              <input id="replay-slider" type="range" min="0" max="${Math.max(0, (tel.replay_length || 1) - 1)}" value="${tel.replay_mode ? (tel.replay_index || 0) : Math.max(0, (tel.replay_length || 1) - 1)}"
                     style="flex:1" onchange="App.seekReplay(this.value)" />
              <span class="mono" style="font-size:11px;color:var(--text-muted)">Drag 3rd-person viewport to orbit · Scroll to zoom</span>
            </div>
          </div>

          <!-- Right: Live Onboard Telemetry, Motor RPMs, Events & Logs -->
          <div class="stack">
            <div class="glass-panel stack" style="gap:8px">
              <div class="panel-header" style="margin-bottom:4px">
                <span class="panel-title">Onboard Telemetry — ${app.esc(d.name || focusId || "")}</span>
                <span class="pill ${(score.collisions || 0) > 0 ? "pill-red" : "pill-green"}">${(score.collisions || 0) > 0 ? `WARN: ${score.collisions} COLL` : "CLEAR"}</span>
              </div>
              <div class="grid-3" style="gap:6px">
                <div class="kpi" style="padding:8px"><div class="kpi-label">Battery</div><div class="kpi-value" style="font-size:15px;color:${(d.battery_pct||100) < 25 ? "var(--accent-red)" : "var(--accent-green)"}">${d.battery_pct ?? 100}%</div><div class="kpi-sub">${d.battery_v ?? 0}V · ${d.current_a ?? 0}A</div></div>
                <div class="kpi" style="padding:8px"><div class="kpi-label">Baro Alt</div><div class="kpi-value" style="font-size:15px">${d.barometer ? d.barometer.altitude_m.toFixed(2) + "m" : "N/A"}</div><div class="kpi-sub">Ultra: ${d.ultrasonic ? d.ultrasonic.distance_m.toFixed(2) + "m" : "N/A"}</div></div>
                <div class="kpi" style="padding:8px"><div class="kpi-label">Energy</div><div class="kpi-value" style="font-size:15px">${(d.energy_wh || 0).toFixed(2)}</div><div class="kpi-sub">Wh consumed</div></div>
              </div>

              <div>
                <div class="kpi-label" style="margin-bottom:4px">Motor RPM (M1 FL · M2 FR · M3 RL · M4 RR)</div>
                ${(d.motor_rpms || [0,0,0,0]).map((rpm, i) => `
                  <div class="row" style="gap:6px;margin-bottom:3px">
                    <span class="mono" style="width:24px;font-size:10.5px;color:var(--text-muted)">M${i+1}</span>
                    <div class="rpm-bar-track" style="flex:1"><div class="rpm-bar-fill" style="width:${Math.min(100, (rpm / 24000) * 100)}%"></div></div>
                    <span class="mono" style="width:52px;text-align:right;font-size:10.5px">${Math.round(rpm)}</span>
                  </div>
                `).join("")}
              </div>

              ${d.gripper ? `
                <div class="diag-item" style="padding:7px 9px;border-left-color:${d.gripper.object_grasped_sensor ? "var(--accent-green)" : "var(--accent-amber)"}">
                  <div class="mono" style="font-size:11px">
                    GRIPPER: ${(d.gripper.opening_width_m*1000).toFixed(1)}mm · Force ${d.gripper.grip_force_n}N ·
                    <strong style="color:${d.gripper.object_grasped_sensor ? "var(--accent-green)" : "var(--text-secondary)"}">${d.gripper.object_grasped_sensor ? "OBJECT GRASPED" : "OPEN/EMPTY"}</strong>
                  </div>
                </div>
              ` : ""}

              <div>
                <div class="kpi-label" style="margin-bottom:4px">Scoring &amp; Mission Events</div>
                <div class="log-console" style="max-height:110px">
                  ${(score.events || []).length === 0 ? `<div style="color:var(--text-muted)">Awaiting mission events...</div>` : (score.events || []).slice(-10).reverse().map((e) => `
                    <div>[${e.sim_time}s] <span style="color:${e.points >= 0 ? "#86efac" : "#fca5a5"}">${e.points >= 0 ? "+" : ""}${e.points}</span> ${app.esc(e.detail)}</div>
                  `).join("")}
                </div>
              </div>

              <div>
                <div class="kpi-label" style="margin-bottom:4px">Autonomy Subprocess Console</div>
                <div class="log-console" style="max-height:105px;color:#cbd5e1">
                  ${d.last_error ? `<div style="color:#fca5a5">ERR: ${app.esc(d.last_error)}</div>` : ""}
                  ${(d.logs || []).length === 0 ? `<div style="color:var(--text-muted)">No logs yet. Use drone.log(...) in Python.</div>` : (d.logs || []).slice(-10).map((l) => `<div>› ${app.esc(l)}</div>`).join("")}
                </div>
              </div>
            </div>
          </div>
        </div>
      </div>
    `;
  },

  renderTeam(app) {
    const team = app.team;
    const drones = app.teamDrones || [];

    if (!team) {
      return `
        <div class="grid-2">
          <div class="glass-panel stack">
            <div class="panel-header"><span class="panel-title">Create a New Robotics Team</span></div>
            <p style="color:var(--text-secondary)">Creating a team provisions your own isolated private laboratory, shared drone fleet, shared Python code, and authoritative multiplayer simulation room.</p>
            <input id="new-team-name" class="input" placeholder="e.g. Quantum Quadrotors" />
            <button class="btn btn-primary" onclick="App.createTeam()">Create Team &amp; Provision Lab</button>
          </div>
          <div class="glass-panel stack">
            <div class="panel-header"><span class="panel-title">Join an Existing Team</span></div>
            <p style="color:var(--text-secondary)">Enter a 6-character invite code shared by a teammate to collaborate in real time on the same authoritative simulation.</p>
            <input id="join-team-code" class="input mono" placeholder="INVITE CODE (e.g. A1B2C3)" />
            <button class="btn btn-success" onclick="App.joinTeam()">Join Team Room</button>
          </div>
        </div>
      `;
    }

    return `
      <div class="stack">
        <div class="grid-2">
          <div class="glass-panel stack">
            <div class="panel-header">
              <span class="panel-title">Team: ${app.esc(team.name)}</span>
              <button class="btn btn-sm btn-danger" onclick="App.leaveTeam()">Leave Team</button>
            </div>
            <div class="row-between" style="background:#0c1119;border:1px solid var(--border);padding:10px 12px;border-radius:4px">
              <div>
                <div class="kpi-label">Team Invite Code</div>
                <div class="mono" style="font-size:18px;font-weight:700;color:var(--accent-cyan)">${app.esc(team.invite_code)}</div>
              </div>
              <button class="btn btn-sm btn-outline" onclick="navigator.clipboard && navigator.clipboard.writeText('${team.invite_code}'); App.toast('Invite code copied!')">Copy Code</button>
            </div>
            <div class="kpi-label">Team Members (${team.members.length})</div>
            <div class="stack" style="gap:5px">
              ${team.members.map((m) => `<div class="row-between" style="padding:6px 10px;background:#0c1119;border:1px solid var(--border);border-radius:4px"><strong>${app.esc(m.username)}</strong><span class="pill pill-muted">${m.role}</span></div>`).join("")}
            </div>
          </div>

          <div class="glass-panel stack">
            <div class="panel-header">
              <span class="panel-title">Team Drone Fleet (${drones.length} / ${(app.competition && app.competition.max_drones_per_team) || 3})</span>
              <button class="btn btn-sm btn-primary" onclick="App.addTeamDrone()">+ Add Drone</button>
            </div>
            <p style="font-size:12px;color:var(--text-secondary)">Run a single drone or configure multiple autonomous drones in the same lab for coordinated multi-drone missions.</p>
            <div class="stack" style="gap:8px">
              ${drones.map((d) => `
                <div class="row-between" style="padding:9px 11px;background:#0c1119;border:1px solid var(--border);border-radius:4px">
                  <div>
                    <strong>${app.esc(d.config.name)}</strong> <span class="mono" style="font-size:11px;color:var(--text-muted)">(${d.drone_id})</span>
                    <div class="mono" style="font-size:11px;color:var(--text-secondary)">${d.config.frame_id} · ${d.config.motor_id} · ${(d.config.sensors || []).length} sensors ${d.config.gripper_id ? "· GRIPPER" : ""}</div>
                  </div>
                  <div class="row">
                    <span class="pill ${d.validation && d.validation.valid ? "pill-green" : "pill-red"}">${d.validation && d.validation.valid ? "VALID" : "INVALID"}</span>
                    <button class="btn btn-sm btn-outline" onclick="App.selectEditingDrone('${d.drone_id}'); App.navigate('builder')">Edit</button>
                    ${drones.length > 1 ? `<button class="btn btn-sm btn-danger" onclick="App.deleteTeamDrone('${d.drone_id}')">×</button>` : ""}
                  </div>
                </div>
              `).join("")}
            </div>
          </div>
        </div>
      </div>
    `;
  },
};
