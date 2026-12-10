/* Python Autonomy IDE, Simulation Lab, and Team Room Views */
window.ViewsSim = {
  renderIDE(app) {
    const drones = app.teamDrones || [];
    if (!drones.length) {
      return `
        <div class="panel empty-state">
          <p>Create or join a team in Team Room first to edit Python autonomy scripts</p>
          <button type="button" class="btn btn-primary" onclick="App.navigate('team')">Go to Team Room</button>
        </div>
      `;
    }

    const maxDrones = app.getMaxDrones();
    const atCap = drones.length >= maxDrones;
    const locked = app.isTeamSubmissionLocked();
    const activeId = app.uiState.ideDroneId || drones[0].drone_id;
    const active = drones.find((d) => d.drone_id === activeId) || drones[0];
    const examples = app.examples || {};
    const libs = window.IdeWorkspace ? window.IdeWorkspace.getPermittedLibraries(app) : [];
    const sensorCount = (active.config.sensors || []).length + 1;

    return `
      <div class="ide-shell">
        <input id="ide-upload-input" type="file" accept=".py,text/plain" class="hidden" />

        <!-- Top IDE Action Bar -->
        <div class="panel ide-toolbar">
          <div class="row">
            <label class="sr-only" for="ide-drone-picker">Target drone</label>
            <select id="ide-drone-picker" class="input input-select-md" aria-label="Target drone" onchange="IdeWorkspace.selectDrone(this.value)">
              ${drones.map((d) => `<option value="${app.esc(d.drone_id)}" ${d.drone_id === active.drone_id ? "selected" : ""}>${app.esc(d.config.name)}</option>`).join("")}
            </select>
            <span id="ide-fleet-count" class="meta-text">${drones.length} / ${maxDrones}</span>
            <button id="ide-add-drone-btn" type="button" class="btn btn-sm btn-outline" ${atCap || locked ? "disabled" : ""} title="${locked ? "Submission locked for Final arena" : atCap ? `Fleet limit reached (${app.plural(maxDrones, "drone")})` : "Add a drone to your team fleet"}" onclick="App.addTeamDrone()">+ Add drone</button>
            <span class="toolbar-sep" aria-hidden="true"></span>
            <select id="example-picker" class="input input-select-lg" aria-label="Load starter script" ${locked ? "disabled" : ""} onchange="IdeWorkspace.loadExample(this.value)">
              <option value="">Load example</option>
              ${Object.keys(examples).map((fname) => `<option value="${app.esc(fname)}">${app.esc(fname)}</option>`).join("")}
            </select>
            <button id="ide-upload-btn" type="button" class="btn btn-sm btn-outline" ${locked ? "disabled" : ""} title="Upload local .py file" onclick="IdeWorkspace.triggerUpload()">Upload</button>
            <button type="button" class="btn btn-sm btn-outline" title="Download script as .py" onclick="IdeWorkspace.downloadPy()">Download</button>
            <button id="ide-revert-btn" type="button" class="btn btn-sm btn-ghost" ${locked ? "disabled" : ""} title="Revert unsaved draft to saved version" onclick="IdeWorkspace.revertToSaved()">Revert</button>
            <button id="ide-reset-btn" type="button" class="btn btn-sm btn-ghost" ${locked ? "disabled" : ""} title="Reset editor to active track starter" onclick="IdeWorkspace.resetToTrackStarter()">Reset</button>
          </div>
          <div class="row">
            <button type="button" class="btn btn-sm btn-outline" title="Ctrl+Shift+V" onclick="IdeWorkspace.validate()">Validate</button>
            <button id="ide-save-btn" type="button" class="btn btn-sm btn-secondary" ${locked ? "disabled" : ""} title="Ctrl+S" onclick="IdeWorkspace.save(false)">Save</button>
            <button id="ide-apply-all-btn" type="button" class="btn btn-sm btn-outline ${drones.length < 2 ? "hidden" : ""}" ${locked ? "disabled" : ""} title="Save this script to every drone in your team fleet" onclick="IdeWorkspace.save(true)">Apply to all (${drones.length})</button>
            <button id="ide-save-run-btn" type="button" class="btn btn-sm btn-primary" ${locked ? "disabled" : ""} title="Ctrl+Enter — validate, save, and launch simulation" onclick="IdeWorkspace.saveAndRun()">Save &amp; run</button>
          </div>
        </div>

        <div id="ide-lock-banner-wrap">${app.renderSubmissionBanner()}</div>

        <!-- Resizable Split Workspace -->
        <div id="ide-split-root" class="ide-split-root">
          <!-- Left: Editor + Collapsible Console -->
          <div class="ide-main-pane">
            <div class="ide-file-header">
              <div class="row">
                <span id="ide-filename" class="mono ide-filename">autonomy_${app.esc(active.drone_id)}.py</span>
                <span id="ide-dirty-badge" class="status-indicator">
                  <span class="status-dot dot-green"></span>
                  <span>Saved</span>
                </span>
              </div>
              <div class="row meta-text">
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
                    <span>Problems</span>
                    <span id="ide-problems-count" class="meta-text">0</span>
                  </button>
                  <button type="button" class="ide-console-tab" data-tab="console" onclick="IdeWorkspace.setConsoleTab('console')">
                    <span>Drone console</span>
                  </button>
                  <button type="button" class="ide-console-tab" data-tab="snippets" onclick="IdeWorkspace.setConsoleTab('snippets')">
                    <span>Snippets</span>
                  </button>
                </div>
                <div class="row">
                  <span id="ide-validation-summary" class="ide-status-note">
                    <kbd>Ctrl+S</kbd> Save
                    <kbd>Ctrl+Enter</kbd> Run
                    <kbd>Ctrl+Space</kbd> Complete
                  </span>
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
              <span class="panel-title">Mounted sensors</span>
              <span id="ide-sensor-count" class="meta-text">${sensorCount}</span>
            </div>
            <div id="ide-sensor-list" class="stack-xs">
              <div class="sensor-chip"><span>IMU</span><span class="meta-text">onboard accel + gyro</span></div>
              ${(active.config.sensors || []).map((s) => `<div class="sensor-chip"><span>${app.esc(app.getCatalogItemName("sensors", s.sensor_id))}</span><span class="meta-text">@ ${app.esc(s.mount_name)}</span></div>`).join("")}
              ${active.config.gripper_id ? `<div class="sensor-chip sensor-chip-amber"><span>Gripper</span><span class="meta-text">${app.esc(app.getCatalogItemName("grippers", active.config.gripper_id))}</span></div>` : ""}
            </div>

            <div class="panel-header mt-4">
              <span class="panel-title">Drone API reference</span>
              <kbd>Ctrl+Space</kbd>
            </div>
            <div class="api-ref-list mono">
              <div class="api-ref-group">Entry points</div>
              <div><code>def step(drone):</code> / <code>on_step(drone)</code></div>
              <div><code>class AutonomousDrone: def step(self, drone)</code></div>

              <div class="api-ref-group">DroneControllerAPI</div>
              <div><code>drone.get_observation()</code> &rarr; Observation</div>
              <div><code>drone.stabilize_motors(target_altitude, target_pitch, target_roll, target_yaw_rate)</code></div>
              <div><code>drone.set_motor_commands(m1, m2, m3, m4)</code></div>
              <div><code>drone.set_gripper(open_frac)</code> <span class="text-muted-xs">0 close, 1 open</span></div>
              <div><code>drone.log(msg)</code> / <code>drone.hardware_info</code></div>

              <div class="api-ref-group">Observation fields</div>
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

            <div class="panel-header mt-4">
              <span class="panel-title">Shortcuts &amp; modules</span>
            </div>
            <div class="text-xs text-secondary stack-xs">
              <div class="row">
                <kbd>Ctrl+S</kbd><span>Save</span>
                <kbd>Ctrl+Enter</kbd><span>Run</span>
                <kbd>Ctrl+/</kbd><span>Comment</span>
                <kbd>Ctrl+F</kbd><span>Find</span>
                <kbd>Ctrl+H</kbd><span>Replace</span>
              </div>
              <div class="chip-wrap mt-1">
                ${libs.map((l) => `<span class="pill pill-muted mono">${app.esc(l)}</span>`).join("")}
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
          <p>Create or join a team in Team Room to open your simulation lab, or inspect a room from the Host Panel</p>
          <button type="button" class="btn btn-primary" onclick="App.navigate('team')">Go to Team Room</button>
        </div>
      `;
    }

    const vm = app.simViewMode || "third_person";
    const isFinal = roomId === "final_arena";
    const isHost = app.user && app.user.role === "host";
    const canControl = !isFinal || isHost;
    const isTeamRoom = app.isTeamSimRoom();
    const drones = app.teamDrones || [];
    const maxDrones = app.getMaxDrones();
    const atCap = drones.length >= maxDrones;
    const roomTitle = app.getRoomDisplayName(roomId);

    const viewButtons = [
      ["third_person", "Orbit"],
      ["drone_fpv", "Front cam"],
      ["drone_fpv_secondary", "Secondary"],
      ["drone_fpv_sensor", "Raw CV"],
      ["lidar", "360° LiDAR"],
      ["top_down", "Top-down"],
    ];
    const activePreset = (window.ApiClient && window.ApiClient.streamPreset) || "1080p";

    return `
      <div class="stack sim-lab-stack">
        <!-- Control Bar -->
        <div class="panel panel-compact row-between">
          <div class="row">
            <span class="panel-title">${app.esc(roomTitle)}</span>
            <span class="toolbar-sep" aria-hidden="true"></span>
            <span id="sim-status-pill" class="status-indicator">
              <span class="status-dot dot-muted"></span>
              <span>Idle</span>
            </span>
            <span id="sim-ws-pill" class="status-indicator">
              <span class="status-dot dot-accent"></span>
              <span class="mono">Connecting</span>
            </span>
            <span class="toolbar-sep" aria-hidden="true"></span>
            <span id="sim-time-readout" class="meta-text">0.00 s / 120 s</span>
          </div>
          <div class="row">
            ${canControl ? `
              <button id="sim-start-btn" type="button" class="btn btn-sm btn-primary" onclick="App.simAction('start')">Start</button>
              <button id="sim-pause-btn" type="button" class="btn btn-sm btn-secondary" data-action="pause" onclick="App.simAction(this.dataset.action)">Pause</button>
              <button id="sim-stop-btn" type="button" class="btn btn-sm btn-danger" onclick="App.simAction('stop')">Stop &amp; record</button>
              <button id="sim-reset-btn" type="button" class="btn btn-sm btn-outline" onclick="App.simAction('reset')">Reset</button>
            ` : `<span class="meta-text">Spectator view</span>`}
          </div>
        </div>

        <div id="sim-stream-banner" class="info-banner hidden"></div>
        <div id="sim-error-banner" class="error-banner hidden"></div>
        <div id="sim-lock-banner-wrap">${isTeamRoom ? app.renderSubmissionBanner() : ""}</div>

        <!-- Pending Restart Banner (shown when fleet changes during an active run) -->
        <div id="sim-fleet-pending-banner" class="fleet-pending-banner hidden" role="status">
          <div class="row">
            <span class="status-dot dot-amber"></span>
            <span>Fleet changed during an active run — reset to spawn the updated fleet on the pad</span>
          </div>
          <button type="button" class="btn btn-sm btn-primary" onclick="App.resetAndSpawnFleet()">Reset &amp; spawn fleet</button>
        </div>

        <!-- Multi-Drone Fleet Strip -->
        <div class="panel panel-compact stack-sm">
          <div class="row-between">
            <div class="row">
              <span class="panel-title">Active fleet</span>
              <span id="sim-fleet-count" class="meta-text">${isTeamRoom ? `${drones.length} / ${maxDrones}` : "0 drones"}</span>
              <span class="text-muted-sm">Click a drone to focus camera and telemetry</span>
            </div>
            <div class="row">
              <span id="sim-viewers" class="meta-text">No viewers</span>
              ${isTeamRoom && canControl ? `
                <span class="toolbar-sep" aria-hidden="true"></span>
                <button id="sim-edit-code-btn" type="button" class="btn btn-sm btn-outline ${drones.length < 1 ? "hidden" : ""}" onclick="App.openFocusedDroneInIde()">Edit code</button>
                <button id="sim-apply-all-btn" type="button" class="btn btn-sm btn-outline ${drones.length < 2 ? "hidden" : ""}" onclick="App.syncFocusedScriptToAll()">Apply script to all</button>
                <button id="sim-add-drone-btn" type="button" class="btn btn-sm btn-secondary" ${atCap ? "disabled" : ""} title="${atCap ? `Fleet limit reached (${app.plural(maxDrones, "drone")})` : "Add a drone to your team fleet"}" onclick="App.addTeamDrone()">+ Add drone</button>
              ` : ""}
            </div>
          </div>
          <div id="sim-fleet-strip" class="fleet-strip">
            <div class="text-muted-sm">Connecting to simulation room...</div>
          </div>
        </div>

        <div class="grid-sim">
          <!-- Left: Viewport + View Switcher + Replay -->
          <div class="panel stack-sm">
            <div class="row-between sim-vp-toolbar">
              <div class="row">
                ${viewButtons.map(([k, lbl]) => `
                  <button type="button" class="btn btn-sm ${vm === k ? "btn-active" : "btn-outline"}"
                          data-sim-view="${k}" aria-pressed="${vm === k}" onclick="SimController.setViewMode('${k}')">${lbl}</button>
                `).join("")}
              </div>
              <div class="row">
                <select id="sim-res-select" class="input input-select-xs mono" aria-label="Stream resolution" title="Video stream resolution"
                        onchange="SimController.setResolutionPreset(this.value)">
                  <option value="540p" ${activePreset === "540p" ? "selected" : ""}>540p</option>
                  <option value="720p" ${activePreset === "720p" ? "selected" : ""}>720p HD</option>
                  <option value="1080p" ${activePreset === "1080p" ? "selected" : ""}>1080p FHD</option>
                  <option value="1440p" ${activePreset === "1440p" ? "selected" : ""}>1440p QHD</option>
                </select>
                <button id="sim-wide-btn" type="button" class="btn btn-sm btn-outline" aria-pressed="false" title="Expand lab viewport across full window" onclick="SimController.toggleWideMode()">Wide</button>
                <button id="sim-fullscreen-btn" type="button" class="btn btn-sm btn-outline" onclick="SimController.toggleFullscreen()">Fullscreen</button>
              </div>
            </div>
            <div class="row-between">
              <span id="sim-orbit-hint" class="meta-text">Drag viewport to orbit · Scroll or pinch to zoom</span>
            </div>

            <div class="sim-viewport-wrap" id="sim-viewport">
              <img id="sim-video-img" class="hidden" alt="MuJoCo simulation feed" />
              <canvas id="sim-lidar-canvas" class="${vm === "lidar" ? "" : "hidden"}"></canvas>
              <div id="sim-viewport-empty" class="sim-viewport-empty">
                <span class="meta-text">Awaiting simulation frame...</span>
              </div>
              <div class="sim-hud-overlay">
                <span class="hud-chip" id="hud-score">Score 0.0</span>
                <span class="hud-chip" id="hud-progress">Ready</span>
              </div>
              <div class="sim-hud-bottom">
                <span class="hud-chip hud-chip-subtle" id="hud-camera-label">3rd-person orbit</span>
              </div>
            </div>

            <div class="replay-bar">
              <span id="sim-replay-label" class="meta-text">Replay · 0 frames</span>
              <input id="replay-slider" type="range" class="replay-slider" min="0" max="0" value="0" disabled
                     aria-label="Replay frame scrubber" onchange="App.seekReplay(this.value)" />
            </div>
          </div>

          <!-- Right: Focused Drone Telemetry + Logs -->
          <div class="stack">
            <div id="sim-team-scores" class="panel stack-sm hidden"></div>

            <div class="panel stack-sm">
              <div class="panel-header">
                <span id="sim-focus-title" class="panel-title">Telemetry</span>
                <span id="sim-coll-pill" class="status-indicator">
                  <span class="status-dot dot-green"></span>
                  <span>Clear</span>
                </span>
              </div>
              <div class="grid-tel-kpis">
                <div class="kpi kpi-compact">
                  <div class="kpi-label">Battery</div>
                  <div id="sim-kpi-bat" class="kpi-value kpi-sm text-green">100%</div>
                  <div id="sim-kpi-bat-sub" class="kpi-sub">0.0 V · 0.0 A</div>
                </div>
                <div class="kpi kpi-compact">
                  <div class="kpi-label">Baro alt</div>
                  <div id="sim-kpi-alt" class="kpi-value kpi-sm">—</div>
                  <div id="sim-kpi-alt-sub" class="kpi-sub">Ultra —</div>
                </div>
                <div class="kpi kpi-compact">
                  <div class="kpi-label">Energy</div>
                  <div id="sim-kpi-energy" class="kpi-value kpi-sm">0.00</div>
                  <div class="kpi-sub">Wh used</div>
                </div>
              </div>

              <div>
                <div class="kpi-label mb-2">Motor RPM · M1 FL · M2 FR · M3 RL · M4 RR</div>
                ${[0, 1, 2, 3].map((i) => `
                  <div class="rpm-row">
                    <span class="meta-text rpm-label">M${i + 1}</span>
                    <div class="rpm-bar-track"><div id="sim-rpm-fill-${i}" class="rpm-bar-fill"></div></div>
                    <span id="sim-rpm-num-${i}" class="mono text-xs rpm-val">0</span>
                  </div>
                `).join("")}
              </div>

              <div id="sim-gripper-box" class="diag-item hidden"></div>

              <div>
                <div class="kpi-label mb-1">Mission events</div>
                <div id="sim-events-log" class="log-console log-console-sm">
                  <div class="text-muted-xs">Awaiting mission events</div>
                </div>
              </div>

              <div>
                <div class="row-between mb-1">
                  <span class="kpi-label">Autonomy console</span>
                  <button id="sim-jump-ide-err" type="button" class="btn btn-xs btn-danger hidden"
                          onclick="App.openIdeAtError(this.dataset.droneId, this.dataset.errorLine)">Open error in IDE</button>
                </div>
                <div id="sim-drone-console" class="log-console log-console-md">
                  <div class="text-muted-xs">No logs yet — call drone.log(...) in Python</div>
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
            <div class="panel-header"><span class="panel-title">Create team</span></div>
            <p class="text-secondary text-sm">Start a new team room with shared drones, scripts, and live simulation</p>
            <div>
              <label class="field-label field-label-inline" for="new-team-name">Team name</label>
              <input id="new-team-name" class="input mt-1" placeholder="QuadControl" />
            </div>
            <button type="button" class="btn btn-primary" onclick="App.createTeam()">Create team</button>
          </div>
          <div class="panel stack">
            <div class="panel-header"><span class="panel-title">Join team</span></div>
            <p class="text-secondary text-sm">Enter a 6-character invite code from a teammate</p>
            <div>
              <label class="field-label field-label-inline" for="join-team-code">Invite code</label>
              <input id="join-team-code" class="input mono mt-1" placeholder="A1B2C3" />
            </div>
            <button type="button" class="btn btn-secondary" onclick="App.joinTeam()">Join team</button>
          </div>
        </div>
      `;
    }

    const maxDrones = app.getMaxDrones();
    const atCap = drones.length >= maxDrones;
    const locked = app.isTeamSubmissionLocked();
    const globalFreeze = app.isGlobalFreeze();
    const ready = app.isTeamReadyForFinal();
    const invalidCount = drones.filter((d) => !(d.validation && d.validation.valid)).length;
    const subTime = team.submitted_at ? app.formatSubmissionTime(team.submitted_at) : "";
    const statusDot = ready ? "dot-green" : globalFreeze ? "dot-amber" : "dot-muted";
    const statusText = globalFreeze
      ? (ready ? "Submitted & frozen by host" : "Frozen by host · Not submitted")
      : (ready ? "Ready for Final arena · Locked" : "Draft · Open for editing");
    const subHint = globalFreeze
      ? "The host has frozen all team submissions for Final arena — editing is paused until unfrozen"
      : ready
        ? `Locked for Final arena${team.submitted_by ? ` by ${team.submitted_by}` : ""}${subTime ? ` at ${subTime}` : ""} — hardware and Python scripts are frozen while you can still practice-run in Simulation Lab`
        : (invalidCount > 0
            ? `${app.plural(invalidCount, "drone")} currently have hardware build errors — fix them before submitting for Final arena`
            : "Validate every drone's hardware and Python script, then lock your team submission when ready for Final arena");

    return `
      <div class="stack">
        <!-- Final Arena Submission Control -->
        <div class="panel panel-compact submission-panel ${ready ? "is-ready" : globalFreeze ? "is-frozen" : ""}">
          <div class="submission-panel-main">
            <div class="row">
              <span class="panel-title">Final arena submission</span>
              <span class="status-indicator">
                <span class="status-dot ${statusDot}"></span>
                <span>${app.esc(statusText)}</span>
              </span>
            </div>
            <p class="text-secondary text-sm">${app.esc(subHint)}</p>
          </div>
          <div class="row">
            ${globalFreeze ? `
              <button type="button" class="btn btn-sm btn-outline" disabled title="Submissions are globally frozen by the host">Frozen by host</button>
            ` : ready || locked ? `
              <button id="team-unlock-submission-btn" type="button" class="btn btn-sm btn-outline" onclick="App.setTeamSubmission(false, false)">Unlock to edit</button>
            ` : `
              <button id="team-submit-final-btn" type="button" class="btn btn-sm btn-primary" onclick="App.setTeamSubmission(true, true)">Submit for Final</button>
            `}
            <button type="button" class="btn btn-sm btn-outline" onclick="App.navigate('sim')">Open Simulation Lab</button>
          </div>
        </div>

        <div class="grid-team">
          <div class="panel stack">
            <div class="panel-header">
              <span class="panel-title">Team · ${app.esc(team.name)}</span>
              <button type="button" class="btn btn-sm btn-danger" onclick="App.leaveTeam()">Leave team</button>
            </div>
            <div class="invite-box">
              <div class="row-between">
                <div>
                  <div class="kpi-label">Invite code</div>
                  <div class="mono invite-code">${app.esc(team.invite_code)}</div>
                </div>
                <div class="row">
                  <button type="button" class="btn btn-sm btn-outline" data-copy-code="${app.esc(team.invite_code)}">Copy code</button>
                  <button type="button" class="btn btn-sm btn-primary" data-copy-invite-link="${app.esc(team.invite_code)}">Copy link</button>
                </div>
              </div>
            </div>
            <div class="row-between">
              <span class="kpi-label">Members</span>
              <span class="meta-text">${app.plural(team.members.length, "member")}</span>
            </div>
            <div class="stack-xs">
              ${team.members.map((m) => `
                <div class="list-row">
                  <span>${app.esc(m.username)}</span>
                  <span class="meta-text">${app.esc(app.formatStatus(m.role))}</span>
                </div>
              `).join("")}
            </div>
          </div>

          <div class="panel stack">
            <div class="panel-header">
              <div class="row">
                <span class="panel-title">Drone fleet</span>
                <span class="meta-text">${drones.length} / ${maxDrones}</span>
              </div>
              <button type="button" class="btn btn-sm btn-primary" ${atCap || locked ? "disabled" : ""} title="${locked ? "Unlock team submission before adding drones" : atCap ? `Fleet limit reached (${app.plural(maxDrones, "drone")})` : "Add a drone to your team fleet"}" onclick="App.addTeamDrone()">+ Add drone</button>
            </div>
            <p class="text-secondary text-sm">
              New drones inherit the active track starter script and a distinct canopy color
            </p>
            <div class="stack-xs">
              ${drones.map((d) => {
                const codeStr = String(d.code || "");
                const firstLine = (codeStr.split("\n").find((l) => l.trim()) || "").replace(/^["']+|["']+$/g, "").slice(0, 64);
                const lineCount = codeStr.split("\n").length;
                const valid = d.validation && d.validation.valid;
                const frameName = app.getCatalogItemName("frames", d.config.frame_id);
                const motorName = app.getCatalogItemName("motors", d.config.motor_id);
                const sensorCount = (d.config.sensors || []).length;
                return `
                  <div class="list-row">
                    <div class="fleet-row-main">
                      <span class="drone-swatch" style="background:${app.esc(d.config.color_hex || "#38bdf8")}"></span>
                      <div class="min-w-0 flex-1">
                        <div class="truncate"><strong>${app.esc(d.config.name)}</strong></div>
                        <div class="text-muted-sm truncate">${app.esc(frameName)} · ${app.esc(motorName)} · ${app.plural(sensorCount, "sensor")}${d.config.gripper_id ? " · Gripper" : ""}</div>
                        <div class="meta-text truncate" title="${app.esc(firstLine)}">${app.plural(lineCount, "line")} · ${app.esc(firstLine || "Empty script")}</div>
                      </div>
                    </div>
                    <div class="fleet-row-actions">
                      <span class="status-indicator">
                        <span class="status-dot ${valid ? "dot-green" : "dot-red"}"></span>
                        <span>${valid ? "Valid" : "Invalid"}</span>
                      </span>
                      <button type="button" class="btn btn-xs btn-outline" data-team-edit="${app.esc(d.drone_id)}">Builder</button>
                      <button type="button" class="btn btn-xs btn-outline" data-team-code="${app.esc(d.drone_id)}">Code</button>
                      ${drones.length > 1 && !locked ? `<button type="button" class="fleet-card-remove" aria-label="Remove ${app.esc(d.config.name)}" title="Remove drone" data-team-delete="${app.esc(d.drone_id)}">&times;</button>` : ""}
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
