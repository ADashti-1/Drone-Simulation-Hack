/* Main Frontend Application Controller & State Coordinator */
window.App = {
  // Neutral/cool drone palette that never overlaps Track A orange hoops or Track B emerald drop zones
  DRONE_PALETTE: ["#3b82f6", "#6366f1", "#64748b", "#0ea5e9", "#94a3b8", "#e2e8f0"],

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
  pendingJoinCode: "",
  _deferredInstallPrompt: null,
  VALID_VIEWS: new Set([
    "dashboard", "competition", "builder", "catalog", "sensors",
    "ide", "sim", "team", "leaderboard", "help", "host",
  ]),

  activeSimRoomId: null,
  simViewMode: "third_person",
  simTelemetry: null,
  simViewers: [],
  lastSimFrameB64: null,

  uiState: {
    catalogTab: "frames",
    showWiring: true,
    ideDroneId: null,
    ideCode: null,
    ideJumpLine: null,
    codeCheck: null,
    lbTrack: "all",
    lbMode: "team",
    lbFinalOnly: false,
    finalArenaSelection: new Set(),
  },

  esc(s) {
    return String(s ?? "").replace(/[&<>"']/g, (c) => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
    }[c]));
  },

  toast(msg, kind = "info") {
    const c = document.getElementById("toast-container");
    if (!c) return;
    while (c.children.length >= 3) {
      c.firstElementChild.remove();
    }
    const el = document.createElement("div");
    el.className = `toast ${kind === "error" ? "toast-error" : kind === "success" ? "toast-success" : ""}`;
    el.setAttribute("role", "status");
    el.textContent = msg;
    c.appendChild(el);
    setTimeout(() => el.remove(), 3400);
  },

  api(path, opts = {}) {
    return window.ApiClient.request(path, opts);
  },

  getDefaultTrackScriptName() {
    const track = (this.competition && this.competition.track) || "track_a";
    if (track === "track_b" && this.examples["06_track_b_autonomous_retrieval.py"]) {
      return "06_track_b_autonomous_retrieval.py";
    }
    if (this.examples["04_track_a_autonomous_hoops.py"]) {
      return "04_track_a_autonomous_hoops.py";
    }
    const keys = Object.keys(this.examples || {});
    return keys[0] || null;
  },

  async init() {
    this._bindGlobalChrome();
    this._initPwaAndDeepLinks();

    window.ApiClient.onUnauthorized = () => {
      if (!this.user) return;
      window.ApiClient.disconnectRoom();
      window.ApiClient.setToken("");
      this.user = null;
      this.team = null;
      this.teamDrones = [];
      this.toast("Session expired — please sign in again", "error");
      this.showAuth();
    };

    window.ApiClient.onServerStatusChange = (status) => {
      this._updateServerIndicators(status);
    };

    window.ApiClient.setRoomListeners({
      onStatus: (wsStatus) => {
        if (window.SimController) window.SimController.onWsStatus(wsStatus);
        this.updateTopbar();
      },
      onFrame: (msg) => {
        this.simTelemetry = msg.telemetry;
        this.simViewers = msg.viewers || [];
        if (msg.frame_b64) this.lastSimFrameB64 = msg.frame_b64;
        this.updateTopbar();
        if (this.currentView === "sim" && window.SimController) {
          window.SimController.onFrame(msg);
        } else if (this.currentView === "ide" && window.IdeWorkspace) {
          window.IdeWorkspace.syncDiagnosticsFromState();
        }
      },
      onRoomEvent: (msg) => {
        this._handleRoomEvent(msg);
      },
      onError: (errMsg) => {
        this.toast(errMsg, "error");
      },
    });

    await window.ApiClient.loadAppConfig();
    await this._bootstrapBackend();
  },

  _initPwaAndDeepLinks() {
    // Capture shareable team invite links (?join=A1B2C3)
    try {
      const params = new URLSearchParams(window.location.search);
      const joinCode = (params.get("join") || "").trim().toUpperCase();
      if (joinCode) {
        this.pendingJoinCode = joinCode;
      }
    } catch {}

    // Restore initial view from URL hash (#ide, #sim, #builder, etc.)
    const initialHash = (window.location.hash || "").replace(/^#/, "").trim();
    if (this.VALID_VIEWS.has(initialHash)) {
      this.currentView = initialHash;
    }

    const syncFromHash = () => {
      const h = (window.location.hash || "").replace(/^#/, "").trim();
      if (this.VALID_VIEWS.has(h) && h !== this.currentView) {
        if (h === "host" && (!this.user || this.user.role !== "host")) return;
        this.navigate(h, true);
      }
    };
    window.addEventListener("hashchange", syncFromHash);
    window.addEventListener("popstate", syncFromHash);

    // Register PWA Service Worker (works over HTTPS and localhost)
    if ("serviceWorker" in navigator && (window.location.protocol === "https:" || window.location.hostname === "localhost" || window.location.hostname === "127.0.0.1")) {
      navigator.serviceWorker.register("./sw.js").catch(() => {});
    }

    // Capture browser install prompt for native-like desktop/mobile install button
    window.addEventListener("beforeinstallprompt", (e) => {
      e.preventDefault();
      this._deferredInstallPrompt = e;
      const btn = document.getElementById("pwa-install-btn");
      if (btn) btn.classList.remove("hidden");
    });

    window.addEventListener("appinstalled", () => {
      this._deferredInstallPrompt = null;
      const btn = document.getElementById("pwa-install-btn");
      if (btn) btn.classList.add("hidden");
      this.toast("DroneSim installed as an app", "success");
    });
  },

  async promptPwaInstall() {
    if (!this._deferredInstallPrompt) return;
    const promptEvt = this._deferredInstallPrompt;
    this._deferredInstallPrompt = null;
    try {
      promptEvt.prompt();
      await promptEvt.userChoice;
    } catch {}
    const btn = document.getElementById("pwa-install-btn");
    if (btn) btn.classList.add("hidden");
  },

  _copyText(text, successMsg) {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(
        () => this.toast(successMsg, "success"),
        () => this.toast(text, "info")
      );
    } else {
      this.toast(text, "info");
    }
  },

  buildShareableUrl(extraParams = {}, hashView = "") {
    const url = new URL(window.location.href);
    url.search = "";
    if (window.ApiClient.manualServerUrl) {
      url.searchParams.set("server", window.ApiClient.manualServerUrl);
    }
    Object.entries(extraParams || {}).forEach(([k, v]) => {
      if (v) url.searchParams.set(k, String(v));
    });
    url.hash = hashView ? `#${hashView}` : (this.currentView ? `#${this.currentView}` : "");
    return url.toString();
  },

  copyShareableAppUrl() {
    this._copyText(this.buildShareableUrl(), "Shareable app link copied");
  },

  async _bootstrapBackend() {
    const health = await window.ApiClient.checkHealth();
    if (!health) {
      this.showAuth();
      this.render();
      return;
    }

    try {
      const [catData, exData] = await Promise.all([
        this.api("api/catalog", { skipUnauthorizedHandler: true }),
        this.api("api/examples", { skipUnauthorizedHandler: true }),
      ]);
      this.catalog = catData.catalog;
      this.competition = catData.competition;
      this.examples = exData.examples || {};
    } catch (e) {
      this.toast(`Failed to load catalog: ${e.message}`, "error");
    }

    if (window.ApiClient.token) {
      try {
        await this.loadUserSession();
        this.hideAuth();
        if (this.pendingJoinCode && !this.team) {
          this.currentView = "team";
        }
        if (this.currentView === "host" && (!this.user || this.user.role !== "host")) {
          this.currentView = "dashboard";
        }
        this.navigate(this.currentView, true);
        return;
      } catch {
        window.ApiClient.setToken("");
        this.showAuth();
      }
    } else {
      this.showAuth();
    }
    this.render();
  },

  _bindGlobalChrome() {
    document.querySelectorAll("#main-nav .nav-item").forEach((btn) => {
      btn.addEventListener("click", () => {
        this.closeSidebar();
        this.navigate(btn.dataset.view);
      });
    });

    // Delegated click handler inside view-container (avoids unescaped inline JS strings)
    const vc = document.getElementById("view-container");
    if (vc) {
      vc.addEventListener("click", (e) => {
        const btn = e.target.closest("button");
        if (!btn) return;

        if (btn.dataset.dashBuild) {
          this.selectEditingDrone(btn.dataset.dashBuild);
          this.navigate("builder");
        } else if (btn.dataset.dashCode) {
          this.uiState.ideDroneId = btn.dataset.dashCode;
          this.navigate("ide");
        } else if (btn.dataset.catalogTab) {
          this.uiState.catalogTab = btn.dataset.catalogTab;
          this.render();
        } else if (btn.dataset.addSensor) {
          this.addSensor(btn.dataset.addSensor);
        } else if (btn.dataset.copyCode) {
          this._copyText(btn.dataset.copyCode, "Invite code copied");
        } else if (btn.dataset.copyInviteLink) {
          const link = this.buildShareableUrl({ join: btn.dataset.copyInviteLink }, "team");
          this._copyText(link, "Shareable team invite link copied");
        } else if (btn.dataset.teamEdit) {
          this.selectEditingDrone(btn.dataset.teamEdit);
          this.navigate("builder");
        } else if (btn.dataset.teamCode) {
          this.uiState.ideDroneId = btn.dataset.teamCode;
          this.navigate("ide");
        } else if (btn.dataset.teamDelete) {
          this.deleteTeamDrone(btn.dataset.teamDelete);
        } else if (btn.dataset.hostCtrl && btn.dataset.teamId) {
          this.hostRoomControl(btn.dataset.teamId, btn.dataset.hostCtrl);
        } else if (btn.dataset.hostInspect) {
          this.hostInspectTeam(btn.dataset.hostInspect);
        } else if (btn.dataset.hostWatch) {
          this.hostWatchRoom(btn.dataset.hostWatch);
        }
      });
    }

    // Close server modal on backdrop click or Escape
    window.addEventListener("keydown", (e) => {
      if (e.key === "Escape") {
        this.closeServerModal();
        this.closeSidebar();
      }
    });
  },

  _updateServerIndicators(status) {
    const pill = document.getElementById("topbar-server-pill");
    const authStatus = document.getElementById("auth-server-status");
    const authInput = document.getElementById("auth-server-url");
    const modalInput = document.getElementById("server-modal-url");
    const modalStatus = document.getElementById("server-modal-status");

    if (pill) {
      pill.className = `btn btn-xs server-pill ${status.reachable ? "server-online" : "server-offline"}`;
      const effective = status.effectiveUrl || status.customUrl || "";
      const hostLabel = effective ? effective.replace(/^https?:\/\//, "") : window.location.host;
      pill.innerHTML = `<span class="status-dot"></span><span class="mono">${this.esc(hostLabel)}</span>`;
      pill.title = status.reachable
        ? `Connected to ${status.serverUrl}${status.info && status.info.version ? ` (v${status.info.version})` : ""}`
        : `Offline: ${status.error || "Cannot reach server"}`;
    }
    if (authStatus) {
      authStatus.className = `pill ${status.reachable ? "pill-green" : "pill-red"}`;
      authStatus.textContent = status.reachable ? "CONNECTED" : "UNREACHABLE";
    }
    if (authInput && document.activeElement !== authInput) {
      authInput.value = status.customUrl || "";
    }
    if (modalInput && document.activeElement !== modalInput) {
      modalInput.value = status.customUrl || "";
    }
    if (modalStatus) {
      modalStatus.className = status.reachable ? "info-banner" : "error-banner";
      modalStatus.textContent = status.reachable
        ? `Connected to ${status.serverUrl}${status.info && status.info.version ? ` (v${status.info.version})` : ""}`
        : `Cannot reach ${status.serverUrl}: ${status.error || "Connection failed"}`;
    }
  },

  // --- Responsive Sidebar & Server Endpoint Modal ---
  toggleSidebar() {
    document.body.classList.toggle("sidebar-open");
  },

  closeSidebar() {
    document.body.classList.remove("sidebar-open");
  },

  openServerModal() {
    const m = document.getElementById("server-modal");
    if (!m) return;
    const inp = document.getElementById("server-modal-url");
    if (inp) {
      inp.value = window.ApiClient.manualServerUrl || "";
      inp.placeholder = window.ApiClient.defaultServerUrl
        ? `Default: ${window.ApiClient.defaultServerUrl}`
        : "Leave blank for same-origin (or https://...)";
    }
    m.classList.remove("hidden");
    window.ApiClient.checkHealth();
  },

  closeServerModal() {
    const m = document.getElementById("server-modal");
    if (m) m.classList.add("hidden");
  },

  async resetServerUrl(fromModal = false) {
    await this.applyServerUrl("", fromModal);
  },

  async applyServerUrl(rawUrl, fromModal = false) {
    window.ApiClient.disconnectRoom();
    window.ApiClient.setServerUrl(rawUrl);
    const info = await window.ApiClient.checkHealth();
    if (!info) {
      this.toast(`Could not connect to ${window.ApiClient.getDisplayServerUrl()}`, "error");
      return;
    }
    this.toast(`Connected to ${window.ApiClient.getDisplayServerUrl()}`, "success");
    if (fromModal) this.closeServerModal();
    await this._bootstrapBackend();
  },

  // --- Auth ---
  showAuth() {
    const el = document.getElementById("auth-overlay");
    if (el) el.classList.remove("hidden");
    const inp = document.getElementById("auth-server-url");
    if (inp) {
      inp.value = window.ApiClient.manualServerUrl || "";
      inp.placeholder = window.ApiClient.defaultServerUrl
        ? `Default: ${window.ApiClient.defaultServerUrl}`
        : "Leave blank for this server (or https://...)";
    }
  },

  hideAuth() {
    const el = document.getElementById("auth-overlay");
    if (el) el.classList.add("hidden");
  },

  setAuthMode(mode) {
    this.authMode = mode;
    document.getElementById("tab-login").classList.toggle("active", mode === "login");
    document.getElementById("tab-register").classList.toggle("active", mode === "register");
    document.getElementById("auth-submit-btn").textContent = mode === "login" ? "Sign In" : "Create Account";
  },

  async submitAuth(e) {
    e.preventDefault();
    const errEl = document.getElementById("auth-error");
    errEl.classList.add("hidden");

    const srvInp = document.getElementById("auth-server-url");
    if (srvInp && srvInp.value.trim() !== (window.ApiClient.manualServerUrl || "")) {
      window.ApiClient.setServerUrl(srvInp.value.trim());
      const ok = await window.ApiClient.checkHealth();
      if (!ok) {
        errEl.textContent = `Server unreachable at ${window.ApiClient.getDisplayServerUrl()}`;
        errEl.classList.remove("hidden");
        return;
      }
      try {
        const [catData, exData] = await Promise.all([
          this.api("api/catalog", { skipUnauthorizedHandler: true }),
          this.api("api/examples", { skipUnauthorizedHandler: true }),
        ]);
        this.catalog = catData.catalog;
        this.competition = catData.competition;
        this.examples = exData.examples || {};
      } catch {}
    }

    const username = document.getElementById("auth-username").value.trim();
    const password = document.getElementById("auth-password").value;
    try {
      const ep = this.authMode === "login" ? "api/auth/login" : "api/auth/register";
      const data = await this.api(ep, {
        method: "POST",
        body: JSON.stringify({ username, password }),
        skipAuth: true,
        skipUnauthorizedHandler: true,
      });
      window.ApiClient.setToken(data.token);
      await this.loadUserSession();
      this.hideAuth();
      this.toast(`Signed in as ${this.user.username}`, "success");
      if (this.pendingJoinCode && !this.team) {
        this.navigate("team");
      } else {
        this.navigate(this.currentView, true);
      }
    } catch (err) {
      errEl.textContent = err.message;
      errEl.classList.remove("hidden");
    }
  },

  async logout() {
    await window.ApiClient.logout();
    this.user = null;
    this.team = null;
    this.teamDrones = [];
    this.editingDrone = null;
    this.activeSimRoomId = null;
    this.simTelemetry = null;
    this.lastSimFrameB64 = null;
    this.showAuth();
  },

  async loadUserSession() {
    const me = await this.api("api/auth/me");
    this.user = me;
    this.team = me.team;
    document.getElementById("ui-username").textContent = me.username;
    document.getElementById("ui-user-meta").textContent = `${me.role.toUpperCase()}${me.team ? " · " + me.team.name : ""}`;
    const isHost = me.role === "host";
    document.getElementById("host-nav-btn").classList.toggle("hidden", !isHost);
    document.getElementById("host-nav-divider").classList.toggle("hidden", !isHost);
    await this.refreshTeamDrones();
    await this.refreshLeaderboard();
    if (isHost) await this.refreshHostOverview(false);
    this.updateTopbar();
  },

  updateTopbar() {
    const c = this.competition || {};
    const tp = document.getElementById("topbar-track-pill");
    if (tp) {
      tp.textContent = c.track === "track_b" ? "TRACK B: RETRIEVAL" : "TRACK A: HOOPS";
      tp.className = `pill ${c.track === "track_b" ? "pill-amber" : "pill-cyan"}`;
    }
    const teamPill = document.getElementById("topbar-team-pill");
    if (teamPill) {
      teamPill.textContent = this.team ? `TEAM: ${this.team.name}` : "NO TEAM";
      teamPill.className = `pill ${this.team ? "pill-green" : "pill-muted"}`;
    }
    const sp = document.getElementById("topbar-sim-pill");
    if (sp) {
      const st = (this.simTelemetry && this.simTelemetry.status) || "idle";
      sp.textContent = `SIM: ${st.toUpperCase()}`;
      sp.className = `pill ${st === "running" ? "pill-green" : st === "error" ? "pill-red" : "pill-muted"}`;
    }
  },

  async refreshTeamDrones() {
    if (!this.team) {
      this.teamDrones = [];
      this.editingDrone = null;
      this.uiState.ideDroneId = null;
      this.uiState.ideCode = null;
      return;
    }
    const data = await this.api("api/team/drones");
    this.teamDrones = data.drones || [];
    if (this.teamDrones.length) {
      const keep = this.editingDrone && this.teamDrones.find((d) => d.drone_id === this.editingDrone.drone_id);
      const chosen = keep || this.teamDrones[0];
      this.editingDrone = JSON.parse(JSON.stringify(chosen.config));
      this.editingValidation = chosen.validation;

      // Fix stale IDE drone selection when a drone is deleted
      const ideFound = this.teamDrones.find((d) => d.drone_id === this.uiState.ideDroneId);
      if (!ideFound) {
        this.uiState.ideDroneId = chosen.drone_id;
        this.uiState.ideCode = chosen.code;
      }
    } else {
      this.editingDrone = null;
      this.uiState.ideDroneId = null;
      this.uiState.ideCode = null;
    }
  },

  async refreshLeaderboard() {
    try {
      const q = new URLSearchParams({
        mode: this.uiState.lbMode,
        final_only: String(this.uiState.lbFinalOnly),
      });
      if (this.uiState.lbTrack !== "all") q.set("track", this.uiState.lbTrack);
      const d = await this.api(`api/leaderboard?${q.toString()}`);
      this.leaderboard = d.leaderboard || [];
      if (d.competition) this.competition = d.competition;
    } catch {}
  },

  async refreshLeaderboardAndRender() {
    await this.refreshLeaderboard();
    if (this.currentView === "leaderboard" || this.currentView === "dashboard") {
      this.render();
    }
  },

  async refreshHostOverview(shouldRender = true) {
    if (!this.user || this.user.role !== "host") return;
    try {
      this.hostOverview = await this.api("api/host/overview");
      if (this.hostOverview.settings) this.competition = this.hostOverview.settings;
      if (shouldRender && this.currentView === "host") this.render();
    } catch {}
  },

  _handleRoomEvent(msg) {
    const evt = msg.event || msg.kind || "";
    if (evt === "fleet_updated") {
      this.refreshTeamDrones().then(() => {
        if (this.currentView === "team" || this.currentView === "dashboard") this.render();
      });
    } else if (evt === "settings_updated") {
      if (msg.settings) this.competition = msg.settings;
      this.updateTopbar();
      if (this.currentView === "competition" || this.currentView === "dashboard") this.render();
    }
  },

  navigate(view, fromHash = false) {
    if (!this.VALID_VIEWS.has(view)) view = "dashboard";
    if (this.currentView === "sim" && view !== "sim") {
      if (window.SimController) window.SimController.destroy();
      window.ApiClient.disconnectRoom();
    }
    if (this.currentView === "ide" && view !== "ide" && window.IdeWorkspace) {
      window.IdeWorkspace.destroy();
    }
    if (this.drone3d && view !== "builder") {
      this.drone3d.destroy();
      this.drone3d = null;
    }

    this.currentView = view;
    if (!fromHash) {
      const targetHash = `#${view}`;
      if (window.location.hash !== targetHash) {
        try {
          window.history.pushState(null, "", targetHash);
        } catch {
          window.location.hash = targetHash;
        }
      }
    }
    document.querySelectorAll("#main-nav .nav-item").forEach((b) => {
      b.classList.toggle("active", b.dataset.view === view);
    });

    const titles = {
      dashboard: "Dashboard",
      competition: "Competition",
      builder: "Drone Builder",
      catalog: "Component Library",
      sensors: "Sensor Configuration",
      ide: "Python IDE",
      sim: "Simulation Lab",
      team: "Team Room",
      leaderboard: "Leaderboard",
      help: "API & Reference",
      host: "Host Control Panel",
    };
    document.getElementById("page-title").textContent = titles[view] || view;

    // Reset IDE full-bleed mode class on view-container
    const vc = document.getElementById("view-container");
    if (vc) vc.classList.toggle("view-container-ide", view === "ide");

    if (view === "leaderboard") {
      this.render();
      this.refreshLeaderboard().then(() => {
        if (this.currentView === "leaderboard") this.render();
      });
      return;
    }
    if (view === "host") {
      this.render();
      this.refreshHostOverview(true);
      return;
    }
    if (view === "sim") {
      if (!this.activeSimRoomId && this.team) {
        this.activeSimRoomId = this.team.team_id;
      }
      this.render();
      if (this.activeSimRoomId) {
        window.ApiClient.connectRoom(
          this.activeSimRoomId,
          this.simViewMode,
          window.SimController ? window.SimController.focusDroneId : null
        );
      }
      return;
    }

    this.render();
  },

  render() {
    if (this.drone3d) {
      this.drone3d.destroy();
      this.drone3d = null;
    }
    if (window.IdeWorkspace && this.currentView !== "ide") {
      window.IdeWorkspace.destroy();
    }
    if (window.SimController && this.currentView !== "sim") {
      window.SimController.destroy();
    }

    this.updateTopbar();
    const container = document.getElementById("view-container");
    if (!container) return;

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
      if (c && window.Drone3DViewer) {
        this.drone3d = Drone3DViewer.create(c);
        this.drone3d.showWiring = this.uiState.showWiring !== false;
        this.drone3d.setData(this.editingDrone, this.catalog, this.editingValidation && this.editingValidation.specs);
      }
      ViewsBuilder.syncWirePortDefaults();
    } else if (this.currentView === "ide" && window.IdeWorkspace) {
      window.IdeWorkspace.mount(this);
    } else if (this.currentView === "sim" && window.SimController) {
      window.SimController.mount(this);
    } else if (this.currentView === "team" && this.pendingJoinCode && !this.team) {
      const joinInp = document.getElementById("join-team-code");
      if (joinInp && !joinInp.value) {
        joinInp.value = this.pendingJoinCode;
      }
    }
  },

  // --- Team Actions ---
  async createTeam() {
    const name = document.getElementById("new-team-name").value.trim();
    if (!name) return;
    try {
      const d = await this.api("api/teams/create", { method: "POST", body: JSON.stringify({ name }) });
      this.team = d.team;
      this.activeSimRoomId = this.team.team_id;
      await this.loadUserSession();
      this.toast(`Team '${this.team.name}' created`, "success");
      this.render();
    } catch (e) {
      this.toast(e.message, "error");
    }
  },

  async joinTeam() {
    const invite_code = document.getElementById("join-team-code").value.trim();
    if (!invite_code) return;
    try {
      const d = await this.api("api/teams/join", { method: "POST", body: JSON.stringify({ invite_code }) });
      this.team = d.team;
      this.pendingJoinCode = "";
      this.activeSimRoomId = this.team.team_id;
      await this.loadUserSession();
      this.toast(`Joined team '${this.team.name}'`, "success");
      this.render();
    } catch (e) {
      this.toast(e.message, "error");
    }
  },

  async leaveTeam() {
    try {
      await this.api("api/teams/leave", { method: "POST" });
      window.ApiClient.disconnectRoom();
      this.team = null;
      this.teamDrones = [];
      this.activeSimRoomId = null;
      this.simTelemetry = null;
      this.lastSimFrameB64 = null;
      await this.loadUserSession();
      this.toast("Left team");
      this.render();
    } catch (e) {
      this.toast(e.message, "error");
    }
  },

  async addTeamDrone() {
    const idx = this.teamDrones.length + 1;
    const base = this.editingDrone
      ? JSON.parse(JSON.stringify(this.editingDrone))
      : (this.teamDrones[0] ? JSON.parse(JSON.stringify(this.teamDrones[0].config)) : {});
    base.drone_id = `drone_${idx}_${Date.now().toString().slice(-4)}`;
    base.name = `Drone #${idx}`;
    base.color_hex = this.DRONE_PALETTE[(idx - 1) % this.DRONE_PALETTE.length];

    // CRITICAL MULTI-DRONE FIX: Default to active track starter script, NEVER 01_basic_stabilization.py!
    const starterName = this.getDefaultTrackScriptName();
    const starterCode = (starterName && this.examples[starterName])
      || (this.teamDrones[0] && this.teamDrones[0].code)
      || "def step(drone):\n    obs = drone.get_observation()\n    drone.set_motor_commands(*drone.stabilize_motors(target_altitude=1.5))\n";

    try {
      await this.api("api/team/drones", {
        method: "POST",
        body: JSON.stringify({ config: base, code: starterCode }),
      });
      await this.refreshTeamDrones();
      this.toast(`Added ${base.name} with ${starterName || "active track script"}`, "success");
      this.render();
    } catch (e) {
      this.toast(e.message, "error");
    }
  },

  async deleteTeamDrone(droneId) {
    try {
      await this.api(`api/team/drones/${encodeURIComponent(droneId)}`, { method: "DELETE" });
      await this.refreshTeamDrones();
      this.toast("Removed drone");
      this.render();
    } catch (e) {
      this.toast(e.message, "error");
    }
  },

  // --- Drone Builder & Sensor Actions ---
  selectEditingDrone(droneId) {
    const found = this.teamDrones.find((d) => d.drone_id === droneId);
    if (!found) return;
    this.editingDrone = JSON.parse(JSON.stringify(found.config));
    this.editingValidation = found.validation;
    if (this.currentView === "builder" || this.currentView === "sensors") {
      this.render();
    }
  },

  async revalidateEditingDrone(forceFullRender = false) {
    if (!this.editingDrone) return;
    try {
      this.editingValidation = await this.api("api/drones/validate", {
        method: "POST",
        body: JSON.stringify({ config: this.editingDrone }),
      });
    } catch {}

    if (this.currentView === "builder" && !forceFullRender) {
      // Patch specs, wiring, diagnostics & 3D canvas in place — keeps 3D orbit angle & input focus!
      ViewsBuilder.patchBuilderLive(this);
    } else {
      this.render();
    }
  },

  updateBuilderField(field, value) {
    this.editingDrone[field] = value;
    this.revalidateEditingDrone(false);
  },

  updateBatOffset(axis, value) {
    const arr = Array.from(this.editingDrone.battery_offset_m || [0, 0, 0]);
    arr[axis] = Number(value) || 0;
    this.editingDrone.battery_offset_m = arr;
    this.revalidateEditingDrone(false);
  },

  toggleBuilderWiring(checked) {
    this.uiState.showWiring = checked;
    if (this.drone3d) this.drone3d.showWiring = checked;
  },

  async applyRecommendedWiring() {
    try {
      const res = await this.api("api/drones/standard-wiring", {
        method: "POST",
        body: JSON.stringify({ config: this.editingDrone }),
      });
      this.editingDrone.wiring = res.wiring;
      this.toast("Applied standard wiring harness", "success");
      await this.revalidateEditingDrone(false);
    } catch (e) {
      this.toast(e.message, "error");
    }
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
    this.revalidateEditingDrone(false);
  },

  removeWire(idx) {
    this.editingDrone.wiring.splice(idx, 1);
    this.revalidateEditingDrone(false);
  },

  async loadPreset(kind) {
    const id = this.editingDrone.drone_id;
    const keepColor = this.editingDrone.color_hex || this.DRONE_PALETTE[0];
    if (kind === "track_a") {
      Object.assign(this.editingDrone, {
        name: "Vortex-5 Track A", frame_id: "frame_5in", motor_id: "motor_2207_1850kv",
        propeller_id: "prop_5x31", esc_id: "esc_45a", fc_id: "fc_f722", battery_id: "bat_4s_1550",
        gripper_id: null, battery_offset_m: [0, 0, -0.015], color_hex: keepColor,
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
        gripper_id: "gripper_standard", battery_offset_m: [0, 0, 0.030], color_hex: keepColor,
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
        gripper_id: null, battery_offset_m: [0, 0, -0.012], color_hex: keepColor,
        sensors: [
          { sensor_id: "cam_pi3_std", mount_name: "front", offset_m: [0.05, 0, 0.008], pitch_deg: 0, yaw_deg: 0, custom_params: {} },
          { sensor_id: "baro_ms5611", mount_name: "top", offset_m: [0, 0, 0.015], pitch_deg: 0, yaw_deg: 0, custom_params: {} },
          { sensor_id: "ultrasonic_down", mount_name: "bottom", offset_m: [0, 0, -0.018], pitch_deg: 0, yaw_deg: 0, custom_params: {} },
        ],
      });
    }
    this.editingDrone.drone_id = id;
    try {
      const res = await this.api("api/drones/standard-wiring", {
        method: "POST",
        body: JSON.stringify({ config: this.editingDrone }),
      });
      this.editingDrone.wiring = res.wiring;
    } catch {}
    await this.revalidateEditingDrone(true);
    this.toast(`Loaded ${kind.toUpperCase()} preset`, "success");
  },

  addSensor(sensorId) {
    const spec = this.catalog.sensors.find((s) => s.id === sensorId);
    if (!spec) return;
    const mount = spec.category === "camera" ? "front" : spec.category === "lidar" ? "top" : spec.category === "ultrasonic" ? "bottom" : "top";
    const off = mount === "front" ? [0.08, 0, 0.01] : mount === "bottom" ? [0.02, 0, -0.025] : [0, 0, 0.055];
    this.editingDrone.sensors.push({ sensor_id: sensorId, mount_name: mount, offset_m: off, pitch_deg: 0, yaw_deg: 0, custom_params: {} });
    this.revalidateEditingDrone(true);
  },

  removeSensor(idx) {
    this.editingDrone.sensors.splice(idx, 1);
    this.revalidateEditingDrone(true);
  },

  updateSensorField(idx, field, val) {
    this.editingDrone.sensors[idx][field] = val;
    this.revalidateEditingDrone(true);
  },

  updateSensorOffset(idx, axis, val) {
    const arr = Array.from(this.editingDrone.sensors[idx].offset_m || [0, 0, 0]);
    arr[axis] = Number(val) || 0;
    this.editingDrone.sensors[idx].offset_m = arr;
    this.revalidateEditingDrone(true);
  },

  updateSensorParam(idx, key, val) {
    this.editingDrone.sensors[idx].custom_params = this.editingDrone.sensors[idx].custom_params || {};
    this.editingDrone.sensors[idx].custom_params[key] = val;
    this.revalidateEditingDrone(true);
  },

  async saveCurrentDrone() {
    try {
      const res = await this.api("api/team/drones", {
        method: "POST",
        body: JSON.stringify({ config: this.editingDrone }),
      });
      this.editingValidation = res.validation;
      await this.refreshTeamDrones();
      this.toast(
        res.validation.valid ? "Drone build saved" : "Saved with validation errors",
        res.validation.valid ? "success" : "error"
      );
      if (this.currentView === "builder") ViewsBuilder.patchBuilderLive(this);
      else this.render();
    } catch (e) {
      this.toast(e.message, "error");
    }
  },

  // --- Simulation Actions ---
  openIdeAtError(droneId, errorLine) {
    if (droneId) this.uiState.ideDroneId = droneId;
    if (errorLine) this.uiState.ideJumpLine = Number(errorLine) || null;
    this.navigate("ide");
  },

  switchSimRoom(roomId) {
    if (this.activeSimRoomId !== roomId) {
      this.simTelemetry = null;
      this.lastSimFrameB64 = null;
      this.simViewers = [];
      if (window.SimController) window.SimController.resetForRoomSwitch();
    }
    this.activeSimRoomId = roomId;
    this.navigate("sim");
  },

  async simAction(action) {
    try {
      if (this.activeSimRoomId === "final_arena") {
        await this.api("api/host/final-arena/control", { method: "POST", body: JSON.stringify({ action }) });
      } else if (this.user && this.user.role === "host" && (!this.team || this.activeSimRoomId !== this.team.team_id)) {
        await this.api(`api/host/room/${encodeURIComponent(this.activeSimRoomId)}/control`, { method: "POST", body: JSON.stringify({ action }) });
      } else {
        await this.api(`api/sim/${encodeURIComponent(action)}`, { method: "POST" });
      }
      this.toast(`Simulation: ${action}`, "success");
    } catch (e) {
      this.toast(e.message, "error");
    }
  },

  async seekReplay(idx) {
    try {
      await this.api("api/sim/replay/seek", {
        method: "POST",
        body: JSON.stringify({ room_id: this.activeSimRoomId, frame_index: Number(idx) }),
      });
    } catch (e) {
      this.toast(e.message, "error");
    }
  },

  openFinalArenaSpectator() {
    this.switchSimRoom("final_arena");
  },

  // --- Leaderboard Filters ---
  setLeaderboardFilter(track, mode, finalOnly) {
    if (track !== null) this.uiState.lbTrack = track;
    if (mode !== null) this.uiState.lbMode = mode;
    if (finalOnly !== null) this.uiState.lbFinalOnly = finalOnly;
    this.refreshLeaderboardAndRender();
  },

  // --- Host Actions ---
  toggleFinalArenaTeam(teamId, checked) {
    if (checked) this.uiState.finalArenaSelection.add(teamId);
    else this.uiState.finalArenaSelection.delete(teamId);
  },

  async hostRoomControl(teamId, action) {
    try {
      await this.api(`api/host/room/${encodeURIComponent(teamId)}/control`, {
        method: "POST",
        body: JSON.stringify({ action }),
      });
      this.toast(`Team room: ${action}`, "success");
      await this.refreshHostOverview(true);
    } catch (e) {
      this.toast(e.message, "error");
    }
  },

  async hostInspectTeam(teamId) {
    try {
      this.hostInspection = await this.api(`api/host/room/${encodeURIComponent(teamId)}/inspect`);
      this.render();
    } catch (e) {
      this.toast(e.message, "error");
    }
  },

  hostWatchRoom(teamId) {
    this.switchSimRoom(teamId);
  },

  async hostLoadFinalArena() {
    const cbs = Array.from(this.uiState.finalArenaSelection);
    if (!cbs.length) {
      this.toast("Select at least one team first", "error");
      return;
    }
    try {
      await this.api("api/host/final-arena/load", { method: "POST", body: JSON.stringify({ team_ids: cbs }) });
      this.toast(`Loaded ${cbs.length} team(s) into Final Arena`, "success");
      await this.refreshHostOverview(true);
    } catch (e) {
      this.toast(e.message, "error");
    }
  },

  async hostFinalControl(action) {
    try {
      await this.api("api/host/final-arena/control", { method: "POST", body: JSON.stringify({ action }) });
      this.toast(`Final Arena: ${action}`, "success");
      await this.refreshHostOverview(true);
    } catch (e) {
      this.toast(e.message, "error");
    }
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
      await this.api("api/host/settings", { method: "POST", body: JSON.stringify(body) });
      this.toast("Competition settings updated", "success");
      await this.refreshHostOverview(true);
    } catch (e) {
      this.toast(e.message, "error");
    }
  },

  async hostResetLeaderboard() {
    try {
      await this.api("api/host/reset-leaderboard", { method: "POST" });
      this.toast("Leaderboard cleared", "success");
      await this.refreshLeaderboard();
      await this.refreshHostOverview(true);
    } catch (e) {
      this.toast(e.message, "error");
    }
  },
};

window.addEventListener("DOMContentLoaded", () => App.init());
