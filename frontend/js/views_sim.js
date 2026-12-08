/* Python Autonomy IDE, Simulation Lab Skeleton, and Team Room Views */
window.ViewsSim = {
  renderIDE(app) {
    const drones = app.teamDrones || [];
    if (!drones.length) {
      return `
        <div class="panel empty-state">
          <p>Create or join a team in Team Room first to edit Python autonomy scripts.</p>
          <button type="button" class="btn btn-primary" onclick="App.navigate('team')">Go to Team Room</button>
        </div>
      `;
    }

    const activeId = app.uiState.ideDroneId || drones[0].drone_id;
    const active = drones.find((d) => d.drone_id === activeId) || drones[0];
    const examples = app.examples || {};
    const libs = window.IdeWorkspace ? window.IdeWorkspace.getPermittedLibraries(app) : [];

    return `
      <div class="ide-shell">
        <input id="ide-upload-input" type="file" accept=".py,text/plain" class="hidden" />

        <!-- Top IDE Action Bar -->
        <div class="panel ide-toolbar">
          <div class="row">
            <label class="sr-only" for="ide-drone-picker">Target Drone</label>
            <select id="ide-drone-picker" class="input input-select-md" aria-label="Target Drone" onchange="IdeWorkspace.selectDrone(this.value)">
              ${drones.map((d) => `<option value="${app.esc(d.drone_id)}" ${d.drone_id === active.drone_id ? "selected" : ""}>${app.esc(d.config.name)} (${app.esc(d.drone_id)})</option>`).join("")}
            </select>
            <select id="example-picker" class="input input-select-lg" aria-label="Load starter script" onchange="IdeWorkspace.loadExample(this.value)">
              <option value="">Load example script...</option>
              ${Object.keys(examples).map((fname) => `<option value="${app.esc(fname)}">${app.esc(fname)}</option>`).join("")}
            </select>
            <button type="button" class="btn btn-sm btn-outline" title="Upload local .py file" onclick="IdeWorkspace.triggerUpload()">Upload .py</button>
            <button type="button" class="btn btn-sm btn-outline" title="Download script as .py" onclick="IdeWorkspace.downloadPy()">Download</button>
            <button type="button" class="btn btn-sm btn-ghost" title="Revert unsaved draft to team saved version" onclick="IdeWorkspace.revertToSaved()">Revert</button>
            <button type="button" class="btn btn-sm btn-ghost" title="Reset editor to active track starter" onclick="IdeWorkspace.resetToTrackStarter()">Reset</button>
          </div>
          <div class="row">
            <button type="button" class="btn btn-sm btn-outline" title="Ctrl+Shift+V" onclick="IdeWorkspace.validate()">Validate</button>
            <button type="button" class="btn btn-sm btn-primary" title="Ctrl+S" onclick="IdeWorkspace.save(false)">Save</button>
            ${drones.length > 1 ? `
              <button type="button" class="btn btn-sm btn-outline" title="Save this script to every drone in your team fleet" onclick="IdeWorkspace.save(true)">Apply to All (${drones.length})</button>
            ` : ""}
            <button type="button" class="btn btn-sm btn-success" title="Ctrl+Enter — validate, save, and launch simulation" onclick="IdeWorkspace.saveAndRun()">Save &amp; Run</button>
          </div>
        </div>

        <!-- Resizable Split Workspace -->
        <div id="ide-split-root" class="ide-split-root">
          <!-- Left: Editor + Collapsible Console -->
          <div class="ide-main-pane">
            <div class="ide-file-header">
              <div class="row">
                <span id="ide-filename" class="mono ide-filename">autonomy_${app.esc(active.drone_id)}.py</span>
                <span id="ide-dirty-badge" class="pill pill-green">SAVED</span>
              </div>
              <div class="row mono text-muted-xs">
                <span id="ide-line-count">0 lines</span>
                <span>&middot;</span>
                <span id="ide-cursor-pos">Ln 1, Col 1</span>
                <span>&middot;</span>
                <span>Python 3</span>
              </div>
            </div>

            <div id="ide-editor-mount" class="ide-editor-mount"></div>

            <div id="ide-h-splitter" class="ide-h-splitter" role="separator" aria-orientation="horizontal" title="Drag to resize console"></div>

            <div id="ide-console-pane" class="ide-console-pane">
              <div class="ide-console-header">
                <div class="row">
                  <button type="button" class="ide-console-tab active" data-tab="problems" onclick="IdeWorkspace.setConsoleTab('problems')">
                    Problems <span id="ide-problems-count" class="pill pill-green">0</span>
                  </button>
                  <button type="button" class="ide-console-tab" data-tab="console" onclick="IdeWorkspace.setConsoleTab('console')">
                    Drone Console
                  </button>
                  <button type="button" class="ide-console-tab" data-tab="snippets" onclick="IdeWorkspace.setConsoleTab('snippets')">
                    Snippets
                  </button>
                </div>
                <div class="row">
                  <span id="ide-validation-summary" class="ide-status-note">Ctrl+S Save · Ctrl+Enter Save &amp; Run · Ctrl+Space Autocomplete</span>
                  <button id="ide-console-toggle" type="button" class="btn btn-xs btn-ghost" aria-expanded="true" onclick="IdeWorkspace.toggleConsole()">Toggle</button>
                </div>
              </div>
              <div id="ide-console-body" class="ide-console-body"></div>
            </div>
          </div>

          <div id="ide-v-splitter" class="ide-v-splitter" role="separator" aria-orientation="vertical" title="Drag to resize reference panel"></div>

          <!-- Right: Mounted Sensors + Complete API Reference -->
          <aside id="ide-side-pane" class="panel ide-side-pane">
            <div class="panel-header">
              <span class="panel-title">Mounted Sensors</span>
              <span class="pill pill-muted">${(active.config.sensors || []).length + 1}</span>
            </div>
            <div id="ide-sensor-list" class="stack-xs">
              <div class="sensor-chip"><span>IMU</span><span class="mono text-muted-xs">onboard accel + gyro</span></div>
              ${(active.config.sensors || []).map((s) => `<div class="sensor-chip"><span>${app.esc(s.sensor_id)}</span><span class="mono text-muted-xs">@ ${app.esc(s.mount_name)}</span></div>`).join("")}
              ${active.config.gripper_id ? `<div class="sensor-chip sensor-chip-amber"><span>Gripper</span><span class="mono text-muted-xs">${app.esc(active.config.gripper_id)}</span></div>` : ""}
            </div>

            <div class="panel-header" style="margin-top:12px">
              <span class="panel-title">Drone API Reference</span>
              <span class="mono text-muted-xs">Ctrl+Space</span>
            </div>
            <div class="api-ref-list mono">
              <div class="api-ref-group">Entry Points</div>
              <div><code>def step(drone):</code> / <code>on_step(drone)</code></div>
              <div><code>class AutonomousDrone: def step(self, drone)</code></div>

              <div class="api-ref-group">DroneControllerAPI</div>
              <div><code>drone.get_observation()</code> &rarr; Observation</div>
              <div><code>drone.stabilize_motors(target_altitude, target_pitch, target_roll, target_yaw_rate)</code></div>
              <div><code>drone.set_motor_commands(m1, m2, m3, m4)</code></div>
              <div><code>drone.set_gripper(open_frac)</code> <span class="text-muted-xs">0=close 1=open</span></div>
              <div><code>drone.log(msg)</code> / <code>drone.hardware_info</code></div>

              <div class="api-ref-group">Observation Fields</div>
              <div><code>obs.sim_time</code> <span class="text-muted-xs">float (s)</span></div>
              <div><code>obs.camera</code>, <code>obs.camera_secondary</code> <span class="text-muted-xs">RGB uint8</span></div>
              <div><code>obs.lidar</code> <span class="text-muted-xs">.angles .ranges .min/max_range_m</span></div>
              <div><code>obs.imu</code> <span class="text-muted-xs">.accel (3,) .gyro (3,)</span></div>
              <div><code>obs.barometer</code> <span class="text-muted-xs">.altitude_m .pressure_pa</span></div>
              <div><code>obs.ultrasonic</code>, <code>obs.ultrasonics[mount]</code></div>
              <div><code>obs.gripper</code> <span class="text-muted-xs">.object_grasped_sensor .opening_width_m .grip_force_n .left/right_pad_contact</span></div>
              <div><code>obs.battery</code> <span class="text-muted-xs">.voltage_v .current_a .percentage .depleted</span></div>
              <div><code>obs.motor_rpms</code>, <code>obs.installed_sensors</code>, <code>obs.has_gripper</code></div>
            </div>

            <div class="panel-header" style="margin-top:12px">
              <span class="panel-title">Shortcuts &amp; Modules</span>
            </div>
            <div class="text-xs text-secondary stack-xs">
              <div><kbd>Ctrl+S</kbd> Save · <kbd>Ctrl+Enter</kbd> Run · <kbd>Ctrl+/</kbd> Comment · <kbd>Ctrl+F</kbd> Find · <kbd>Ctrl+H</kbd> Replace</div>
              <div class="chip-wrap" style="margin-top:4px">
                ${libs.map((l) => `<span class="pill pill-muted">${app.esc(l)}</span>`).join("")}
              </div>
            </div>
          </aside>
        </div>
      </div>
    `;
  },

  renderSim(app) {
    const roomId = app.activeSimRoomId || (app.team && app.team.team_id);
    if (!roomId) {
      return `
        <div class="panel empty-state">
          <p>Create or join a team in Team Room to open your simulation lab, or inspect a room from the Host Control Panel.</p>
          <button type="button" class="btn btn-primary" onclick="App.navigate('team')">Go to Team Room</button>
        </div>
      `;
    }

    const vm = app.simViewMode || "third_person";
    const isFinal = roomId === "final_arena";
    const isHost = app.user && app.user.role === "host";
    const canControl = !isFinal || isHost;
    const viewButtons = [
      ["third_person", "3rd-Person Orbit"],
      ["drone_fpv", "Front Camera"],
      ["drone_fpv_secondary", "Secondary Cam"],
      ["drone_fpv_sensor", "Raw CV"],
      ["lidar", "360° LiDAR"],
      ["top_down", "Top-Down"],
    ];
    const activePreset = (window.ApiClient && window.ApiClient.streamPreset) || "720p";

    return `
      <div class="stack">
        <!-- Control Bar -->
        <div class="panel row-between">
          <div class="row">
            <span class="pill ${isFinal ? "pill-amber" : "pill-cyan"}">${isFinal ? "FINAL ARENA" : `ROOM: ${app.esc(roomId)}`}</span>
            <span id="sim-status-pill" class="pill pill-muted">IDLE</span>
            <span id="sim-ws-pill" class="pill pill-muted">CONNECTING</span>
            <span id="sim-time-readout" class="mono text-secondary text-sm">0.00s / 120s</span>
          </div>
          <div class="row">
            ${canControl ? `
              <button type="button" class="btn btn-sm btn-success" onclick="App.simAction('start')">Start</button>
              <button id="sim-pause-btn" type="button" class="btn btn-sm btn-amber" data-action="pause" onclick="App.simAction(this.dataset.action)">Pause</button>
              <button type="button" class="btn btn-sm btn-danger" onclick="App.simAction('stop')">Stop &amp; Record</button>
              <button type="button" class="btn btn-sm btn-outline" onclick="App.simAction('reset')">Reset</button>
            ` : `<span class="pill pill-muted">Spectator View</span>`}
          </div>
        </div>

        <div id="sim-stream-banner" class="info-banner hidden"></div>
        <div id="sim-error-banner" class="error-banner hidden"></div>

        <!-- Multi-Drone Fleet Strip -->
        <div class="panel stack-xs">
          <div class="row-between">
            <span class="panel-title">Active Fleet (click a drone to focus camera &amp; telemetry)</span>
            <span id="sim-viewers" class="mono text-muted-xs">No viewers</span>
          </div>
          <div id="sim-fleet-strip" class="fleet-strip">
            <div class="text-muted-sm">Connecting to simulation room...</div>
          </div>
        </div>

        <div class="grid-sim">
          <!-- Left: Viewport + View Switcher + Replay -->
          <div class="panel stack-sm">
            <div class="row-between sim-vp-toolbar">
              <div class="row" style="flex-wrap:wrap">
                ${viewButtons.map(([k, lbl]) => `
                  <button type="button" class="btn btn-sm ${vm === k ? "btn-primary" : "btn-outline"}"
                          data-sim-view="${k}" aria-pressed="${vm === k}" onclick="SimController.setViewMode('${k}')">${lbl}</button>
                `).join("")}
              </div>
              <div class="row">
                <select id="sim-res-select" class="input input-select-xs mono" aria-label="Stream resolution" title="Video stream resolution"
                        onchange="SimController.setResolutionPreset(this.value)">
                  <option value="540p" ${activePreset === "540p" ? "selected" : ""}>540p</option>
                  <option value="720p" ${activePreset === "720p" ? "selected" : ""}>720p HD</option>
                  <option value="1080p" ${activePreset === "1080p" ? "selected" : ""}>1080p FHD</option>
                </select>
                <button id="sim-fullscreen-btn" type="button" class="btn btn-sm btn-outline" onclick="SimController.toggleFullscreen()">Fullscreen</button>
              </div>
            </div>
            <div class="row-between">
              <span id="sim-orbit-hint" class="mono text-muted-xs">Drag viewport to orbit · Scroll or pinch to zoom</span>
            </div>

            <div class="sim-viewport-wrap" id="sim-viewport">
              <img id="sim-video-img" class="hidden" alt="MuJoCo Simulation Feed" />
              <canvas id="sim-lidar-canvas" class="${vm === "lidar" ? "" : "hidden"}"></canvas>
              <div id="sim-viewport-empty" class="sim-viewport-empty">
                <span class="mono text-muted-sm">Awaiting simulation frame...</span>
              </div>
              <div class="sim-hud-overlay">
                <span class="hud-chip" id="hud-score">SCORE 0.0</span>
                <span class="hud-chip" id="hud-progress">READY</span>
              </div>
              <div class="sim-hud-bottom">
                <span class="hud-chip hud-chip-subtle" id="hud-camera-label">3rd-Person Orbit</span>
              </div>
            </div>

            <div class="row" style="gap:10px">
              <span id="sim-replay-label" class="mono text-muted-xs">REPLAY (0 frames)</span>
              <input id="replay-slider" type="range" min="0" max="0" value="0" disabled
                     aria-label="Replay frame scrubber" style="flex:1" onchange="App.seekReplay(this.value)" />
            </div>
          </div>

          <!-- Right: Focused Drone Telemetry + Logs -->
          <div class="stack">
            <div id="sim-team-scores" class="panel stack-sm hidden"></div>

            <div class="panel stack-sm">
              <div class="panel-header">
                <span id="sim-focus-title" class="panel-title">Telemetry</span>
                <span id="sim-coll-pill" class="pill pill-green">CLEAR</span>
              </div>
              <div class="grid-3" style="gap:6px">
                <div class="kpi kpi-compact">
                  <div class="kpi-label">Battery</div>
                  <div id="sim-kpi-bat" class="kpi-value kpi-sm text-green">100%</div>
                  <div id="sim-kpi-bat-sub" class="kpi-sub">0V · 0A</div>
                </div>
                <div class="kpi kpi-compact">
                  <div class="kpi-label">Baro Alt</div>
                  <div id="sim-kpi-alt" class="kpi-value kpi-sm">N/A</div>
                  <div id="sim-kpi-alt-sub" class="kpi-sub">Ultra: N/A</div>
                </div>
                <div class="kpi kpi-compact">
                  <div class="kpi-label">Energy</div>
                  <div id="sim-kpi-energy" class="kpi-value kpi-sm">0.00</div>
                  <div class="kpi-sub">Wh used</div>
                </div>
              </div>

              <div>
                <div class="kpi-label" style="margin-bottom:4px">Motor RPM (M1 FL · M2 FR · M3 RL · M4 RR)</div>
                ${[0, 1, 2, 3].map((i) => `
                  <div class="row" style="gap:6px;margin-bottom:3px">
                    <span class="mono text-muted-xs" style="width:24px">M${i + 1}</span>
                    <div class="rpm-bar-track" style="flex:1"><div id="sim-rpm-fill-${i}" class="rpm-bar-fill" style="width:0%"></div></div>
                    <span id="sim-rpm-num-${i}" class="mono text-xs" style="width:52px;text-align:right">0</span>
                  </div>
                `).join("")}
              </div>

              <div id="sim-gripper-box" class="diag-item hidden" style="padding:7px 9px"></div>

              <div>
                <div class="kpi-label" style="margin-bottom:4px">Mission Events</div>
                <div id="sim-events-log" class="log-console" style="max-height:110px">
                  <div class="text-muted-xs">Awaiting mission events...</div>
                </div>
              </div>

              <div>
                <div class="row-between" style="margin-bottom:4px">
                  <span class="kpi-label">Autonomy Console</span>
                  <button id="sim-jump-ide-err" type="button" class="btn btn-xs btn-danger hidden"
                          onclick="App.openIdeAtError(this.dataset.droneId, this.dataset.errorLine)">Open Error in IDE</button>
                </div>
                <div id="sim-drone-console" class="log-console" style="max-height:125px">
                  <div class="text-muted-xs">No logs yet. Use drone.log(...) in Python.</div>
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
          <div class="panel stack">
            <div class="panel-header"><span class="panel-title">Create Team</span></div>
            <p class="text-secondary">Start a new team room with shared drones, scripts, and live simulation.</p>
            <label class="field-label" for="new-team-name">Team Name</label>
            <input id="new-team-name" class="input" placeholder="e.g. QuadControl" />
            <button type="button" class="btn btn-primary" onclick="App.createTeam()">Create Team</button>
          </div>
          <div class="panel stack">
            <div class="panel-header"><span class="panel-title">Join Team</span></div>
            <p class="text-secondary">Enter a 6-character invite code from a teammate.</p>
            <label class="field-label" for="join-team-code">Invite Code</label>
            <input id="join-team-code" class="input mono" placeholder="A1B2C3" />
            <button type="button" class="btn btn-success" onclick="App.joinTeam()">Join Team</button>
          </div>
        </div>
      `;
    }

    const maxDrones = (app.competition && app.competition.max_drones_per_team) || 3;
    return `
      <div class="stack">
        <div class="grid-2">
          <div class="panel stack">
            <div class="panel-header">
              <span class="panel-title">Team — ${app.esc(team.name)}</span>
              <button type="button" class="btn btn-sm btn-danger" onclick="App.leaveTeam()">Leave Team</button>
            </div>
            <div class="invite-box">
              <div>
                <div class="kpi-label">Invite Code</div>
                <div class="mono invite-code">${app.esc(team.invite_code)}</div>
              </div>
              <div class="row">
                <button type="button" class="btn btn-sm btn-outline" data-copy-code="${app.esc(team.invite_code)}">Copy Code</button>
                <button type="button" class="btn btn-sm btn-primary" data-copy-invite-link="${app.esc(team.invite_code)}">Copy Invite Link</button>
              </div>
            </div>
            <div class="kpi-label">Members (${team.members.length})</div>
            <div class="stack-xs">
              ${team.members.map((m) => `
                <div class="list-row">
                  <strong>${app.esc(m.username)}</strong>
                  <span class="pill pill-muted">${app.esc(m.role)}</span>
                </div>
              `).join("")}
            </div>
          </div>

          <div class="panel stack">
            <div class="panel-header">
              <span class="panel-title">Drone Fleet (${drones.length} / ${maxDrones})</span>
              <button type="button" class="btn btn-sm btn-primary" ${drones.length >= maxDrones ? "disabled" : ""} onclick="App.addTeamDrone()">+ Add Drone</button>
            </div>
            <p class="text-secondary text-sm">
              New drones automatically inherit the active track's starter autonomy script and a distinct non-target canopy color.
            </p>
            <div class="stack-sm">
              ${drones.map((d) => {
                const codeStr = String(d.code || "");
                const firstLine = (codeStr.split("\n").find((l) => l.trim()) || "").replace(/^["']+|["']+$/g, "").slice(0, 64);
                const lineCount = codeStr.split("\n").length;
                const valid = d.validation && d.validation.valid;
                return `
                  <div class="list-row">
                    <div class="row" style="min-width:0">
                      <span class="drone-swatch" style="background:${app.esc(d.config.color_hex || "#3b82f6")}"></span>
                      <div class="min-w-0">
                        <div><strong>${app.esc(d.config.name)}</strong> <span class="mono text-muted-xs">(${app.esc(d.drone_id)})</span></div>
                        <div class="mono text-muted-xs">${app.esc(d.config.frame_id)} · ${app.esc(d.config.motor_id)} · ${(d.config.sensors || []).length} sensors${d.config.gripper_id ? " · GRIPPER" : ""}</div>
                        <div class="mono text-muted-xs truncate" title="${app.esc(firstLine)}">Script (${lineCount}L): ${app.esc(firstLine || "empty")}</div>
                      </div>
                    </div>
                    <div class="row">
                      <span class="pill ${valid ? "pill-green" : "pill-red"}">${valid ? "VALID" : "INVALID"}</span>
                      <button type="button" class="btn btn-xs btn-outline" data-team-edit="${app.esc(d.drone_id)}">Builder</button>
                      <button type="button" class="btn btn-xs btn-outline" data-team-code="${app.esc(d.drone_id)}">Code</button>
                      ${drones.length > 1 ? `<button type="button" class="btn btn-xs btn-danger" aria-label="Remove ${app.esc(d.config.name)}" title="Remove drone" data-team-delete="${app.esc(d.drone_id)}">&times;</button>` : ""}
                    </div>
                  </div>
                `;
              }).join("")}
            </div>
          </div>
        </div>
      </div>
    `;
  },
};
