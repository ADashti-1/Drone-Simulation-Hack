/* Live Leaderboard & Host-Only Administrative Control Panel */
window.ViewsHost = {
  renderLeaderboard(app) {
    const rows = app.leaderboard || [];
    const fTrack = app.uiState.lbTrack || "all";
    const fMode = app.uiState.lbMode || "team";
    const fFinal = !!app.uiState.lbFinalOnly;

    const top3 = rows.slice(0, 3);
    return `
      <div class="stack">
        <div class="glass-panel row-between">
          <div class="row">
            <span class="panel-title">Filter:</span>
            ${[["all", "All Tracks"], ["track_a", "Track A (Hoops)"], ["track_b", "Track B (Retrieval)"]].map(([k, l]) => `
              <button class="btn btn-sm ${fTrack === k ? "btn-primary" : "btn-outline"}" onclick="App.setLeaderboardFilter('${k}', null, null)">${l}</button>
            `).join("")}
            <span style="color:var(--border-strong)">|</span>
            ${[["team", "Team Rankings"], ["individual", "Individual"], ["overall", "Overall Combined"]].map(([k, l]) => `
              <button class="btn btn-sm ${fMode === k ? "btn-primary" : "btn-outline"}" onclick="App.setLeaderboardFilter(null, '${k}', null)">${l}</button>
            `).join("")}
          </div>
          <div class="row">
            <label style="font-size:12px;color:var(--text-secondary);display:flex;align-items:center;gap:6px;cursor:pointer">
              <input type="checkbox" ${fFinal ? "checked" : ""} onchange="App.setLeaderboardFilter(null, null, this.checked)" /> Main Final Arena Only
            </label>
            <button class="btn btn-sm btn-outline" onclick="App.refreshLeaderboard()">↻ Refresh</button>
          </div>
        </div>

        ${top3.length > 0 ? `
          <div class="grid-3">
            ${top3.map((r, i) => `
              <div class="glass-panel" style="border-top:3px solid ${i === 0 ? "#f59e0b" : i === 1 ? "#94a3b8" : "#b45309"}">
                <div class="row-between">
                  <span class="mono" style="font-size:12px;color:var(--text-muted)">RANK #${r.rank}</span>
                  <span class="pill ${r.track === "track_b" ? "pill-amber" : "pill-cyan"}">${r.track.toUpperCase()}</span>
                </div>
                <div style="font-size:17px;font-weight:700;margin:6px 0 2px">${app.esc(fMode === "individual" ? (r.username || r.team_name) : r.team_name)}</div>
                <div class="mono" style="font-size:22px;color:var(--accent-green);font-weight:700">${Number(r.score).toFixed(1)} pts</div>
                <div class="mono" style="font-size:11px;color:var(--text-secondary);margin-top:4px">
                  Hoops: ${r.hoops_completed} · Pickups: ${r.objects_picked_up} · Delivered: ${r.objects_delivered} · Coll: ${r.collisions}
                </div>
              </div>
            `).join("")}
          </div>
        ` : ""}

        <div class="glass-panel">
          <div class="panel-header"><span class="panel-title">Persistent Competition Results</span><span class="pill pill-muted">${rows.length} Entries</span></div>
          ${rows.length === 0 ? `<div style="color:var(--text-muted);padding:16px 0">No recorded results match the selected filter.</div>` : `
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
                    <td><span class="pill ${r.track === "track_b" ? "pill-amber" : "pill-cyan"}">${r.track.toUpperCase()}</span></td>
                    <td class="mono" style="color:var(--accent-green);font-weight:700">${Number(r.score).toFixed(1)}</td>
                    <td class="mono">${r.hoops_completed}/${r.hoops_total}</td>
                    <td class="mono">${r.objects_discovered}</td>
                    <td class="mono">${r.objects_picked_up}</td>
                    <td class="mono">${r.objects_delivered}/${r.objects_total}</td>
                    <td class="mono" style="color:${r.collisions > 0 ? "var(--accent-red)" : "var(--text-secondary)"}">${r.collisions}</td>
                    <td class="mono">${r.completion_time_s ? `${r.completion_time_s}s` : "—"}</td>
                    <td class="mono">${r.energy_efficiency}%</td>
                  </tr>
                `).join("")}
              </tbody>
            </table>
          `}
        </div>
      </div>
    `;
  },

  renderHostPanel(app) {
    if (!app.user || app.user.role !== "host") {
      return `<div class="error-banner">Host Administrator privileges are required to view this control panel.</div>`;
    }
    const ov = app.hostOverview;
    if (!ov) return `<div class="glass-panel">Loading host dashboard...</div>`;
    const s = ov.settings || {};
    const rooms = ov.rooms || [];
    const finalInfo = ov.final_arena;
    const insp = app.hostInspection;

    return `
      <div class="stack">
        <!-- Top Host KPIs -->
        <div class="grid-4">
          <div class="kpi"><div class="kpi-label">Registered Teams</div><div class="kpi-value">${ov.teams_count}</div><div class="kpi-sub">${ov.users_count} total users</div></div>
          <div class="kpi"><div class="kpi-label">Active Track</div><div class="kpi-value" style="font-size:16px;color:var(--accent-amber)">${(s.track || "track_a").toUpperCase()}</div><div class="kpi-sub">Duration ${s.duration_s}s · Seed ${s.seed}</div></div>
          <div class="kpi"><div class="kpi-label">Running Rooms</div><div class="kpi-value" style="color:var(--accent-green)">${rooms.filter((r) => r.sim_status === "running").length}</div><div class="kpi-sub">Crashes: ${rooms.reduce((a, r) => a + (r.crashes || 0), 0)}</div></div>
          <div class="kpi"><div class="kpi-label">Main Final Arena</div><div class="kpi-value" style="font-size:16px">${finalInfo ? finalInfo.status.toUpperCase() : "STANDBY"}</div><div class="kpi-sub">${finalInfo ? `${finalInfo.participating_teams.length} team(s) loaded` : "Select teams below"}</div></div>
        </div>

        <!-- Main Competition Final Testing Laboratory -->
        <div class="glass-panel stack">
          <div class="panel-header">
            <span class="panel-title">Main Competition Final Testing Laboratory</span>
            <div class="row">
              <button class="btn btn-sm btn-primary" onclick="App.hostLoadFinalArena()">Load Selected Teams</button>
              <button class="btn btn-sm btn-success" onclick="App.hostFinalControl('start')">▶ Start Final</button>
              <button class="btn btn-sm btn-amber" onclick="App.hostFinalControl('pause')">❚❚ Pause</button>
              <button class="btn btn-sm btn-danger" onclick="App.hostFinalControl('stop')">■ Stop &amp; Record</button>
              <button class="btn btn-sm btn-outline" onclick="App.openFinalArenaSpectator()">Open Live Arena View</button>
            </div>
          </div>
          <div class="row" style="gap:10px">
            <span style="font-size:12px;color:var(--text-secondary)">Select 1 team (demo/sequential) or multiple teams (simultaneous competition):</span>
            ${rooms.map((r) => `
              <label class="wiring-node" style="cursor:pointer">
                <input type="checkbox" class="final-team-cb" value="${r.team.team_id}" />
                ${app.esc(r.team.name)} (${r.drone_count} drones)
              </label>
            `).join("") || `<span style="color:var(--text-muted)">No teams registered yet.</span>`}
          </div>
        </div>

        <!-- Multi-Team Live Monitoring Grid -->
        <div class="glass-panel stack">
          <div class="panel-header">
            <span class="panel-title">All Team Rooms &amp; Active Simulations</span>
            <button class="btn btn-sm btn-outline" onclick="App.refreshHostOverview()">↻ Refresh All</button>
          </div>
          ${rooms.length === 0 ? `<div style="color:var(--text-muted)">No teams created yet.</div>` : `
            <table class="data-table">
              <thead><tr><th>Team</th><th>Members</th><th>Drones</th><th>Status</th><th>Time</th><th>Score</th><th>Controls</th></tr></thead>
              <tbody>
                ${rooms.map((r) => `
                  <tr>
                    <td><strong>${app.esc(r.team.name)}</strong><div class="mono" style="font-size:10.5px;color:var(--text-muted)">${r.team.invite_code}</div></td>
                    <td style="font-size:12px">${r.team.members.map((m) => app.esc(m.username)).join(", ")}</td>
                    <td class="mono">${r.drone_count}</td>
                    <td><span class="pill ${r.sim_status === "running" ? "pill-green" : r.sim_status === "error" ? "pill-red" : "pill-muted"}">${r.sim_status.toUpperCase()}</span></td>
                    <td class="mono">${(r.sim_time || 0).toFixed(1)}s</td>
                    <td class="mono" style="color:var(--accent-green)">${r.score ? Number(r.score.total_score).toFixed(1) : "—"}</td>
                    <td>
                      <div class="row" style="gap:4px">
                        <button class="btn btn-sm btn-success" onclick="App.hostRoomControl('${r.team.team_id}','start')">▶</button>
                        <button class="btn btn-sm btn-amber" onclick="App.hostRoomControl('${r.team.team_id}','pause')">❚❚</button>
                        <button class="btn btn-sm btn-outline" onclick="App.hostRoomControl('${r.team.team_id}','reset')">↺</button>
                        <button class="btn btn-sm btn-primary" onclick="App.hostInspectTeam('${r.team.team_id}')">Inspect</button>
                        <button class="btn btn-sm btn-outline" onclick="App.hostWatchRoom('${r.team.team_id}')">Live 3D</button>
                      </div>
                    </td>
                  </tr>
                `).join("")}
              </tbody>
            </table>
          `}
        </div>

        ${insp ? `
          <div class="glass-panel stack">
            <div class="panel-header">
              <span class="panel-title">Host Privileged Inspection — ${app.esc(insp.team.name)}</span>
              <button class="btn btn-sm btn-ghost" onclick="App.hostInspection=null; App.render()">Close</button>
            </div>
            <div class="grid-2">
              <div>
                ${insp.preview_b64 ? `<img src="data:image/jpeg;base64,${insp.preview_b64}" style="width:100%;border-radius:4px;border:1px solid var(--border)" />` : ""}
                <div class="kpi-label" style="margin-top:8px">Ground Truth Targets (Host-Only)</div>
                <pre class="log-console" style="max-height:140px">${app.esc(JSON.stringify(insp.telemetry.host_ground_truth || {}, null, 2))}</pre>
              </div>
              <div>
                <div class="kpi-label">Configured Drones &amp; Telemetry</div>
                <pre class="log-console" style="max-height:240px">${app.esc(JSON.stringify(insp.drones.map((d) => ({ id: d.drone_id, frame: d.config.frame_id, motor: d.config.motor_id, bat: d.config.battery_id, gripper: d.config.gripper_id, sensors: d.config.sensors.map((x) => x.sensor_id) })), null, 2))}</pre>
              </div>
            </div>
          </div>
        ` : ""}

        <!-- No-Code Competition Configuration Editor + Audit Logs -->
        <div class="grid-2">
          <div class="glass-panel stack">
            <div class="panel-header">
              <span class="panel-title">Competition Settings (Live Host Config)</span>
              <button class="btn btn-sm btn-danger" onclick="App.hostResetLeaderboard()">Reset Leaderboard</button>
            </div>
            <div class="grid-2" style="gap:8px">
              <div><label class="field-label">Competition Track</label>
                <select id="hs-track" class="input">
                  <option value="track_a" ${s.track === "track_a" ? "selected" : ""}>Track A: Hoop Navigation</option>
                  <option value="track_b" ${s.track === "track_b" ? "selected" : ""}>Track B: Object Retrieval</option>
                </select>
              </div>
              <div><label class="field-label">Duration (seconds)</label><input id="hs-duration" type="number" class="input mono" value="${s.duration_s}" /></div>
              <div><label class="field-label">Randomization Seed</label><input id="hs-seed" type="number" class="input mono" value="${s.seed}" /></div>
              <div><label class="field-label">Obstacle Density (0–1)</label><input id="hs-clutter" type="number" step="0.1" class="input mono" value="${s.obstacle_density}" /></div>
              <div><label class="field-label">Track A: Number of Hoops</label><input id="hs-hoops" type="number" class="input mono" value="${s.num_hoops}" /></div>
              <div><label class="field-label">Track A: Hoop Diameter (m)</label><input id="hs-hoop-d" type="number" step="0.05" class="input mono" value="${s.hoop_diameter_m}" /></div>
              <div><label class="field-label">Track B: Number of Objects</label><input id="hs-objs" type="number" class="input mono" value="${s.num_objects}" /></div>
              <div><label class="field-label">Track B: Drop Zones</label><input id="hs-dz" type="number" class="input mono" value="${s.num_drop_zones}" /></div>
              <div><label class="field-label">Max Drone Weight (kg)</label><input id="hs-maxw" type="number" step="0.2" class="input mono" value="${s.max_drone_weight_kg}" /></div>
              <div><label class="field-label">Max Frame Size (inch)</label><input id="hs-maxf" type="number" class="input mono" value="${s.max_frame_size_inch}" /></div>
              <div><label class="field-label">Ranking Formula</label>
                <select id="hs-rank" class="input">
                  <option value="score_primary" ${s.ranking_formula === "score_primary" ? "selected" : ""}>Score Primary</option>
                  <option value="time_weighted" ${s.ranking_formula === "time_weighted" ? "selected" : ""}>Time Weighted</option>
                  <option value="efficiency_weighted" ${s.ranking_formula === "efficiency_weighted" ? "selected" : ""}>Energy Efficiency Weighted</option>
                </select>
              </div>
              <div><label class="field-label">Lab Length × Width (m)</label>
                <div class="row" style="gap:4px">
                  <input id="hs-lx" type="number" class="input mono" style="width:48%" value="${s.lab_length_x}" />
                  <input id="hs-wy" type="number" class="input mono" style="width:48%" value="${s.lab_width_y}" />
                </div>
              </div>
            </div>
            <button class="btn btn-primary" onclick="App.hostSaveSettings()">Apply Competition Settings</button>
          </div>

          <div class="glass-panel stack">
            <div class="panel-header"><span class="panel-title">Competition Audit Log</span><span class="pill pill-muted">Integrity Trail</span></div>
            <div class="log-console" style="max-height:360px">
              ${(ov.audit_logs || []).map((l) => `
                <div><span style="color:var(--text-muted)">${new Date(l.timestamp * 1000).toLocaleTimeString()}</span> <strong style="color:var(--accent-cyan)">${app.esc(l.actor)}</strong> [${app.esc(l.action)}] ${app.esc(l.detail)}</div>
              `).join("")}
            </div>
          </div>
        </div>
      </div>
    `;
  },
};
