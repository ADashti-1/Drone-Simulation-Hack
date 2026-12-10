/* Incremental Live Host Overseer Controller (All Team Labs, Status, Telemetry & Live Code Viewer) */
window.HostMonitor = (function () {
  function statusDotClass(st) {
    const v = String(st || "inactive").toLowerCase();
    if (v === "running") return "dot-green";
    if (v === "paused") return "dot-amber";
    if (v === "error" || v === "crashed" || v === "timeout" || v === "depleted") return "dot-red";
    return "dot-muted";
  }

  function formatTimestamp(ts) {
    if (!ts) return "—";
    try {
      return new Date(Number(ts) * 1000).toLocaleTimeString();
    } catch {
      return "—";
    }
  }

  class Controller {
    constructor() {
      this.app = null;
      this.mounted = false;
      this.thumbView = "third_person";
      this.filterMode = "all"; // all | running | errors
      this.paused = false;

      this.watchTeamId = null;
      this.watchView = "third_person";
      this.watchDroneId = null;
      this.teamDetail = null;
      this._codeCache = new Map(); // `${teamId}:${droneId}` -> { code, hash, lines, updated_at, diagnostics }
      this._cm = null;
      this._cmFallbackPre = null;
      this._cmLoadedKey = null;
      this._cmErrorMarks = [];
      this._lastDetailPreviewB64 = null;
      this._lastThumbMap = new Map(); // teamId -> b64
      this._lastWallIds = "";
      this._lastFinalIds = "";
    }

    mount(app) {
      this.destroy();
      this.app = app;
      if (!app || !app.user || app.user.role !== "host") return;
      if (!document.getElementById("host-lab-wall")) return;

      this.mounted = true;
      this._lastWallIds = "";
      this._lastFinalIds = "";
      this._lastThumbMap.clear();
      this._lastDetailPreviewB64 = null;
      this._cmLoadedKey = null;

      this._syncWallToolbar();
      if (app.hostOverview) {
        this.patchOverview(app.hostOverview);
      }
      if (this.watchTeamId && this.teamDetail && this.teamDetail.team && this.teamDetail.team.team_id === this.watchTeamId) {
        this._renderOverseerDrawer();
        this._patchTeamDetail(this.teamDetail);
      }

      window.ApiClient.connectHostMonitor(
        {
          onStatus: (st) => this.onWsStatus(st),
          onSnapshot: (snap) => this.onSnapshot(snap),
          onTeamDetail: (detail) => this.onTeamDetail(detail),
          onError: (msg) => {
            if (this.app) this.app.toast(msg, "error");
          },
        },
        {
          include_thumbs: true,
          thumb_view: this.thumbView,
          watch_team_id: this.watchTeamId || null,
          watch_view: this.watchView,
          watch_drone_id: this.watchDroneId || null,
          paused: this.paused,
        }
      );
    }

    destroy() {
      window.ApiClient.disconnectHostMonitor();
      this._destroyCodeViewer();
      this.mounted = false;
      this._lastWallIds = "";
      this._lastFinalIds = "";
      this._lastThumbMap.clear();
      this._lastDetailPreviewB64 = null;
    }

    _destroyCodeViewer() {
      this._clearErrorMarks();
      if (this._cm) {
        try {
          this._cm.toTextArea && this._cm.toTextArea();
        } catch {}
        this._cm = null;
      }
      this._cmFallbackPre = null;
      this._cmLoadedKey = null;
    }

    _clearErrorMarks() {
      if (!this._cm) return;
      this._cmErrorMarks.forEach((ln) => {
        try {
          this._cm.removeLineClass(ln, "background", "cm-error-line");
          this._cm.setGutterMarker(ln, "cm-error-gutter", null);
        } catch {}
      });
      this._cmErrorMarks = [];
    }

    onWsStatus(wsStatus) {
      if (!this.mounted) return;
      const el = document.getElementById("host-live-status");
      if (!el) return;
      const st = (wsStatus && wsStatus.state) || "disconnected";
      const lat = wsStatus && typeof wsStatus.latencyMs === "number" ? ` · ${wsStatus.latencyMs} ms` : "";
      let dot = "dot-muted";
      let label = "Offline";
      if (this.paused) {
        dot = "dot-amber";
        label = "Paused";
      } else if (st === "connected") {
        dot = "dot-green";
        label = `Live${lat}`;
      } else if (st === "connecting" || st === "authenticating") {
        dot = "dot-accent";
        label = "Connecting";
      } else if (st === "reconnecting") {
        dot = "dot-amber";
        label = "Reconnecting";
      } else if (st === "error") {
        dot = "dot-red";
        label = "Stream error";
      }
      el.innerHTML = `<span class="status-dot ${dot}"></span><span class="mono">${this.app ? this.app.esc(label) : label}</span>`;
    }

    setThumbView(view) {
      if (view !== "third_person" && view !== "top_down") return;
      this.thumbView = view;
      this._syncWallToolbar();
      window.ApiClient.sendHostMonitor({ type: "set_options", thumb_view: view });
    }

    setFilter(mode) {
      this.filterMode = mode;
      this._syncWallToolbar();
      this._lastWallIds = "";
      if (this.app && this.app.hostOverview) {
        this._patchLabWall(this.app.hostOverview.rooms || [], this.app.hostOverview.settings || {});
      }
    }

    togglePause() {
      this.paused = !this.paused;
      this._syncWallToolbar();
      window.ApiClient.sendHostMonitor({ type: "set_options", paused: this.paused });
      this.onWsStatus({
        state: window.ApiClient.hostWsState,
        latencyMs: window.ApiClient.hostWsLatencyMs,
      });
    }

    refreshNow() {
      window.ApiClient.sendHostMonitor({ type: "refresh" });
      if (this.app) this.app.refreshHostOverview(false);
    }

    selectTeam(teamId) {
      if (!teamId) {
        this.closeOverseer();
        return;
      }
      const changed = this.watchTeamId !== teamId;
      this.watchTeamId = teamId;
      if (changed) {
        this.watchDroneId = null;
        this.teamDetail = null;
        this._lastDetailPreviewB64 = null;
        this._cmLoadedKey = null;
      }
      this._renderOverseerDrawer();
      this._highlightSelectedCard();
      window.ApiClient.sendHostMonitor({
        type: "set_options",
        watch_team_id: teamId,
        watch_view: this.watchView,
        watch_drone_id: this.watchDroneId,
        force_code_sync: true,
      });
      // Immediate HTTP fallback fetch so the drawer populates instantly even before next WS push
      if (this.app) {
        this.app
          .api(`api/host/room/${encodeURIComponent(teamId)}/inspect?view=${encodeURIComponent(this.watchView)}`)
          .then((detail) => {
            if (this.mounted && this.watchTeamId === teamId) {
              this.onTeamDetail(detail);
            }
          })
          .catch(() => {});
      }
      const drawer = document.getElementById("host-overseer-drawer");
      if (drawer) {
        drawer.scrollIntoView({ behavior: "smooth", block: "nearest" });
      }
    }

    closeOverseer() {
      this.watchTeamId = null;
      this.watchDroneId = null;
      this.teamDetail = null;
      this._lastDetailPreviewB64 = null;
      this._destroyCodeViewer();
      const drawer = document.getElementById("host-overseer-drawer");
      if (drawer) {
        drawer.classList.add("hidden");
        drawer.innerHTML = "";
      }
      this._highlightSelectedCard();
      window.ApiClient.sendHostMonitor({
        type: "set_options",
        watch_team_id: null,
        watch_drone_id: null,
      });
    }

    setOverseerView(view) {
      this.watchView = view;
      document.querySelectorAll("[data-host-ov-view]").forEach((btn) => {
        const active = btn.dataset.hostOvView === view;
        btn.classList.toggle("btn-active", active);
        btn.classList.toggle("btn-outline", !active);
        btn.setAttribute("aria-pressed", String(active));
      });
      window.ApiClient.sendHostMonitor({
        type: "set_options",
        watch_team_id: this.watchTeamId,
        watch_view: view,
        watch_drone_id: this.watchDroneId,
      });
    }

    selectOverseerDrone(droneId) {
      if (!droneId) return;
      this.watchDroneId = droneId;
      this._cmLoadedKey = null;
      window.ApiClient.sendHostMonitor({
        type: "set_options",
        watch_team_id: this.watchTeamId,
        watch_view: this.watchView,
        watch_drone_id: droneId,
      });
      if (this.teamDetail) {
        this._patchTeamDetail(this.teamDetail);
      }
    }

    copyActiveCode() {
      if (!this.watchTeamId || !this.watchDroneId || !this.app) return;
      const cached = this._codeCache.get(`${this.watchTeamId}:${this.watchDroneId}`);
      const text = (cached && cached.code) || "";
      if (!text) {
        this.app.toast("No Python code saved for this drone yet", "info");
        return;
      }
      this.app._copyText(text, `Copied ${this.watchDroneId} code`);
    }

    _syncWallToolbar() {
      document.querySelectorAll("[data-host-thumb-view]").forEach((btn) => {
        const active = btn.dataset.hostThumbView === this.thumbView;
        btn.classList.toggle("btn-active", active);
        btn.classList.toggle("btn-outline", !active);
        btn.setAttribute("aria-pressed", String(active));
      });
      document.querySelectorAll("[data-host-filter]").forEach((btn) => {
        const active = btn.dataset.hostFilter === this.filterMode;
        btn.classList.toggle("btn-active", active);
        btn.classList.toggle("btn-outline", !active);
        btn.setAttribute("aria-pressed", String(active));
      });
      const pauseBtn = document.getElementById("host-pause-feed-btn");
      if (pauseBtn) {
        pauseBtn.textContent = this.paused ? "Resume feed" : "Pause feed";
        pauseBtn.classList.toggle("btn-active", this.paused);
        pauseBtn.classList.toggle("btn-outline", !this.paused);
      }
    }

    _highlightSelectedCard() {
      document.querySelectorAll("[data-lab-card-team]").forEach((card) => {
        const sel = card.dataset.labCardTeam === this.watchTeamId;
        card.classList.toggle("active", sel);
      });
    }

    onSnapshot(snap) {
      if (!this.mounted || !this.app || !snap) return;
      this.app.hostOverview = snap;
      if (snap.settings) this.app.competition = snap.settings;
      this.patchOverview(snap);
    }

    patchOverview(ov) {
      if (!this.mounted || !this.app || !ov) return;
      const rooms = ov.rooms || [];
      const s = ov.settings || {};
      const finalInfo = ov.final_arena;

      // 1. Top KPI numbers + global freeze controls
      const runningCount = rooms.filter((r) => r.sim_status === "running").length;
      const readyCount = rooms.filter((r) => r.team && r.team.ready_for_final).length;
      const frozen = Boolean(s.submissions_locked);
      const crashesCount = rooms.reduce((a, r) => a + (r.crashes || 0), 0);
      const errCount = rooms.reduce((a, r) => a + (r.active_errors || 0), 0);
      const setTxt = (id, val) => {
        const el = document.getElementById(id);
        if (el && el.textContent !== val) el.textContent = val;
      };
      setTxt("host-kpi-teams", String(ov.teams_count ?? rooms.length));
      setTxt("host-kpi-users", `${this.app.plural(ov.users_count ?? 0, "user")} · ${readyCount} ready`);
      setTxt("host-kpi-running", String(runningCount));
      setTxt("host-kpi-crashes", `Crashes ${crashesCount} · Errors ${errCount}`);
      setTxt("host-kpi-final", finalInfo ? this.app.formatStatus(finalInfo.status) : "Standby");
      setTxt(
        "host-kpi-final-sub",
        finalInfo ? `${this.app.plural(finalInfo.participating_teams.length, "team")} loaded` : "Select teams below"
      );
      setTxt("host-rooms-count", this.app.plural(rooms.length, "room"));
      setTxt("host-ready-summary", `${readyCount} / ${rooms.length} ready`);

      const freezeInd = document.getElementById("host-freeze-indicator");
      if (freezeInd) {
        freezeInd.innerHTML = `<span class="status-dot ${frozen ? "dot-amber" : "dot-green"}"></span><span>${frozen ? "Submissions frozen" : "Submissions open"}</span>`;
      }
      const freezeBtn = document.getElementById("host-freeze-btn");
      if (freezeBtn) {
        freezeBtn.textContent = frozen ? "Unfreeze all" : "Freeze all";
        freezeBtn.className = `btn btn-sm ${frozen ? "btn-danger" : "btn-outline"}`;
      }

      // 2. Final Arena team picker checkboxes (only rebuild when team list changes so clicks aren't interrupted)
      this._patchFinalArenaPicker(rooms);

      // 3. Live Multi-Lab Wall
      this._patchLabWall(rooms, s);

      // 4. Dense Team Rooms Table
      this._patchRoomsTable(rooms);

      // 5. Live Audit Log
      this._patchAuditLog(ov.audit_logs || []);
    }

    _patchFinalArenaPicker(rooms) {
      const box = document.getElementById("host-final-team-list");
      if (!box) return;
      const sig = rooms
        .map((r) => `${r.team.team_id}:${r.team.name}:${r.drone_count}:${r.team.ready_for_final ? 1 : 0}`)
        .join("|");
      if (sig === this._lastFinalIds) return;
      this._lastFinalIds = sig;
      const esc = this.app.esc;
      const selected = this.app.uiState.finalArenaSelection || new Set();
      box.innerHTML = rooms.length
        ? `<span class="text-secondary text-sm">Select 1 or more teams</span>` +
          rooms
            .map((r) => {
              const checked = selected.has(r.team.team_id);
              const isReady = Boolean(r.team && r.team.ready_for_final);
              return `
                <label class="wiring-node checkbox-label">
                  <input type="checkbox" class="final-team-cb" value="${esc(r.team.team_id)}" ${checked ? "checked" : ""}
                         onchange="App.toggleFinalArenaTeam(this.value, this.checked)" />
                  <span class="status-dot ${isReady ? "dot-green" : "dot-muted"}" title="${isReady ? "Ready for Final" : "Not submitted"}"></span>
                  ${esc(r.team.name)} (${r.drone_count})${isReady ? " · Ready" : ""}
                </label>
              `;
            })
            .join("")
        : `<span class="text-muted-sm">No teams registered yet</span>`;
    }

    _patchLabWall(rooms, settings) {
      const wall = document.getElementById("host-lab-wall");
      if (!wall) return;
      const esc = this.app.esc;

      const filtered = rooms.filter((r) => {
        if (this.filterMode === "running") return r.sim_status === "running" || r.sim_status === "paused";
        if (this.filterMode === "ready") return Boolean(r.team && r.team.ready_for_final);
        if (this.filterMode === "errors") return (r.active_errors || 0) > 0 || r.sim_status === "error" || (r.crashes || 0) > 0;
        return true;
      });

      const countEl = document.getElementById("host-wall-count");
      if (countEl) {
        countEl.textContent =
          filtered.length === rooms.length
            ? this.app.plural(rooms.length, "team")
            : `${filtered.length} of ${this.app.plural(rooms.length, "team")}`;
      }

      if (!filtered.length) {
        if (this._lastWallIds !== "__empty__") {
          this._lastWallIds = "__empty__";
          wall.innerHTML = `<div class="text-muted-sm">${
            rooms.length ? "No teams match the current filter" : "No teams registered yet"
          }</div>`;
        }
        return;
      }

      const idSig = filtered.map((r) => r.team.team_id).join("|");
      if (idSig !== this._lastWallIds) {
        this._lastWallIds = idSig;
        this._lastThumbMap.clear();
        wall.innerHTML = filtered
          .map((r) => {
            const tid = r.team.team_id;
            const selected = tid === this.watchTeamId;
            return `
              <article class="host-lab-card ${selected ? "active" : ""}" data-lab-card-team="${esc(tid)}">
                <div class="host-lab-thumb-wrap" data-host-inspect="${esc(tid)}" role="button" tabindex="0" aria-label="Oversee ${esc(r.team.name)}">
                  <img class="host-lab-thumb hidden" data-hl-img alt="${esc(r.team.name)} live lab" />
                  <div class="host-lab-thumb-empty" data-hl-empty>
                    <span class="meta-text">Room idle · click Oversee to wake</span>
                  </div>
                  <div class="host-lab-thumb-hud">
                    <span class="hud-chip" data-hl-status>
                      <span class="status-dot dot-muted"></span>
                      <span>Inactive</span>
                    </span>
                    <span class="hud-chip" data-hl-time>0.0 s</span>
                  </div>
                  <div class="host-lab-thumb-bottom">
                    <span class="hud-chip hud-chip-subtle" data-hl-mission>Ready</span>
                  </div>
                </div>
                <div class="host-lab-meta">
                  <div class="row-between">
                    <div class="host-lab-ident">
                      <div class="row-tight">
                        <span class="host-lab-name" data-hl-name>${esc(r.team.name)}</span>
                        <span class="status-indicator hidden" data-hl-sub></span>
                      </div>
                      <span class="meta-text" data-hl-members></span>
                    </div>
                    <span class="mono text-sm text-green" data-hl-score>—</span>
                  </div>
                  <div class="host-lab-drones" data-hl-drones></div>
                  <div class="row-between mt-1">
                    <div class="row-tight">
                      <button type="button" class="btn btn-xs btn-secondary" data-host-ctrl="start" data-team-id="${esc(tid)}">Start</button>
                      <button type="button" class="btn btn-xs btn-outline" data-host-ctrl="pause" data-team-id="${esc(tid)}">Pause</button>
                      <button type="button" class="btn btn-xs btn-outline" data-host-ctrl="reset" data-team-id="${esc(tid)}">Reset</button>
                    </div>
                    <div class="row-tight">
                      <button type="button" class="btn btn-xs btn-outline" data-host-inspect="${esc(tid)}">Oversee</button>
                      <button type="button" class="btn btn-xs btn-ghost" data-host-watch="${esc(tid)}">Full lab</button>
                    </div>
                  </div>
                </div>
              </article>
            `;
          })
          .join("");
      }

      const track = settings.track || "track_a";
      filtered.forEach((r) => {
        const tid = r.team.team_id;
        const card = wall.querySelector(`[data-lab-card-team="${CSS.escape(tid)}"]`);
        if (!card) return;
        card.classList.toggle("active", tid === this.watchTeamId);
        card.classList.toggle("has-error", (r.active_errors || 0) > 0 || r.sim_status === "error");

        // Thumbnail image (update src only when changed)
        const img = card.querySelector("[data-hl-img]");
        const empty = card.querySelector("[data-hl-empty]");
        if (img && empty) {
          if (r.thumb_b64) {
            if (this._lastThumbMap.get(tid) !== r.thumb_b64) {
              this._lastThumbMap.set(tid, r.thumb_b64);
              img.src = `data:image/jpeg;base64,${r.thumb_b64}`;
            }
            img.classList.remove("hidden");
            empty.classList.add("hidden");
          } else {
            this._lastThumbMap.delete(tid);
            img.classList.add("hidden");
            empty.classList.remove("hidden");
          }
        }

        const stEl = card.querySelector("[data-hl-status]");
        if (stEl) {
          stEl.innerHTML = `<span class="status-dot ${statusDotClass(r.sim_status)}"></span><span>${esc(this.app.formatStatus(r.sim_status || "inactive"))}</span>`;
        }
        const timeEl = card.querySelector("[data-hl-time]");
        if (timeEl) {
          timeEl.textContent = `${Number(r.sim_time || 0).toFixed(1)} s`;
        }
        const missionEl = card.querySelector("[data-hl-mission]");
        if (missionEl) {
          const sc = r.score || {};
          if (!r.score) {
            missionEl.textContent = `${this.app.plural(r.drone_count, "drone")} configured`;
          } else if (track === "track_b") {
            missionEl.textContent = `Delivered ${sc.objects_delivered || 0}/${sc.objects_total || 0} · Picked ${sc.objects_picked_up || 0} · Collisions ${sc.collisions || 0}`;
          } else {
            missionEl.textContent = `Hoops ${sc.hoops_completed || 0}/${sc.hoops_total || 0} · Collisions ${sc.collisions || 0}`;
          }
        }
        const nameEl = card.querySelector("[data-hl-name]");
        if (nameEl) nameEl.textContent = r.team.name;
        const subEl = card.querySelector("[data-hl-sub]");
        if (subEl) {
          if (r.team.ready_for_final) {
            subEl.classList.remove("hidden");
            subEl.innerHTML = `<span class="status-dot dot-green"></span><span>Ready</span>`;
          } else if (r.team.submission_locked) {
            subEl.classList.remove("hidden");
            subEl.innerHTML = `<span class="status-dot dot-amber"></span><span>Locked</span>`;
          } else {
            subEl.classList.add("hidden");
          }
        }
        const memEl = card.querySelector("[data-hl-members]");
        if (memEl) {
          const names = (r.team.members || []).map((m) => m.username).join(", ");
          const viewers = (r.viewers || []).length ? ` · ${this.app.plural(r.viewers.length, "viewer")}` : "";
          memEl.textContent = `${names || "No members"}${viewers}`;
        }
        const scEl = card.querySelector("[data-hl-score]");
        if (scEl) {
          scEl.textContent = r.score ? `${Number(r.score.total_score || 0).toFixed(1)} pts` : "—";
        }
        const dronesEl = card.querySelector("[data-hl-drones]");
        if (dronesEl) {
          const ds = r.drones || [];
          dronesEl.innerHTML = ds
            .map((d) => {
              const hasErr = !!d.last_error;
              const bat = typeof d.battery_pct === "number" ? `${Math.round(d.battery_pct)}%` : "";
              const lines = typeof d.code_lines === "number" ? `${d.code_lines}L` : "";
              return `
                <span class="host-drone-tag ${hasErr ? "host-drone-tag-err" : ""}" title="${esc(hasErr ? d.last_error : `${d.name || d.drone_id} · ${lines}`)}">
                  <span class="status-dot ${statusDotClass(hasErr ? "error" : d.status)}"></span>
                  <span>${esc(d.name || d.drone_id)}</span>
                  <span class="mono text-muted-xs">${esc([bat, lines].filter(Boolean).join(" · "))}</span>
                </span>
              `;
            })
            .join("");
        }
      });
    }

    _patchRoomsTable(rooms) {
      const tbody = document.getElementById("host-rooms-tbody");
      const empty = document.getElementById("host-rooms-empty");
      const wrap = document.getElementById("host-rooms-table-wrap");
      if (!tbody) return;
      if (empty) empty.classList.toggle("hidden", rooms.length > 0);
      if (wrap) wrap.classList.toggle("hidden", rooms.length === 0);
      if (!rooms.length) {
        tbody.innerHTML = "";
        return;
      }
      const esc = this.app.esc;
      tbody.innerHTML = rooms
        .map((r) => {
          const tid = r.team.team_id;
          const totalLines = (r.drones || []).reduce((a, d) => a + (d.code_lines || 0), 0);
          const isReady = Boolean(r.team.ready_for_final);
          const isLocked = Boolean(r.team.submission_locked);
          const subDot = isReady ? "dot-green" : isLocked ? "dot-amber" : "dot-muted";
          const subLabel = isReady ? (isLocked ? "Ready · Locked" : "Ready") : isLocked ? "Locked" : "Draft";
          const subMeta = r.team.submitted_at ? formatTimestamp(r.team.submitted_at) : "";
          const nextReady = isReady || isLocked ? "0" : "1";
          const nextLock = isReady || isLocked ? "0" : "1";
          const toggleLabel = isReady || isLocked ? "Unlock" : "Mark ready";
          return `
            <tr class="${tid === this.watchTeamId ? "row-selected" : ""}">
              <td>
                <strong>${esc(r.team.name)}</strong>
                <div class="meta-text">${esc(r.team.invite_code)}</div>
              </td>
              <td class="text-sm">${(r.team.members || []).map((m) => esc(m.username)).join(", ")}</td>
              <td class="mono num-col">${r.drone_count}</td>
              <td class="mono num-col text-secondary">${totalLines} lines</td>
              <td>
                <span class="status-indicator">
                  <span class="status-dot ${subDot}"></span>
                  <span>${esc(subLabel)}</span>
                </span>
                ${subMeta ? `<div class="meta-text">${esc(subMeta)}</div>` : ""}
              </td>
              <td>
                <span class="status-indicator">
                  <span class="status-dot ${statusDotClass(r.sim_status)}"></span>
                  <span>${esc(this.app.formatStatus(r.sim_status || "inactive"))}</span>
                </span>
                ${r.active_errors ? `<div class="text-red text-xs">${this.app.plural(r.active_errors, "error")}</div>` : ""}
              </td>
              <td class="mono num-col">${Number(r.sim_time || 0).toFixed(1)} s</td>
              <td class="mono num-col text-green">${r.score ? Number(r.score.total_score).toFixed(1) : "—"}</td>
              <td>
                <div class="row-tight">
                  <button type="button" class="btn btn-xs btn-secondary" title="Start simulation" aria-label="Start ${esc(r.team.name)}" data-host-ctrl="start" data-team-id="${esc(tid)}">Start</button>
                  <button type="button" class="btn btn-xs btn-outline" title="Pause simulation" aria-label="Pause ${esc(r.team.name)}" data-host-ctrl="pause" data-team-id="${esc(tid)}">Pause</button>
                  <button type="button" class="btn btn-xs btn-outline" title="Reset simulation" aria-label="Reset ${esc(r.team.name)}" data-host-ctrl="reset" data-team-id="${esc(tid)}">Reset</button>
                  <button type="button" class="btn btn-xs btn-outline" data-host-sub-toggle="1" data-team-id="${esc(tid)}" data-next-ready="${nextReady}" data-next-lock="${nextLock}">${toggleLabel}</button>
                  <button type="button" class="btn btn-xs btn-outline" data-host-inspect="${esc(tid)}">Oversee</button>
                  <button type="button" class="btn btn-xs btn-ghost" data-host-watch="${esc(tid)}">Full lab</button>
                </div>
              </td>
            </tr>
          `;
        })
        .join("");
    }

    _patchAuditLog(logs) {
      const el = document.getElementById("host-audit-log");
      const cnt = document.getElementById("host-audit-count");
      if (cnt) cnt.textContent = this.app.plural(logs.length, "event");
      if (!el) return;
      const esc = this.app.esc;
      const html = logs
        .map(
          (l) =>
            `<div><span class="text-muted-xs">${formatTimestamp(l.timestamp)}</span> <strong class="text-cyan">${esc(l.actor)}</strong> [${esc(l.action)}] ${esc(l.detail)}</div>`
        )
        .join("");
      if (el.dataset.prevHtml !== html) {
        el.dataset.prevHtml = html;
        el.innerHTML = html || `<div class="text-muted-xs">No audit events recorded yet</div>`;
      }
    }

    // --- Live Team Overseer Drawer (Live Lab Stream + Live Code Viewer) ---
    _renderOverseerDrawer() {
      const drawer = document.getElementById("host-overseer-drawer");
      if (!drawer || !this.watchTeamId || !this.app) return;
      this._destroyCodeViewer();
      const esc = this.app.esc;
      const tid = this.watchTeamId;
      const ovRoom = ((this.app.hostOverview && this.app.hostOverview.rooms) || []).find(
        (r) => r.team.team_id === tid
      );
      const tname = (ovRoom && ovRoom.team.name) || (this.teamDetail && this.teamDetail.team.name) || tid;

      drawer.classList.remove("hidden");
      drawer.innerHTML = `
        <div class="panel-header">
          <div class="row">
            <span class="panel-title">Live overseer &middot; <span id="host-ov-team-name">${esc(tname)}</span></span>
            <span id="host-ov-sub-status" class="status-indicator">
              <span class="status-dot dot-muted"></span>
              <span>Draft</span>
            </span>
            <span id="host-ov-status" class="status-indicator">
              <span class="status-dot dot-muted"></span>
              <span>Connecting</span>
            </span>
            <span id="host-ov-time" class="meta-text">0.00 s</span>
            <span id="host-ov-score" class="meta-text text-green">Score 0.0</span>
          </div>
          <div class="row">
            <button id="host-ov-sub-btn" type="button" class="btn btn-sm btn-outline" data-host-sub-toggle="1" data-team-id="${esc(tid)}" data-next-ready="1" data-next-lock="1">Mark ready</button>
            <span class="toolbar-sep" aria-hidden="true"></span>
            <button type="button" class="btn btn-sm btn-secondary" data-host-ctrl="start" data-team-id="${esc(tid)}">Start</button>
            <button type="button" class="btn btn-sm btn-outline" data-host-ctrl="pause" data-team-id="${esc(tid)}">Pause</button>
            <button type="button" class="btn btn-sm btn-outline" data-host-ctrl="resume" data-team-id="${esc(tid)}">Resume</button>
            <button type="button" class="btn btn-sm btn-danger" data-host-ctrl="stop" data-team-id="${esc(tid)}">Stop &amp; record</button>
            <button type="button" class="btn btn-sm btn-outline" data-host-ctrl="reset" data-team-id="${esc(tid)}">Reset</button>
            <span class="toolbar-sep" aria-hidden="true"></span>
            <button type="button" class="btn btn-sm btn-primary" data-host-watch="${esc(tid)}">Open 1080p lab</button>
            <button type="button" class="btn btn-sm btn-ghost" onclick="HostMonitor.closeOverseer()">Close</button>
          </div>
        </div>

        <div class="host-overseer-grid">
          <!-- Left: Live Lab Feed + Telemetry + Console -->
          <div class="stack-sm">
            <div class="row-between">
              <div class="row-tight">
                ${[
                  ["third_person", "Orbit"],
                  ["top_down", "Top-down"],
                  ["drone_fpv", "Front cam"],
                ]
                  .map(
                    ([k, lbl]) => `
                      <button type="button" class="btn btn-xs ${this.watchView === k ? "btn-active" : "btn-outline"}"
                              data-host-ov-view="${k}" aria-pressed="${this.watchView === k}"
                              onclick="HostMonitor.setOverseerView('${k}')">${lbl}</button>
                    `
                  )
                  .join("")}
              </div>
              <span id="host-ov-viewers" class="meta-text">No active viewers</span>
            </div>

            <div class="sim-viewport-wrap host-ov-viewport">
              <img id="host-ov-img" class="hidden" alt="Live team simulation feed" />
              <div id="host-ov-empty" class="sim-viewport-empty">
                <span class="meta-text">Loading live team lab...</span>
              </div>
              <div class="sim-hud-overlay">
                <span class="hud-chip" id="host-ov-hud-score">Score 0.0</span>
                <span class="hud-chip" id="host-ov-hud-prog">Ready</span>
              </div>
            </div>

            <div id="host-ov-drones-bar" class="host-ov-drones-bar"></div>

            <div class="stack-xs">
              <div class="row-between">
                <span class="kpi-label">Live autonomy console &amp; errors</span>
                <span id="host-ov-drone-metrics" class="meta-text"></span>
              </div>
              <div id="host-ov-console" class="log-console log-console-sm">
                <div class="text-muted-xs">Awaiting drone telemetry</div>
              </div>
            </div>

            <details class="host-details">
              <summary class="host-details-summary">Host ground truth targets &amp; hardware specs</summary>
              <div class="grid-2 mt-2">
                <div>
                  <div class="kpi-label mb-1">Ground truth targets</div>
                  <pre id="host-ov-gt" class="log-console log-console-sm"></pre>
                </div>
                <div>
                  <div class="kpi-label mb-1">Drone hardware</div>
                  <pre id="host-ov-hw" class="log-console log-console-sm"></pre>
                </div>
              </div>
            </details>
          </div>

          <!-- Right: Live Team Python Code Viewer -->
          <div class="host-code-pane">
            <div class="ide-file-header">
              <div class="row">
                <span id="host-ov-code-filename" class="mono ide-filename">autonomy_drone_1.py</span>
                <span id="host-ov-code-diag" class="status-indicator">
                  <span class="status-dot dot-green"></span>
                  <span>Valid</span>
                </span>
              </div>
              <div class="row">
                <span id="host-ov-code-meta" class="meta-text">0 lines</span>
                <button type="button" class="btn btn-xs btn-outline" onclick="HostMonitor.copyActiveCode()">Copy code</button>
              </div>
            </div>
            <div id="host-ov-code-tabs" class="host-code-tabs"></div>
            <div id="host-ov-code-err-banner" class="error-banner hidden"></div>
            <div id="host-ov-code-mount" class="host-code-mount"></div>
          </div>
        </div>
      `;
    }

    onTeamDetail(detail) {
      if (!this.mounted || !detail || !detail.team) return;
      if (detail.team.team_id !== this.watchTeamId) return;

      const tid = detail.team.team_id;
      // Merge incremental code updates into local cache so unchanged payloads preserve full source text
      (detail.drones || []).forEach((d) => {
        const key = `${tid}:${d.drone_id}`;
        const prev = this._codeCache.get(key) || {};
        if (!d.code_unchanged && typeof d.code === "string") {
          this._codeCache.set(key, {
            code: d.code,
            hash: d.code_hash || "",
            lines: d.code_lines || 0,
            updated_at: d.updated_at,
            diagnostics: d.code_diagnostics || [],
          });
        } else if (!this._codeCache.has(key)) {
          this._codeCache.set(key, {
            code: prev.code || "",
            hash: d.code_hash || prev.hash || "",
            lines: d.code_lines || prev.lines || 0,
            updated_at: d.updated_at || prev.updated_at,
            diagnostics: d.code_diagnostics || prev.diagnostics || [],
          });
        }
      });

      this.teamDetail = detail;
      const drawer = document.getElementById("host-overseer-drawer");
      if (drawer && drawer.classList.contains("hidden")) {
        this._renderOverseerDrawer();
      }
      this._patchTeamDetail(detail);
    }

    _patchTeamDetail(detail) {
      if (!this.app || !detail) return;
      const esc = this.app.esc;
      const tid = detail.team.team_id;
      const tel = detail.telemetry || {};
      const score = tel.score || {};
      const drones = detail.drones || [];
      const telDrones = tel.drones || {};

      if (!this.watchDroneId || !drones.some((d) => d.drone_id === this.watchDroneId)) {
        this.watchDroneId = (detail.focus_drone_id && drones.some((d) => d.drone_id === detail.focus_drone_id))
          ? detail.focus_drone_id
          : (drones[0] ? drones[0].drone_id : null);
      }

      const nameEl = document.getElementById("host-ov-team-name");
      if (nameEl) nameEl.textContent = detail.team.name;
      const ovSubEl = document.getElementById("host-ov-sub-status");
      if (ovSubEl) {
        const isReady = Boolean(detail.team.ready_for_final);
        const isLocked = Boolean(detail.team.submission_locked);
        const dot = isReady ? "dot-green" : isLocked ? "dot-amber" : "dot-muted";
        const lbl = isReady ? (isLocked ? "Ready · Locked" : "Ready") : isLocked ? "Locked" : "Draft";
        ovSubEl.innerHTML = `<span class="status-dot ${dot}"></span><span>${esc(lbl)}</span>`;
      }
      const ovSubBtn = document.getElementById("host-ov-sub-btn");
      if (ovSubBtn) {
        const lockedOrReady = Boolean(detail.team.ready_for_final || detail.team.submission_locked);
        ovSubBtn.dataset.teamId = tid;
        ovSubBtn.dataset.nextReady = lockedOrReady ? "0" : "1";
        ovSubBtn.dataset.nextLock = lockedOrReady ? "0" : "1";
        ovSubBtn.textContent = lockedOrReady ? "Unlock" : "Mark ready";
      }
      const stEl = document.getElementById("host-ov-status");
      if (stEl) {
        const st = String(tel.status || "idle").toLowerCase();
        stEl.innerHTML = `<span class="status-dot ${statusDotClass(st)}"></span><span>${esc(this.app.formatStatus(st))}</span>`;
      }
      const timeEl = document.getElementById("host-ov-time");
      if (timeEl) timeEl.textContent = `${Number(tel.sim_time || 0).toFixed(2)} s / ${tel.duration_s || 120} s`;
      const scoreEl = document.getElementById("host-ov-score");
      if (scoreEl) scoreEl.textContent = `Score ${Number(score.total_score || 0).toFixed(1)}`;
      const viewersEl = document.getElementById("host-ov-viewers");
      if (viewersEl) {
        const vs = detail.viewers || [];
        viewersEl.textContent = vs.length
          ? `${this.app.plural(vs.length, "viewer")}: ${vs.join(", ")}`
          : "No active viewers";
      }

      // Live Lab Feed
      const img = document.getElementById("host-ov-img");
      const empty = document.getElementById("host-ov-empty");
      if (img && empty) {
        if (detail.preview_b64) {
          if (this._lastDetailPreviewB64 !== detail.preview_b64) {
            this._lastDetailPreviewB64 = detail.preview_b64;
            img.src = `data:image/jpeg;base64,${detail.preview_b64}`;
          }
          img.classList.remove("hidden");
          empty.classList.add("hidden");
        } else {
          img.classList.add("hidden");
          empty.classList.remove("hidden");
        }
      }

      const hudScore = document.getElementById("host-ov-hud-score");
      if (hudScore) hudScore.textContent = `Score ${Number(score.total_score || 0).toFixed(1)}`;
      const hudProg = document.getElementById("host-ov-hud-prog");
      if (hudProg) {
        hudProg.textContent =
          tel.track === "track_b"
            ? `Delivered ${score.objects_delivered || 0}/${score.objects_total || 0} · Picked ${score.objects_picked_up || 0} · Collisions ${score.collisions || 0}`
            : `Hoops ${score.hoops_completed || 0}/${score.hoops_total || 0} · Collisions ${score.collisions || 0}`;
      }

      // Drone selector bar (left) + Code tabs (right)
      const dBar = document.getElementById("host-ov-drones-bar");
      const cTabs = document.getElementById("host-ov-code-tabs");
      if (dBar) {
        dBar.innerHTML = drones
          .map((d) => {
            const dt = telDrones[d.drone_id] || {};
            const active = d.drone_id === this.watchDroneId;
            const st = dt.last_error ? "error" : (dt.status || tel.status || "idle");
            const bat = typeof dt.battery_pct === "number" ? `${Math.round(dt.battery_pct)}%` : "—";
            return `
              <button type="button" class="btn btn-xs ${active ? "btn-active" : "btn-outline"}"
                      onclick="HostMonitor.selectOverseerDrone('${esc(d.drone_id)}')">
                <span class="status-dot ${statusDotClass(st)}"></span>
                <span>${esc((d.config && d.config.name) || d.drone_id)}</span>
                <span class="mono text-muted-xs">${esc(bat)}</span>
              </button>
            `;
          })
          .join("");
      }
      if (cTabs) {
        cTabs.innerHTML = drones
          .map((d) => {
            const active = d.drone_id === this.watchDroneId;
            const cached = this._codeCache.get(`${tid}:${d.drone_id}`);
            const lines = (cached && cached.lines) || d.code_lines || 0;
            return `
              <button type="button" class="host-code-tab ${active ? "active" : ""}"
                      onclick="HostMonitor.selectOverseerDrone('${esc(d.drone_id)}')">
                <span>${esc((d.config && d.config.name) || d.drone_id)}</span>
                <span class="meta-text">${lines}L</span>
              </button>
            `;
          })
          .join("");
      }

      // Focused drone live telemetry, logs, and errors
      const activeTel = (this.watchDroneId && telDrones[this.watchDroneId]) || {};
      const metricsEl = document.getElementById("host-ov-drone-metrics");
      if (metricsEl) {
        const parts = [];
        if (typeof activeTel.battery_pct === "number") parts.push(`Battery ${activeTel.battery_pct}%`);
        if (activeTel.barometer) parts.push(`Alt ${Number(activeTel.barometer.altitude_m).toFixed(2)} m`);
        if (Array.isArray(activeTel.true_pos_m)) {
          parts.push(`XYZ (${activeTel.true_pos_m.map((v) => Number(v).toFixed(1)).join(", ")})`);
        }
        metricsEl.textContent = parts.join(" · ");
      }

      const conEl = document.getElementById("host-ov-console");
      if (conEl) {
        const parts = [];
        if (activeTel.last_error) {
          parts.push(
            `<div class="text-red">Error${activeTel.error_line ? ` (line ${activeTel.error_line})` : ""}: ${esc(activeTel.last_error)}</div>`
          );
        }
        if (activeTel.traceback) {
          parts.push(`<pre class="sim-tb">${esc(activeTel.traceback)}</pre>`);
        }
        const logs = activeTel.logs || [];
        if (logs.length) {
          logs.slice(-14).forEach((l) => parts.push(`<div>&rsaquo; ${esc(l)}</div>`));
        } else if (!activeTel.last_error) {
          parts.push(`<div class="text-muted-xs">No logs yet from ${esc(activeTel.name || this.watchDroneId || "drone")}</div>`);
        }
        const html = parts.join("");
        if (conEl.dataset.prevHtml !== html) {
          conEl.dataset.prevHtml = html;
          conEl.innerHTML = html;
        }
      }

      // Ground truth + hardware JSON
      const gtEl = document.getElementById("host-ov-gt");
      if (gtEl) {
        const gtText = JSON.stringify(tel.host_ground_truth || {}, null, 2);
        if (gtEl.textContent !== gtText) gtEl.textContent = gtText;
      }
      const hwEl = document.getElementById("host-ov-hw");
      if (hwEl) {
        const hwText = JSON.stringify(
          drones.map((d) => ({
            id: d.drone_id,
            name: d.config && d.config.name,
            frame: d.config && d.config.frame_id,
            motor: d.config && d.config.motor_id,
            battery: d.config && d.config.battery_id,
            gripper: d.config && d.config.gripper_id,
            sensors: ((d.config && d.config.sensors) || []).map((x) => x.sensor_id),
          })),
          null,
          2
        );
        if (hwEl.textContent !== hwText) hwEl.textContent = hwText;
      }

      // Live Python Code Viewer (read-only CodeMirror 5 cm-s-dronesim, updated only when hash changes)
      this._patchCodeViewer(tid, this.watchDroneId, activeTel);
    }

    _patchCodeViewer(teamId, droneId, activeTel) {
      const mount = document.getElementById("host-ov-code-mount");
      const fnameEl = document.getElementById("host-ov-code-filename");
      const metaEl = document.getElementById("host-ov-code-meta");
      const diagEl = document.getElementById("host-ov-code-diag");
      const errBanner = document.getElementById("host-ov-code-err-banner");
      if (!mount || !droneId) return;

      const esc = this.app.esc;
      const cacheKey = `${teamId}:${droneId}`;
      const cached = this._codeCache.get(cacheKey) || { code: "", hash: "", lines: 0, updated_at: null, diagnostics: [] };
      const diags = cached.diagnostics || [];
      const runtimeErr = activeTel && activeTel.last_error ? activeTel : null;

      if (fnameEl) fnameEl.textContent = `autonomy_${droneId}.py`;
      if (metaEl) {
        const upd = cached.updated_at ? ` · Updated ${formatTimestamp(cached.updated_at)}` : "";
        metaEl.textContent = `${this.app.plural(cached.lines || 0, "line")}${upd}`;
      }
      if (diagEl) {
        const errTotal = diags.length + (runtimeErr ? 1 : 0);
        if (errTotal > 0) {
          diagEl.innerHTML = `<span class="status-dot dot-red"></span><span>${this.app.plural(errTotal, "issue")}</span>`;
        } else {
          diagEl.innerHTML = `<span class="status-dot dot-green"></span><span>Valid</span>`;
        }
      }
      if (errBanner) {
        if (runtimeErr) {
          errBanner.textContent = `Runtime error${runtimeErr.error_line ? ` (line ${runtimeErr.error_line})` : ""}: ${runtimeErr.last_error}`;
          errBanner.classList.remove("hidden");
        } else if (diags.length > 0) {
          errBanner.textContent = `Line ${diags[0].line}: ${diags[0].message}`;
          errBanner.classList.remove("hidden");
        } else {
          errBanner.classList.add("hidden");
        }
      }

      const loadKey = `${cacheKey}:${cached.hash}`;
      if (!this._cm && !this._cmFallbackPre) {
        mount.innerHTML = "";
        if (typeof window.CodeMirror === "function") {
          this._cm = window.CodeMirror(mount, {
            value: cached.code || "# No autonomy script saved yet\n",
            mode: "python",
            theme: "dronesim",
            readOnly: true,
            lineNumbers: true,
            lineWrapping: false,
            gutters: ["CodeMirror-linenumbers", "cm-error-gutter"],
          });
        } else {
          const pre = document.createElement("pre");
          pre.className = "log-console host-code-fallback";
          pre.textContent = cached.code || "# No autonomy script saved yet";
          mount.appendChild(pre);
          this._cmFallbackPre = pre;
        }
        this._cmLoadedKey = loadKey;
      } else if (this._cmLoadedKey !== loadKey) {
        this._cmLoadedKey = loadKey;
        const text = cached.code || "# No autonomy script saved yet\n";
        if (this._cm) {
          const scroll = this._cm.getScrollInfo();
          this._cm.setValue(text);
          this._cm.scrollTo(scroll.left, scroll.top);
        } else if (this._cmFallbackPre) {
          this._cmFallbackPre.textContent = text;
        }
      }

      // Apply gutter/line highlights for any static or runtime error line
      if (this._cm) {
        this._clearErrorMarks();
        const errLines = new Set();
        diags.forEach((d) => {
          if (d && d.line) errLines.add(Math.max(0, Number(d.line) - 1));
        });
        if (runtimeErr && runtimeErr.error_line) {
          errLines.add(Math.max(0, Number(runtimeErr.error_line) - 1));
        }
        const totalLines = this._cm.lineCount();
        errLines.forEach((ln) => {
          if (ln >= 0 && ln < totalLines) {
            this._cm.addLineClass(ln, "background", "cm-error-line");
            const dot = document.createElement("div");
            dot.className = "cm-error-dot";
            this._cm.setGutterMarker(ln, "cm-error-gutter", dot);
            this._cmErrorMarks.push(ln);
          }
        });
      }
    }
  }

  return new Controller();
})();
