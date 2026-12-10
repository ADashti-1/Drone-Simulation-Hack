/* REST API Client, Configurable Server Endpoint & Reconnecting WebSocket Manager */
window.ApiClient = (function () {
  const STORAGE_SERVER_KEY = "dronesim_server_url";
  const STORAGE_TOKEN_KEY = "aero_token";
  const STORAGE_STREAM_KEY = "dronesim_stream_preset_v2";

  const STREAM_PRESETS = {
    "540p": { id: "540p", label: "540p", width: 960, height: 540, quality: 82, fps: 30 },
    "720p": { id: "720p", label: "720p HD", width: 1280, height: 720, quality: 86, fps: 30 },
    "1080p": { id: "1080p", label: "1080p FHD", width: 1920, height: 1080, quality: 88, fps: 30 },
    "1440p": { id: "1440p", label: "1440p QHD", width: 2560, height: 1440, quality: 88, fps: 24 },
  };

  function loadInitialStreamPreset() {
    try {
      const saved = localStorage.getItem(STORAGE_STREAM_KEY);
      if (saved && STREAM_PRESETS[saved]) return saved;
    } catch {}
    return "1080p";
  }

  function normalizeServerUrl(raw) {
    const trimmed = String(raw || "").trim();
    if (!trimmed) return "";
    let url = trimmed;
    if (!/^https?:\/\//i.test(url)) {
      url = (window.location.protocol === "https:" ? "https://" : "http://") + url;
    }
    return url.replace(/\/+$/, "");
  }

  function detectInitialServerUrl() {
    try {
      const params = new URLSearchParams(window.location.search);
      const fromQuery = params.get("server");
      if (fromQuery !== null) {
        const clean = normalizeServerUrl(fromQuery);
        if (clean) localStorage.setItem(STORAGE_SERVER_KEY, clean);
        else localStorage.removeItem(STORAGE_SERVER_KEY);
        return clean;
      }
      return normalizeServerUrl(localStorage.getItem(STORAGE_SERVER_KEY) || "");
    } catch {
      return "";
    }
  }

  class Client {
    constructor() {
      this.defaultServerUrl = "";
      this.manualServerUrl = detectInitialServerUrl();
      this.serverUrl = this.manualServerUrl;
      this.token = "";
      try {
        this.token = localStorage.getItem(STORAGE_TOKEN_KEY) || "";
      } catch {
        this.token = "";
      }

      this.streamPreset = loadInitialStreamPreset();
      this.streamPresets = STREAM_PRESETS;
      this.serverInfo = null;
      this.serverReachable = false;
      this.lastHealthError = null;
      this.wsAuthMode = "first_frame"; // upgraded backend default; auto-detects legacy pre-v2 only if /api/health lacks version

      this.onUnauthorized = null;
      this.onServerStatusChange = null;

      // Active room WebSocket state
      this.ws = null;
      this.wsRoomId = null;
      this.wsViewMode = "third_person";
      this.wsFocusDroneId = null;
      this.wsState = "disconnected"; // disconnected | connecting | authenticating | connected | reconnecting | error
      this.wsError = null;
      this.wsLatencyMs = null;
      this._wsIntentionalClose = false;
      this._wsReconnectAttempt = 0;
      this._wsReconnectTimer = null;
      this._wsPingTimer = null;
      this._wsListeners = {
        onStatus: null,
        onFrame: null,
        onRoomEvent: null,
        onError: null,
      };

      // Active host live monitor WebSocket state
      this.hostWs = null;
      this.hostWsState = "disconnected";
      this.hostWsError = null;
      this.hostWsLatencyMs = null;
      this._hostWsIntentionalClose = false;
      this._hostWsReconnectAttempt = 0;
      this._hostWsReconnectTimer = null;
      this._hostWsPingTimer = null;
      this._hostWsOptions = {};
      this._hostWsListeners = {
        onStatus: null,
        onSnapshot: null,
        onTeamDetail: null,
        onError: null,
      };
    }

    async loadAppConfig() {
      try {
        const res = await fetch("./app-config.json", { cache: "no-store" });
        if (res.ok) {
          const cfg = await res.json();
          if (cfg && typeof cfg.defaultServerUrl === "string") {
            this.defaultServerUrl = normalizeServerUrl(cfg.defaultServerUrl);
          }
        }
      } catch {
        // Optional when served directly from backend without app-config.json
      }
      if (!this.manualServerUrl && this.defaultServerUrl) {
        this.serverUrl = this.defaultServerUrl;
      }
      return this.defaultServerUrl;
    }

    setToken(token) {
      this.token = token || "";
      try {
        if (this.token) localStorage.setItem(STORAGE_TOKEN_KEY, this.token);
        else localStorage.removeItem(STORAGE_TOKEN_KEY);
      } catch {}
    }

    setServerUrl(rawUrl) {
      const clean = normalizeServerUrl(rawUrl);
      this.manualServerUrl = clean;
      this.serverUrl = clean || this.defaultServerUrl || "";
      try {
        if (clean) localStorage.setItem(STORAGE_SERVER_KEY, clean);
        else localStorage.removeItem(STORAGE_SERVER_KEY);
      } catch {}
      this.serverInfo = null;
      this.wsAuthMode = "first_frame";
      this._emitServerStatus();
    }

    resetToDefaultServer() {
      this.setServerUrl("");
    }

    getStreamPresetConfig() {
      return STREAM_PRESETS[this.streamPreset] || STREAM_PRESETS["1080p"];
    }

    setStreamPreset(presetId) {
      if (!STREAM_PRESETS[presetId]) return;
      this.streamPreset = presetId;
      try {
        localStorage.setItem(STORAGE_STREAM_KEY, presetId);
      } catch {}
      const cfg = STREAM_PRESETS[presetId];
      this.sendWs({
        type: "set_stream",
        width: cfg.width,
        height: cfg.height,
        quality: cfg.quality,
        fps: cfg.fps,
      });
    }

    getDisplayServerUrl() {
      return this.serverUrl || window.location.origin;
    }

    buildApiUrl(path) {
      const cleanPath = String(path || "").replace(/^\/+/, "");
      if (this.serverUrl) {
        return `${this.serverUrl}/${cleanPath}`;
      }
      // Relative path preserves subpath reverse-proxy deployments (e.g. https://host/dronesim/)
      return cleanPath;
    }

    buildWsUrl(roomId, viewMode, includeLegacyToken = false) {
      const encodedRoom = encodeURIComponent(roomId);
      const streamCfg = this.getStreamPresetConfig();
      const query = new URLSearchParams({
        view: viewMode || "third_person",
        width: String(streamCfg.width),
        height: String(streamCfg.height),
        quality: String(streamCfg.quality),
      });
      if (includeLegacyToken && this.token) {
        query.set("token", this.token);
      }
      const rel = `ws/room/${encodedRoom}?${query.toString()}`;

      if (this.serverUrl) {
        const parsed = new URL(this.serverUrl + "/");
        const wsProto = parsed.protocol === "https:" ? "wss:" : "ws:";
        const basePath = parsed.pathname.replace(/\/+$/, "");
        return `${wsProto}//${parsed.host}${basePath}/${rel}`;
      }
      const resolved = new URL(rel, window.location.href);
      resolved.protocol = resolved.protocol === "https:" ? "wss:" : "ws:";
      return resolved.toString();
    }

    _emitServerStatus() {
      if (typeof this.onServerStatusChange === "function") {
        this.onServerStatusChange({
          serverUrl: this.getDisplayServerUrl(),
          customUrl: this.manualServerUrl,
          effectiveUrl: this.serverUrl,
          defaultUrl: this.defaultServerUrl,
          reachable: this.serverReachable,
          info: this.serverInfo,
          error: this.lastHealthError,
        });
      }
    }

    async request(path, opts = {}) {
      const timeoutMs = Number(opts.timeoutMs || 15000);
      const controller = new AbortController();
      const timer = setTimeout(() => controller.abort(), timeoutMs);

      const headers = Object.assign({}, opts.headers || {});
      if (opts.body !== undefined && !headers["Content-Type"]) {
        headers["Content-Type"] = "application/json";
      }
      if (this.token && !opts.skipAuth) {
        headers["Authorization"] = `Bearer ${this.token}`;
      }

      const url = this.buildApiUrl(path);
      try {
        const res = await fetch(url, {
          method: opts.method || "GET",
          headers,
          body: opts.body,
          signal: controller.signal,
        });
        const text = await res.text();
        let data = {};
        if (text) {
          try {
            data = JSON.parse(text);
          } catch {
            data = { error: text };
          }
        }
        if (!res.ok) {
          const msg = data.error || data.message || text || `HTTP ${res.status}`;
          const err = new Error(msg);
          err.status = res.status;
          err.data = data;
          if (res.status === 401 && !opts.skipUnauthorizedHandler && typeof this.onUnauthorized === "function") {
            this.onUnauthorized(err);
          }
          throw err;
        }
        return data;
      } catch (err) {
        if (err && err.name === "AbortError") {
          const timeoutErr = new Error(`Request timed out after ${Math.round(timeoutMs / 1000)}s`);
          timeoutErr.isTimeout = true;
          throw timeoutErr;
        }
        if (err instanceof TypeError) {
          const netErr = new Error(`Unable to reach server at ${this.getDisplayServerUrl()}`);
          netErr.isNetworkError = true;
          throw netErr;
        }
        throw err;
      } finally {
        clearTimeout(timer);
      }
    }

    async checkHealth() {
      try {
        const info = await this.request("api/health", {
          timeoutMs: 6000,
          skipUnauthorizedHandler: true,
        });
        this.serverInfo = info;
        this.serverReachable = true;
        this.lastHealthError = null;
        // Upgraded server returns `version` (and supports first-frame WS auth).
        // Pre-merge server returns only `{status, track}` and expects query token.
        this.wsAuthMode = info && info.version ? "first_frame" : "legacy_query";
        this._emitServerStatus();
        return info;
      } catch (err) {
        this.serverReachable = false;
        this.lastHealthError = err.message;
        this._emitServerStatus();
        return null;
      }
    }

    async logout() {
      const hadToken = !!this.token;
      if (hadToken) {
        try {
          await this.request("api/auth/logout", {
            method: "POST",
            timeoutMs: 4000,
            skipUnauthorizedHandler: true,
          });
        } catch {
          // Endpoint may be absent on older backends or token already expired
        }
      }
      this.disconnectRoom();
      this.disconnectHostMonitor();
      this.setToken("");
    }

    // --- Reconnecting Room WebSocket ---
    setRoomListeners(listeners) {
      this._wsListeners = Object.assign(
        { onStatus: null, onFrame: null, onRoomEvent: null, onError: null },
        listeners || {}
      );
    }

    _setWsState(state, error = null) {
      this.wsState = state;
      this.wsError = error;
      if (typeof this._wsListeners.onStatus === "function") {
        this._wsListeners.onStatus({
          state: this.wsState,
          error: this.wsError,
          latencyMs: this.wsLatencyMs,
          attempt: this._wsReconnectAttempt,
          roomId: this.wsRoomId,
        });
      }
    }

    connectRoom(roomId, viewMode = "third_person", focusDroneId = null) {
      this.disconnectRoom();
      if (!roomId) return;
      this.wsRoomId = roomId;
      this.wsViewMode = viewMode || "third_person";
      this.wsFocusDroneId = focusDroneId || null;
      this._wsIntentionalClose = false;
      this._wsReconnectAttempt = 0;
      this._openWs();
    }

    _openWs() {
      this._clearWsTimers();
      if (!this.wsRoomId || this._wsIntentionalClose) return;

      const useLegacy = this.wsAuthMode === "legacy_query";
      const url = this.buildWsUrl(this.wsRoomId, this.wsViewMode, useLegacy);
      this._setWsState(this._wsReconnectAttempt > 0 ? "reconnecting" : "connecting", null);

      let ws;
      try {
        ws = new WebSocket(url);
      } catch (err) {
        this._setWsState("error", err.message);
        this._scheduleReconnect();
        return;
      }
      this.ws = ws;

      ws.onopen = () => {
        if (this.ws !== ws) return;
        this._wsReconnectAttempt = 0;
        const streamCfg = this.getStreamPresetConfig();
        if (!useLegacy) {
          this._setWsState("authenticating", null);
          this.sendWs({
            type: "auth",
            token: this.token,
            view_mode: this.wsViewMode,
            width: streamCfg.width,
            height: streamCfg.height,
            quality: streamCfg.quality,
          });
        } else {
          this._setWsState("connected", null);
        }
        if (this.wsViewMode) {
          this.sendWs({ type: "set_view", view_mode: this.wsViewMode });
        }
        if (this.wsFocusDroneId) {
          this.sendWs({ type: "focus_drone", drone_id: this.wsFocusDroneId });
        }
        this.sendWs({
          type: "set_stream",
          width: streamCfg.width,
          height: streamCfg.height,
          quality: streamCfg.quality,
          fps: streamCfg.fps,
        });
        this._startPingLoop();
      };

      ws.onmessage = (ev) => {
        if (this.ws !== ws) return;
        let msg;
        try {
          msg = JSON.parse(ev.data);
        } catch {
          return;
        }
        if (!msg || typeof msg !== "object") return;

        if (msg.type === "auth_ok") {
          this._setWsState("connected", null);
          return;
        }
        if (msg.type === "pong") {
          if (typeof msg.ts === "number") {
            this.wsLatencyMs = Math.max(0, Math.round(Date.now() - msg.ts));
            this._setWsState("connected", null);
          }
          return;
        }
        if (msg.type === "sim_frame") {
          if (this.wsState !== "connected") {
            this._setWsState("connected", null);
          }
          if (typeof this._wsListeners.onFrame === "function") {
            this._wsListeners.onFrame(msg);
          }
          return;
        }
        if (msg.type === "room_event") {
          if (typeof this._wsListeners.onRoomEvent === "function") {
            this._wsListeners.onRoomEvent(msg);
          }
          return;
        }
        if (msg.type === "error") {
          const errMsg = msg.error || msg.message || "Simulation stream error";
          const isAuthErr = msg.code === 401 || msg.code === "unauthorized" || /auth|token/i.test(errMsg);
          if (isAuthErr) {
            this._wsIntentionalClose = true;
            this._setWsState("error", errMsg);
            if (typeof this.onUnauthorized === "function") {
              this.onUnauthorized(new Error(errMsg));
            }
          }
          if (typeof this._wsListeners.onError === "function") {
            this._wsListeners.onError(errMsg, msg);
          }
        }
      };

      ws.onerror = () => {
        if (this.ws !== ws) return;
        // onclose will follow and handle reconnect / error reporting cleanly
      };

      ws.onclose = (ev) => {
        if (this.ws !== ws) return;
        this.ws = null;
        this._clearWsTimers();

        if (this._wsIntentionalClose) {
          this._setWsState("disconnected", null);
          return;
        }

        // Fatal application close codes (unauthorized / forbidden / room missing)
        const isUnauth = ev.code === 4401 || ev.code === 4001;
        const isForbidden = ev.code === 4403 || ev.code === 4003;
        const isMissing = ev.code === 4404 || ev.code === 4004;
        if (isUnauth || isForbidden || isMissing) {
          const reason = ev.reason || (isMissing ? "Room is not active" : "Stream access denied");
          this._setWsState("error", reason);
          if (isUnauth && typeof this.onUnauthorized === "function") {
            this.onUnauthorized(new Error(reason));
          }
          if (typeof this._wsListeners.onError === "function") {
            this._wsListeners.onError(reason, { code: ev.code });
          }
          return;
        }

        this._scheduleReconnect();
      };
    }

    _startPingLoop() {
      if (this._wsPingTimer) clearInterval(this._wsPingTimer);
      this._wsPingTimer = setInterval(() => {
        if (this.ws && this.ws.readyState === WebSocket.OPEN) {
          this.sendWs({ type: "ping", ts: Date.now() });
        }
      }, 5000);
    }

    _scheduleReconnect() {
      this._wsReconnectAttempt += 1;
      const baseDelay = Math.min(15000, 1000 * Math.pow(1.8, this._wsReconnectAttempt - 1));
      const jitter = Math.round(Math.random() * 350);
      const delay = Math.round(baseDelay + jitter);
      const hint = this.wsRoomId === "final_arena"
        ? "Waiting for Final Arena..."
        : `Reconnecting in ${(delay / 1000).toFixed(1)}s...`;
      this._setWsState("reconnecting", hint);
      this._wsReconnectTimer = setTimeout(() => {
        if (!this._wsIntentionalClose && this.wsRoomId) {
          this._openWs();
        }
      }, delay);
    }

    _clearWsTimers() {
      if (this._wsReconnectTimer) {
        clearTimeout(this._wsReconnectTimer);
        this._wsReconnectTimer = null;
      }
      if (this._wsPingTimer) {
        clearInterval(this._wsPingTimer);
        this._wsPingTimer = null;
      }
    }

    disconnectRoom() {
      this._wsIntentionalClose = true;
      this._clearWsTimers();
      this.wsRoomId = null;
      this.wsLatencyMs = null;
      if (this.ws) {
        const old = this.ws;
        this.ws = null;
        try {
          old.close(1000, "client_disconnect");
        } catch {}
      }
      this._setWsState("disconnected", null);
    }

    sendWs(payload) {
      if (this.ws && this.ws.readyState === WebSocket.OPEN) {
        try {
          this.ws.send(JSON.stringify(payload));
          return true;
        } catch {
          return false;
        }
      }
      return false;
    }

    setViewMode(mode) {
      this.wsViewMode = mode;
      this.sendWs({ type: "set_view", view_mode: mode });
    }

    setFocusDrone(droneId, orbitState) {
      this.wsFocusDroneId = droneId;
      // Send both new per-client focus_drone and orbit focus_drone_id for full compat
      this.sendWs({ type: "focus_drone", drone_id: droneId });
      this.sendWs(Object.assign({ type: "orbit", focus_drone_id: droneId }, orbitState || {}));
    }

    sendOrbit(orbitState) {
      this.sendWs({
        type: "orbit",
        azimuth: orbitState.azimuth,
        elevation: orbitState.elevation,
        distance: orbitState.distance,
        focus_drone_id: this.wsFocusDroneId || undefined,
      });
    }

    // --- Reconnecting Host Live Overseer WebSocket (/ws/host/monitor) ---
    buildHostMonitorWsUrl(includeLegacyToken = false) {
      const query = new URLSearchParams({
        include_thumbs: this._hostWsOptions.include_thumbs === false ? "0" : "1",
        thumb_view: this._hostWsOptions.thumb_view || "third_person",
      });
      if (includeLegacyToken && this.token) {
        query.set("token", this.token);
      }
      const rel = `ws/host/monitor?${query.toString()}`;
      if (this.serverUrl) {
        const parsed = new URL(this.serverUrl + "/");
        const wsProto = parsed.protocol === "https:" ? "wss:" : "ws:";
        const basePath = parsed.pathname.replace(/\/+$/, "");
        return `${wsProto}//${parsed.host}${basePath}/${rel}`;
      }
      const resolved = new URL(rel, window.location.href);
      resolved.protocol = resolved.protocol === "https:" ? "wss:" : "ws:";
      return resolved.toString();
    }

    _setHostWsState(state, error = null) {
      this.hostWsState = state;
      this.hostWsError = error;
      if (typeof this._hostWsListeners.onStatus === "function") {
        this._hostWsListeners.onStatus({
          state: this.hostWsState,
          error: this.hostWsError,
          latencyMs: this.hostWsLatencyMs,
          attempt: this._hostWsReconnectAttempt,
        });
      }
    }

    connectHostMonitor(listeners, initialOptions = {}) {
      this.disconnectHostMonitor();
      this._hostWsListeners = Object.assign(
        { onStatus: null, onSnapshot: null, onTeamDetail: null, onError: null },
        listeners || {}
      );
      this._hostWsOptions = Object.assign({}, initialOptions || {});
      this._hostWsIntentionalClose = false;
      this._hostWsReconnectAttempt = 0;
      this._openHostWs();
    }

    _openHostWs() {
      this._clearHostWsTimers();
      if (this._hostWsIntentionalClose || !this.token) return;
      const url = this.buildHostMonitorWsUrl(false);
      this._setHostWsState(this._hostWsReconnectAttempt > 0 ? "reconnecting" : "connecting", null);

      let ws;
      try {
        ws = new WebSocket(url);
      } catch (err) {
        this._setHostWsState("error", err.message);
        this._scheduleHostWsReconnect();
        return;
      }
      this.hostWs = ws;

      ws.onopen = () => {
        if (this.hostWs !== ws) return;
        this._hostWsReconnectAttempt = 0;
        this._setHostWsState("authenticating", null);
        this.sendHostMonitor({ type: "auth", token: this.token });
        if (this._hostWsOptions && Object.keys(this._hostWsOptions).length > 0) {
          this.sendHostMonitor(Object.assign({ type: "set_options" }, this._hostWsOptions));
        }
        if (this._hostWsPingTimer) clearInterval(this._hostWsPingTimer);
        this._hostWsPingTimer = setInterval(() => {
          if (this.hostWs && this.hostWs.readyState === WebSocket.OPEN) {
            this.sendHostMonitor({ type: "ping", ts: Date.now() });
          }
        }, 5000);
      };

      ws.onmessage = (ev) => {
        if (this.hostWs !== ws) return;
        let msg;
        try {
          msg = JSON.parse(ev.data);
        } catch {
          return;
        }
        if (!msg || typeof msg !== "object") return;
        if (msg.type === "auth_ok") {
          this._setHostWsState("connected", null);
          return;
        }
        if (msg.type === "pong") {
          if (typeof msg.ts === "number") {
            this.hostWsLatencyMs = Math.max(0, Math.round(Date.now() - msg.ts));
            this._setHostWsState("connected", null);
          }
          return;
        }
        if (msg.type === "host_snapshot") {
          if (this.hostWsState !== "connected") this._setHostWsState("connected", null);
          if (typeof this._hostWsListeners.onSnapshot === "function") {
            this._hostWsListeners.onSnapshot(msg.data);
          }
          return;
        }
        if (msg.type === "host_team_detail") {
          if (this.hostWsState !== "connected") this._setHostWsState("connected", null);
          if (typeof this._hostWsListeners.onTeamDetail === "function") {
            this._hostWsListeners.onTeamDetail(msg.data);
          }
          return;
        }
        if (msg.type === "error") {
          const errMsg = msg.message || msg.error || "Host monitor error";
          if (typeof this._hostWsListeners.onError === "function") {
            this._hostWsListeners.onError(errMsg, msg);
          }
        }
      };

      ws.onerror = () => {};

      ws.onclose = (ev) => {
        if (this.hostWs !== ws) return;
        this.hostWs = null;
        this._clearHostWsTimers();
        if (this._hostWsIntentionalClose) {
          this._setHostWsState("disconnected", null);
          return;
        }
        if (ev.code === 4401 || ev.code === 4001 || ev.code === 4403 || ev.code === 4003) {
          const reason = ev.reason || "Host monitor access denied";
          this._setHostWsState("error", reason);
          if ((ev.code === 4401 || ev.code === 4001) && typeof this.onUnauthorized === "function") {
            this.onUnauthorized(new Error(reason));
          }
          return;
        }
        this._scheduleHostWsReconnect();
      };
    }

    _scheduleHostWsReconnect() {
      this._hostWsReconnectAttempt += 1;
      const delay = Math.min(12000, Math.round(1000 * Math.pow(1.7, this._hostWsReconnectAttempt - 1)));
      this._setHostWsState("reconnecting", `Reconnecting in ${(delay / 1000).toFixed(1)} s`);
      this._hostWsReconnectTimer = setTimeout(() => {
        if (!this._hostWsIntentionalClose) this._openHostWs();
      }, delay);
    }

    _clearHostWsTimers() {
      if (this._hostWsReconnectTimer) {
        clearTimeout(this._hostWsReconnectTimer);
        this._hostWsReconnectTimer = null;
      }
      if (this._hostWsPingTimer) {
        clearInterval(this._hostWsPingTimer);
        this._hostWsPingTimer = null;
      }
    }

    disconnectHostMonitor() {
      this._hostWsIntentionalClose = true;
      this._clearHostWsTimers();
      this.hostWsLatencyMs = null;
      if (this.hostWs) {
        const old = this.hostWs;
        this.hostWs = null;
        try {
          old.close(1000, "host_monitor_disconnect");
        } catch {}
      }
      this._setHostWsState("disconnected", null);
    }

    sendHostMonitor(payload) {
      if (payload && payload.type === "set_options") {
        this._hostWsOptions = Object.assign({}, this._hostWsOptions, payload);
        delete this._hostWsOptions.type;
      }
      if (this.hostWs && this.hostWs.readyState === WebSocket.OPEN) {
        try {
          this.hostWs.send(JSON.stringify(payload));
          return true;
        } catch {
          return false;
        }
      }
      return false;
    }
  }

  return new Client();
})();
