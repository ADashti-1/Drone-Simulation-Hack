/* Drone Builder (Persistent 3D Orbit + Incremental Spec/Diagnostics Patching) & Sensor Configuration */
window.ViewsBuilder = {
  _renderWiringNodes(app, wiring) {
    return wiring.map((w, idx) => `
      <span class="wiring-node">
        <span class="text-amber">${app.esc(w.source)}.${app.esc(w.source_port)}</span>
        <span class="text-muted-xs">&rarr;</span>
        <span class="text-cyan">${app.esc(w.target)}.${app.esc(w.target_port)}</span>
        <button type="button" class="wire-remove-btn" aria-label="Remove wire ${idx + 1}" onclick="App.removeWire(${idx})">&times;</button>
      </span>
    `).join("");
  },

  _renderSpecsHtml(specs) {
    if (!specs) return `<div class="text-muted-sm">Validating specifications...</div>`;
    return `
      <div class="grid-2" style="gap:8px">
        <div class="kpi"><div class="kpi-label">Total Mass</div><div class="kpi-value kpi-md">${(specs.total_mass_kg * 1000).toFixed(0)} g</div><div class="kpi-sub">Payload: ${(specs.payload_mass_kg * 1000).toFixed(0)} g</div></div>
        <div class="kpi"><div class="kpi-label">TWR</div><div class="kpi-value kpi-md ${specs.thrust_to_weight_ratio >= 1.8 ? "text-green" : specs.thrust_to_weight_ratio >= 1.2 ? "text-amber" : "text-red"}">${specs.thrust_to_weight_ratio}:1</div><div class="kpi-sub">Max ${specs.max_total_thrust_n.toFixed(1)} N</div></div>
        <div class="kpi"><div class="kpi-label">Hover Time</div><div class="kpi-value kpi-md">${specs.estimated_hover_flight_min.toFixed(1)}m</div><div class="kpi-sub">${specs.hover_current_a}A @ ${specs.nominal_voltage_v}V</div></div>
        <div class="kpi"><div class="kpi-label">FC Compute</div><div class="kpi-value kpi-md ${specs.compute_load_used > specs.compute_load_max ? "text-red" : "text-cyan"}">${specs.compute_load_used}/${specs.compute_load_max}</div><div class="kpi-sub">5V BEC: ${specs.avionics_current_5v_a}A</div></div>
      </div>
      <table class="data-table text-xs">
        <tbody>
          <tr><td>Center of Mass (mm)</td><td class="mono">${specs.center_of_mass_m.map((v) => (v * 1000).toFixed(1)).join(", ")}</td></tr>
          <tr><td>Inertia diag (g&middot;m&sup2;)</td><td class="mono">${specs.inertia_diag_kg_m2.map((v) => (v * 1000).toFixed(2)).join(", ")}</td></tr>
          <tr><td>Prop Tip Clearance</td><td class="mono">${(specs.prop_tip_clearance_m * 1000).toFixed(1)} mm</td></tr>
          <tr><td>Remaining Payload</td><td class="mono">${(specs.max_payload_remaining_kg * 1000).toFixed(0)} g</td></tr>
          <tr><td>Hover Throttle</td><td class="mono">${(specs.hover_throttle_fraction * 100).toFixed(1)} %</td></tr>
        </tbody>
      </table>
    `;
  },

  _renderDiagnosticsHtml(app, errors, warnings) {
    if (errors.length === 0 && warnings.length === 0) {
      return `
        <div class="diag-item diag-ok">
          <div class="diag-title">Validation Passed</div>
          Clearances, current ratings, 5V BEC budget, center of mass, and wiring checks passed.
        </div>
      `;
    }
    return [
      ...errors.map((e) => `
        <div class="diag-item diag-error">
          <div class="diag-title text-red">${app.esc(e.title)}</div>
          <div class="text-secondary">${app.esc(e.explanation)}</div>
          <div class="diag-suggest">&rarr; ${app.esc(e.suggestion)}</div>
        </div>
      `),
      ...warnings.map((w) => `
        <div class="diag-item diag-warning">
          <div class="diag-title text-amber">${app.esc(w.title)}</div>
          <div class="text-secondary">${app.esc(w.explanation)}</div>
          <div class="diag-suggest">&rarr; ${app.esc(w.suggestion)}</div>
        </div>
      `),
    ].join("");
  },

  patchBuilderLive(app) {
    const cfg = app.editingDrone;
    const rep = app.editingValidation || {};
    if (!cfg) return;
    const errors = rep.errors || [];
    const warnings = rep.warnings || [];
    const wiring = cfg.wiring || [];

    const validPill = document.getElementById("builder-valid-pill");
    if (validPill) {
      validPill.className = `pill ${rep.valid ? "pill-green" : "pill-red"}`;
      validPill.textContent = rep.valid ? "VALID BUILD" : `${errors.length} ERROR(S)`;
    }
    const wirePill = document.getElementById("builder-wiring-pill");
    if (wirePill) {
      const wOk = rep.wiring_status && rep.wiring_status.valid;
      wirePill.className = `pill ${wOk ? "pill-green" : "pill-red"}`;
      wirePill.textContent = wOk ? "WIRING VALID" : "WIRING INCOMPLETE";
    }
    const wireTitle = document.getElementById("builder-wiring-title");
    if (wireTitle) wireTitle.textContent = `Wiring Harness (${wiring.length} Links)`;

    const wireList = document.getElementById("builder-wiring-list");
    if (wireList) wireList.innerHTML = this._renderWiringNodes(app, wiring);

    const specsWrap = document.getElementById("builder-specs-body");
    if (specsWrap) specsWrap.innerHTML = this._renderSpecsHtml(rep.specs || null);

    const diagPill = document.getElementById("builder-diag-pill");
    if (diagPill) {
      diagPill.className = `pill ${errors.length ? "pill-red" : warnings.length ? "pill-amber" : "pill-green"}`;
      diagPill.textContent = `${errors.length} ERR · ${warnings.length} WARN`;
    }
    const diagList = document.getElementById("builder-diag-list");
    if (diagList) diagList.innerHTML = this._renderDiagnosticsHtml(app, errors, warnings);

    // Update 3D model IN PLACE without destroying camera yaw/pitch/zoom!
    if (app.drone3d) {
      app.drone3d.setData(cfg, app.catalog, rep.specs || null);
    }
  },

  syncWirePortDefaults() {
    const src = document.getElementById("wire-src");
    const dst = document.getElementById("wire-dst");
    const srcPort = document.getElementById("wire-src-port");
    const dstPort = document.getElementById("wire-dst-port");
    if (!src || !dst || !srcPort || !dstPort) return;
    const s = src.value;
    const d = dst.value;
    if (s === "battery" && d === "esc") {
      srcPort.value = "VBAT_OUT";
      dstPort.value = "VBAT_IN";
    } else if (s === "esc" && d === "motors") {
      srcPort.value = "MOTOR_PHASE_1_4";
      dstPort.value = "PHASE_IN";
    } else if (s === "esc" && d === "fc") {
      srcPort.value = "BEC_5V";
      dstPort.value = "POWER_5V";
    } else if (s === "fc" && d === "esc") {
      srcPort.value = "MOTOR_SIG_1_4";
      dstPort.value = "SIGNAL_1_4";
    } else if (s === "fc" && d === "gripper") {
      srcPort.value = "PWM_SERVO";
      dstPort.value = "SIGNAL";
    } else if (d.startsWith("sensor:")) {
      if (d.includes("cam")) { srcPort.value = "CSI_0"; dstPort.value = "CSI"; }
      else if (d.includes("lidar")) { srcPort.value = "UART_1"; dstPort.value = "UART"; }
      else if (d.includes("baro")) { srcPort.value = "I2C_1"; dstPort.value = "I2C"; }
      else { srcPort.value = "UART_2"; dstPort.value = "UART"; }
    }
  },

  renderBuilder(app) {
    const cat = app.catalog;
    const cfg = app.editingDrone;
    if (!cat || !cfg) return `<div class="panel">Create or join a team in Team Room first to build drones.</div>`;

    const rep = app.editingValidation || {};
    const specs = rep.specs || null;
    const errors = rep.errors || [];
    const warnings = rep.warnings || [];
    const drones = app.teamDrones || [];
    const sensors = cfg.sensors || [];
    const wiring = cfg.wiring || [];

    const selectOpt = (list, current, includeNone = false) => {
      let html = includeNone ? `<option value="" ${!current ? "selected" : ""}>— None —</option>` : "";
      html += list.map((item) => `<option value="${app.esc(item.id)}" ${item.id === current ? "selected" : ""}>${app.esc(item.name)}</option>`).join("");
      return html;
    };

    return `
      <div class="stack">
        <div class="panel row-between">
          <div class="row">
            <span class="panel-title">Drone:</span>
            <select class="input input-select-md" aria-label="Select drone to edit" onchange="App.selectEditingDrone(this.value)">
              ${drones.map((d) => `<option value="${app.esc(d.drone_id)}" ${d.drone_id === cfg.drone_id ? "selected" : ""}>${app.esc(d.config.name)} (${app.esc(d.drone_id)})</option>`).join("")}
            </select>
            <input class="input input-name" aria-label="Drone name" value="${app.esc(cfg.name)}" placeholder="Drone Name" onchange="App.updateBuilderField('name', this.value)" />
            <input type="color" class="color-swatch-input" aria-label="Drone color" value="${app.esc(cfg.color_hex || "#3b82f6")}" onchange="App.updateBuilderField('color_hex', this.value)" />
          </div>
          <div class="row">
            <button type="button" class="btn btn-sm btn-outline" onclick="App.loadPreset('track_a')">5" Track A</button>
            <button type="button" class="btn btn-sm btn-outline" onclick="App.loadPreset('track_b')">7" Track B</button>
            <button type="button" class="btn btn-sm btn-outline" onclick="App.loadPreset('micro')">3" Micro</button>
            <button type="button" class="btn btn-sm btn-primary" onclick="App.saveCurrentDrone()">Save Build</button>
          </div>
        </div>

        <div class="grid-builder">
          <!-- Column 1: Airframe & Propulsion -->
          <div class="panel stack">
            <div class="panel-header">
              <span class="panel-title">Airframe &amp; Propulsion</span>
              <span id="builder-valid-pill" class="pill ${rep.valid ? "pill-green" : "pill-red"}">${rep.valid ? "VALID BUILD" : `${errors.length} ERROR(S)`}</span>
            </div>
            <div>
              <label class="field-label" for="bld-frame">Frame (3"–12")</label>
              <select id="bld-frame" class="input" onchange="App.updateBuilderField('frame_id', this.value)">${selectOpt(cat.frames, cfg.frame_id)}</select>

              <label class="field-label" for="bld-motor">Brushless Motors (&times;4)</label>
              <select id="bld-motor" class="input" onchange="App.updateBuilderField('motor_id', this.value)">${selectOpt(cat.motors, cfg.motor_id)}</select>

              <label class="field-label" for="bld-prop">Propellers (&times;4)</label>
              <select id="bld-prop" class="input" onchange="App.updateBuilderField('propeller_id', this.value)">${selectOpt(cat.propellers, cfg.propeller_id)}</select>

              <label class="field-label" for="bld-esc">4-in-1 ESC</label>
              <select id="bld-esc" class="input" onchange="App.updateBuilderField('esc_id', this.value)">${selectOpt(cat.escs, cfg.esc_id)}</select>

              <label class="field-label" for="bld-fc">Flight Controller</label>
              <select id="bld-fc" class="input" onchange="App.updateBuilderField('fc_id', this.value)">${selectOpt(cat.flight_controllers, cfg.fc_id)}</select>

              <label class="field-label" for="bld-bat">LiPo Battery</label>
              <select id="bld-bat" class="input" onchange="App.updateBuilderField('battery_id', this.value)">${selectOpt(cat.batteries, cfg.battery_id)}</select>

              <label class="field-label">Battery Offset X / Y / Z (m)</label>
              <div class="grid-3" style="gap:6px">
                <input type="number" step="0.005" aria-label="Battery offset X" class="input mono" value="${(cfg.battery_offset_m || [0, 0, 0])[0]}" onchange="App.updateBatOffset(0, this.value)" />
                <input type="number" step="0.005" aria-label="Battery offset Y" class="input mono" value="${(cfg.battery_offset_m || [0, 0, 0])[1]}" onchange="App.updateBatOffset(1, this.value)" />
                <input type="number" step="0.005" aria-label="Battery offset Z" class="input mono" value="${(cfg.battery_offset_m || [0, 0, 0])[2]}" onchange="App.updateBatOffset(2, this.value)" />
              </div>

              <label class="field-label" for="bld-grip">Servo Gripper (Track B)</label>
              <select id="bld-grip" class="input" onchange="App.updateBuilderField('gripper_id', this.value || null)">${selectOpt(cat.grippers, cfg.gripper_id, true)}</select>
            </div>
          </div>

          <!-- Column 2: 3D Preview + Wiring -->
          <div class="stack">
            <div class="panel stack-sm">
              <div class="panel-header">
                <span class="panel-title">3D Preview &amp; CoM</span>
                <div class="row">
                  <label class="checkbox-label">
                    <input type="checkbox" ${app.uiState.showWiring !== false ? "checked" : ""} onchange="App.toggleBuilderWiring(this.checked)" /> Wiring
                  </label>
                  <button type="button" class="btn btn-sm btn-outline" onclick="App.navigate('sensors')">Sensors (${sensors.length})</button>
                </div>
              </div>
              <canvas id="drone3d-canvas" class="drone3d-canvas"></canvas>
            </div>

            <div class="panel stack">
              <div class="panel-header">
                <span id="builder-wiring-title" class="panel-title">Wiring Harness (${wiring.length} Links)</span>
                <div class="row">
                  <span id="builder-wiring-pill" class="pill ${rep.wiring_status && rep.wiring_status.valid ? "pill-green" : "pill-red"}">
                    ${rep.wiring_status && rep.wiring_status.valid ? "WIRING VALID" : "WIRING INCOMPLETE"}
                  </span>
                  <button type="button" class="btn btn-sm btn-outline" onclick="App.applyRecommendedWiring()">Auto-Wire Standard</button>
                </div>
              </div>
              <div class="row" style="gap:6px">
                <select id="wire-src" class="input" style="width:92px" aria-label="Wire source" onchange="ViewsBuilder.syncWirePortDefaults()">
                  <option value="battery">battery</option>
                  <option value="esc">esc</option>
                  <option value="fc" selected>fc</option>
                </select>
                <input id="wire-src-port" class="input mono" style="width:108px" aria-label="Source port" placeholder="Source Port" value="CSI_0" />
                <span class="text-muted-xs">&rarr;</span>
                <select id="wire-dst" class="input" style="flex:1;min-width:128px" aria-label="Wire target" onchange="ViewsBuilder.syncWirePortDefaults()">
                  <option value="esc">esc</option>
                  <option value="fc">fc</option>
                  <option value="motors">motors</option>
                  <option value="gripper">gripper</option>
                  ${sensors.map((s, idx) => `<option value="sensor:${idx}:${app.esc(s.sensor_id)}">sensor:${idx}:${app.esc(s.sensor_id)}</option>`).join("")}
                </select>
                <input id="wire-dst-port" class="input mono" style="width:95px" aria-label="Target port" placeholder="Target Port" value="CSI" />
                <button type="button" class="btn btn-sm btn-primary" onclick="App.addWireConnection()">+ Wire</button>
              </div>
              <div id="builder-wiring-list" class="wiring-list">
                ${this._renderWiringNodes(app, wiring)}
              </div>
            </div>
          </div>

          <!-- Column 3: Calculated Specs + Diagnostics -->
          <div class="stack">
            <div class="panel stack">
              <div class="panel-header"><span class="panel-title">Calculated Physics Specs</span></div>
              <div id="builder-specs-body" class="stack-sm">
                ${this._renderSpecsHtml(specs)}
              </div>
            </div>

            <div class="panel stack">
              <div class="panel-header">
                <span class="panel-title">Build Diagnostics</span>
                <span id="builder-diag-pill" class="pill ${errors.length ? "pill-red" : warnings.length ? "pill-amber" : "pill-green"}">${errors.length} ERR · ${warnings.length} WARN</span>
              </div>
              <div id="builder-diag-list" class="stack-sm diag-scroll">
                ${this._renderDiagnosticsHtml(app, errors, warnings)}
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
    if (!cat || !cfg) return `<div class="panel">Join or create a team first to configure sensors.</div>`;
    const sensors = cfg.sensors || [];
    const rep = app.editingValidation || {};
    const specs = rep.specs || {};

    return `
      <div class="stack">
        <div class="panel row-between">
          <div class="row">
            <strong>Sensors — ${app.esc(cfg.name)}</strong>
            <span class="pill pill-cyan">Compute: ${specs.compute_load_used || 0}/${specs.compute_load_max || "?"}</span>
            <span class="pill pill-muted">Mass: ${((specs.sensors_mass_kg || 0) * 1000).toFixed(0)} g</span>
          </div>
          <div class="row">
            <button type="button" class="btn btn-sm btn-outline" onclick="App.applyRecommendedWiring()">Update Wiring</button>
            <button type="button" class="btn btn-sm btn-primary" onclick="App.saveCurrentDrone()">Save Sensors</button>
          </div>
        </div>

        <div class="grid-2">
          <div class="panel stack">
            <div class="panel-header"><span class="panel-title">Installed Sensors (${sensors.length})</span></div>
            ${sensors.length === 0 ? `<div class="text-muted-sm">No external sensors installed (onboard FC IMU only).</div>` : sensors.map((s, idx) => {
              const spec = cat.sensors.find((x) => x.id === s.sensor_id) || {};
              const cp = s.custom_params || {};
              const p = Object.assign({}, spec.params || {}, cp);
              const off = Array.isArray(s.offset_m) && s.offset_m.length === 3 ? s.offset_m : [0, 0, 0];
              const borderCol = spec.category === "camera" ? "var(--accent-green)" : spec.category === "lidar" ? "var(--accent-cyan)" : "var(--accent-purple)";
              return `
                <div class="diag-item" style="border-left-color:${borderCol}">
                  <div class="row-between">
                    <div><strong>${app.esc(spec.name || s.sensor_id)}</strong> <span class="pill pill-muted">${app.esc(spec.interface || "")} · ${((spec.mass_kg || 0) * 1000).toFixed(0)}g</span></div>
                    <button type="button" class="btn btn-xs btn-danger" onclick="App.removeSensor(${idx})">Remove</button>
                  </div>
                  <div class="grid-4" style="gap:6px;margin-top:8px">
                    <div><label class="field-label">Mount</label><input class="input mono" value="${app.esc(s.mount_name)}" onchange="App.updateSensorField(${idx}, 'mount_name', this.value)" /></div>
                    <div><label class="field-label">X (m)</label><input type="number" step="0.01" class="input mono" value="${off[0]}" onchange="App.updateSensorOffset(${idx}, 0, this.value)" /></div>
                    <div><label class="field-label">Y (m)</label><input type="number" step="0.01" class="input mono" value="${off[1]}" onchange="App.updateSensorOffset(${idx}, 1, this.value)" /></div>
                    <div><label class="field-label">Z (m)</label><input type="number" step="0.01" class="input mono" value="${off[2]}" onchange="App.updateSensorOffset(${idx}, 2, this.value)" /></div>
                  </div>
                  ${spec.category === "camera" ? `
                    <div class="grid-4" style="gap:6px;margin-top:4px">
                      <div><label class="field-label">Pitch (&deg;)</label><input type="number" step="2" class="input mono" value="${s.pitch_deg || 0}" onchange="App.updateSensorField(${idx}, 'pitch_deg', Number(this.value))" /></div>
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

          <div class="panel stack">
            <div class="panel-header"><span class="panel-title">Add Sensor from Catalog</span></div>
            <div class="stack-sm sensor-catalog-scroll">
              ${cat.sensors.map((spec) => `
                <div class="list-row">
                  <div>
                    <strong>${app.esc(spec.name)}</strong>
                    <div class="text-secondary text-xs">${app.esc(spec.description)}</div>
                    <div class="mono text-muted-xs" style="margin-top:3px">
                      ${app.esc(spec.interface)} · ${(spec.mass_kg * 1000).toFixed(0)}g · ${spec.power_w}W · Load ${spec.compute_load} · ${spec.sample_rate_hz}Hz
                    </div>
                  </div>
                  <button type="button" class="btn btn-sm btn-primary" data-add-sensor="${app.esc(spec.id)}">+ Add</button>
                </div>
              `).join("")}
            </div>
          </div>
        </div>
      </div>
    `;
  },
};
