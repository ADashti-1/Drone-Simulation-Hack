/* Main Frontend Application Controller, REST API Client & Multiplayer WebSocket Manager */
window.App = {
  token: localStorage.getItem("aero_token") || "",
  user: null,
  team: null,
  teamDrones: [],
  catalog: null,
  competition: null,
  examples: {},
  leaderboard: [],
  hostOverview: null,
  hostInspection: null,

  currentView: "dashboard",
  authMode: "login",
  editingDrone: null,
  editingValidation: null,
  drone3d: null,

  activeSimRoomId: null,
  simWs: null,
  simViewMode: "third_person",
  simTelemetry: null,
  simViewers: [],
  lastSimFrameB64: null,
  orbitState: { azimuth: 135, elevation: -24, distance: 4.2, dragging: false, lx: 0, ly: 0 },

  uiState: {
    catalogTab: "frames",
    showWiring: true,
    ideDroneId: null,
    ideCode: null,
    codeCheck: null,
    lbTrack: "all",
    lbMode: "team",
    lbFinalOnly: false,
  },

  esc(s) {
    return String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  },

  toast(msg, kind = "info") {
    const c = document.getElementById("toast-container");
    const el = document.createElement("div");
    el.className = `toast ${kind === "error" ? "toast-error" : kind === "success" ? "toast-success" : ""}`;
    el.textContent = msg;
    c.appendChild(el);
    setTimeout(() => el.remove(), 3800);
  },

  async api(path, opts = {}) {
    const headers = Object.assign({ "Content-Type": "application/json" }, opts.headers || {});
    if (this.token) headers["Authorization"] = `Bearer ${this.token}`;
    const res = await fetch(path, Object.assign({}, opts, { headers }));
    const text = await res.text();
    let data = {};
    try { data = JSON.parse(text); } catch { data = { error: text }; }
    if (!res.ok) throw new Error(data.error || text || `HTTP ${res.status}`);
    return data;
  },

  async init() {
    document.querySelectorAll("#main-nav .nav-item").forEach((btn) => {
      btn.addEventListener("click", () => this.navigate(btn.dataset.view));
    });
    try {
      const catData = await this.api("/api/catalog");
      this.catalog = catData.catalog;
      this.competition = catData.competition;
      const exData = await this.api("/api/examples");
      this.examples = exData.examples || {};
    } catch (e) {
      console.error(e);
    }

    if (this.token) {
      try {
        await this.loadUserSession();
        this.hideAuth();
      } catch {
        this.token = "";
        localStorage.removeItem("aero_token");
        this.showAuth();
      }
    } else {
      this.showAuth();
    }
    this.render();
  },

  showAuth() { document.getElementById("auth-overlay").classList.remove("hidden"); },
  hideAuth() { document.getElementById("auth-overlay").classList.add("hidden"); },

  setAuthMode(mode) {
    this.authMode = mode;
    document.getElementById("tab-login").classList.toggle("active", mode === "login");
    document.getElementById("tab-register").classList.toggle("active", mode === "register");
    document.getElementById("auth-submit-btn").textContent = mode === "login" ? "Sign In" : "Create Participant Account";
  },

  async submitAuth(e) {
    e.preventDefault();
    const errEl = document.getElementById("auth-error");
    errEl.classList.add("hidden");
    const username = document.getElementById("auth-username").value.trim();
    const password = document.getElementById("auth-password").value;
    try {
      const ep = this.authMode === "login" ? "/api/auth/login" : "/api/auth/register";
      const data = await this.api(ep, { method: "POST", body: JSON.stringify({ username, password }) });
      this.token = data.token;
      localStorage.setItem("aero_token", this.token);
      await this.loadUserSession();
      this.hideAuth();
      this.toast(`Signed in as ${this.user.username}`, "success");
      this.render();
    } catch (err) {
      errEl.textContent = err.message;
      errEl.classList.remove("hidden");
    }
  },

  logout() {
    this.disconnectSimWs();
    this.token = "";
    this.user = null;
    this.team = null;
    this.teamDrones = [];
    localStorage.removeItem("aero_token");
    this.showAuth();
  },

  async loadUserSession() {
    const me = await this.api("/api/auth/me");
    this.user = me;
    this.team = me.team;
    document.getElementById("ui-username").textContent = me.username;
    document.getElementById("ui-user-meta").textContent = `${me.role.toUpperCase()} ${me.team ? "· " + me.team.name : ""}`;
    const isHost = me.role === "host";
    document.getElementById("host-nav-btn").classList.toggle("hidden", !isHost);
    document.getElementById("host-nav-divider").classList.toggle("hidden", !isHost);
    await this.refreshTeamDrones();
    await this.refreshLeaderboard();
    if (isHost) await this.refreshHostOverview();
    this.updateTopbar();
  },

  updateTopbar() {
    const c = this.competition || {};
    const tp = document.getElementById("topbar-track-pill");
    tp.textContent = c.track === "track_b" ? "TRACK B: OBJECT RETRIEVAL" : "TRACK A: HOOP NAVIGATION";
    tp.className = `pill ${c.track === "track_b" ? "pill-amber" : "pill-cyan"}`;
    const teamPill = document.getElementById("topbar-team-pill");
    teamPill.textContent = this.team ? `TEAM: ${this.team.name}` : "NO TEAM";
    teamPill.className = `pill ${this.team ? "pill-green" : "pill-muted"}`;
    const sp = document.getElementById("topbar-sim-pill");
    const st = (this.simTelemetry && this.simTelemetry.status) || "idle";
    sp.textContent = `SIM: ${st.toUpperCase()}`;
    sp.className = `pill ${st === "running" ? "pill-green" : st === "error" ? "pill-red" : "pill-muted"}`;
  },

  async refreshTeamDrones() {
    if (!this.team) { this.teamDrones = []; this.editingDrone = null; return; }
    const data = await this.api("/api/team/drones");
    this.teamDrones = data.drones || [];
    if (this.teamDrones.length) {
      const keep = this.editingDrone && this.teamDrones.find((d) => d.drone_id === this.editingDrone.drone_id);
      const chosen = keep || this.teamDrones[0];
      this.editingDrone = JSON.parse(JSON.stringify(chosen.config));
      this.editingValidation = chosen.validation;
      if (!this.uiState.ideDroneId) {
        this.uiState.ideDroneId = chosen.drone_id;
        this.uiState.ideCode = chosen.code;
      }
    }
  },

  async refreshLeaderboard() {
    try {
      const q = new URLSearchParams({
        mode: this.uiState.lbMode,
        final_only: String(this.uiState.lbFinalOnly),
      });
      if (this.uiState.lbTrack !== "all") q.set("track", this.uiState.lbTrack);
      const d = await this.api(`/api/leaderboard?${q.toString()}`);
      this.leaderboard = d.leaderboard || [];
      if (d.competition) this.competition = d.competition;
    } catch {}
  },

  async refreshHostOverview() {
    if (!this.user || this.user.role !== "host") return;
    try {
      this.hostOverview = await this.api("/api/host/overview");
      if (this.hostOverview.settings) this.competition = this.hostOverview.settings;
      if (this.currentView === "host") this.render();
    } catch {}
  },

  navigate(view) {
    if (this.currentView === "sim" && view !== "sim") this.disconnectSimWs();
    this.currentView = view;
    document.querySelectorAll("#main-nav .nav-item").forEach((b) => b.classList.toggle("active", b.dataset.view === view));
    const titles = {
      dashboard: "Dashboard",
      competition: "Competition Overview",
      builder: "Drone Builder & Wiring",
      catalog: "Component Library",
      sensors: "Sensor Configuration",
      ide: "Python Autonomy IDE",
      sim: "Simulation Lab",
      team: "Team Room",
      leaderboard: "Live Leaderboard",
      help: "Help & Documentation",
      host: "Host Control Panel",
    };
    document.getElementById("page-title").textContent = titles[view] || view;
    if (view === "leaderboard") this.refreshLeaderboard().then(() => this.render());
    if (view === "host") this.refreshHostOverview().then(() => this.render());
    if (view === "sim") {
      if (!this.activeSimRoomId && this.team) this.activeSimRoomId = this.team.team_id;
      this.render();
      if (this.activeSimRoomId) this.connectSimWs(this.activeSimRoomId);
      return;
    }
    this.render();
  },

  render() {
    if (this.drone3d) { this.drone3d.destroy(); this.drone3d = null; }
    this.updateTopbar();
    const container = document.getElementById("view-container");
    let html = "";
    switch (this.currentView) {
      case "dashboard": html = ViewsCore.renderDashboard(this); break;
      case "competition": html = ViewsCore.renderCompetition(this); break;
      case "catalog": html = ViewsCore.renderCatalog(this); break;
      case "help": html = ViewsCore.renderHelp(this); break;
      case "builder": html = ViewsBuilder.renderBuilder(this); break;
      case "sensors": html = ViewsBuilder.renderSensors(this); break;
      case "ide": html = ViewsSim.renderIDE(this); break;
      case "sim": html = ViewsSim.renderSim(this); break;
      case "team": html = ViewsSim.renderTeam(this); break;
      case "leaderboard": html = ViewsHost.renderLeaderboard(this); break;
      case "host": html = ViewsHost.renderHostPanel(this); break;
    }
    container.innerHTML = html;

    if (this.currentView === "builder") {
      const c = document.getElementById("drone3d-canvas");
      if (c) {
        this.drone3d = Drone3DViewer.create(c);
        this.drone3d.showWiring = this.uiState.showWiring !== false;
        this.drone3d.setData(this.editingDrone, this.catalog, this.editingValidation && this.editingValidation.specs);
      }
    }
    if (this.currentView === "sim") {
      this._bindSimViewportOrbit();
      if (this.simViewMode === "lidar") this._drawLidarNow();
    }
  },

  // --- Team Actions ---
  async createTeam() {
    const name = document.getElementById("new-team-name").value.trim();
    if (!name) return;
    try {
      const d = await this.api("/api/teams/create", { method: "POST", body: JSON.stringify({ name }) });
      this.team = d.team;
      this.activeSimRoomId = this.team.team_id;
      await this.loadUserSession();
      this.toast(`Team '${this.team.name}' created!`, "success");
      this.render();
    } catch (e) { this.toast(e.message, "error"); }
  },

  async joinTeam() {
    const invite_code = document.getElementById("join-team-code").value.trim();
    try {
      const d = await this.api("/api/teams/join", { method: "POST", body: JSON.stringify({ invite_code }) });
      this.team = d.team;
      this.activeSimRoomId = this.team.team_id;
      await this.loadUserSession();
      this.toast(`Joined team '${this.team.name}'!`, "success");
      this.render();
    } catch (e) { this.toast(e.message, "error"); }
  },

  async leaveTeam() {
    try {
      await this.api("/api/teams/leave", { method: "POST" });
      this.disconnectSimWs();
      this.team = null;
      this.teamDrones = [];
      this.activeSimRoomId = null;
      await this.loadUserSession();
      this.toast("Left team");
      this.render();
    } catch (e) { this.toast(e.message, "error"); }
  },

  async addTeamDrone() {
    const idx = this.teamDrones.length + 1;
    const base = this.editingDrone ? JSON.parse(JSON.stringify(this.editingDrone)) : {};
    base.drone_id = `drone_${idx}_${Date.now().toString().slice(-3)}`;
    base.name = `Squad Drone #${idx}`;
    try {
      await this.api("/api/team/drones", { method: "POST", body: JSON.stringify({ config: base, code: this.examples["01_basic_stabilization.py"] || "" }) });
      await this.refreshTeamDrones();
      this.toast("Added drone to team fleet", "success");
      this.render();
    } catch (e) { this.toast(e.message, "error"); }
  },

  async deleteTeamDrone(droneId) {
    try {
      await this.api(`/api/team/drones/${droneId}`, { method: "DELETE" });
      await this.refreshTeamDrones();
      this.toast("Removed drone");
      this.render();
    } catch (e) { this.toast(e.message, "error"); }
  },

  // --- Drone Builder & Sensor Actions ---
  selectEditingDrone(droneId) {
    const found = this.teamDrones.find((d) => d.drone_id === droneId);
    if (!found) return;
    this.editingDrone = JSON.parse(JSON.stringify(found.config));
    this.editingValidation = found.validation;
    this.render();
  },

  async revalidateEditingDrone() {
    if (!this.editingDrone) return;
    try {
      this.editingValidation = await this.api("/api/drones/validate", { method: "POST", body: JSON.stringify({ config: this.editingDrone }) });
    } catch {}
    this.render();
  },

  updateBuilderField(field, value) {
    this.editingDrone[field] = value;
    this.revalidateEditingDrone();
  },

  updateBatOffset(axis, value) {
    const arr = Array.from(this.editingDrone.battery_offset_m || [0, 0, 0]);
    arr[axis] = Number(value) || 0;
    this.editingDrone.battery_offset_m = arr;
    this.revalidateEditingDrone();
  },

  toggleBuilderWiring(checked) {
    this.uiState.showWiring = checked;
    if (this.drone3d) this.drone3d.showWiring = checked;
  },

  async applyRecommendedWiring() {
    try {
      const res = await this.api("/api/drones/standard-wiring", { method: "POST", body: JSON.stringify({ config: this.editingDrone }) });
      this.editingDrone.wiring = res.wiring;
      this.toast("Applied standard wiring harness — review & save", "success");
      await this.revalidateEditingDrone();
    } catch (e) { this.toast(e.message, "error"); }
  },

  addWireConnection() {
    const w = {
      source: document.getElementById("wire-src").value,
      source_port: document.getElementById("wire-src-port").value.trim(),
      target: document.getElementById("wire-dst").value,
      target_port: document.getElementById("wire-dst-port").value.trim(),
    };
    this.editingDrone.wiring = this.editingDrone.wiring || [];
    this.editingDrone.wiring.push(w);
    this.revalidateEditingDrone();
  },

  removeWire(idx) {
    this.editingDrone.wiring.splice(idx, 1);
    this.revalidateEditingDrone();
  },

  loadPreset(kind) {
    const id = this.editingDrone.drone_id;
    if (kind === "track_a") {
      Object.assign(this.editingDrone, {
        name: "Vortex-5 Track A", frame_id: "frame_5in", motor_id: "motor_2207_1850kv",
        propeller_id: "prop_5x31", esc_id: "esc_45a", fc_id: "fc_f722", battery_id: "bat_4s_1550",
        gripper_id: null, battery_offset_m: [0, 0, -0.015],
        sensors: [
          { sensor_id: "cam_pi3_wide", mount_name: "front", offset_m: [0.075, 0, 0.01], pitch_deg: 0, yaw_deg: 0, custom_params: {} },
          { sensor_id: "lidar_360_std", mount_name: "top", offset_m: [0, 0, 0.055], pitch_deg: 0, yaw_deg: 0, custom_params: {} },
          { sensor_id: "baro_bmp390", mount_name: "top", offset_m: [-0.02, 0, 0.02], pitch_deg: 0, yaw_deg: 0, custom_params: {} },
          { sensor_id: "ultrasonic_down", mount_name: "bottom", offset_m: [0.02, 0, -0.025], pitch_deg: 0, yaw_deg: 0, custom_params: {} },
        ],
      });
    } else if (kind === "track_b") {
      Object.assign(this.editingDrone, {
        name: "Strider-7 Gripper", frame_id: "frame_7in", motor_id: "motor_2806_1300kv",
        propeller_id: "prop_7x35", esc_id: "esc_65a", fc_id: "fc_h743", battery_id: "bat_4s_2600",
        gripper_id: "gripper_standard", battery_offset_m: [0, 0, 0.030],
        sensors: [
          { sensor_id: "cam_pi3_wide", mount_name: "front", offset_m: [0.095, 0, 0.015], pitch_deg: -18, yaw_deg: 0, custom_params: {} },
          { sensor_id: "cam_pi3_std", mount_name: "downward_cam", offset_m: [0.035, 0, -0.035], pitch_deg: -85, yaw_deg: 0, custom_params: {} },
          { sensor_id: "lidar_360_std", mount_name: "top", offset_m: [0, 0, 0.068], pitch_deg: 0, yaw_deg: 0, custom_params: {} },
          { sensor_id: "baro_bmp390", mount_name: "top", offset_m: [-0.02, 0, 0.025], pitch_deg: 0, yaw_deg: 0, custom_params: {} },
          { sensor_id: "ultrasonic_down", mount_name: "bottom", offset_m: [0.03, 0, -0.030], pitch_deg: 0, yaw_deg: 0, custom_params: {} },
        ],
      });
    } else {
      Object.assign(this.editingDrone, {
        name: "Apex-3 Micro", frame_id: "frame_3in", motor_id: "motor_1404_3800kv",
        propeller_id: "prop_3x25", esc_id: "esc_20a", fc_id: "fc_f405", battery_id: "bat_2s_850",
        gripper_id: null, battery_offset_m: [0, 0, -0.012],
        sensors: [
          { sensor_id: "cam_pi3_std", mount_name: "front", offset_m: [0.05, 0, 0.008], pitch_deg: 0, yaw_deg: 0, custom_params: {} },
          { sensor_id: "baro_ms5611", mount_name: "top", offset_m: [0, 0, 0.015], pitch_deg: 0, yaw_deg: 0, custom_params: {} },
          { sensor_id: "ultrasonic_down", mount_name: "bottom", offset_m: [0, 0, -0.018], pitch_deg: 0, yaw_deg: 0, custom_params: {} },
        ],
      });
    }
    this.editingDrone.drone_id = id;
    this.applyRecommendedWiring();
  },

  addSensor(sensorId) {
    const spec = this.catalog.sensors.find((s) => s.id === sensorId);
    const mount = spec.category === "camera" ? "front" : spec.category === "lidar" ? "top" : spec.category === "ultrasonic" ? "bottom" : "top";
    const off = mount === "front" ? [0.08, 0, 0.01] : mount === "bottom" ? [0.02, 0, -0.025] : [0, 0, 0.055];
    this.editingDrone.sensors.push({ sensor_id: sensorId, mount_name: mount, offset_m: off, pitch_deg: 0, yaw_deg: 0, custom_params: {} });
    this.revalidateEditingDrone();
  },

  removeSensor(idx) {
    this.editingDrone.sensors.splice(idx, 1);
    this.revalidateEditingDrone();
  },

  updateSensorField(idx, field, val) {
    this.editingDrone.sensors[idx][field] = val;
    this.revalidateEditingDrone();
  },

  updateSensorOffset(idx, axis, val) {
    const arr = Array.from(this.editingDrone.sensors[idx].offset_m);
    arr[axis] = Number(val) || 0;
    this.editingDrone.sensors[idx].offset_m = arr;
    this.revalidateEditingDrone();
  },

  updateSensorParam(idx, key, val) {
    this.editingDrone.sensors[idx].custom_params = this.editingDrone.sensors[idx].custom_params || {};
    this.editingDrone.sensors[idx].custom_params[key] = val;
    this.revalidateEditingDrone();
  },

  async saveCurrentDrone() {
    try {
      const res = await this.api("/api/team/drones", { method: "POST", body: JSON.stringify({ config: this.editingDrone }) });
      this.editingValidation = res.validation;
      await this.refreshTeamDrones();
      this.toast(res.validation.valid ? "Drone build saved & validated!" : "Saved (fix errors before competition launch)", res.validation.valid ? "success" : "error");
      this.render();
    } catch (e) { this.toast(e.message, "error"); }
  },

  // --- Python IDE Actions ---
  selectIdeDrone(droneId) {
    const found = this.teamDrones.find((d) => d.drone_id === droneId);
    if (!found) return;
    this.uiState.ideDroneId = droneId;
    this.uiState.ideCode = found.code;
    this.uiState.codeCheck = null;
    this.render();
  },

  loadExampleIntoIde(fname) {
    if (!fname || !this.examples[fname]) return;
    this.uiState.ideCode = this.examples[fname];
    const ta = document.getElementById("ide-textarea");
    if (ta) ta.value = this.uiState.ideCode;
    this.toast(`Loaded ${fname}`);
  },

  async checkIdeCode() {
    const code = document.getElementById("ide-textarea").value;
    this.uiState.ideCode = code;
    try {
      this.uiState.codeCheck = await this.api("/api/code/validate", { method: "POST", body: JSON.stringify({ code }) });
      this.render();
    } catch (e) { this.toast(e.message, "error"); }
  },

  async saveIdeCode() {
    const ta = document.getElementById("ide-textarea");
    if (ta) this.uiState.ideCode = ta.value;
    const found = this.teamDrones.find((d) => d.drone_id === this.uiState.ideDroneId) || this.teamDrones[0];
    if (!found) return;
    try {
      const res = await this.api("/api/team/drones", {
        method: "POST",
        body: JSON.stringify({ config: found.config, code: this.uiState.ideCode }),
      });
      this.uiState.codeCheck = { valid: (res.code_violations || []).length === 0, violations: res.code_violations || [] };
      await this.refreshTeamDrones();
      this.toast("Autonomy script saved to shared team room", "success");
      this.render();
    } catch (e) { this.toast(e.message, "error"); }
  },

  // --- Simulation WebSocket & Controls ---
  connectSimWs(roomId) {
    this.disconnectSimWs();
    const proto = location.protocol === "https:" ? "wss:" : "ws:";
    const url = `${proto}//${location.host}/ws/room/${roomId}?token=${encodeURIComponent(this.token)}&view=${this.simViewMode}`;
    const ws = new WebSocket(url);
    this.simWs = ws;
    ws.onmessage = (ev) => {
      const msg = JSON.parse(ev.data);
      if (msg.type === "sim_frame") {
        this.simTelemetry = msg.telemetry;
        this.simViewers = msg.viewers || [];
        if (msg.frame_b64) this.lastSimFrameB64 = msg.frame_b64;
        this._patchSimLiveUI();
      }
    };
    ws.onerror = () => this.toast("Simulation stream disconnected", "error");
  },

  disconnectSimWs() {
    if (this.simWs) { try { this.simWs.close(); } catch {} this.simWs = null; }
  },

  _patchSimLiveUI() {
    if (this.currentView !== "sim") return;
    this.updateTopbar();
    // Fast DOM update of video frame & LiDAR without destroying mouse drag state
    const img = document.getElementById("sim-video-img");
    if (img && this.lastSimFrameB64 && this.simViewMode !== "lidar") {
      img.src = `data:image/jpeg;base64,${this.lastSimFrameB64}`;
    }
    if (this.simViewMode === "lidar") {
      this._drawLidarNow();
    }
    // Re-render telemetry panel periodically (every 300ms) so dragging stays buttery smooth
    const now = performance.now();
    if (!this._lastFullSimRender || now - this._lastFullSimRender > 320) {
      if (!this.orbitState.dragging) {
        this._lastFullSimRender = now;
        this.render();
      }
    }
  },

  _drawLidarNow() {
    const c = document.getElementById("sim-lidar-canvas");
    if (!c || !this.simTelemetry) return;
    const dObj = this.simTelemetry.drones || {};
    const fid = this.simTelemetry.focus_drone_id || Object.keys(dObj)[0];
    LidarRenderer.draw(c, dObj[fid] && dObj[fid].lidar);
  },

  _bindSimViewportOrbit() {
    const vp = document.getElementById("sim-viewport");
    if (!vp || vp.dataset.bound) return;
    vp.dataset.bound = "1";
    vp.addEventListener("mousedown", (e) => {
      if (this.simViewMode !== "third_person") return;
      this.orbitState.dragging = true;
      this.orbitState.lx = e.clientX;
      this.orbitState.ly = e.clientY;
    });
    window.addEventListener("mouseup", () => (this.orbitState.dragging = false));
    vp.addEventListener("mousemove", (e) => {
      if (!this.orbitState.dragging) return;
      this.orbitState.azimuth = (this.orbitState.azimuth - (e.clientX - this.orbitState.lx) * 0.55 + 360) % 360;
      this.orbitState.elevation = Math.max(-85, Math.min(-5, this.orbitState.elevation - (e.clientY - this.orbitState.ly) * 0.45));
      this.orbitState.lx = e.clientX;
      this.orbitState.ly = e.clientY;
      this._sendOrbit();
    });
    vp.addEventListener("wheel", (e) => {
      if (this.simViewMode !== "third_person") return;
      e.preventDefault();
      this.orbitState.distance = Math.max(1.2, Math.min(16, this.orbitState.distance * (e.deltaY > 0 ? 1.09 : 0.92)));
      this._sendOrbit();
    }, { passive: false });
  },

  _sendOrbit() {
    if (this.simWs && this.simWs.readyState === 1) {
      this.simWs.send(JSON.stringify({
        type: "orbit",
        azimuth: this.orbitState.azimuth,
        elevation: this.orbitState.elevation,
        distance: this.orbitState.distance,
      }));
    }
  },

  setSimViewMode(mode) {
    this.simViewMode = mode;
    if (this.simWs && this.simWs.readyState === 1) {
      this.simWs.send(JSON.stringify({ type: "set_view", view_mode: mode }));
    }
    this.render();
  },

  setSimFocusDrone(droneId) {
    if (this.simWs && this.simWs.readyState === 1) {
      this.simWs.send(JSON.stringify({ type: "orbit", focus_drone_id: droneId }));
    }
  },

  async simAction(action) {
    try {
      if (this.activeSimRoomId === "final_arena") {
        await this.api("/api/host/final-arena/control", { method: "POST", body: JSON.stringify({ action }) });
      } else if (this.user && this.user.role === "host" && (!this.team || this.activeSimRoomId !== this.team.team_id)) {
        await this.api(`/api/host/room/${this.activeSimRoomId}/control`, { method: "POST", body: JSON.stringify({ action }) });
      } else {
        await this.api(`/api/sim/${action}`, { method: "POST" });
      }
      this.toast(`Simulation: ${action}`, "success");
    } catch (e) { this.toast(e.message, "error"); }
  },

  async seekReplay(idx) {
    try {
      await this.api("/api/sim/replay/seek", {
        method: "POST",
        body: JSON.stringify({ room_id: this.activeSimRoomId, frame_index: Number(idx) }),
      });
    } catch (e) { this.toast(e.message, "error"); }
  },

  openFinalArenaSpectator() {
    this.activeSimRoomId = "final_arena";
    this.navigate("sim");
  },

  // --- Leaderboard Filters ---
  setLeaderboardFilter(track, mode, finalOnly) {
    if (track !== null) this.uiState.lbTrack = track;
    if (mode !== null) this.uiState.lbMode = mode;
    if (finalOnly !== null) this.uiState.lbFinalOnly = finalOnly;
    this.refreshLeaderboard().then(() => this.render());
  },

  // --- Host Actions ---
  async hostRoomControl(teamId, action) {
    try {
      await this.api(`/api/host/room/${teamId}/control`, { method: "POST", body: JSON.stringify({ action }) });
      this.toast(`Team room ${action}`, "success");
      await this.refreshHostOverview();
    } catch (e) { this.toast(e.message, "error"); }
  },

  async hostInspectTeam(teamId) {
    try {
      this.hostInspection = await this.api(`/api/host/room/${teamId}/inspect`);
      this.render();
    } catch (e) { this.toast(e.message, "error"); }
  },

  hostWatchRoom(teamId) {
    this.activeSimRoomId = teamId;
    this.navigate("sim");
  },

  async hostLoadFinalArena() {
    const cbs = Array.from(document.querySelectorAll(".final-team-cb:checked")).map((c) => c.value);
    try {
      await this.api("/api/host/final-arena/load", { method: "POST", body: JSON.stringify({ team_ids: cbs }) });
      this.toast(`Loaded ${cbs.length} team(s) into Main Competition Final Arena`, "success");
      await this.refreshHostOverview();
    } catch (e) { this.toast(e.message, "error"); }
  },

  async hostFinalControl(action) {
    try {
      await this.api("/api/host/final-arena/control", { method: "POST", body: JSON.stringify({ action }) });
      this.toast(`Final Arena: ${action}`, "success");
      await this.refreshHostOverview();
    } catch (e) { this.toast(e.message, "error"); }
  },

  async hostSaveSettings() {
    const body = {
      track: document.getElementById("hs-track").value,
      duration_s: Number(document.getElementById("hs-duration").value),
      seed: Number(document.getElementById("hs-seed").value),
      obstacle_density: Number(document.getElementById("hs-clutter").value),
      num_hoops: Number(document.getElementById("hs-hoops").value),
      hoop_diameter_m: Number(document.getElementById("hs-hoop-d").value),
      num_objects: Number(document.getElementById("hs-objs").value),
      num_drop_zones: Number(document.getElementById("hs-dz").value),
      max_drone_weight_kg: Number(document.getElementById("hs-maxw").value),
      max_frame_size_inch: Number(document.getElementById("hs-maxf").value),
      ranking_formula: document.getElementById("hs-rank").value,
      lab_length_x: Number(document.getElementById("hs-lx").value),
      lab_width_y: Number(document.getElementById("hs-wy").value),
    };
    try {
      await this.api("/api/host/settings", { method: "POST", body: JSON.stringify(body) });
      this.toast("Competition settings updated live!", "success");
      await this.refreshHostOverview();
    } catch (e) { this.toast(e.message, "error"); }
  },

  async hostResetLeaderboard() {
    try {
      await this.api("/api/host/reset-leaderboard", { method: "POST" });
      this.toast("Leaderboard cleared", "success");
      await this.refreshLeaderboard();
      await this.refreshHostOverview();
    } catch (e) { this.toast(e.message, "error"); }
  },
};

window.addEventListener("DOMContentLoaded", () => App.init());
