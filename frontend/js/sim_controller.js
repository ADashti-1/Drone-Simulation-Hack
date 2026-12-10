/* Incremental Simulation Lab Controller (Zero Full-DOM Rebuilds, Multi-Drone Fleet Strip, GPU RPM Bars) */
window.SimController = (function () {
  const VIEW_LABELS = {
    third_person: "3rd-person orbit",
    drone_fpv: "Front camera",
    drone_fpv_secondary: "Secondary camera",
    drone_fpv_sensor: "Raw CV sensor",
    lidar: "360° LiDAR",
    top_down: "Top-down lab",
  };

  function inferDroneStatus(drone, simStatus) {
    if (drone.status) return String(drone.status).toLowerCase();
    if (drone.last_error) return "error";
    if (drone.depleted) return "depleted";
    if (simStatus === "running") return "running";
    return simStatus || "idle";
  }

  function statusDotClass(st) {
    if (st === "running") return "dot-green";
    if (st === "error" || st === "crashed" || st === "timeout" || st === "depleted") return "dot-red";
    if (st === "paused") return "dot-amber";
    return "dot-muted";
  }

  function wsIndicatorInfo(wsStatus) {
    const st = (wsStatus && wsStatus.state) || "disconnected";
    const lat = wsStatus && typeof wsStatus.latencyMs === "number" ? ` · ${wsStatus.latencyMs} ms` : "";
    if (st === "connected") return { dot: "dot-green", text: `Live${lat}` };
    if (st === "connecting" || st === "authenticating") return { dot: "dot-accent", text: "Connecting" };
    if (st === "reconnecting") return { dot: "dot-amber", text: "Reconnecting" };
    if (st === "error") return { dot: "dot-red", text: "Stream error" };
    return { dot: "dot-muted", text: "Offline" };
  }

  class Controller {
    constructor() {
      this.app = null;
      this.mounted = false;
      this.focusDroneId = null;
      this._pendingFocusDroneId = null;
      this._pendingRestart = false;
      this.orbitState = { azimuth: 135, elevation: -24, distance: 4.2, dragging: false, lx: 0, ly: 0 };
      this._scrubberDragging = false;
      this._boundCleanup = [];
      this._lastFleetKeys = "";
      this._frameCount = 0;
      this._fpsTimer = 0;
      this._fps = 0;
      this._renderRes = null;
      this._touchPinchDist = null;
      this._wideMode = false;
      this._lastRenderedFrameB64 = null;
    }

    resetForRoomSwitch() {
      this.focusDroneId = null;
      this._pendingFocusDroneId = null;
      this._pendingRestart = false;
      this._lastFleetKeys = "";
      this._lastRenderedFrameB64 = null;
      this._frameCount = 0;
      this._fps = 0;
    }

    mount(app) {
      this.destroy();
      this.app = app;
      const vp = document.getElementById("sim-viewport");
      if (!vp) return;
      this.mounted = true;

      const onMouseDown = (e) => {
        if (this.app.simViewMode !== "third_person") return;
        this.orbitState.dragging = true;
        this.orbitState.lx = e.clientX;
        this.orbitState.ly = e.clientY;
      };
      const onMouseUp = () => {
        this.orbitState.dragging = false;
      };
      const onMouseMove = (e) => {
        if (!this.orbitState.dragging) return;
        this.orbitState.azimuth = (this.orbitState.azimuth - (e.clientX - this.orbitState.lx) * 0.55 + 360) % 360;
        this.orbitState.elevation = Math.max(-85, Math.min(-5, this.orbitState.elevation - (e.clientY - this.orbitState.ly) * 0.45));
        this.orbitState.lx = e.clientX;
        this.orbitState.ly = e.clientY;
        window.ApiClient.sendOrbit(this.orbitState);
      };
      const onWheel = (e) => {
        if (this.app.simViewMode !== "third_person") return;
        e.preventDefault();
        this.orbitState.distance = Math.max(1.2, Math.min(16, this.orbitState.distance * (e.deltaY > 0 ? 1.09 : 0.92)));
        window.ApiClient.sendOrbit(this.orbitState);
      };

      const touchDist = (t) => Math.hypot(t[0].clientX - t[1].clientX, t[0].clientY - t[1].clientY);
      const onTouchStart = (e) => {
        if (this.app.simViewMode !== "third_person") return;
        if (e.touches.length === 1) {
          this.orbitState.dragging = true;
          this.orbitState.lx = e.touches[0].clientX;
          this.orbitState.ly = e.touches[0].clientY;
          this._touchPinchDist = null;
        } else if (e.touches.length === 2) {
          this.orbitState.dragging = false;
          this._touchPinchDist = touchDist(e.touches);
        }
      };
      const onTouchMove = (e) => {
        if (this.app.simViewMode !== "third_person") return;
        if (e.touches.length === 1 && this.orbitState.dragging) {
          e.preventDefault();
          const t = e.touches[0];
          this.orbitState.azimuth = (this.orbitState.azimuth - (t.clientX - this.orbitState.lx) * 0.55 + 360) % 360;
          this.orbitState.elevation = Math.max(-85, Math.min(-5, this.orbitState.elevation - (t.clientY - this.orbitState.ly) * 0.45));
          this.orbitState.lx = t.clientX;
          this.orbitState.ly = t.clientY;
          window.ApiClient.sendOrbit(this.orbitState);
        } else if (e.touches.length === 2 && this._touchPinchDist) {
          e.preventDefault();
          const d = touchDist(e.touches);
          if (d > 5) {
            const ratio = this._touchPinchDist / d;
            this.orbitState.distance = Math.max(1.2, Math.min(16, this.orbitState.distance * ratio));
            this._touchPinchDist = d;
            window.ApiClient.sendOrbit(this.orbitState);
          }
        }
      };
      const onTouchEnd = () => {
        this.orbitState.dragging = false;
        this._touchPinchDist = null;
      };

      const onFsChange = () => {
        const fsBtn = document.getElementById("sim-fullscreen-btn");
        if (fsBtn) {
          fsBtn.textContent = document.fullscreenElement === vp ? "Exit fullscreen" : "Fullscreen";
        }
      };

      vp.addEventListener("mousedown", onMouseDown);
      window.addEventListener("mouseup", onMouseUp);
      window.addEventListener("mousemove", onMouseMove);
      vp.addEventListener("wheel", onWheel, { passive: false });
      vp.addEventListener("touchstart", onTouchStart, { passive: true });
      vp.addEventListener("touchmove", onTouchMove, { passive: false });
      vp.addEventListener("touchend", onTouchEnd);
      document.addEventListener("fullscreenchange", onFsChange);

      this._boundCleanup.push(() => {
        vp.removeEventListener("mousedown", onMouseDown);
        window.removeEventListener("mouseup", onMouseUp);
        window.removeEventListener("mousemove", onMouseMove);
        vp.removeEventListener("wheel", onWheel);
        vp.removeEventListener("touchstart", onTouchStart);
        vp.removeEventListener("touchmove", onTouchMove);
        vp.removeEventListener("touchend", onTouchEnd);
        document.removeEventListener("fullscreenchange", onFsChange);
      });

      const slider = document.getElementById("replay-slider");
      if (slider) {
        const onStart = () => { this._scrubberDragging = true; };
        const onEnd = () => { this._scrubberDragging = false; };
        slider.addEventListener("pointerdown", onStart);
        window.addEventListener("pointerup", onEnd);
        this._boundCleanup.push(() => {
          slider.removeEventListener("pointerdown", onStart);
          window.removeEventListener("pointerup", onEnd);
        });
      }

      document.body.classList.toggle("sim-wide", !!this._wideMode);
      this._syncWideButton();
      this.syncFleetHeader();
      this.setPendingRestart(this._pendingRestart);
      this.patchAll();
    }

    destroy() {
      this._boundCleanup.forEach((fn) => fn());
      this._boundCleanup = [];
      this._lastFleetKeys = "";
      this._lastRenderedFrameB64 = null;
      this.orbitState.dragging = false;
      this._scrubberDragging = false;
      document.body.classList.remove("sim-wide");
      this.mounted = false;
    }

    _syncWideButton() {
      const btn = document.getElementById("sim-wide-btn");
      if (!btn) return;
      const active = !!this._wideMode;
      btn.textContent = active ? "Standard" : "Wide";
      btn.classList.toggle("btn-active", active);
      btn.classList.toggle("btn-outline", !active);
      btn.setAttribute("aria-pressed", String(active));
    }

    toggleWideMode() {
      this._wideMode = !this._wideMode;
      document.body.classList.toggle("sim-wide", this._wideMode);
      this._syncWideButton();
    }

    setPendingRestart(pending) {
      this._pendingRestart = Boolean(pending);
      const banner = document.getElementById("sim-fleet-pending-banner");
      if (banner) {
        banner.classList.toggle("hidden", !this._pendingRestart);
      }
    }

    clearPendingRestart() {
      this.setPendingRestart(false);
    }

    syncFleetHeader() {
      if (!this.app) return;
      const isTeamRoom = this.app.isTeamSimRoom();
      const locked = isTeamRoom && this.app.isTeamSubmissionLocked();
      const drones = this.app.teamDrones || [];
      const maxDrones = this.app.getMaxDrones();
      const count = isTeamRoom ? drones.length : Object.keys((this.app.simTelemetry && this.app.simTelemetry.drones) || {}).length;

      const lockWrap = document.getElementById("sim-lock-banner-wrap");
      if (lockWrap) {
        const nextHtml = isTeamRoom ? this.app.renderSubmissionBanner() : "";
        if (lockWrap.dataset.prevHtml !== nextHtml) {
          lockWrap.dataset.prevHtml = nextHtml;
          lockWrap.innerHTML = nextHtml;
        }
      }

      const countEl = document.getElementById("sim-fleet-count");
      if (countEl) {
        countEl.textContent = isTeamRoom ? `${drones.length} / ${maxDrones}` : this.app.plural(count, "drone");
      }

      const addBtn = document.getElementById("sim-add-drone-btn");
      if (addBtn && isTeamRoom) {
        const atCap = drones.length >= maxDrones;
        addBtn.disabled = locked || atCap;
        addBtn.title = locked
          ? "Submission locked for Final arena"
          : atCap
            ? `Fleet limit reached (${this.app.plural(maxDrones, "drone")})`
            : "Add a drone to your team fleet";
      }

      const applyAllBtn = document.getElementById("sim-apply-all-btn");
      if (applyAllBtn && isTeamRoom) {
        applyAllBtn.classList.toggle("hidden", drones.length < 2);
        applyAllBtn.disabled = locked;
      }

      const editCodeBtn = document.getElementById("sim-edit-code-btn");
      if (editCodeBtn && isTeamRoom) {
        editCodeBtn.classList.toggle("hidden", drones.length < 1);
        editCodeBtn.textContent = locked ? "View code" : "Edit code";
      }
    }

    onFleetMutated(res, opts = {}) {
      if (!this.app) return;
      this.syncFleetHeader();
      const needsRestart = Boolean(res && res.needs_restart);
      if (needsRestart) {
        this.setPendingRestart(true);
      } else {
        this.setPendingRestart(false);
      }

      if (opts.focusDroneId && !needsRestart) {
        const telDrones = (this.app.simTelemetry && this.app.simTelemetry.drones) || {};
        if (telDrones[opts.focusDroneId]) {
          this._pendingFocusDroneId = null;
          this.selectFocusDrone(opts.focusDroneId);
        } else {
          this._pendingFocusDroneId = opts.focusDroneId;
        }
      }

      if (opts.removedDroneId && this.focusDroneId === opts.removedDroneId && !needsRestart) {
        const fallback = (this.app.teamDrones && this.app.teamDrones[0] && this.app.teamDrones[0].drone_id) || null;
        this.focusDroneId = fallback;
        if (fallback) {
          window.ApiClient.setFocusDrone(fallback, this.orbitState);
        }
      }

      // Force fleet strip refresh so remove buttons reflect latest drone count
      this._lastFleetKeys = "";
      this.patchAll();
    }

    selectFocusDrone(droneId) {
      if (!droneId) return;
      this.focusDroneId = droneId;
      window.ApiClient.setFocusDrone(droneId, this.orbitState);
      this.patchAll();
    }

    setViewMode(mode) {
      if (!this.app) return;
      this.app.simViewMode = mode;
      window.ApiClient.setViewMode(mode);
      document.querySelectorAll("[data-sim-view]").forEach((btn) => {
        const active = btn.dataset.simView === mode;
        btn.classList.toggle("btn-active", active);
        btn.classList.toggle("btn-outline", !active);
        btn.setAttribute("aria-pressed", String(active));
      });
      const img = document.getElementById("sim-video-img");
      const lidar = document.getElementById("sim-lidar-canvas");
      if (img) img.classList.toggle("hidden", mode === "lidar");
      if (lidar) lidar.classList.toggle("hidden", mode !== "lidar");
      const hint = document.getElementById("sim-orbit-hint");
      if (hint) {
        hint.textContent = mode === "third_person"
          ? "Drag viewport to orbit · Scroll or pinch to zoom"
          : `${VIEW_LABELS[mode] || mode} feed`;
      }
      this.patchAll();
    }

    onWsStatus(wsStatus) {
      if (!this.mounted) return;
      const ind = document.getElementById("sim-ws-pill");
      const info = wsIndicatorInfo(wsStatus);
      if (ind) {
        ind.className = "status-indicator";
        ind.innerHTML = `<span class="status-dot ${info.dot}"></span><span class="mono">${this.app ? this.app.esc(info.text) : info.text}</span>`;
      }
      const banner = document.getElementById("sim-stream-banner");
      if (banner) {
        if (wsStatus && (wsStatus.state === "error" || wsStatus.state === "reconnecting") && wsStatus.error) {
          banner.className = wsStatus.state === "error" ? "error-banner" : "info-banner";
          banner.textContent = wsStatus.error;
          banner.classList.remove("hidden");
        } else {
          banner.classList.add("hidden");
        }
      }
    }

    setResolutionPreset(presetId) {
      window.ApiClient.setStreamPreset(presetId);
      const sel = document.getElementById("sim-res-select");
      if (sel && sel.value !== presetId) sel.value = presetId;
      const cfg = window.ApiClient.getStreamPresetConfig();
      this._renderRes = `${cfg.width}x${cfg.height}`;
      this.patchAll();
    }

    toggleFullscreen() {
      const vp = document.getElementById("sim-viewport");
      if (!vp) return;
      if (document.fullscreenElement === vp) {
        document.exitFullscreen().catch(() => {});
      } else if (vp.requestFullscreen) {
        vp.requestFullscreen().catch(() => {});
      }
    }

    onFrame(frameMsg) {
      if (frameMsg && frameMsg.render_width && frameMsg.render_height) {
        this._renderRes = `${frameMsg.render_width}x${frameMsg.render_height}`;
      }
      const now = performance.now();
      this._frameCount += 1;
      if (!this._fpsTimer) this._fpsTimer = now;
      else if (now - this._fpsTimer >= 1000) {
        this._fps = Math.round((this._frameCount * 1000) / (now - this._fpsTimer));
        this._frameCount = 0;
        this._fpsTimer = now;
      }

      const tel = frameMsg && frameMsg.telemetry;
      if (this._pendingFocusDroneId && tel && tel.drones && tel.drones[this._pendingFocusDroneId]) {
        const target = this._pendingFocusDroneId;
        this._pendingFocusDroneId = null;
        this.focusDroneId = target;
        window.ApiClient.setFocusDrone(target, this.orbitState);
      }

      if (!this.mounted) return;
      this.patchAll();
    }

    patchAll() {
      if (!this.app) return;
      const tel = this.app.simTelemetry || {};
      const dronesObj = tel.drones || {};
      const droneIds = Object.keys(dronesObj);

      if (!this.focusDroneId || !dronesObj[this.focusDroneId]) {
        this.focusDroneId = (tel.focus_drone_id && dronesObj[tel.focus_drone_id])
          ? tel.focus_drone_id
          : (droneIds[0] || null);
      }

      const d = (this.focusDroneId && dronesObj[this.focusDroneId]) || {};
      const score = tel.score || {};
      const vm = this.app.simViewMode || "third_person";
      const status = String(tel.status || "idle").toLowerCase();

      // Auto-clear pending restart banner once simulation returns to idle
      if (this._pendingRestart && status === "idle") {
        this.clearPendingRestart();
      }

      // 1. Video frame or 360° LiDAR canvas
      const img = document.getElementById("sim-video-img");
      const emptyOverlay = document.getElementById("sim-viewport-empty");
      if (vm === "lidar") {
        if (emptyOverlay) emptyOverlay.classList.add("hidden");
        const canvas = document.getElementById("sim-lidar-canvas");
        if (canvas && window.LidarRenderer) {
          window.LidarRenderer.draw(canvas, d.lidar || null, {
            droneName: d.name || this.focusDroneId || "",
          });
        }
      } else if (img) {
        if (this.app.lastSimFrameB64) {
          if (this._lastRenderedFrameB64 !== this.app.lastSimFrameB64) {
            this._lastRenderedFrameB64 = this.app.lastSimFrameB64;
            img.src = `data:image/jpeg;base64,${this.app.lastSimFrameB64}`;
          }
          img.classList.remove("hidden");
          if (emptyOverlay) emptyOverlay.classList.add("hidden");
        } else {
          this._lastRenderedFrameB64 = null;
          img.classList.add("hidden");
          if (emptyOverlay) emptyOverlay.classList.remove("hidden");
        }
      }

      // 2. Top status indicators, time, single-primary control bar, viewers, error banner
      const statusEl = document.getElementById("sim-status-pill");
      if (statusEl) {
        statusEl.className = "status-indicator";
        statusEl.innerHTML = `<span class="status-dot ${statusDotClass(status)}"></span><span>${this.app.esc(this.app.formatStatus(status))}</span>`;
      }
      const timeEl = document.getElementById("sim-time-readout");
      if (timeEl) {
        timeEl.textContent = `${Number(tel.sim_time || 0).toFixed(2)} s / ${tel.duration_s || 120} s`;
      }
      const startBtn = document.getElementById("sim-start-btn");
      const pauseBtn = document.getElementById("sim-pause-btn");
      if (startBtn) {
        const startIsPrimary = status === "idle" || status === "stopped" || status === "error";
        startBtn.className = `btn btn-sm ${startIsPrimary ? "btn-primary" : "btn-secondary"}`;
      }
      if (pauseBtn) {
        const isPaused = status === "paused";
        pauseBtn.dataset.action = isPaused ? "resume" : "pause";
        pauseBtn.textContent = isPaused ? "Resume" : "Pause";
        pauseBtn.className = `btn btn-sm ${isPaused ? "btn-primary" : "btn-secondary"}`;
      }
      const viewersEl = document.getElementById("sim-viewers");
      if (viewersEl) {
        const vs = this.app.simViewers || [];
        viewersEl.textContent = vs.length
          ? `${this.app.plural(vs.length, "viewer")}: ${vs.join(", ")}`
          : "No viewers";
      }
      const errBanner = document.getElementById("sim-error-banner");
      if (errBanner) {
        if (tel.error_message) {
          errBanner.textContent = `Simulation error: ${tel.error_message}`;
          errBanner.classList.remove("hidden");
        } else {
          errBanner.classList.add("hidden");
        }
      }

      // 3. Viewport HUD chips (sentence case)
      const hudScore = document.getElementById("hud-score");
      if (hudScore) {
        hudScore.textContent = `Score ${Number(score.total_score || 0).toFixed(1)}`;
      }
      const hudProg = document.getElementById("hud-progress");
      if (hudProg) {
        hudProg.textContent = tel.track === "track_b"
          ? `Discovered ${score.objects_discovered || 0}/${score.objects_total || 0} · Picked ${score.objects_picked_up || 0} · Delivered ${score.objects_delivered || 0}`
          : `Hoops ${score.hoops_completed || 0}/${score.hoops_total || 0} · Collisions ${score.collisions || 0}`;
      }
      const hudCam = document.getElementById("hud-camera-label");
      if (hudCam) {
        const dLabel = d.name || this.focusDroneId || "No drone";
        const cfg = window.ApiClient.getStreamPresetConfig();
        const resLabel = vm === "lidar" ? "" : ` · ${this._renderRes || `${cfg.width}x${cfg.height}`}`;
        const fpsLabel = this._fps > 0 ? ` · ${this._fps} fps` : "";
        hudCam.textContent = `${dLabel} · ${VIEW_LABELS[vm] || vm}${resLabel}${fpsLabel}`;
      }

      // 4. Replay slider
      const replayLabel = document.getElementById("sim-replay-label");
      const replayLen = tel.replay_length || 0;
      if (replayLabel) {
        replayLabel.textContent = `Replay · ${this.app.plural(replayLen, "frame")}`;
      }
      const slider = document.getElementById("replay-slider");
      if (slider && !this._scrubberDragging) {
        const maxIdx = Math.max(0, replayLen - 1);
        slider.max = String(maxIdx);
        slider.disabled = replayLen === 0;
        slider.value = String(tel.replay_mode ? (tel.replay_index || 0) : maxIdx);
      }

      // 5. Multi-Drone Fleet Strip & Header
      this.syncFleetHeader();
      this._patchFleetStrip(dronesObj, droneIds, status);

      // 6. Focused Drone Telemetry Panel
      this._patchFocusedTelemetry(d, score);

      // 7. Per-team breakdown in Final Arena when >1 team
      this._patchTeamScores(score.per_team || null);
    }

    _patchFleetStrip(dronesObj, droneIds, simStatus) {
      const strip = document.getElementById("sim-fleet-strip");
      if (!strip) return;
      const esc = this.app.esc;

      if (!droneIds.length) {
        if (this._lastFleetKeys !== "__empty__") {
          this._lastFleetKeys = "__empty__";
          strip.innerHTML = `<div class="text-muted-sm">Waiting for drone telemetry...</div>`;
        }
        return;
      }

      const isTeamRoom = this.app.isTeamSimRoom();
      const locked = isTeamRoom && this.app.isTeamSubmissionLocked();
      const teamIds = new Set((this.app.teamDrones || []).map((td) => td.drone_id));
      const canRemove = isTeamRoom && !locked && (this.app.teamDrones || []).length > 1;
      const keySig = `${droneIds.join("|")}::${canRemove ? "1" : "0"}::${Array.from(teamIds).join(",")}`;

      if (this._lastFleetKeys !== keySig) {
        this._lastFleetKeys = keySig;
        strip.innerHTML = droneIds.map((id) => {
          const drone = dronesObj[id] || {};
          const color = drone.color_hex || "#38bdf8";
          const showRemove = canRemove && teamIds.has(id);
          return `
            <div role="button" tabindex="0" class="fleet-card" data-fleet-id="${esc(id)}">
              <div class="fleet-card-head">
                <div class="fleet-card-identity">
                  <span class="drone-swatch" style="background:${esc(color)}"></span>
                  <span class="fleet-card-name">${esc(drone.name || id)}</span>
                </div>
                <div class="fleet-card-right">
                  <span class="status-indicator" data-fc-status>
                    <span class="status-dot dot-muted"></span>
                    <span>Idle</span>
                  </span>
                  ${showRemove ? `<button type="button" class="fleet-card-remove" data-fleet-remove="${esc(id)}" aria-label="Remove ${esc(drone.name || id)}" title="Remove drone">&times;</button>` : ""}
                </div>
              </div>
              <div class="fleet-card-metrics mono">
                <span data-fc-bat>--%</span>
                <span data-fc-alt>-- m</span>
                <span data-fc-rpm>0 rpm</span>
                <span data-fc-score></span>
              </div>
              <div class="fleet-card-err hidden" data-fc-err></div>
            </div>
          `;
        }).join("");

        strip.querySelectorAll(".fleet-card").forEach((card) => {
          card.addEventListener("click", () => {
            this.selectFocusDrone(card.dataset.fleetId);
          });
          card.addEventListener("keydown", (e) => {
            if (e.key === "Enter" || e.key === " ") {
              e.preventDefault();
              this.selectFocusDrone(card.dataset.fleetId);
            }
          });
        });

        strip.querySelectorAll("[data-fleet-remove]").forEach((btn) => {
          btn.addEventListener("click", (e) => {
            e.stopPropagation();
            this.app.deleteTeamDrone(btn.dataset.fleetRemove);
          });
        });
      }

      strip.querySelectorAll(".fleet-card").forEach((card) => {
        const id = card.dataset.fleetId;
        const drone = dronesObj[id];
        if (!drone) return;
        const isFocus = id === this.focusDroneId;
        card.classList.toggle("active", isFocus);
        card.setAttribute("aria-pressed", String(isFocus));

        const st = inferDroneStatus(drone, simStatus);
        const stEl = card.querySelector("[data-fc-status]");
        if (stEl) {
          stEl.innerHTML = `<span class="status-dot ${statusDotClass(st)}"></span><span>${esc(this.app.formatStatus(st))}</span>`;
        }
        const batEl = card.querySelector("[data-fc-bat]");
        if (batEl) {
          const pct = drone.battery_pct ?? 100;
          batEl.textContent = `${pct}%`;
          batEl.className = pct < 25 ? "text-red" : "";
        }
        const altEl = card.querySelector("[data-fc-alt]");
        if (altEl) {
          const alt = drone.ultrasonic ? drone.ultrasonic.distance_m : (drone.barometer ? drone.barometer.altitude_m : null);
          altEl.textContent = alt !== null ? `${Number(alt).toFixed(2)} m` : "—";
        }
        const rpmEl = card.querySelector("[data-fc-rpm]");
        if (rpmEl) {
          const rpms = drone.motor_rpms || [0, 0, 0, 0];
          const avg = rpms.reduce((a, b) => a + Number(b || 0), 0) / Math.max(1, rpms.length);
          rpmEl.textContent = `${Math.round(avg)} rpm`;
        }
        const scEl = card.querySelector("[data-fc-score]");
        if (scEl) {
          if (drone.score && typeof drone.score.total_score === "number") {
            scEl.textContent = `${drone.score.total_score.toFixed(0)} pts`;
            scEl.className = "text-green";
          } else {
            scEl.textContent = "";
          }
        }
        const errEl = card.querySelector("[data-fc-err]");
        if (errEl) {
          if (drone.last_error) {
            errEl.textContent = drone.last_error;
            errEl.classList.remove("hidden");
            card.classList.add("has-error");
          } else {
            errEl.textContent = "";
            errEl.classList.add("hidden");
            card.classList.remove("has-error");
          }
        }
      });
    }

    _patchFocusedTelemetry(d, score) {
      const esc = this.app.esc;
      const titleEl = document.getElementById("sim-focus-title");
      if (titleEl) {
        titleEl.textContent = `Telemetry · ${d.name || this.focusDroneId || "No drone"}`;
      }
      const collEl = document.getElementById("sim-coll-pill");
      if (collEl) {
        const colls = score.collisions || 0;
        collEl.className = "status-indicator";
        collEl.innerHTML = `<span class="status-dot ${colls > 0 ? "dot-red" : "dot-green"}"></span><span>${colls > 0 ? this.app.plural(colls, "collision") : "Clear"}</span>`;
      }

      const batVal = document.getElementById("sim-kpi-bat");
      const batSub = document.getElementById("sim-kpi-bat-sub");
      if (batVal) {
        const pct = d.battery_pct ?? 100;
        batVal.textContent = `${pct}%`;
        batVal.className = `kpi-value kpi-sm ${pct < 25 ? "text-red" : "text-green"}`;
      }
      if (batSub) batSub.textContent = `${Number(d.battery_v ?? 0).toFixed(1)} V · ${Number(d.current_a ?? 0).toFixed(1)} A`;

      const altVal = document.getElementById("sim-kpi-alt");
      const altSub = document.getElementById("sim-kpi-alt-sub");
      if (altVal) altVal.textContent = d.barometer ? `${d.barometer.altitude_m.toFixed(2)} m` : "—";
      if (altSub) altSub.textContent = `Ultra ${d.ultrasonic ? d.ultrasonic.distance_m.toFixed(2) + " m" : "—"}`;

      const enVal = document.getElementById("sim-kpi-energy");
      if (enVal) enVal.textContent = `${Number(d.energy_wh || 0).toFixed(2)}`;

      // Motor RPM bars (GPU transform scaleX — NEVER animates width)
      const rpms = d.motor_rpms || [0, 0, 0, 0];
      for (let i = 0; i < 4; i++) {
        const fill = document.getElementById(`sim-rpm-fill-${i}`);
        const num = document.getElementById(`sim-rpm-num-${i}`);
        const val = Number(rpms[i] || 0);
        const ratio = Math.max(0, Math.min(1, val / 24000));
        if (fill) fill.style.transform = `scaleX(${ratio.toFixed(4)})`;
        if (num) num.textContent = String(Math.round(val));
      }

      // Gripper status
      const gripBox = document.getElementById("sim-gripper-box");
      if (gripBox) {
        if (d.gripper) {
          gripBox.classList.remove("hidden");
          gripBox.className = `diag-item ${d.gripper.object_grasped_sensor ? "diag-ok" : "diag-warning"}`;
          gripBox.innerHTML = `<div class="mono text-xs">Gripper ${(d.gripper.opening_width_m * 1000).toFixed(1)} mm · ${d.gripper.grip_force_n} N · <strong class="${d.gripper.object_grasped_sensor ? "text-green" : "text-secondary"}">${d.gripper.object_grasped_sensor ? "Grasped" : "Open"}</strong></div>`;
        } else {
          gripBox.classList.add("hidden");
        }
      }

      // Scoring events
      const evEl = document.getElementById("sim-events-log");
      if (evEl) {
        const events = score.events || [];
        const html = events.length === 0
          ? `<div class="text-muted-xs">Awaiting mission events</div>`
          : events.slice(-14).reverse().map((e) => `
              <div>[${e.sim_time} s] <span class="${e.points >= 0 ? "text-green" : "text-red"}">${e.points >= 0 ? "+" : ""}${e.points}</span> ${esc(e.detail)}</div>
            `).join("");
        if (evEl.dataset.prevHtml !== html) {
          evEl.dataset.prevHtml = html;
          evEl.innerHTML = html;
        }
      }

      // Focused drone autonomy console + jump-to-IDE error button
      const consoleEl = document.getElementById("sim-drone-console");
      const jumpBtn = document.getElementById("sim-jump-ide-err");
      if (jumpBtn) {
        const isTeamDrone = (this.app.teamDrones || []).some((td) => td.drone_id === this.focusDroneId);
        if (d.last_error && isTeamDrone) {
          jumpBtn.classList.remove("hidden");
          jumpBtn.dataset.droneId = this.focusDroneId || "";
          jumpBtn.dataset.errorLine = String(d.error_line || "");
        } else {
          jumpBtn.classList.add("hidden");
        }
      }
      if (consoleEl) {
        const parts = [];
        if (d.last_error) {
          parts.push(`<div class="text-red">Error${d.error_line ? ` (line ${d.error_line})` : ""}: ${esc(d.last_error)}</div>`);
        }
        if (d.traceback) {
          parts.push(`<pre class="sim-tb">${esc(d.traceback)}</pre>`);
        }
        const logs = d.logs || [];
        if (logs.length) {
          logs.slice(-15).forEach((l) => parts.push(`<div>&rsaquo; ${esc(l)}</div>`));
        } else if (!d.last_error) {
          parts.push(`<div class="text-muted-xs">No logs yet — call drone.log(...) in Python</div>`);
        }
        const html = parts.join("");
        if (consoleEl.dataset.prevHtml !== html) {
          const atBottom = consoleEl.scrollHeight - consoleEl.scrollTop - consoleEl.clientHeight < 24;
          consoleEl.dataset.prevHtml = html;
          consoleEl.innerHTML = html;
          if (atBottom) consoleEl.scrollTop = consoleEl.scrollHeight;
        }
      }
    }

    _patchTeamScores(perTeam) {
      const box = document.getElementById("sim-team-scores");
      if (!box) return;
      const entries = perTeam ? Object.entries(perTeam) : [];
      if (entries.length <= 1) {
        box.classList.add("hidden");
        return;
      }
      box.classList.remove("hidden");
      const esc = this.app.esc;
      box.innerHTML = `
        <div class="panel-header"><span class="panel-title">Arena team standings</span></div>
        <div class="stack-xs">
          ${entries.map(([tid, ts]) => `
            <div class="row-between mono text-xs">
              <span>${esc(ts.team_name || tid)}</span>
              <span class="text-green">${Number(ts.total_score || 0).toFixed(1)} pts · Hoops ${ts.hoops_completed || 0} · Delivered ${ts.objects_delivered || 0} · Collisions ${ts.collisions || 0}</span>
            </div>
          `).join("")}
        </div>
      `;
    }
  }

  return new Controller();
})();
