/* Leaderboard & Host Panel Views */
window.ViewsHost = {
  renderLeaderboard(app) {
    const rows = app.leaderboard || [];
    const fTrack = app.uiState.lbTrack || "all";
    const fMode = app.uiState.lbMode || "team";
    const fFinal = !!app.uiState.lbFinalOnly;
    const top3 = rows.slice(0, 3);

    return `
      <div class="stack">
        <div class="panel panel-compact row-between">
          <div class="row">
            <span class="meta-text">Filter</span>
            ${[["all", "All tracks"], ["track_a", "Track A"], ["track_b", "Track B"]].map(([k, l]) => `
              <button type="button" class="btn btn-sm ${fTrack === k ? "btn-active" : "btn-outline"}" onclick="App.setLeaderboardFilter('${k}', null, null)">${l}</button>
            `).join("")}
            <span class="toolbar-sep" aria-hidden="true"></span>
            ${[["team", "Teams"], ["individual", "Individual"], ["overall", "Combined"]].map(([k, l]) => `
              <button type="button" class="btn btn-sm ${fMode === k ? "btn-active" : "btn-outline"}" onclick="App.setLeaderboardFilter(null, '${k}', null)">${l}</button>
            `).join("")}
          </div>
          <div class="row">
            <label class="checkbox-label">
              <input type="checkbox" ${fFinal ? "checked" : ""} onchange="App.setLeaderboardFilter(null, null, this.checked)" /> Final arena only
            </label>
            <button type="button" class="btn btn-sm btn-outline" onclick="App.refreshLeaderboardAndRender()">Refresh</button>
          </div>
        </div>

        ${top3.length > 0 ? `
          <div class="grid-3">
            ${top3.map((r, i) => `
              <div class="panel podium-card podium-${i + 1}">
                <div class="row-between">
                  <span class="meta-text">Rank #${r.rank}</span>
                  <span class="status-indicator">
                    <span class="status-dot ${r.track === "track_b" ? "dot-amber" : "dot-accent"}"></span>
                    <span>${app.esc(app.formatTrack(r.track, true))}</span>
                  </span>
                </div>
                <div class="podium-name">${app.esc(fMode === "individual" ? (r.username || r.team_name) : r.team_name)}</div>
                <div class="mono podium-score text-green">${Number(r.score).toFixed(1)} pts</div>
                <div class="meta-text mt-1">
                  Hoops ${r.hoops_completed} · Pickups ${r.objects_picked_up} · Delivered ${r.objects_delivered} · Collisions ${r.collisions}
                </div>
              </div>
            `).join("")}
          </div>
        ` : ""}

        <div class="panel">
          <div class="panel-header">
            <span class="panel-title">Competition results</span>
            <span class="meta-text">${app.plural(rows.length, "entry", "entries")}</span>
          </div>
          ${rows.length === 0 ? `<div class="empty-state">No recorded results match the selected filter</div>` : `
            <div class="table-scroll">
              <table class="data-table">
                <thead>
                  <tr>
                    <th class="num-col">Rank</th>
                    <th>${fMode === "individual" ? "Participant" : "Team"}</th>
                    <th>Track</th>
                    <th class="num-col">Score</th>
                    <th class="num-col">Hoops</th>
                    <th class="num-col">Discovered</th>
                    <th class="num-col">Pickups</th>
                    <th class="num-col">Delivered</th>
                    <th class="num-col">Collisions</th>
                    <th class="num-col">Time</th>
                    <th class="num-col">Efficiency</th>
                  </tr>
                </thead>
                <tbody>
                  ${rows.map((r) => `
                    <tr>
                      <td class="mono num-col">#${r.rank}</td>
                      <td>
                        <strong>${app.esc(fMode === "individual" ? (r.username || r.team_name) : r.team_name)}</strong>
                        ${r.is_final_arena ? `<span class="pill pill-amber">Final</span>` : ""}
                      </td>
                      <td>
                        <span class="status-indicator">
                          <span class="status-dot ${r.track === "track_b" ? "dot-amber" : "dot-accent"}"></span>
                          <span>${app.esc(app.formatTrack(r.track, true))}</span>
                        </span>
                      </td>
                      <td class="mono num-col text-green">${Number(r.score).toFixed(1)}</td>
                      <td class="mono num-col">${r.hoops_completed}/${r.hoops_total}</td>
                      <td class="mono num-col">${r.objects_discovered}</td>
                      <td class="mono num-col">${r.objects_picked_up}</td>
                      <td class="mono num-col">${r.objects_delivered}/${r.objects_total}</td>
                      <td class="mono num-col ${r.collisions > 0 ? "text-red" : "text-secondary"}">${r.collisions}</td>
                      <td class="mono num-col">${r.completion_time_s ? `${r.completion_time_s} s` : "—"}</td>
                      <td class="mono num-col">${r.energy_efficiency}%</td>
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
      return `<div class="error-banner">Host administrator privileges are required to view this panel</div>`;
    }
    const ov = app.hostOverview;
    if (!ov) return `<div class="panel">Loading host dashboard...</div>`;
    const s = ov.settings || {};
    const rooms = ov.rooms || [];
    const finalInfo = ov.final_arena;
    const selectedFinal = app.uiState.finalArenaSelection || new Set();
    const errTotal = rooms.reduce((a, r) => a + (r.active_errors || 0), 0);
    const readyCount = rooms.filter((r) => r.team && r.team.ready_for_final).length;
    const frozen = Boolean(s.submissions_locked);

    return `
      <div class="stack">
        <!-- KPI Summary Strip (patched live by HostMonitor) -->
        <div class="grid-4">
          <div class="kpi">
            <div class="kpi-label">Registered teams</div>
            <div id="host-kpi-teams" class="kpi-value">${ov.teams_count}</div>
            <div id="host-kpi-users" class="kpi-sub">${app.plural(ov.users_count, "user")} · ${readyCount} ready</div>
          </div>
          <div class="kpi">
            <div class="kpi-label">Active track</div>
            <div class="kpi-value kpi-md ${s.track === "track_b" ? "text-amber" : "text-cyan"}">${app.esc(app.formatTrack(s.track))}</div>
            <div class="kpi-sub mono">${s.duration_s} s · Seed ${s.seed}</div>
          </div>
          <div class="kpi">
            <div class="kpi-label">Running rooms</div>
            <div id="host-kpi-running" class="kpi-value text-green">${rooms.filter((r) => r.sim_status === "running").length}</div>
            <div id="host-kpi-crashes" class="kpi-sub">Crashes ${rooms.reduce((a, r) => a + (r.crashes || 0), 0)} · Errors ${errTotal}</div>
          </div>
          <div class="kpi">
            <div class="kpi-label">Final arena</div>
            <div id="host-kpi-final" class="kpi-value kpi-md">${finalInfo ? app.esc(app.formatStatus(finalInfo.status)) : "Standby"}</div>
            <div id="host-kpi-final-sub" class="kpi-sub">${finalInfo ? `${app.plural(finalInfo.participating_teams.length, "team")} loaded` : "Select teams below"}</div>
          </div>
        </div>

        <!-- Live Multi-Team Lab Wall -->
        <div class="panel stack-sm">
          <div class="panel-header">
            <div class="row">
              <span class="panel-title">Live team labs</span>
              <span id="host-wall-count" class="meta-text">${app.plural(rooms.length, "team")}</span>
              <span class="toolbar-sep" aria-hidden="true"></span>
              <span id="host-live-status" class="status-indicator">
                <span class="status-dot dot-accent"></span>
                <span class="mono">Connecting</span>
              </span>
            </div>
            <div class="row">
              <div class="row-tight">
                <button type="button" class="btn btn-xs btn-active" data-host-filter="all" aria-pressed="true" onclick="HostMonitor.setFilter('all')">All</button>
                <button type="button" class="btn btn-xs btn-outline" data-host-filter="running" aria-pressed="false" onclick="HostMonitor.setFilter('running')">Running</button>
                <button type="button" class="btn btn-xs btn-outline" data-host-filter="ready" aria-pressed="false" onclick="HostMonitor.setFilter('ready')">Ready</button>
                <button type="button" class="btn btn-xs btn-outline" data-host-filter="errors" aria-pressed="false" onclick="HostMonitor.setFilter('errors')">Errors</button>
              </div>
              <span class="toolbar-sep" aria-hidden="true"></span>
              <div class="row-tight">
                <button type="button" class="btn btn-xs btn-active" data-host-thumb-view="third_person" aria-pressed="true" onclick="HostMonitor.setThumbView('third_person')">3rd-person</button>
                <button type="button" class="btn btn-xs btn-outline" data-host-thumb-view="top_down" aria-pressed="false" onclick="HostMonitor.setThumbView('top_down')">Top-down</button>
              </div>
              <span class="toolbar-sep" aria-hidden="true"></span>
              <button id="host-pause-feed-btn" type="button" class="btn btn-xs btn-outline" onclick="HostMonitor.togglePause()">Pause feed</button>
              <button type="button" class="btn btn-xs btn-outline" onclick="HostMonitor.refreshNow()">Refresh</button>
            </div>
          </div>
          <div id="host-lab-wall" class="host-lab-wall">
            <div class="text-muted-sm">Loading live team labs...</div>
          </div>
        </div>

        <!-- Live Team Overseer Drawer (Live Lab Feed + Live CodeMirror 5 Python Code Viewer) -->
        <div id="host-overseer-drawer" class="panel stack-sm hidden"></div>

        <!-- Final Arena Control -->
        <div class="panel stack-sm">
          <div class="panel-header">
            <div class="row">
              <span class="panel-title">Final arena control</span>
              <span id="host-ready-summary" class="meta-text">${readyCount} / ${rooms.length} ready</span>
              <span class="toolbar-sep" aria-hidden="true"></span>
              <span id="host-freeze-indicator" class="status-indicator">
                <span class="status-dot ${frozen ? "dot-amber" : "dot-green"}"></span>
                <span>${frozen ? "Submissions frozen" : "Submissions open"}</span>
              </span>
            </div>
            <div class="row">
              <button id="host-freeze-btn" type="button" class="btn btn-sm ${frozen ? "btn-danger" : "btn-outline"}" onclick="App.hostToggleGlobalFreeze()">${frozen ? "Unfreeze all" : "Freeze all"}</button>
              <button id="host-select-ready-btn" type="button" class="btn btn-sm btn-outline" onclick="App.hostSelectAllReadyTeams()">Select ready</button>
              <span class="toolbar-sep" aria-hidden="true"></span>
              <button type="button" class="btn btn-sm btn-primary" onclick="App.hostLoadFinalArena()">Load selected teams</button>
              <button type="button" class="btn btn-sm btn-secondary" onclick="App.hostFinalControl('start')">Start final</button>
              <button type="button" class="btn btn-sm btn-outline" onclick="App.hostFinalControl('pause')">Pause</button>
              <button type="button" class="btn btn-sm btn-danger" onclick="App.hostFinalControl('stop')">Stop &amp; record</button>
              <button type="button" class="btn btn-sm btn-outline" onclick="App.openFinalArenaSpectator()">Watch arena</button>
            </div>
          </div>
          <div id="host-final-team-list" class="row">
            <span class="text-secondary text-sm">Select 1 or more teams</span>
            ${rooms.map((r) => {
              const checked = selectedFinal.has(r.team.team_id);
              const isReady = Boolean(r.team && r.team.ready_for_final);
              return `
                <label class="wiring-node checkbox-label">
                  <input type="checkbox" class="final-team-cb" value="${app.esc(r.team.team_id)}" ${checked ? "checked" : ""}
                         onchange="App.toggleFinalArenaTeam(this.value, this.checked)" />
                  <span class="status-dot ${isReady ? "dot-green" : "dot-muted"}" title="${isReady ? "Ready for Final" : "Not submitted"}"></span>
                  ${app.esc(r.team.name)} (${r.drone_count})${isReady ? " · Ready" : ""}
                </label>
              `;
            }).join("") || `<span class="text-muted-sm">No teams registered yet</span>`}
          </div>
        </div>

        <!-- Team Rooms Summary Table (updated live in place) -->
        <div class="panel stack-sm">
          <div class="panel-header">
            <div class="row">
              <span class="panel-title">Team rooms</span>
              <span id="host-rooms-count" class="meta-text">${app.plural(rooms.length, "room")}</span>
            </div>
            <button type="button" class="btn btn-sm btn-outline" onclick="HostMonitor.refreshNow()">Refresh all</button>
          </div>
          <div id="host-rooms-empty" class="text-muted-sm ${rooms.length ? "hidden" : ""}">No teams created yet</div>
          <div id="host-rooms-table-wrap" class="table-scroll ${rooms.length ? "" : "hidden"}">
            <table class="data-table">
              <thead>
                <tr>
                  <th>Team</th>
                  <th>Members</th>
                  <th class="num-col">Drones</th>
                  <th class="num-col">Code</th>
                  <th>Submission</th>
                  <th>Status</th>
                  <th class="num-col">Time</th>
                  <th class="num-col">Score</th>
                  <th>Controls</th>
                </tr>
              </thead>
              <tbody id="host-rooms-tbody"></tbody>
            </table>
          </div>
        </div>

        <div class="grid-2">
          <div class="panel stack-sm">
            <div class="panel-header">
              <span class="panel-title">Competition settings</span>
              <button type="button" class="btn btn-sm btn-danger" onclick="App.hostResetLeaderboard()">Reset leaderboard</button>
            </div>
            <div class="grid-2-tight">
              <div>
                <label class="field-label field-label-inline" for="hs-track">Track</label>
                <select id="hs-track" class="input mt-1">
                  <option value="track_a" ${s.track === "track_a" ? "selected" : ""}>Track A · Hoop navigation</option>
                  <option value="track_b" ${s.track === "track_b" ? "selected" : ""}>Track B · Object retrieval</option>
                </select>
              </div>
              <div><label class="field-label field-label-inline" for="hs-duration">Duration (s)</label><input id="hs-duration" type="number" class="input mono mt-1" value="${s.duration_s}" /></div>
              <div><label class="field-label" for="hs-seed">Randomization seed</label><input id="hs-seed" type="number" class="input mono" value="${s.seed}" /></div>
              <div><label class="field-label" for="hs-clutter">Obstacle density (0–1)</label><input id="hs-clutter" type="number" step="0.1" class="input mono" value="${s.obstacle_density}" /></div>
              <div><label class="field-label" for="hs-hoops">Track A · Hoops</label><input id="hs-hoops" type="number" class="input mono" value="${s.num_hoops}" /></div>
              <div><label class="field-label" for="hs-hoop-d">Track A · Hoop diameter (m)</label><input id="hs-hoop-d" type="number" step="0.05" class="input mono" value="${s.hoop_diameter_m}" /></div>
              <div><label class="field-label" for="hs-objs">Track B · Objects</label><input id="hs-objs" type="number" class="input mono" value="${s.num_objects}" /></div>
              <div><label class="field-label" for="hs-dz">Track B · Drop zones</label><input id="hs-dz" type="number" class="input mono" value="${s.num_drop_zones}" /></div>
              <div><label class="field-label" for="hs-maxw">Max weight (kg)</label><input id="hs-maxw" type="number" step="0.2" class="input mono" value="${s.max_drone_weight_kg}" /></div>
              <div><label class="field-label" for="hs-maxf">Max frame (inch)</label><input id="hs-maxf" type="number" class="input mono" value="${s.max_frame_size_inch}" /></div>
              <div>
                <label class="field-label" for="hs-rank">Ranking formula</label>
                <select id="hs-rank" class="input">
                  <option value="score_primary" ${s.ranking_formula === "score_primary" ? "selected" : ""}>Score primary</option>
                  <option value="time_weighted" ${s.ranking_formula === "time_weighted" ? "selected" : ""}>Time weighted</option>
                  <option value="efficiency_weighted" ${s.ranking_formula === "efficiency_weighted" ? "selected" : ""}>Energy efficiency</option>
                </select>
              </div>
              <div>
                <label class="field-label">Lab length &times; width (m)</label>
                <div class="grid-2-tight">
                  <input id="hs-lx" type="number" aria-label="Lab length" class="input mono" value="${s.lab_length_x}" />
                  <input id="hs-wy" type="number" aria-label="Lab width" class="input mono" value="${s.lab_width_y}" />
                </div>
              </div>
            </div>
            <button type="button" class="btn btn-primary mt-2" onclick="App.hostSaveSettings()">Apply settings</button>
          </div>

          <div class="panel stack-sm">
            <div class="panel-header">
              <span class="panel-title">Audit log</span>
              <span id="host-audit-count" class="meta-text">${app.plural((ov.audit_logs || []).length, "event")}</span>
            </div>
            <div id="host-audit-log" class="log-console log-console-xl">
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
