/* Leaderboard & Host Control Panel Views */
window.ViewsHost = {
  renderLeaderboard(app) {
    const rows = app.leaderboard || [];
    const fTrack = app.uiState.lbTrack || "all";
    const fMode = app.uiState.lbMode || "team";
    const fFinal = !!app.uiState.lbFinalOnly;
    const top3 = rows.slice(0, 3);

    return `
      <div class="stack">
        <div class="panel row-between">
          <div class="row">
            <span class="panel-title">Filter:</span>
            ${[["all", "All Tracks"], ["track_a", "Track A"], ["track_b", "Track B"]].map(([k, l]) => `
              <button type="button" class="btn btn-sm ${fTrack === k ? "btn-primary" : "btn-outline"}" onclick="App.setLeaderboardFilter('${k}', null, null)">${l}</button>
            `).join("")}
            <span class="toolbar-sep"></span>
            ${[["team", "Teams"], ["individual", "Individual"], ["overall", "Combined"]].map(([k, l]) => `
              <button type="button" class="btn btn-sm ${fMode === k ? "btn-primary" : "btn-outline"}" onclick="App.setLeaderboardFilter(null, '${k}', null)">${l}</button>
            `).join("")}
          </div>
          <div class="row">
            <label class="checkbox-label">
              <input type="checkbox" ${fFinal ? "checked" : ""} onchange="App.setLeaderboardFilter(null, null, this.checked)" /> Final Arena Only
            </label>
            <button type="button" class="btn btn-sm btn-outline" onclick="App.refreshLeaderboardAndRender()">Refresh</button>
          </div>
        </div>

        ${top3.length > 0 ? `
          <div class="grid-3">
            ${top3.map((r, i) => `
              <div class="panel podium-card podium-${i + 1}">
                <div class="row-between">
                  <span class="mono text-muted-xs">RANK #${r.rank}</span>
                  <span class="pill ${r.track === "track_b" ? "pill-amber" : "pill-cyan"}">${app.esc(String(r.track || "").toUpperCase())}</span>
                </div>
                <div class="podium-name">${app.esc(fMode === "individual" ? (r.username || r.team_name) : r.team_name)}</div>
                <div class="mono podium-score text-green">${Number(r.score).toFixed(1)} pts</div>
                <div class="mono text-muted-xs" style="margin-top:4px">
                  Hoops: ${r.hoops_completed} · Pickups: ${r.objects_picked_up} · Delivered: ${r.objects_delivered} · Coll: ${r.collisions}
                </div>
              </div>
            `).join("")}
          </div>
        ` : ""}

        <div class="panel">
          <div class="panel-header">
            <span class="panel-title">Competition Results</span>
            <span class="pill pill-muted">${rows.length} Entries</span>
          </div>
          ${rows.length === 0 ? `<div class="empty-state">No recorded results match the selected filter.</div>` : `
            <div class="table-scroll">
              <table class="data-table">
                <thead>
                  <tr>
                    <th>Rank</th><th>${fMode === "individual" ? "Participant" : "Team"}</th><th>Track</th><th>Score</th>
                    <th>Hoops</th><th>Discovered</th><th>Pickups</th><th>Delivered</th><th>Collisions</th><th>Time</th><th>Efficiency</th>
                  </tr>
                </thead>
                <tbody>
                  ${rows.map((r) => `
                    <tr>
                      <td class="mono"><strong>#${r.rank}</strong></td>
                      <td><strong>${app.esc(fMode === "individual" ? (r.username || r.team_name) : r.team_name)}</strong> ${r.is_final_arena ? `<span class="pill pill-amber">FINAL</span>` : ""}</td>
                      <td><span class="pill ${r.track === "track_b" ? "pill-amber" : "pill-cyan"}">${app.esc(String(r.track || "").toUpperCase())}</span></td>
                      <td class="mono text-green"><strong>${Number(r.score).toFixed(1)}</strong></td>
                      <td class="mono">${r.hoops_completed}/${r.hoops_total}</td>
                      <td class="mono">${r.objects_discovered}</td>
                      <td class="mono">${r.objects_picked_up}</td>
                      <td class="mono">${r.objects_delivered}/${r.objects_total}</td>
                      <td class="mono ${r.collisions > 0 ? "text-red" : "text-secondary"}">${r.collisions}</td>
                      <td class="mono">${r.completion_time_s ? `${r.completion_time_s}s` : "—"}</td>
                      <td class="mono">${r.energy_efficiency}%</td>
                    </tr>
                  `).join("")}
                </tbody>
              </table>
            </div>
          `}
        </div>
      </div>
    `;
  },

  renderHostPanel(app) {
    if (!app.user || app.user.role !== "host") {
      return `<div class="error-banner">Host administrator privileges are required to view this control panel.</div>`;
    }
    const ov = app.hostOverview;
    if (!ov) return `<div class="panel">Loading host dashboard...</div>`;
    const s = ov.settings || {};
    const rooms = ov.rooms || [];
    const finalInfo = ov.final_arena;
    const insp = app.hostInspection;
    const selectedFinal = app.uiState.finalArenaSelection || new Set();

    return `
      <div class="stack">
        <div class="grid-4">
          <div class="kpi"><div class="kpi-label">Registered Teams</div><div class="kpi-value">${ov.teams_count}</div><div class="kpi-sub">${ov.users_count} users</div></div>
          <div class="kpi"><div class="kpi-label">Active Track</div><div class="kpi-value kpi-md text-amber">${app.esc((s.track || "track_a").toUpperCase())}</div><div class="kpi-sub">${s.duration_s}s · Seed ${s.seed}</div></div>
          <div class="kpi"><div class="kpi-label">Running Rooms</div><div class="kpi-value text-green">${rooms.filter((r) => r.sim_status === "running").length}</div><div class="kpi-sub">Crashes: ${rooms.reduce((a, r) => a + (r.crashes || 0), 0)}</div></div>
          <div class="kpi"><div class="kpi-label">Final Arena</div><div class="kpi-value kpi-md">${finalInfo ? app.esc(finalInfo.status.toUpperCase()) : "STANDBY"}</div><div class="kpi-sub">${finalInfo ? `${finalInfo.participating_teams.length} team(s) loaded` : "Select teams below"}</div></div>
        </div>

        <div class="panel stack">
          <div class="panel-header">
            <span class="panel-title">Final Arena Control</span>
            <div class="row">
              <button type="button" class="btn btn-sm btn-primary" onclick="App.hostLoadFinalArena()">Load Selected Teams</button>
              <button type="button" class="btn btn-sm btn-success" onclick="App.hostFinalControl('start')">Start Final</button>
              <button type="button" class="btn btn-sm btn-amber" onclick="App.hostFinalControl('pause')">Pause</button>
              <button type="button" class="btn btn-sm btn-danger" onclick="App.hostFinalControl('stop')">Stop &amp; Record</button>
              <button type="button" class="btn btn-sm btn-outline" onclick="App.openFinalArenaSpectator()">Watch Arena</button>
            </div>
          </div>
          <div class="row" style="gap:8px">
            <span class="text-secondary text-sm">Select 1 or more teams:</span>
            ${rooms.map((r) => {
              const checked = selectedFinal.has(r.team.team_id);
              return `
                <label class="wiring-node checkbox-label">
                  <input type="checkbox" class="final-team-cb" value="${app.esc(r.team.team_id)}" ${checked ? "checked" : ""}
                         onchange="App.toggleFinalArenaTeam(this.value, this.checked)" />
                  ${app.esc(r.team.name)} (${r.drone_count})
                </label>
              `;
            }).join("") || `<span class="text-muted-sm">No teams registered yet.</span>`}
          </div>
        </div>

        <div class="panel stack">
          <div class="panel-header">
            <span class="panel-title">Team Rooms (${rooms.length})</span>
            <button type="button" class="btn btn-sm btn-outline" onclick="App.refreshHostOverview()">Refresh All</button>
          </div>
          ${rooms.length === 0 ? `<div class="text-muted-sm">No teams created yet.</div>` : `
            <div class="table-scroll">
              <table class="data-table">
                <thead><tr><th>Team</th><th>Members</th><th>Drones</th><th>Status</th><th>Time</th><th>Score</th><th>Controls</th></tr></thead>
                <tbody>
                  ${rooms.map((r) => `
                    <tr>
                      <td><strong>${app.esc(r.team.name)}</strong><div class="mono text-muted-xs">${app.esc(r.team.invite_code)}</div></td>
                      <td class="text-sm">${r.team.members.map((m) => app.esc(m.username)).join(", ")}</td>
                      <td class="mono">${r.drone_count}</td>
                      <td><span class="pill ${r.sim_status === "running" ? "pill-green" : r.sim_status === "error" ? "pill-red" : "pill-muted"}">${app.esc(String(r.sim_status || "inactive").toUpperCase())}</span></td>
                      <td class="mono">${(r.sim_time || 0).toFixed(1)}s</td>
                      <td class="mono text-green">${r.score ? Number(r.score.total_score).toFixed(1) : "—"}</td>
                      <td>
                        <div class="row" style="gap:4px">
                          <button type="button" class="btn btn-xs btn-success" title="Start simulation" aria-label="Start ${app.esc(r.team.name)}" data-host-ctrl="start" data-team-id="${app.esc(r.team.team_id)}">Start</button>
                          <button type="button" class="btn btn-xs btn-amber" title="Pause simulation" aria-label="Pause ${app.esc(r.team.name)}" data-host-ctrl="pause" data-team-id="${app.esc(r.team.team_id)}">Pause</button>
                          <button type="button" class="btn btn-xs btn-outline" title="Reset simulation" aria-label="Reset ${app.esc(r.team.name)}" data-host-ctrl="reset" data-team-id="${app.esc(r.team.team_id)}">Reset</button>
                          <button type="button" class="btn btn-xs btn-primary" data-host-inspect="${app.esc(r.team.team_id)}">Inspect</button>
                          <button type="button" class="btn btn-xs btn-outline" data-host-watch="${app.esc(r.team.team_id)}">Watch</button>
                        </div>
                      </td>
                    </tr>
                  `).join("")}
                </tbody>
              </table>
            </div>
          `}
        </div>

        ${insp ? `
          <div class="panel stack">
            <div class="panel-header">
              <span class="panel-title">Host Inspection — ${app.esc(insp.team.name)}</span>
              <button type="button" class="btn btn-sm btn-ghost" onclick="App.hostInspection=null; App.render()">Close</button>
            </div>
            <div class="grid-2">
              <div>
                ${insp.preview_b64 ? `<img src="data:image/jpeg;base64,${insp.preview_b64}" alt="Team preview" class="inspect-img" />` : ""}
                <div class="kpi-label" style="margin-top:8px">Ground Truth Targets (Host Only)</div>
                <pre class="log-console" style="max-height:140px">${app.esc(JSON.stringify(insp.telemetry.host_ground_truth || {}, null, 2))}</pre>
              </div>
              <div>
                <div class="kpi-label">Configured Drones</div>
                <pre class="log-console" style="max-height:240px">${app.esc(JSON.stringify(insp.drones.map((d) => ({ id: d.drone_id, frame: d.config.frame_id, motor: d.config.motor_id, bat: d.config.battery_id, gripper: d.config.gripper_id, sensors: d.config.sensors.map((x) => x.sensor_id) })), null, 2))}</pre>
              </div>
            </div>
          </div>
        ` : ""}

        <div class="grid-2">
          <div class="panel stack">
            <div class="panel-header">
              <span class="panel-title">Competition Settings</span>
              <button type="button" class="btn btn-sm btn-danger" onclick="App.hostResetLeaderboard()">Reset Leaderboard</button>
            </div>
            <div class="grid-2" style="gap:8px">
              <div><label class="field-label" for="hs-track">Track</label>
                <select id="hs-track" class="input">
                  <option value="track_a" ${s.track === "track_a" ? "selected" : ""}>Track A: Hoop Navigation</option>
                  <option value="track_b" ${s.track === "track_b" ? "selected" : ""}>Track B: Object Retrieval</option>
                </select>
              </div>
              <div><label class="field-label" for="hs-duration">Duration (s)</label><input id="hs-duration" type="number" class="input mono" value="${s.duration_s}" /></div>
              <div><label class="field-label" for="hs-seed">Randomization Seed</label><input id="hs-seed" type="number" class="input mono" value="${s.seed}" /></div>
              <div><label class="field-label" for="hs-clutter">Obstacle Density (0–1)</label><input id="hs-clutter" type="number" step="0.1" class="input mono" value="${s.obstacle_density}" /></div>
              <div><label class="field-label" for="hs-hoops">Track A: Hoops</label><input id="hs-hoops" type="number" class="input mono" value="${s.num_hoops}" /></div>
              <div><label class="field-label" for="hs-hoop-d">Track A: Hoop Dia (m)</label><input id="hs-hoop-d" type="number" step="0.05" class="input mono" value="${s.hoop_diameter_m}" /></div>
              <div><label class="field-label" for="hs-objs">Track B: Objects</label><input id="hs-objs" type="number" class="input mono" value="${s.num_objects}" /></div>
              <div><label class="field-label" for="hs-dz">Track B: Drop Zones</label><input id="hs-dz" type="number" class="input mono" value="${s.num_drop_zones}" /></div>
              <div><label class="field-label" for="hs-maxw">Max Weight (kg)</label><input id="hs-maxw" type="number" step="0.2" class="input mono" value="${s.max_drone_weight_kg}" /></div>
              <div><label class="field-label" for="hs-maxf">Max Frame (inch)</label><input id="hs-maxf" type="number" class="input mono" value="${s.max_frame_size_inch}" /></div>
              <div><label class="field-label" for="hs-rank">Ranking Formula</label>
                <select id="hs-rank" class="input">
                  <option value="score_primary" ${s.ranking_formula === "score_primary" ? "selected" : ""}>Score Primary</option>
                  <option value="time_weighted" ${s.ranking_formula === "time_weighted" ? "selected" : ""}>Time Weighted</option>
                  <option value="efficiency_weighted" ${s.ranking_formula === "efficiency_weighted" ? "selected" : ""}>Energy Efficiency</option>
                </select>
              </div>
              <div><label class="field-label">Lab Length &times; Width (m)</label>
                <div class="row" style="gap:4px">
                  <input id="hs-lx" type="number" aria-label="Lab length" class="input mono" style="width:48%" value="${s.lab_length_x}" />
                  <input id="hs-wy" type="number" aria-label="Lab width" class="input mono" style="width:48%" value="${s.lab_width_y}" />
                </div>
              </div>
            </div>
            <button type="button" class="btn btn-primary" onclick="App.hostSaveSettings()">Apply Settings</button>
          </div>

          <div class="panel stack">
            <div class="panel-header"><span class="panel-title">Audit Log</span><span class="pill pill-muted">${(ov.audit_logs || []).length} events</span></div>
            <div class="log-console" style="max-height:360px">
              ${(ov.audit_logs || []).map((l) => `
                <div><span class="text-muted-xs">${new Date(l.timestamp * 1000).toLocaleTimeString()}</span> <strong class="text-cyan">${app.esc(l.actor)}</strong> [${app.esc(l.action)}] ${app.esc(l.detail)}</div>
              `).join("")}
            </div>
          </div>
        </div>
      </div>
    `;
  },
};
