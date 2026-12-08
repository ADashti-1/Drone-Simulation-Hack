/* Drone Builder (3D Preview + Wiring + Config Assistant) & Sensor Configuration Views */
window.ViewsBuilder = {
  renderBuilder(app) {
    const cat = app.catalog;
    const cfg = app.editingDrone;
    if (!cat || !cfg) return `<div class="glass-panel">Create or join a team in Team Room first to build drones.</div>`;

    const rep = app.editingValidation || {};
    const specs = rep.specs || null;
    const errors = rep.errors || [];
    const warnings = rep.warnings || [];
    const drones = app.teamDrones || [];

    const selectOpt = (list, current, includeNone = false) => {
      let html = includeNone ? `<option value="" ${!current ? "selected" : ""}>— None —</option>` : "";
      html += list.map((item) => `<option value="${item.id}" ${item.id === current ? "selected" : ""}>${app.esc(item.name)}</option>`).join("");
      return html;
    };

    const sensors = cfg.sensors || [];
    const wiring = cfg.wiring || [];

    return `
      <div class="stack">
        <div class="glass-panel row-between">
          <div class="row">
            <span class="panel-title">Editing Drone:</span>
            <select class="input" style="width:210px" onchange="App.selectEditingDrone(this.value)">
              ${drones.map((d) => `<option value="${d.drone_id}" ${d.drone_id === cfg.drone_id ? "selected" : ""}>${app.esc(d.config.name)} (${d.drone_id})</option>`).join("")}
            </select>
            <input class="input" style="width:185px" value="${app.esc(cfg.name)}" placeholder="Drone Name" onchange="App.updateBuilderField('name', this.value)" />
            <input type="color" value="${cfg.color_hex || "#00d4ff"}" style="height:32px;width:40px;background:none;border:1px solid var(--border-strong);border-radius:4px" onchange="App.updateBuilderField('color_hex', this.value)" />
          </div>
          <div class="row">
            <button class="btn btn-sm btn-outline" onclick="App.loadPreset('track_a')">5" Track A Preset</button>
            <button class="btn btn-sm btn-outline" onclick="App.loadPreset('track_b')">7" Track B Gripper</button>
            <button class="btn btn-sm btn-outline" onclick="App.loadPreset('micro')">3" Micro</button>
            <button class="btn btn-sm btn-primary" onclick="App.saveCurrentDrone()">Save Drone Build</button>
          </div>
        </div>

        <div class="grid-builder">
          <!-- Column 1: Modular Component Selection & Offsets -->
          <div class="glass-panel stack">
            <div class="panel-header">
              <span class="panel-title">Airframe &amp; Propulsion</span>
              <span class="pill ${rep.valid ? "pill-green" : "pill-red"}">${rep.valid ? "VALID BUILD" : `${errors.length} ERROR(S)`}</span>
            </div>
            <div>
              <label class="field-label">Carbon-Fibre Frame (3"–12")</label>
              <select class="input" onchange="App.updateBuilderField('frame_id', this.value)">${selectOpt(cat.frames, cfg.frame_id)}</select>

              <label class="field-label">Brushless Motors (×4)</label>
              <select class="input" onchange="App.updateBuilderField('motor_id', this.value)">${selectOpt(cat.motors, cfg.motor_id)}</select>

              <label class="field-label">Propellers (×4)</label>
              <select class="input" onchange="App.updateBuilderField('propeller_id', this.value)">${selectOpt(cat.propellers, cfg.propeller_id)}</select>

              <label class="field-label">4-in-1 Electronic Speed Controller (ESC)</label>
              <select class="input" onchange="App.updateBuilderField('esc_id', this.value)">${selectOpt(cat.escs, cfg.esc_id)}</select>

              <label class="field-label">Flight Controller &amp; Autonomy Compute</label>
              <select class="input" onchange="App.updateBuilderField('fc_id', this.value)">${selectOpt(cat.flight_controllers, cfg.fc_id)}</select>

              <label class="field-label">LiPo Battery (2S / 3S / 4S)</label>
              <select class="input" onchange="App.updateBuilderField('battery_id', this.value)">${selectOpt(cat.batteries, cfg.battery_id)}</select>

              <label class="field-label">Battery Mount Offset X / Y / Z (m)</label>
              <div class="grid-3" style="gap:6px">
                <input type="number" step="0.005" class="input mono" value="${(cfg.battery_offset_m || [0,0,0])[0]}" onchange="App.updateBatOffset(0, this.value)" />
                <input type="number" step="0.005" class="input mono" value="${(cfg.battery_offset_m || [0,0,0])[1]}" onchange="App.updateBatOffset(1, this.value)" />
                <input type="number" step="0.005" class="input mono" value="${(cfg.battery_offset_m || [0,0,0])[2]}" onchange="App.updateBatOffset(2, this.value)" />
              </div>

              <label class="field-label">Physical 2-Finger Servo Gripper (Track B)</label>
              <select class="input" onchange="App.updateBuilderField('gripper_id', this.value || null)">${selectOpt(cat.grippers, cfg.gripper_id, true)}</select>
            </div>
          </div>

          <!-- Column 2: 3D Preview + Interactive Electrical Wiring Harness -->
          <div class="stack">
            <div class="glass-panel stack" style="gap:8px">
              <div class="panel-header" style="margin-bottom:4px">
                <span class="panel-title">3D Drone CAD &amp; CoM Preview</span>
                <div class="row">
                  <label style="font-size:11.5px;color:var(--text-secondary);display:flex;align-items:center;gap:5px;cursor:pointer">
                    <input type="checkbox" ${app.uiState.showWiring !== false ? "checked" : ""} onchange="App.toggleBuilderWiring(this.checked)" /> Show Wiring
                  </label>
                  <button class="btn btn-sm btn-outline" onclick="App.navigate('sensors')">Configure Sensors (${sensors.length})</button>
                </div>
              </div>
              <canvas id="drone3d-canvas" class="drone3d-canvas"></canvas>
            </div>

            <div class="glass-panel stack">
              <div class="panel-header">
                <span class="panel-title">Electrical Wiring Harness (${wiring.length} Links)</span>
                <div class="row">
                  <span class="pill ${rep.wiring_status && rep.wiring_status.valid ? "pill-green" : "pill-red"}">
                    ${rep.wiring_status && rep.wiring_status.valid ? "WIRING VALID" : "WIRING INCOMPLETE"}
                  </span>
                  <button class="btn btn-sm btn-outline" onclick="App.applyRecommendedWiring()">Apply Standard Harness</button>
                </div>
              </div>
              <div class="row" style="gap:6px">
                <select id="wire-src" class="input" style="width:95px">
                  <option value="battery">battery</option>
                  <option value="esc">esc</option>
                  <option value="fc" selected>fc</option>
                </select>
                <input id="wire-src-port" class="input mono" style="width:110px" placeholder="Port (e.g. CSI_0)" value="CSI_0" />
                <span style="color:var(--text-muted)">→</span>
                <select id="wire-dst" class="input" style="flex:1;min-width:130px">
                  <option value="esc">esc</option>
                  <option value="fc">fc</option>
                  <option value="motors">motors</option>
                  <option value="gripper">gripper</option>
                  ${sensors.map((s, idx) => `<option value="sensor:${idx}:${s.sensor_id}">sensor:${idx}:${s.sensor_id}</option>`).join("")}
                </select>
                <input id="wire-dst-port" class="input mono" style="width:95px" placeholder="Target Port" value="CSI" />
                <button class="btn btn-sm btn-primary" onclick="App.addWireConnection()">+ Wire</button>
              </div>
              <div style="max-height:175px;overflow-y:auto;display:flex;flex-wrap:wrap;gap:6px">
                ${wiring.map((w, idx) => `
                  <span class="wiring-node">
                    <span style="color:var(--accent-amber)">${app.esc(w.source)}.${app.esc(w.source_port)}</span>
                    <span>→</span>
                    <span style="color:var(--accent-cyan)">${app.esc(w.target)}.${app.esc(w.target_port)}</span>
                    <button style="background:none;border:none;color:var(--accent-red);cursor:pointer;font-weight:700" onclick="App.removeWire(${idx})">×</button>
                  </span>
                `).join("")}
              </div>
            </div>
          </div>

          <!-- Column 3: Live Physics Specs + Configuration Assistant -->
          <div class="stack">
            <div class="glass-panel stack">
              <div class="panel-header"><span class="panel-title">Calculated Physics Specs</span></div>
              ${specs ? `
                <div class="grid-2" style="gap:8px">
                  <div class="kpi"><div class="kpi-label">Total Mass</div><div class="kpi-value" style="font-size:17px">${(specs.total_mass_kg * 1000).toFixed(0)} g</div><div class="kpi-sub">Payload: ${(specs.payload_mass_kg*1000).toFixed(0)}g</div></div>
                  <div class="kpi"><div class="kpi-label">TWR</div><div class="kpi-value" style="font-size:17px;color:${specs.thrust_to_weight_ratio >= 1.8 ? "var(--accent-green)" : specs.thrust_to_weight_ratio >= 1.2 ? "var(--accent-amber)" : "var(--accent-red)"}">${specs.thrust_to_weight_ratio}:1</div><div class="kpi-sub">Max ${specs.max_total_thrust_n.toFixed(1)} N</div></div>
                  <div class="kpi"><div class="kpi-label">Hover Time</div><div class="kpi-value" style="font-size:17px">${specs.estimated_hover_flight_min.toFixed(1)}m</div><div class="kpi-sub">${specs.hover_current_a}A @ ${specs.nominal_voltage_v}V</div></div>
                  <div class="kpi"><div class="kpi-label">FC Compute</div><div class="kpi-value" style="font-size:17px;color:${specs.compute_load_used > specs.compute_load_max ? "var(--accent-red)" : "var(--accent-cyan)"}">${specs.compute_load_used}/${specs.compute_load_max}</div><div class="kpi-sub">5V BEC: ${specs.avionics_current_5v_a}A</div></div>
                </div>
                <table class="data-table" style="font-size:11.5px">
                  <tbody>
                    <tr><td>Center of Mass (mm)</td><td class="mono">${specs.center_of_mass_m.map((v) => (v*1000).toFixed(1)).join(", ")}</td></tr>
                    <tr><td>Inertia diag (g·m²)</td><td class="mono">${specs.inertia_diag_kg_m2.map((v) => (v*1000).toFixed(2)).join(", ")}</td></tr>
                    <tr><td>Prop Tip Clearance</td><td class="mono">${(specs.prop_tip_clearance_m*1000).toFixed(1)} mm</td></tr>
                    <tr><td>Remaining Payload</td><td class="mono">${(specs.max_payload_remaining_kg*1000).toFixed(0)} g</td></tr>
                    <tr><td>Hover Throttle</td><td class="mono">${(specs.hover_throttle_fraction*100).toFixed(1)} %</td></tr>
                  </tbody>
                </table>
              ` : `<div style="color:var(--text-muted)">Validating specifications...</div>`}
            </div>

            <div class="glass-panel stack">
              <div class="panel-header">
                <span class="panel-title">Configuration Assistant</span>
                <span class="pill ${errors.length ? "pill-red" : warnings.length ? "pill-amber" : "pill-green"}">${errors.length} ERR · ${warnings.length} WARN</span>
              </div>
              <div class="stack" style="max-height:310px;overflow-y:auto;gap:8px">
                ${errors.length === 0 && warnings.length === 0 ? `
                  <div class="diag-item diag-ok">
                    <div class="diag-title">All Systems Nominal</div>
                    Airframe clearances, electrical current ratings, 5V BEC budget, center of mass, and wiring harness pass all physical &amp; competition checks.
                  </div>
                ` : ""}
                ${errors.map((e) => `
                  <div class="diag-item diag-error">
                    <div class="diag-title" style="color:#fca5a5">✕ ${app.esc(e.title)}</div>
                    <div style="color:var(--text-secondary)">${app.esc(e.explanation)}</div>
                    <div class="diag-suggest">→ ${app.esc(e.suggestion)}</div>
                  </div>
                `).join("")}
                ${warnings.map((w) => `
                  <div class="diag-item diag-warning">
                    <div class="diag-title" style="color:#fcd34d">▲ ${app.esc(w.title)}</div>
                    <div style="color:var(--text-secondary)">${app.esc(w.explanation)}</div>
                    <div class="diag-suggest">→ ${app.esc(w.suggestion)}</div>
                  </div>
                `).join("")}
              </div>
            </div>
          </div>
        </div>
      </div>
    `;
  },

  renderSensors(app) {
    const cat = app.catalog;
    const cfg = app.editingDrone;
    if (!cat || !cfg) return `<div class="glass-panel">Join or create a team first to configure sensors.</div>`;
    const sensors = cfg.sensors || [];
    const rep = app.editingValidation || {};
    const specs = rep.specs || {};

    return `
      <div class="stack">
        <div class="glass-panel row-between">
          <div>
            <strong>Sensor Suite for ${app.esc(cfg.name)}</strong>
            <span class="pill pill-cyan" style="margin-left:8px">Compute: ${specs.compute_load_used || 0}/${specs.compute_load_max || "?"}</span>
            <span class="pill pill-muted" style="margin-left:6px">Sensor Mass: ${((specs.sensors_mass_kg || 0) * 1000).toFixed(0)} g</span>
          </div>
          <div class="row">
            <button class="btn btn-sm btn-outline" onclick="App.applyRecommendedWiring()">Update Wiring Harness</button>
            <button class="btn btn-sm btn-primary" onclick="App.saveCurrentDrone()">Save Sensor Suite</button>
          </div>
        </div>

        <div class="grid-2">
          <div class="glass-panel stack">
            <div class="panel-header"><span class="panel-title">Installed Sensors (${sensors.length})</span></div>
            ${sensors.length === 0 ? `<div style="color:var(--text-muted)">No external sensors installed (onboard FC IMU only).</div>` : sensors.map((s, idx) => {
              const spec = cat.sensors.find((x) => x.id === s.sensor_id) || {};
              const cp = s.custom_params || {};
              const p = Object.assign({}, spec.params || {}, cp);
              return `
                <div class="diag-item" style="border-left-color:${spec.category === "camera" ? "var(--accent-green)" : spec.category === "lidar" ? "var(--accent-cyan)" : "var(--accent-purple)"}">
                  <div class="row-between">
                    <div><strong>${app.esc(spec.name || s.sensor_id)}</strong> <span class="pill pill-muted">${spec.interface || ""} · ${(spec.mass_kg*1000||0).toFixed(0)}g</span></div>
                    <button class="btn btn-sm btn-danger" onclick="App.removeSensor(${idx})">Remove</button>
                  </div>
                  <div class="grid-4" style="gap:6px;margin-top:8px">
                    <div><label class="field-label">Mount</label><input class="input mono" value="${app.esc(s.mount_name)}" onchange="App.updateSensorField(${idx}, 'mount_name', this.value)" /></div>
                    <div><label class="field-label">X (m)</label><input type="number" step="0.01" class="input mono" value="${s.offset_m[0]}" onchange="App.updateSensorOffset(${idx}, 0, this.value)" /></div>
                    <div><label class="field-label">Y (m)</label><input type="number" step="0.01" class="input mono" value="${s.offset_m[1]}" onchange="App.updateSensorOffset(${idx}, 1, this.value)" /></div>
                    <div><label class="field-label">Z (m)</label><input type="number" step="0.01" class="input mono" value="${s.offset_m[2]}" onchange="App.updateSensorOffset(${idx}, 2, this.value)" /></div>
                  </div>
                  ${spec.category === "camera" ? `
                    <div class="grid-4" style="gap:6px;margin-top:4px">
                      <div><label class="field-label">Pitch (°)</label><input type="number" step="2" class="input mono" value="${s.pitch_deg || 0}" onchange="App.updateSensorField(${idx}, 'pitch_deg', Number(this.value))" /></div>
                      <div><label class="field-label">Noise Std</label><input type="number" step="0.5" class="input mono" value="${p.noise_std ?? 3.5}" onchange="App.updateSensorParam(${idx}, 'noise_std', Number(this.value))" /></div>
                      <div><label class="field-label">Distortion k1</label><input type="number" step="0.02" class="input mono" value="${p.distortion_k1 ?? -0.04}" onchange="App.updateSensorParam(${idx}, 'distortion_k1', Number(this.value))" /></div>
                      <div><label class="field-label">Exposure</label><input type="number" step="0.05" class="input mono" value="${p.exposure ?? 1.0}" onchange="App.updateSensorParam(${idx}, 'exposure', Number(this.value))" /></div>
                    </div>
                  ` : ""}
                  ${spec.category === "lidar" ? `
                    <div class="grid-3" style="gap:6px;margin-top:4px">
                      <div><label class="field-label">Max Range (m)</label><input type="number" step="1" class="input mono" value="${p.max_range_m ?? 12}" onchange="App.updateSensorParam(${idx}, 'max_range_m', Number(this.value))" /></div>
                      <div><label class="field-label">Noise Std (m)</label><input type="number" step="0.005" class="input mono" value="${p.range_noise_std_m ?? 0.025}" onchange="App.updateSensorParam(${idx}, 'range_noise_std_m', Number(this.value))" /></div>
                      <div><label class="field-label">Dropout Prob</label><input type="number" step="0.01" class="input mono" value="${p.dropout_prob ?? 0.02}" onchange="App.updateSensorParam(${idx}, 'dropout_prob', Number(this.value))" /></div>
                    </div>
                  ` : ""}
                </div>
              `;
            }).join("")}
          </div>

          <div class="glass-panel stack">
            <div class="panel-header"><span class="panel-title">Add Sensor from Catalog</span></div>
            <div class="stack" style="max-height:540px;overflow-y:auto;gap:8px">
              ${cat.sensors.map((spec) => `
                <div class="row-between" style="padding:9px 10px;background:#0c1119;border:1px solid var(--border);border-radius:4px">
                  <div>
                    <div style="font-weight:600">${app.esc(spec.name)}</div>
                    <div style="font-size:11.5px;color:var(--text-secondary)">${app.esc(spec.description)}</div>
                    <div class="mono" style="font-size:10.5px;color:var(--text-muted);margin-top:3px">
                      ${spec.interface} · ${(spec.mass_kg*1000).toFixed(0)}g · ${spec.power_w}W · Compute ${spec.compute_load} · ${spec.sample_rate_hz}Hz
                    </div>
                  </div>
                  <button class="btn btn-sm btn-primary" onclick="App.addSensor('${spec.id}')">+ Add</button>
                </div>
              `).join("")}
            </div>
          </div>
        </div>
      </div>
    `;
  },
};
