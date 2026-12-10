/* Main Frontend Application Controller & State Coordinator */
window.App = {
  // Graphite-compatible cool avionics drone palette (zero purple/indigo, zero overlap with Track A orange hoops or Track B emerald drop zones)
  DRONE_PALETTE: ["#38bdf8", "#94a3b8", "#2dd4bf", "#60a5fa", "#cbd5e1", "#0ea5e9"],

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

  plural(count, singular, pluralWord = null) {
    const n = Number(count) || 0;
    const word = n === 1 ? singular : (pluralWord || `${singular}s`);
    return `${n} ${word}`;
  },

  formatStatus(status) {
    const raw = String(status || "idle").toLowerCase();
    const map = {
      idle: "Idle",
      running: "Running",
      paused: "Paused",
      stopped: "Stopped",
      error: "Error",
      crashed: "Crashed",
      timeout: "Timeout",
      depleted: "Depleted",
      inactive: "Inactive",
      standby: "Standby",
      participant: "Participant",
      host: "Host",
      sandbox: "Sandbox",
      runtime: "Runtime",
    };
    return map[raw] || (raw.charAt(0).toUpperCase() + raw.slice(1).replace(/_/g, " "));
  },

  formatTrack(track, short = false) {
    if (track === "track_b") return short ? "Track B" : "Track B · Retrieval";
    return short ? "Track A" : "Track A · Hoops";
  },

  formatRankingFormula(formula) {
    const map = {
      score_primary: "Score primary",
      time_weighted: "Time weighted",
      efficiency_weighted: "Energy efficiency",
    };
    return map[formula] || this.formatStatus(formula || "score_primary");
  },

  getCatalogItemName(group, id) {
    if (!id) return "None";
    const list = this.catalog && this.catalog[group];
    if (Array.isArray(list)) {
      const found = list.find((item) => item.id === id);
      if (found && found.name) return found.name;
    }
    return String(id);
  },

  getMaxDrones() {
    return Number((this.competition && this.competition.max_drones_per_team) || 3);
  },

  isGlobalFreeze() {
    return Boolean(this.competition && this.competition.submissions_locked);
  },

  isTeamSubmissionLocked() {
    return Boolean(this.isGlobalFreeze() || (this.team && this.team.submission_locked));
  },

  isTeamReadyForFinal() {
    return Boolean(this.team && this.team.ready_for_final);
  },

  formatSubmissionTime(ts) {
    if (!ts) return "";
    try {
      return new Date(Number(ts) * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
    } catch {
      return "";
    }
  },

  renderSubmissionBanner() {
    if (!this.team || !this.isTeamSubmissionLocked()) return "";
    const globalFreeze = this.isGlobalFreeze();
    const ready = this.isTeamReadyForFinal();
    const dotCls = ready ? "dot-green" : "dot-amber";
    const title = globalFreeze
      ? (ready ? "Submitted & frozen by host for Final arena" : "Submissions frozen by host for Final arena")
      : "Team submission locked for Final arena";
    const sub = globalFreeze
      ? "Editing hardware and code is disabled until the host unfreezes submissions — you can still run practice simulations"
      : `Fleet and code are frozen for judging${this.team.submitted_by ? ` (submitted by ${this.team.submitted_by}${this.team.submitted_at ? ` at ${this.formatSubmissionTime(this.team.submitted_at)}` : ""})` : ""}`;
    return `
      <div class="submission-lock-banner ${globalFreeze ? "is-frozen" : "is-ready"}" role="status">
        <div class="submission-lock-copy">
          <div class="row-tight">
            <span class="status-dot ${dotCls}"></span>
            <strong>${this.esc(title)}</strong>
          </div>
          <span class="text-muted-sm">${this.esc(sub)}</span>
        </div>
        <div class="row-tight">
          ${globalFreeze
            ? `<span class="meta-text">Read-only</span>`
            : `<button type="button" class="btn btn-xs btn-outline" onclick="App.setTeamSubmission(false, false)">Unlock to edit</button>`}
        </div>
      </div>
    `;
  },

  isTeamSimRoom() {
    return Boolean(this.team && this.activeSimRoomId === this.team.team_id);
  },

  getRoomDisplayName(roomId) {
    if (!roomId) return "Simulation room";
    if (roomId === "final_arena") return "Final arena";
    if (this.team && roomId === this.team.team_id) return this.team.name;
    if (this.hostOverview && Array.isArray(this.hostOverview.rooms)) {
      const match = this.hostOverview.rooms.find((r) => r.team && r.team.team_id === roomId);
      if (match && match.team && match.team.name) return match.team.name;
    }
    return "Team room";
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
      this.toast("Session expired — sign in again", "error");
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
    try {
      const params = new URLSearchParams(window.location.search);
      const joinCode = (params.get("join") || "").trim().toUpperCase();
      if (joinCode) {
        this.pendingJoinCode = joinCode;
      }
    } catch {}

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

    if ("serviceWorker" in navigator && (window.location.protocol === "https:" || window.location.hostname === "localhost" || window.location.hostname === "127.0.0.1")) {
      navigator.serviceWorker.register("./sw.js").catch(() => {});
    }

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

    const vc = document.getElementById("view-container");
    if (vc) {
      vc.addEventListener("click", (e) => {
        const btn = e.target.closest("button, [data-host-inspect]");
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
        } else if (btn.dataset.hostSubToggle && btn.dataset.teamId) {
          const nextReady = btn.dataset.nextReady === "1";
          const nextLock = btn.dataset.nextLock === "1";
          this.hostSetTeamSubmission(btn.dataset.teamId, nextReady, nextLock);
        } else if (btn.dataset.hostInspect) {
          this.hostInspectTeam(btn.dataset.hostInspect);
        } else if (btn.dataset.hostWatch) {
          this.hostWatchRoom(btn.dataset.hostWatch);
        }
      });

      vc.addEventListener("keydown", (e) => {
        if (e.key !== "Enter" && e.key !== " ") return;
        const cardThumb = e.target.closest("[data-host-inspect]");
        if (cardThumb && cardThumb.tagName !== "BUTTON") {
          e.preventDefault();
          this.hostInspectTeam(cardThumb.dataset.hostInspect);
        }
      });
    }

    window.addEventListener("keydown", (e) => {
      if (e.key === "Escape") {
        this.closeConfirmModal(false);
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
      pill.innerHTML = `<span class="status-dot ${status.reachable ? "dot-green" : "dot-red"}"></span><span class="mono">${this.esc(hostLabel)}</span>`;
      pill.title = status.reachable
        ? `Connected to ${status.serverUrl}${status.info && status.info.version ? ` (v${status.info.version})` : ""}`
        : `Offline: ${status.error || "Cannot reach server"}`;
    }
    if (authStatus) {
      authStatus.className = "status-indicator";
      authStatus.innerHTML = `<span class="status-dot ${status.reachable ? "dot-green" : "dot-red"}"></span><span>${status.reachable ? "Connected" : "Unreachable"}</span>`;
    }
    if (authInput && document.activeElement !== authInput) {
      authInput.value = status.customUrl || "";
    }
    if (modalInput && document.activeElement !== modalInput) {
      modalInput.value = status.customUrl || "";
    }
    if (modalStatus) {
      modalStatus.className = `${status.reachable ? "info-banner" : "error-banner"} mb-3`;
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
        ? window.ApiClient.defaultServerUrl
        : "https://sim.example.com";
    }
    m.classList.remove("hidden");
    window.ApiClient.checkHealth();
  },

  closeServerModal() {
    const m = document.getElementById("server-modal");
    if (m) m.classList.add("hidden");
  },

  _confirmResolver: null,

  confirmAction({ title = "Are you sure?", message = "", detail = "", confirmLabel = "Confirm", confirmVariant = "btn-primary" } = {}) {
    const modal = document.getElementById("confirm-modal");
    if (!modal) return Promise.resolve(true);
    if (this._confirmResolver) {
      const prev = this._confirmResolver;
      this._confirmResolver = null;
      prev(false);
    }
    const titleEl = document.getElementById("confirm-modal-title");
    const msgEl = document.getElementById("confirm-modal-message");
    const detailEl = document.getElementById("confirm-modal-detail");
    const okBtn = document.getElementById("confirm-modal-ok");
    if (titleEl) titleEl.textContent = title;
    if (msgEl) msgEl.textContent = message;
    if (detailEl) {
      if (detail) {
        detailEl.textContent = detail;
        detailEl.classList.remove("hidden");
      } else {
        detailEl.textContent = "";
        detailEl.classList.add("hidden");
      }
    }
    if (okBtn) {
      okBtn.textContent = confirmLabel;
      okBtn.className = `btn btn-sm ${confirmVariant || "btn-primary"}`;
    }
    modal.classList.remove("hidden");
    setTimeout(() => {
      if (okBtn) okBtn.focus();
    }, 10);
    return new Promise((resolve) => {
      this._confirmResolver = resolve;
    });
  },

  closeConfirmModal(confirmed = false) {
    const modal = document.getElementById("confirm-modal");
    if (modal) modal.classList.add("hidden");
    if (this._confirmResolver) {
      const resolve = this._confirmResolver;
      this._confirmResolver = null;
      resolve(Boolean(confirmed));
    }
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
        ? window.ApiClient.defaultServerUrl
        : "https://sim.example.com";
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
    document.getElementById("auth-submit-btn").textContent = mode === "login" ? "Sign in" : "Create account";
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
    if (window.HostMonitor) window.HostMonitor.destroy();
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
    if (typeof me.submissions_locked === "boolean") {
      this.competition = Object.assign({}, this.competition || {}, { submissions_locked: me.submissions_locked });
    }
    document.getElementById("ui-username").textContent = me.username;
    document.getElementById("ui-user-meta").textContent = `${this.formatStatus(me.role)}${me.team ? " · " + me.team.name : ""}`;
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
      const isB = c.track === "track_b";
      tp.innerHTML = `<span class="status-dot ${isB ? "dot-amber" : "dot-accent"}"></span><span>${this.esc(this.formatTrack(c.track))}</span>`;
    }
    const teamPill = document.getElementById("topbar-team-pill");
    if (teamPill) {
      let dot = "dot-muted";
      let label = "No team";
      if (this.team) {
        if (this.isGlobalFreeze()) {
          dot = this.team.ready_for_final ? "dot-green" : "dot-amber";
          label = `${this.team.name} · Frozen`;
        } else if (this.team.ready_for_final) {
          dot = "dot-green";
          label = `${this.team.name} · Ready`;
        } else {
          dot = "dot-green";
          label = this.team.name;
        }
      }
      teamPill.innerHTML = `<span class="status-dot ${dot}"></span><span>${this.esc(label)}</span>`;
    }
    const sp = document.getElementById("topbar-sim-pill");
    if (sp) {
      const st = (this.simTelemetry && this.simTelemetry.status) || "idle";
      const dotCls = st === "running" ? "dot-green"
        : st === "paused" ? "dot-amber"
        : (st === "error" || st === "crashed") ? "dot-red"
        : "dot-muted";
      sp.innerHTML = `<span class="status-dot ${dotCls}"></span><span>${this.esc(this.formatStatus(st))}</span>`;
    }
    const simCta = document.getElementById("topbar-sim-cta");
    if (simCta) {
      simCta.classList.toggle("hidden", this.currentView === "sim");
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
      this.hostOverview = await this.api("api/host/overview?include_thumbs=1");
      if (this.hostOverview.settings) this.competition = this.hostOverview.settings;
      if (shouldRender && this.currentView === "host") {
        if (window.HostMonitor && window.HostMonitor.mounted) {
          window.HostMonitor.patchOverview(this.hostOverview);
        } else {
          this.render();
        }
      }
    } catch {}
  },

  _handleRoomEvent(msg) {
    const evt = msg.event || msg.kind || "";
    const payload = (msg && msg.data && typeof msg.data === "object") ? msg.data : msg;
    if (evt === "fleet_updated") {
      this.refreshTeamDrones().then(() => {
        if (this.currentView === "sim" && window.SimController) {
          window.SimController.syncFleetHeader();
          if (payload && payload.needs_restart) {
            window.SimController.setPendingRestart(true);
          }
        } else if (this.currentView === "ide" && window.IdeWorkspace) {
          window.IdeWorkspace.syncDronePicker(true);
        } else if (
          this.currentView === "team" ||
          this.currentView === "dashboard" ||
          this.currentView === "builder" ||
          this.currentView === "sensors"
        ) {
          this.render();
        }
      });
    } else if (evt === "submission_updated") {
      if (payload && payload.team && this.team && payload.team.team_id === this.team.team_id) {
        this.team = payload.team;
      }
      if (payload && typeof payload.submissions_locked === "boolean") {
        this.competition = Object.assign({}, this.competition || {}, { submissions_locked: payload.submissions_locked });
      }
      this._syncSubmissionUi();
    } else if (evt === "settings_updated") {
      const nextSettings = (msg.data && msg.data.settings) || msg.settings;
      if (nextSettings) this.competition = nextSettings;
      this._syncSubmissionUi();
      if (this.currentView === "competition" || this.currentView === "host") {
        this.render();
      }
    }
  },

  _syncSubmissionUi() {
    this.updateTopbar();
    if (this.currentView === "sim" && window.SimController) {
      window.SimController.syncFleetHeader();
      window.SimController._lastFleetKeys = "";
      window.SimController.patchAll();
    } else if (this.currentView === "ide" && window.IdeWorkspace) {
      window.IdeWorkspace.syncLockState();
    } else if (
      this.currentView === "team" ||
      this.currentView === "dashboard" ||
      this.currentView === "builder" ||
      this.currentView === "sensors"
    ) {
      this.render();
    }
  },

  async setTeamSubmission(ready, lock = ready) {
    if (!this.team) {
      this.toast("Create or join a team first", "error");
      return;
    }
    if (this.isGlobalFreeze()) {
      this.toast("Submissions are frozen by the host for Final arena", "error");
      return;
    }
    const confirmed = await this.confirmAction(
      ready
        ? {
            title: "Submit for Final arena?",
            message: "Are you sure you want to submit? This validates every drone's hardware and Python code, then locks your team from further edits while still allowing practice runs.",
            detail: `${this.team.name} · ${this.plural((this.teamDrones || []).length, "drone")} ready to freeze`,
            confirmLabel: "Yes, submit & lock",
            confirmVariant: "btn-primary",
          }
        : {
            title: "Unlock team submission?",
            message: "Are you sure you want to unlock? Your team will be unmarked as ready for Final arena until you submit again.",
            detail: `${this.team.name} · Re-enables hardware and Python editing`,
            confirmLabel: "Yes, unlock",
            confirmVariant: "btn-secondary",
          }
    );
    if (!confirmed) return;
    try {
      const res = await this.api("api/team/submission", {
        method: "POST",
        body: JSON.stringify({ ready: !!ready, lock: !!lock }),
      });
      if (res.team) this.team = res.team;
      if (typeof res.submissions_locked === "boolean") {
        this.competition = Object.assign({}, this.competition || {}, { submissions_locked: res.submissions_locked });
      }
      this._syncSubmissionUi();
      this.toast(
        ready
          ? "Submitted & locked for Final arena"
          : "Submission unlocked — editing re-enabled",
        "success"
      );
    } catch (e) {
      this.toast(e.message, "error");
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
      sensors: "Sensors",
      ide: "Python IDE",
      sim: "Simulation Lab",
      team: "Team Room",
      leaderboard: "Leaderboard",
      help: "API & Docs",
      host: "Host Panel",
    };
    document.getElementById("page-title").textContent = titles[view] || view;

    const vc = document.getElementById("view-container");
    if (vc) {
      vc.classList.toggle("view-container-ide", view === "ide");
      vc.classList.toggle("view-container-sim", view === "sim");
    }
    if (view !== "sim") {
      document.body.classList.remove("sim-wide");
    }

    if (view === "leaderboard") {
      this.render();
      this.refreshLeaderboard().then(() => {
        if (this.currentView === "leaderboard") this.render();
      });
      return;
    }
    if (view === "host") {
      this.render();
      if (!this.hostOverview) {
        this.refreshHostOverview(true);
      }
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
    if (window.HostMonitor && this.currentView !== "host") {
      window.HostMonitor.destroy();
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
    } else if (this.currentView === "host" && window.HostMonitor && this.hostOverview) {
      window.HostMonitor.mount(this);
    } else if (this.currentView === "team" && this.pendingJoinCode && !this.team) {
      const joinInp = document.getElementById("join-team-code");
      if (joinInp && !joinInp.value) {
        joinInp.value = this.pendingJoinCode;
      }
    }
  },

  // --- Team & Multi-Drone Fleet Actions ---
  async createTeam() {
    const name = document.getElementById("new-team-name").value.trim();
    if (!name) return;
    try {
      const d = await this.api("api/teams/create", { method: "POST", body: JSON.stringify({ name }) });
      this.team = d.team;
      this.activeSimRoomId = this.team.team_id;
      await this.loadUserSession();
      this.toast(`Team ${this.team.name} created`, "success");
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
      this.toast(`Joined team ${this.team.name}`, "success");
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

  _pickNextDroneSlot() {
    const usedNums = new Set();
    const usedColors = new Set();
    (this.teamDrones || []).forEach((d) => {
      const idMatch = String(d.drone_id || "").match(/drone_(\d+)/i);
      if (idMatch) usedNums.add(Number(idMatch[1]));
      const nameMatch = String((d.config && d.config.name) || "").match(/\bdrone\s*#?(\d+)\b/i);
      if (nameMatch) usedNums.add(Number(nameMatch[1]));
      if (d.config && d.config.color_hex) {
        usedColors.add(String(d.config.color_hex).toLowerCase());
      }
    });
    let slot = 1;
    while (usedNums.has(slot)) slot += 1;
    const unusedColor = this.DRONE_PALETTE.find((c) => !usedColors.has(c.toLowerCase()));
    const color = unusedColor || this.DRONE_PALETTE[(slot - 1) % this.DRONE_PALETTE.length];
    return { slot, color };
  },

  async addTeamDrone() {
    if (!this.team) {
      this.toast("Create or join a team first", "error");
      return;
    }
    if (this.isTeamSubmissionLocked()) {
      this.toast(this.isGlobalFreeze() ? "Submissions are frozen by the host" : "Team submission is locked — unlock to add drones", "error");
      return;
    }
    const maxDrones = this.getMaxDrones();
    if (this.teamDrones.length >= maxDrones) {
      this.toast(`Fleet limit reached (${this.plural(maxDrones, "drone")})`, "error");
      return;
    }

    const { slot, color } = this._pickNextDroneSlot();
    const focusedTeamDrone = (this.currentView === "sim" && window.SimController && window.SimController.focusDroneId)
      ? this.teamDrones.find((d) => d.drone_id === window.SimController.focusDroneId)
      : null;
    const baseSource = focusedTeamDrone
      ? focusedTeamDrone.config
      : (this.editingDrone || (this.teamDrones[0] && this.teamDrones[0].config) || {});
    const base = JSON.parse(JSON.stringify(baseSource));
    base.drone_id = `drone_${slot}_${Date.now().toString().slice(-4)}`;
    base.name = `Drone ${slot}`;
    base.color_hex = color;

    // Default to active track starter script
    const starterName = this.getDefaultTrackScriptName();
    const starterCode = (starterName && this.examples[starterName])
      || (focusedTeamDrone && focusedTeamDrone.code)
      || (this.teamDrones[0] && this.teamDrones[0].code)
      || "def step(drone):\n    obs = drone.get_observation()\n    drone.set_motor_commands(*drone.stabilize_motors(target_altitude=1.5))\n";

    try {
      const res = await this.api("api/team/drones", {
        method: "POST",
        body: JSON.stringify({ config: base, code: starterCode }),
      });
      await this.refreshTeamDrones();

      if (this.currentView === "sim") {
        // Non-destructive update: keep viewport, orbit state, and WS stream intact
        if (window.SimController) {
          window.SimController.onFleetMutated(res, {
            focusDroneId: !res.needs_restart ? base.drone_id : null,
          });
        }
        this.toast(
          res.needs_restart
            ? `Added ${base.name} — reset simulation to spawn`
            : `Added ${base.name} to active fleet`,
          "success"
        );
      } else if (this.currentView === "builder") {
        this.selectEditingDrone(base.drone_id);
        this.toast(`Added ${base.name}`, "success");
      } else if (this.currentView === "ide") {
        if (window.IdeWorkspace) window.IdeWorkspace.syncDronePicker(false);
        this.toast(`Added ${base.name}`, "success");
      } else {
        this.toast(`Added ${base.name}`, "success");
        this.render();
      }
    } catch (e) {
      this.toast(e.message, "error");
    }
  },

  async deleteTeamDrone(droneId) {
    if (!droneId) return;
    if (this.isTeamSubmissionLocked()) {
      this.toast(this.isGlobalFreeze() ? "Submissions are frozen by the host" : "Team submission is locked — unlock to remove drones", "error");
      return;
    }
    if (this.teamDrones.length <= 1) {
      this.toast("At least 1 drone is required in a team fleet", "error");
      return;
    }
    const existing = this.teamDrones.find((d) => d.drone_id === droneId);
    const label = (existing && existing.config && existing.config.name) || droneId;
    try {
      const res = await this.api(`api/team/drones/${encodeURIComponent(droneId)}`, { method: "DELETE" });
      await this.refreshTeamDrones();

      if (this.currentView === "sim") {
        if (window.SimController) {
          window.SimController.onFleetMutated(res, { removedDroneId: droneId });
        }
        this.toast(
          res.needs_restart
            ? `Removed ${label} — reset simulation to update pad`
            : `Removed ${label}`
        );
      } else if (this.currentView === "ide") {
        if (window.IdeWorkspace) window.IdeWorkspace.syncDronePicker(true);
        this.toast(`Removed ${label}`);
      } else {
        this.toast(`Removed ${label}`);
        this.render();
      }
    } catch (e) {
      this.toast(e.message, "error");
    }
  },

  async resetAndSpawnFleet() {
    await this.simAction("reset");
    if (window.SimController) {
      window.SimController.clearPendingRestart();
    }
  },

  openFocusedDroneInIde() {
    const drones = this.teamDrones || [];
    if (!drones.length) return;
    const focusedId = window.SimController && window.SimController.focusDroneId;
    const match = drones.find((d) => d.drone_id === focusedId) || drones[0];
    this.uiState.ideDroneId = match.drone_id;
    this.navigate("ide");
  },

  async syncFocusedScriptToAll() {
    if (this.isTeamSubmissionLocked()) {
      this.toast(this.isGlobalFreeze() ? "Submissions are frozen by the host" : "Team submission is locked — unlock to edit scripts", "error");
      return;
    }
    const drones = this.teamDrones || [];
    if (drones.length < 2) return;
    const focusedId = window.SimController && window.SimController.focusDroneId;
    const source = drones.find((d) => d.drone_id === focusedId) || drones[0];
    const code = source.code || "";

    try {
      const res = await this.api("api/team/drones", {
        method: "POST",
        body: JSON.stringify({
          config: source.config,
          code,
          apply_to_all: true,
        }),
      });
      const serverBulkApplied = Boolean(
        res.applied_to_all ||
        res.applied_count > 1 ||
        (Array.isArray(res.updated_drones) && res.updated_drones.length > 1)
      );
      if (!serverBulkApplied) {
        for (const d of drones) {
          if (d.drone_id === source.drone_id) continue;
          await this.api("api/team/drones", {
            method: "POST",
            body: JSON.stringify({ config: d.config, code }),
          });
        }
      }
      await this.refreshTeamDrones();
      if (this.currentView === "sim" && window.SimController) {
        window.SimController.onFleetMutated(res);
      }
      this.toast(
        `Applied ${source.config.name} script to all ${this.plural(drones.length, "drone")}${res.needs_restart ? " — reset to apply" : ""}`,
        "success"
      );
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
    let presetLabel = "3\" Micro";
    if (kind === "track_a") {
      presetLabel = "5\" Track A";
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
      presetLabel = "7\" Track B";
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
    this.toast(`Loaded ${presetLabel} preset`, "success");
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
    if (this.isTeamSubmissionLocked()) {
      this.toast(this.isGlobalFreeze() ? "Submissions are frozen by the host" : "Team submission is locked — unlock to save hardware", "error");
      return;
    }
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
      if (action === "reset" && window.SimController) {
        window.SimController.clearPendingRestart();
      }
      const labels = {
        start: "Simulation started",
        pause: "Simulation paused",
        resume: "Simulation resumed",
        stop: "Simulation stopped and recorded",
        reset: "Simulation reset",
      };
      this.toast(labels[action] || `Simulation: ${action}`, "success");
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

  hostSelectAllReadyTeams() {
    const rooms = (this.hostOverview && this.hostOverview.rooms) || [];
    const readyIds = rooms.filter((r) => r.team && r.team.ready_for_final).map((r) => r.team.team_id);
    if (!readyIds.length) {
      this.toast("No teams are marked ready for Final arena yet", "info");
      return;
    }
    this.uiState.finalArenaSelection = new Set(readyIds);
    document.querySelectorAll("#host-final-team-list .final-team-cb").forEach((cb) => {
      cb.checked = this.uiState.finalArenaSelection.has(cb.value);
    });
    this.toast(`Selected ${this.plural(readyIds.length, "ready team")}`, "success");
  },

  async hostToggleGlobalFreeze() {
    const nextLocked = !this.isGlobalFreeze();
    const confirmed = await this.confirmAction(
      nextLocked
        ? {
            title: "Freeze all team submissions?",
            message: "Are you sure? Every team will become read-only and cannot edit drones, change Python code, or unlock submissions until you unfreeze.",
            confirmLabel: "Yes, freeze all",
            confirmVariant: "btn-danger",
          }
        : {
            title: "Unfreeze all team submissions?",
            message: "Are you sure? Teams will be able to unlock their submissions and edit drones and Python scripts again.",
            confirmLabel: "Yes, unfreeze all",
            confirmVariant: "btn-primary",
          }
    );
    if (!confirmed) return;
    try {
      const res = await this.api("api/host/settings", {
        method: "POST",
        body: JSON.stringify({ submissions_locked: nextLocked }),
      });
      if (res.settings) this.competition = res.settings;
      this.updateTopbar();
      this.toast(
        nextLocked
          ? "Froze all team submissions for Final arena"
          : "Unfroze team submissions",
        "success"
      );
      if (window.HostMonitor && window.HostMonitor.mounted) {
        window.HostMonitor.refreshNow();
      } else {
        await this.refreshHostOverview(true);
      }
    } catch (e) {
      this.toast(e.message, "error");
    }
  },

  async hostSetTeamSubmission(teamId, ready, lock = ready) {
    const rooms = (this.hostOverview && this.hostOverview.rooms) || [];
    const match = rooms.find((r) => r.team && r.team.team_id === teamId);
    const label = (match && match.team && match.team.name) || teamId;
    const confirmed = await this.confirmAction(
      lock
        ? {
            title: `Mark ${label} ready & lock?`,
            message: `Are you sure you want to mark ${label} as ready for Final arena and lock their fleet and Python code?`,
            confirmLabel: "Yes, mark ready",
            confirmVariant: "btn-primary",
          }
        : {
            title: `Unlock ${label}?`,
            message: `Are you sure you want to unlock ${label}? Their submission will return to draft so they can edit again.`,
            confirmLabel: "Yes, unlock",
            confirmVariant: "btn-secondary",
          }
    );
    if (!confirmed) return;
    try {
      const res = await this.api(`api/host/room/${encodeURIComponent(teamId)}/submission`, {
        method: "POST",
        body: JSON.stringify({ ready: !!ready, lock: !!lock }),
      });
      const tname = (res.team && res.team.name) || teamId;
      this.toast(
        lock
          ? `Locked ${tname}${ready ? " (Ready for Final)" : ""}`
          : `Unlocked ${tname}`,
        "success"
      );
      if (window.HostMonitor && window.HostMonitor.mounted) {
        window.HostMonitor.refreshNow();
      } else {
        await this.refreshHostOverview(true);
      }
    } catch (e) {
      this.toast(e.message, "error");
    }
  },

  async hostRoomControl(teamId, action) {
    try {
      await this.api(`api/host/room/${encodeURIComponent(teamId)}/control`, {
        method: "POST",
        body: JSON.stringify({ action }),
      });
      this.toast(`Team room: ${action}`, "success");
      if (window.HostMonitor && window.HostMonitor.mounted) {
        window.HostMonitor.refreshNow();
      } else {
        await this.refreshHostOverview(true);
      }
    } catch (e) {
      this.toast(e.message, "error");
    }
  },

  async hostInspectTeam(teamId) {
    if (window.HostMonitor && window.HostMonitor.mounted) {
      window.HostMonitor.selectTeam(teamId);
      return;
    }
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
      this.toast(`Loaded ${this.plural(cbs.length, "team")} into Final arena`, "success");
      await this.refreshHostOverview(true);
    } catch (e) {
      this.toast(e.message, "error");
    }
  },

  async hostFinalControl(action) {
    try {
      await this.api("api/host/final-arena/control", { method: "POST", body: JSON.stringify({ action }) });
      this.toast(`Final arena: ${action}`, "success");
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
