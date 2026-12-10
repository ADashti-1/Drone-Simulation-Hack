/* Python Autonomy IDE Workspace (CodeMirror 5 + Drone API Autocomplete + Diagnostics + Console) */
window.IdeWorkspace = (function () {
  const DRAFT_PREFIX = "dronesim_ide_draft_v1_";
  const DEFAULT_ALLOWED_LIBS = [
    "math", "cmath", "random", "statistics", "collections", "itertools",
    "functools", "dataclasses", "typing", "enum", "time",
    "numpy", "cv2", "scipy", "sklearn", "torch",
  ];

  const API_COMPLETIONS = {
    drone: [
      { text: "get_observation()", display: "get_observation()", detail: "-> Observation" },
      { text: "set_motor_commands(m1, m2, m3, m4)", display: "set_motor_commands(m1, m2, m3, m4)", detail: "FL, FR, RL, RR [0..1]" },
      { text: "stabilize_motors(target_altitude=1.5, target_pitch=0.0, target_roll=0.0, target_yaw_rate=0.0)", display: "stabilize_motors(...)", detail: "-> (m1, m2, m3, m4)" },
      { text: "set_gripper(1.0)", display: "set_gripper(open_fraction)", detail: "0.0=close, 1.0=open" },
      { text: "log(\"\")", display: "log(message)", detail: "Emit console log" },
      { text: "hardware_info", display: "hardware_info", detail: "dict: mass, hover_throttle_fraction..." },
    ],
    obs: [
      { text: "sim_time", display: "sim_time", detail: "float (seconds)" },
      { text: "camera", display: "camera", detail: "(H,W,3) uint8 RGB | None" },
      { text: "camera_secondary", display: "camera_secondary", detail: "(H,W,3) uint8 RGB | None" },
      { text: "lidar", display: "lidar", detail: "LidarScan | None" },
      { text: "imu", display: "imu", detail: "ImuReading | None" },
      { text: "barometer", display: "barometer", detail: "BarometerReading | None" },
      { text: "ultrasonic", display: "ultrasonic", detail: "UltrasonicReading | None" },
      { text: "ultrasonics", display: "ultrasonics", detail: "dict[mount, UltrasonicReading]" },
      { text: "gripper", display: "gripper", detail: "GripperFeedback | None" },
      { text: "battery", display: "battery", detail: "BatteryReading" },
      { text: "motor_rpms", display: "motor_rpms", detail: "ndarray (4,)" },
      { text: "installed_sensors", display: "installed_sensors", detail: "tuple[str, ...]" },
      { text: "has_gripper", display: "has_gripper", detail: "bool" },
    ],
    lidar: [
      { text: "angles", display: "angles", detail: "ndarray (N,) rad [0, 2pi)" },
      { text: "ranges", display: "ranges", detail: "ndarray (N,) meters" },
      { text: "min_range_m", display: "min_range_m", detail: "float" },
      { text: "max_range_m", display: "max_range_m", detail: "float" },
      { text: "timestamp", display: "timestamp", detail: "float" },
    ],
    imu: [
      { text: "accel", display: "accel", detail: "ndarray (3,) m/s^2 body" },
      { text: "gyro", display: "gyro", detail: "ndarray (3,) rad/s body" },
      { text: "timestamp", display: "timestamp", detail: "float" },
    ],
    barometer: [
      { text: "altitude_m", display: "altitude_m", detail: "float (meters)" },
      { text: "pressure_pa", display: "pressure_pa", detail: "float (Pa)" },
      { text: "timestamp", display: "timestamp", detail: "float" },
    ],
    ultrasonic: [
      { text: "distance_m", display: "distance_m", detail: "float (meters)" },
      { text: "mount", display: "mount", detail: "str (e.g. 'bottom')" },
      { text: "min_range_m", display: "min_range_m", detail: "float" },
      { text: "max_range_m", display: "max_range_m", detail: "float" },
      { text: "timestamp", display: "timestamp", detail: "float" },
    ],
    gripper: [
      { text: "opening_width_m", display: "opening_width_m", detail: "float (meters)" },
      { text: "max_width_m", display: "max_width_m", detail: "float (meters)" },
      { text: "left_pad_contact", display: "left_pad_contact", detail: "bool" },
      { text: "right_pad_contact", display: "right_pad_contact", detail: "bool" },
      { text: "object_grasped_sensor", display: "object_grasped_sensor", detail: "bool" },
      { text: "grip_force_n", display: "grip_force_n", detail: "float (Newtons)" },
    ],
    battery: [
      { text: "voltage_v", display: "voltage_v", detail: "float (Volts)" },
      { text: "current_a", display: "current_a", detail: "float (Amps)" },
      { text: "percentage", display: "percentage", detail: "float (0..100)" },
      { text: "depleted", display: "depleted", detail: "bool" },
    ],
    np: [
      { text: "array(", display: "array(obj)", detail: "numpy" },
      { text: "clip(", display: "clip(a, a_min, a_max)", detail: "numpy" },
      { text: "mean(", display: "mean(a)", detail: "numpy" },
      { text: "min(", display: "min(a)", detail: "numpy" },
      { text: "max(", display: "max(a)", detail: "numpy" },
      { text: "where(", display: "where(cond)", detail: "numpy" },
      { text: "pi", display: "pi", detail: "float" },
      { text: "sin(", display: "sin(x)", detail: "numpy" },
      { text: "cos(", display: "cos(x)", detail: "numpy" },
      { text: "arctan2(", display: "arctan2(y, x)", detail: "numpy" },
      { text: "linalg.norm(", display: "linalg.norm(x)", detail: "numpy" },
      { text: "zeros(", display: "zeros(shape)", detail: "numpy" },
      { text: "ones(", display: "ones(shape)", detail: "numpy" },
      { text: "uint8", display: "uint8", detail: "dtype" },
      { text: "float64", display: "float64", detail: "dtype" },
    ],
    cv2: [
      { text: "cvtColor(rgb, cv2.COLOR_RGB2HSV)", display: "cvtColor(src, code)", detail: "cv2" },
      { text: "inRange(hsv, low, high)", display: "inRange(src, lowerb, upperb)", detail: "cv2" },
      { text: "morphologyEx(mask, cv2.MORPH_OPEN, kernel)", display: "morphologyEx(src, op, kernel)", detail: "cv2" },
      { text: "connectedComponentsWithStats(mask)", display: "connectedComponentsWithStats(mask)", detail: "cv2" },
      { text: "bitwise_and(a, b)", display: "bitwise_and(src1, src2)", detail: "cv2" },
      { text: "bitwise_not(a)", display: "bitwise_not(src)", detail: "cv2" },
      { text: "GaussianBlur(img, (5, 5), 0)", display: "GaussianBlur(src, ksize, sigmaX)", detail: "cv2" },
      { text: "findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)", display: "findContours(...)", detail: "cv2" },
      { text: "COLOR_RGB2HSV", display: "COLOR_RGB2HSV", detail: "const" },
      { text: "COLOR_RGB2GRAY", display: "COLOR_RGB2GRAY", detail: "const" },
      { text: "MORPH_OPEN", display: "MORPH_OPEN", detail: "const" },
      { text: "MORPH_CLOSE", display: "MORPH_CLOSE", detail: "const" },
    ],
  };

  const PYTHON_GLOBALS = [
    { text: "class AutonomousDrone:\n    def __init__(self):\n        pass\n\n    def step(self, drone):\n        obs = drone.get_observation()\n        cmds = drone.stabilize_motors(target_altitude=1.5)\n        drone.set_motor_commands(*cmds)\n", display: "AutonomousDrone (class template)", detail: "snippet" },
    { text: "def step(drone):\n    obs = drone.get_observation()\n    cmds = drone.stabilize_motors(target_altitude=1.5)\n    drone.set_motor_commands(*cmds)\n", display: "def step(drone):", detail: "entry point" },
    { text: "def on_step(drone):", display: "def on_step(drone):", detail: "alt entry point" },
    { text: "drone", display: "drone", detail: "DroneControllerAPI" },
    { text: "obs", display: "obs", detail: "Observation" },
    { text: "import numpy as np", display: "import numpy as np", detail: "import" },
    { text: "import cv2", display: "import cv2", detail: "import" },
    { text: "import math", display: "import math", detail: "import" },
  ];

  const CODE_SNIPPETS = [
    {
      id: "stabilize",
      title: "Hover & attitude control",
      desc: "Safe takeoff and hover using onboard IMU and baro/ultrasonic stabilizer",
      code:
`obs = drone.get_observation()
cmds = drone.stabilize_motors(
    target_altitude=1.50,
    target_pitch=0.05,
    target_roll=0.0,
    target_yaw_rate=0.0,
)
drone.set_motor_commands(*cmds)
`,
    },
    {
      id: "lidar_sector",
      title: "360° LiDAR sector clearance",
      desc: "Compute front, left, and right minimum clearance from planar LiDAR",
      code:
`if obs.lidar is not None:
    a, r = obs.lidar.angles, obs.lidar.ranges
    front_mask = (a < 0.45) | (a > 2.0 * np.pi - 0.45)
    left_mask = (a >= 0.45) & (a < 1.65)
    right_mask = (a > 2.0 * np.pi - 1.65) & (a <= 2.0 * np.pi - 0.45)
    front_min = float(np.min(r[front_mask])) if np.any(front_mask) else 10.0
    left_mean = float(np.mean(r[left_mask])) if np.any(left_mask) else 10.0
    right_mean = float(np.mean(r[right_mask])) if np.any(right_mask) else 10.0
`,
    },
    {
      id: "hsv_detect",
      title: "HSV target centroid (OpenCV)",
      desc: "Find largest connected orange hoop component in RGB camera",
      code:
`if obs.camera is not None:
    hsv = cv2.cvtColor(obs.camera, cv2.COLOR_RGB2HSV)
    mask = cv2.inRange(hsv, np.array([5, 130, 90]), np.array([24, 255, 255]))
    n, _, stats, centroids = cv2.connectedComponentsWithStats(mask)
    if n > 1:
        best = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
        h, w = obs.camera.shape[:2]
        err_x = (centroids[best][0] - w * 0.5) / (w * 0.5)
        err_y = (centroids[best][1] - h * 0.5) / (h * 0.5)
`,
    },
    {
      id: "gripper_grasp",
      title: "Gripper tactile check",
      desc: "Close servo gripper and verify contact feedback",
      code:
`if obs.gripper is not None:
    if obs.gripper.object_grasped_sensor:
        drone.set_gripper(0.0)
        drone.log(f"Grasped: force={obs.gripper.grip_force_n:.1f}N")
    else:
        drone.set_gripper(1.0)
`,
    },
    {
      id: "altitude_fuse",
      title: "Altitude read (ultra + baro)",
      desc: "Prefer bottom ultrasonic when in range and fall back to barometer",
      code:
`alt = (
    obs.ultrasonic.distance_m
    if (obs.ultrasonic and obs.ultrasonic.mount == "bottom" and obs.ultrasonic.distance_m < obs.ultrasonic.max_range_m - 0.1)
    else (obs.barometer.altitude_m if obs.barometer else 0.0)
)
`,
    },
  ];

  function parseDiagnostics(validateRes, droneTelemetry) {
    const out = [];
    if (validateRes) {
      if (Array.isArray(validateRes.diagnostics) && validateRes.diagnostics.length) {
        validateRes.diagnostics.forEach((d) => {
          out.push({
            source: "sandbox",
            severity: d.severity || "error",
            line: Number(d.line) || null,
            col: Number(d.col) || null,
            message: String(d.message || ""),
          });
        });
      } else if (Array.isArray(validateRes.violations) && validateRes.violations.length) {
        validateRes.violations.forEach((v) => {
          const msg = String(v);
          const m = msg.match(/(?:at line|line)\s+(\d+)/i);
          out.push({
            source: "sandbox",
            severity: "error",
            line: m ? Number(m[1]) : null,
            col: null,
            message: msg,
          });
        });
      }
    }

    if (droneTelemetry && (droneTelemetry.last_error || droneTelemetry.error_line)) {
      let line = Number(droneTelemetry.error_line) || null;
      const tb = droneTelemetry.traceback || "";
      if (!line && tb) {
        const matches = [...tb.matchAll(/<participant_autonomy>", line (\d+)/g)];
        if (matches.length) line = Number(matches[matches.length - 1][1]);
      }
      if (!line && droneTelemetry.last_error) {
        const m = String(droneTelemetry.last_error).match(/line\s+(\d+)/i);
        if (m) line = Number(m[1]);
      }
      out.push({
        source: "runtime",
        severity: "error",
        line,
        col: null,
        message: String(droneTelemetry.last_error || "Runtime error"),
        traceback: tb || null,
      });
    }
    return out;
  }

  function buildHintList(cm) {
    const cur = cm.getCursor();
    const line = cm.getLine(cur.line);
    const before = line.slice(0, cur.ch);

    // Check chained member access like obs.lidar. or drone.
    const chainMatch = before.match(/([A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*)\.([A-Za-z_]\w*)?$/);
    if (chainMatch) {
      const chain = chainMatch[1];
      const prefix = (chainMatch[2] || "").toLowerCase();
      const parts = chain.split(".");
      const tail = parts[parts.length - 1];

      let key = tail;
      if (tail === "baro") key = "barometer";
      else if (tail === "ultra") key = "ultrasonic";
      else if (tail === "grip") key = "gripper";
      else if (tail === "bat") key = "battery";

      const candidates = API_COMPLETIONS[key] || [];
      const filtered = candidates.filter((c) => c.display.toLowerCase().startsWith(prefix));
      if (!filtered.length) return null;

      return {
        list: filtered.map((item) => ({
          text: item.text,
          displayText: item.display,
          detail: item.detail,
          render(el, _self, data) {
            el.innerHTML = `<span class="cm-hint-name">${window.App.esc(data.displayText)}</span><span class="cm-hint-detail">${window.App.esc(data.detail)}</span>`;
          },
        })),
        from: window.CodeMirror.Pos(cur.line, cur.ch - (chainMatch[2] || "").length),
        to: cur,
      };
    }

    const wordMatch = before.match(/([A-Za-z_]\w*)$/);
    const prefix = wordMatch ? wordMatch[1].toLowerCase() : "";
    const fromCh = wordMatch ? cur.ch - wordMatch[1].length : cur.ch;

    // Collect words from current buffer for local identifier completion
    const bufferWords = new Set();
    const text = cm.getValue();
    const re = /\b([A-Za-z_]\w{2,})\b/g;
    let m;
    while ((m = re.exec(text)) !== null) {
      bufferWords.add(m[1]);
    }

    const combined = [...PYTHON_GLOBALS];
    const seen = new Set(combined.map((x) => x.display));
    bufferWords.forEach((w) => {
      if (!seen.has(w)) {
        seen.add(w);
        combined.push({ text: w, display: w, detail: "local" });
      }
    });

    const filtered = combined.filter((item) => !prefix || item.display.toLowerCase().startsWith(prefix));
    if (!filtered.length) return null;

    return {
      list: filtered.slice(0, 28).map((item) => ({
        text: item.text,
        displayText: item.display,
        detail: item.detail,
        render(el, _self, data) {
          el.innerHTML = `<span class="cm-hint-name">${window.App.esc(data.displayText)}</span><span class="cm-hint-detail">${window.App.esc(data.detail)}</span>`;
        },
      })),
      from: window.CodeMirror.Pos(cur.line, fromCh),
      to: cur,
    };
  }

  class Workspace {
    constructor() {
      this.app = null;
      this.cm = null;
      this.fallbackTextarea = null;
      this.activeDroneId = null;
      this.savedCode = "";
      this.dirty = false;
      this.diagnostics = [];
      this.validateRes = null;
      this.consoleTab = "problems"; // problems | console | snippets
      this.consoleCollapsed = false;
      this._errorMarkers = [];
      this._resizeCleanup = [];
      this._draftTimer = null;
      this._suppressChange = false;
    }

    _draftKey(teamId, droneId) {
      return `${DRAFT_PREFIX}${teamId || "no_team"}_${droneId || "none"}`;
    }

    getDraft(teamId, droneId) {
      try {
        return localStorage.getItem(this._draftKey(teamId, droneId));
      } catch {
        return null;
      }
    }

    saveDraft(teamId, droneId, code) {
      try {
        if (code === this.savedCode) {
          localStorage.removeItem(this._draftKey(teamId, droneId));
        } else {
          localStorage.setItem(this._draftKey(teamId, droneId), code);
        }
      } catch {}
    }

    clearDraft(teamId, droneId) {
      try {
        localStorage.removeItem(this._draftKey(teamId, droneId));
      } catch {}
    }

    getCode() {
      if (this.cm) return this.cm.getValue();
      if (this.fallbackTextarea) return this.fallbackTextarea.value;
      return this.app ? (this.app.uiState.ideCode || "") : "";
    }

    setCode(code, markDirty = true) {
      const val = String(code ?? "");
      this._suppressChange = true;
      if (this.cm) {
        this.cm.setValue(val);
        this.cm.clearHistory();
      } else if (this.fallbackTextarea) {
        this.fallbackTextarea.value = val;
      }
      this._suppressChange = false;
      if (this.app) this.app.uiState.ideCode = val;
      this.dirty = markDirty ? val !== this.savedCode : false;
      if (this.app && this.app.team && this.activeDroneId) {
        this.saveDraft(this.app.team.team_id, this.activeDroneId, val);
      }
      this._updateStatusBar();
    }

    insertSnippet(code) {
      if (this.app && this.app.isTeamSubmissionLocked()) {
        this.app.toast("Submission is locked — unlock to edit code", "error");
        return;
      }
      if (this.cm) {
        const doc = this.cm.getDoc();
        const cur = doc.getCursor();
        doc.replaceRange(code, cur);
        this.cm.focus();
      } else if (this.fallbackTextarea) {
        const ta = this.fallbackTextarea;
        const start = ta.selectionStart || 0;
        const end = ta.selectionEnd || 0;
        ta.value = ta.value.slice(0, start) + code + ta.value.slice(end);
        ta.selectionStart = ta.selectionEnd = start + code.length;
        ta.focus();
        this._handleCodeChanged();
      }
    }

    jumpToLine(lineNum, colNum = 1) {
      const ln = Math.max(1, Number(lineNum) || 1);
      if (this.cm) {
        const targetLine = Math.min(this.cm.lineCount() - 1, ln - 1);
        const targetCh = Math.max(0, (Number(colNum) || 1) - 1);
        this.cm.focus();
        this.cm.setCursor({ line: targetLine, ch: targetCh });
        this.cm.scrollIntoView({ line: targetLine, ch: targetCh }, 120);
      } else if (this.fallbackTextarea) {
        const lines = this.fallbackTextarea.value.split("\n");
        let offset = 0;
        for (let i = 0; i < Math.min(ln - 1, lines.length); i++) offset += lines[i].length + 1;
        this.fallbackTextarea.focus();
        this.fallbackTextarea.setSelectionRange(offset, offset);
      }
    }

    mount(app) {
      this.destroy();
      this.app = app;
      const drones = app.teamDrones || [];
      if (!drones.length) return;

      // Ensure activeDroneId points to a real drone (fixes stale deleted-drone bug)
      const validDrone = drones.find((d) => d.drone_id === app.uiState.ideDroneId) || drones[0];
      app.uiState.ideDroneId = validDrone.drone_id;
      this.activeDroneId = validDrone.drone_id;
      this.savedCode = validDrone.code || "";

      const teamId = app.team ? app.team.team_id : "";
      const draft = this.getDraft(teamId, this.activeDroneId);
      const initialCode = draft !== null ? draft : this.savedCode;
      this.dirty = initialCode !== this.savedCode;
      app.uiState.ideCode = initialCode;

      const host = document.getElementById("ide-editor-mount");
      if (!host) return;

      if (window.CodeMirror) {
        this._mountCodeMirror(host, initialCode);
      } else {
        this._mountFallbackTextarea(host, initialCode);
      }

      this._bindResizers();
      this._bindToolbarInputs();
      this.validateRes = app.uiState.codeCheck || null;
      this.syncDiagnosticsFromState();
      this.syncLockState();
      this._updateStatusBar();
      this._renderConsoleBody();

      // If requested jump to a runtime error line (e.g. from Sim Lab)
      if (app.uiState.ideJumpLine) {
        const jumpLine = app.uiState.ideJumpLine;
        app.uiState.ideJumpLine = null;
        setTimeout(() => this.jumpToLine(jumpLine), 40);
      }
    }

    _mountCodeMirror(host, initialCode) {
      host.innerHTML = "";
      const locked = Boolean(this.app && this.app.isTeamSubmissionLocked());
      const cm = window.CodeMirror(host, {
        value: initialCode,
        mode: { name: "python", version: 3, singleLineStringErrors: false },
        theme: "dronesim",
        readOnly: locked,
        lineNumbers: true,
        styleActiveLine: true,
        indentUnit: 4,
        tabSize: 4,
        indentWithTabs: false,
        smartIndent: true,
        autoCloseBrackets: true,
        matchBrackets: true,
        lineWrapping: false,
        gutters: ["CodeMirror-linenumbers", "cm-error-gutter"],
        extraKeys: {
          "Tab": (editor) => {
            if (editor.somethingSelected()) {
              editor.indentSelection("add");
            } else {
              editor.replaceSelection("    ", "end");
            }
          },
          "Shift-Tab": (editor) => editor.indentSelection("subtract"),
          "Ctrl-/": "toggleComment",
          "Cmd-/": "toggleComment",
          "Ctrl-Space": (editor) => editor.showHint({ hint: buildHintList, completeSingle: false }),
          "Ctrl-S": () => this.save(false),
          "Cmd-S": () => this.save(false),
          "Ctrl-Enter": () => this.saveAndRun(),
          "Cmd-Enter": () => this.saveAndRun(),
          "Ctrl-Shift-V": () => this.validate(),
          "Cmd-Shift-V": () => this.validate(),
          "Ctrl-F": "findPersistent",
          "Cmd-F": "findPersistent",
          "Ctrl-H": "replace",
          "Cmd-Alt-F": "replace",
          "Alt-G": "jumpToLine",
        },
      });

      cm.on("change", (_instance, changeObj) => {
        if (this._suppressChange) return;
        this._handleCodeChanged();
        // Auto-show member autocomplete when typing `.` after known objects
        if (changeObj.origin === "+input" && changeObj.text && changeObj.text[0] === ".") {
          const cur = cm.getCursor();
          const before = cm.getLine(cur.line).slice(0, cur.ch);
          if (/\b(drone|obs|lidar|imu|barometer|baro|ultrasonic|ultra|gripper|grip|battery|bat|np|cv2)\.$/.test(before)) {
            cm.showHint({ hint: buildHintList, completeSingle: false });
          }
        }
      });

      cm.on("cursorActivity", () => this._updateCursorPos());

      this.cm = cm;
      // Ensure proper layout after flex paint
      setTimeout(() => {
        if (this.cm === cm) cm.refresh();
      }, 20);
    }

    _mountFallbackTextarea(host, initialCode) {
      host.innerHTML = `<textarea id="ide-textarea" class="code-editor ide-fallback" spellcheck="false"></textarea>`;
      const ta = host.querySelector("textarea");
      ta.value = initialCode;
      ta.readOnly = Boolean(this.app && this.app.isTeamSubmissionLocked());
      ta.addEventListener("input", () => this._handleCodeChanged());
      ta.addEventListener("keydown", (e) => {
        if (e.key === "Tab") {
          e.preventDefault();
          const s = ta.selectionStart;
          const end = ta.selectionEnd;
          ta.value = ta.value.slice(0, s) + "    " + ta.value.slice(end);
          ta.selectionStart = ta.selectionEnd = s + 4;
          this._handleCodeChanged();
        } else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "s") {
          e.preventDefault();
          this.save(false);
        } else if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
          e.preventDefault();
          this.saveAndRun();
        }
      });
      this.fallbackTextarea = ta;
    }

    _handleCodeChanged() {
      const code = this.getCode();
      if (this.app) this.app.uiState.ideCode = code;
      this.dirty = code !== this.savedCode;
      this._updateStatusBar();

      if (this._draftTimer) clearTimeout(this._draftTimer);
      this._draftTimer = setTimeout(() => {
        if (this.app && this.app.team && this.activeDroneId) {
          this.saveDraft(this.app.team.team_id, this.activeDroneId, this.getCode());
        }
      }, 300);
    }

    _updateCursorPos() {
      const el = document.getElementById("ide-cursor-pos");
      if (!el || !this.cm) return;
      const cur = this.cm.getCursor();
      el.textContent = `Ln ${cur.line + 1}, Col ${cur.ch + 1}`;
    }

    _updateStatusBar() {
      const badge = document.getElementById("ide-dirty-badge");
      const locked = Boolean(this.app && this.app.isTeamSubmissionLocked());
      if (badge) {
        badge.className = "status-indicator";
        if (locked) {
          badge.innerHTML = `<span class="status-dot ${this.app.isTeamReadyForFinal() ? "dot-green" : "dot-amber"}"></span><span>Read-only · Locked</span>`;
        } else {
          badge.innerHTML = `<span class="status-dot ${this.dirty ? "dot-amber" : "dot-green"}"></span><span>${this.dirty ? "Unsaved draft" : "Saved"}</span>`;
        }
      }
      const lineCountEl = document.getElementById("ide-line-count");
      if (lineCountEl) {
        const lines = this.cm ? this.cm.lineCount() : this.getCode().split("\n").length;
        lineCountEl.textContent = this.app ? this.app.plural(lines, "line") : `${lines} lines`;
      }
      this._updateCursorPos();
    }

    _applyEditorErrorMarkers() {
      if (!this.cm) return;
      this.cm.clearGutter("cm-error-gutter");
      this._errorMarkers.forEach((ln) => {
        this.cm.removeLineClass(ln, "background", "cm-error-line");
      });
      this._errorMarkers = [];

      const totalLines = this.cm.lineCount();
      const seenLines = new Set();
      this.diagnostics.forEach((d) => {
        if (!d.line || d.line < 1 || d.line > totalLines || seenLines.has(d.line)) return;
        seenLines.add(d.line);
        const lineIdx = d.line - 1;
        const marker = document.createElement("div");
        marker.className = "cm-error-dot";
        marker.title = d.message;
        this.cm.setGutterMarker(lineIdx, "cm-error-gutter", marker);
        this.cm.addLineClass(lineIdx, "background", "cm-error-line");
        this._errorMarkers.push(lineIdx);
      });
    }

    syncDiagnosticsFromState() {
      const telDrones = (this.app && this.app.simTelemetry && this.app.simTelemetry.drones) || {};
      const dTel = telDrones[this.activeDroneId] || null;
      this.diagnostics = parseDiagnostics(this.validateRes, dTel);
      this._applyEditorErrorMarkers();
      this._updateProblemsBadge();
      this._renderConsoleBody();
    }

    _updateProblemsBadge() {
      const badge = document.getElementById("ide-problems-count");
      if (badge) {
        badge.textContent = String(this.diagnostics.length);
        badge.className = this.diagnostics.length ? "meta-text text-red" : "meta-text";
      }
      const banner = document.getElementById("ide-validation-summary");
      if (banner) {
        if (!this.validateRes) {
          banner.className = "ide-status-note";
          banner.innerHTML = `<kbd>Ctrl+S</kbd> Save <kbd>Ctrl+Enter</kbd> Run <kbd>Ctrl+Space</kbd> Complete`;
        } else if (this.validateRes.valid) {
          banner.className = "ide-status-note ide-status-ok";
          banner.textContent = "Sandbox check passed";
        } else {
          banner.className = "ide-status-note ide-status-err";
          const countTxt = this.app ? this.app.plural(this.diagnostics.length, "issue") : `${this.diagnostics.length} issues`;
          banner.textContent = `${countTxt} found — click in Console to jump`;
        }
      }
    }

    setConsoleTab(tab) {
      this.consoleTab = tab;
      if (this.consoleCollapsed) {
        this.consoleCollapsed = false;
        const pane = document.getElementById("ide-console-pane");
        if (pane) pane.classList.remove("collapsed");
      }
      document.querySelectorAll(".ide-console-tab").forEach((btn) => {
        btn.classList.toggle("active", btn.dataset.tab === tab);
      });
      this._renderConsoleBody();
      if (this.cm) setTimeout(() => this.cm.refresh(), 10);
    }

    toggleConsole() {
      this.consoleCollapsed = !this.consoleCollapsed;
      const pane = document.getElementById("ide-console-pane");
      if (pane) pane.classList.toggle("collapsed", this.consoleCollapsed);
      const btn = document.getElementById("ide-console-toggle");
      if (btn) btn.setAttribute("aria-expanded", String(!this.consoleCollapsed));
      if (this.cm) setTimeout(() => this.cm.refresh(), 20);
    }

    _renderConsoleBody() {
      const body = document.getElementById("ide-console-body");
      if (!body || !this.app) return;
      const esc = this.app.esc;

      if (this.consoleTab === "problems") {
        if (!this.diagnostics.length) {
          body.innerHTML = `<div class="ide-console-empty">No syntax, sandbox, or runtime issues detected for <code>${esc(this.activeDroneId)}</code></div>`;
          return;
        }
        body.innerHTML = this.diagnostics.map((d, idx) => `
          <button type="button" class="ide-diag-row" data-diag-idx="${idx}">
            <span class="status-indicator">
              <span class="status-dot ${d.source === "runtime" ? "dot-amber" : "dot-red"}"></span>
              <span>${esc(this.app.formatStatus(d.source))}</span>
            </span>
            <span class="mono ide-diag-loc">${d.line ? `Ln ${d.line}${d.col ? `:${d.col}` : ""}` : "Global"}</span>
            <span class="ide-diag-msg">${esc(d.message)}</span>
          </button>
        `).join("");
        body.querySelectorAll(".ide-diag-row").forEach((row) => {
          row.addEventListener("click", () => {
            const d = this.diagnostics[Number(row.dataset.diagIdx)];
            if (d && d.line) this.jumpToLine(d.line, d.col || 1);
          });
        });
        return;
      }

      if (this.consoleTab === "console") {
        const telDrones = (this.app.simTelemetry && this.app.simTelemetry.drones) || {};
        const dTel = telDrones[this.activeDroneId];
        if (!dTel) {
          body.innerHTML = `<div class="ide-console-empty">Run a simulation in Simulation Lab or press <kbd>Ctrl+Enter</kbd> to view live <code>drone.log(...)</code> output and tracebacks</div>`;
          return;
        }
        const parts = [];
        if (dTel.last_error) {
          parts.push(`<div class="ide-log-err"><strong>Runtime error:</strong> ${esc(dTel.last_error)}</div>`);
        }
        if (dTel.traceback) {
          parts.push(`<pre class="ide-log-tb">${esc(dTel.traceback)}</pre>`);
        }
        const logs = dTel.logs || [];
        if (logs.length) {
          parts.push(logs.map((l) => `<div class="ide-log-line">&rsaquo; ${esc(l)}</div>`).join(""));
        } else if (!dTel.last_error) {
          parts.push(`<div class="ide-console-empty">No log messages emitted yet — call <code>drone.log("...")</code> inside <code>step(drone)</code></div>`);
        }
        body.innerHTML = parts.join("");
        return;
      }

      if (this.consoleTab === "snippets") {
        body.innerHTML = `<div class="ide-snippet-grid">${CODE_SNIPPETS.map((s) => `
          <div class="ide-snippet-card">
            <div class="row-between">
              <strong>${esc(s.title)}</strong>
              <button type="button" class="btn btn-xs btn-outline" data-snippet-id="${s.id}">Insert</button>
            </div>
            <div class="text-muted-sm">${esc(s.desc)}</div>
          </div>
        `).join("")}</div>`;
        body.querySelectorAll("[data-snippet-id]").forEach((btn) => {
          btn.addEventListener("click", () => {
            const found = CODE_SNIPPETS.find((x) => x.id === btn.dataset.snippetId);
            if (found) {
              this.insertSnippet(found.code);
              this.app.toast(`Inserted snippet: ${found.title}`);
            }
          });
        });
      }
    }

    _bindToolbarInputs() {
      const uploadInput = document.getElementById("ide-upload-input");
      if (uploadInput) {
        uploadInput.addEventListener("change", (e) => {
          const file = e.target.files && e.target.files[0];
          if (!file) return;
          const reader = new FileReader();
          reader.onload = () => {
            this.setCode(String(reader.result || ""), true);
            this.validateRes = null;
            this.syncDiagnosticsFromState();
            this.app.toast(`Loaded ${file.name} into editor`, "success");
          };
          reader.readAsText(file);
          uploadInput.value = "";
        });
      }
    }

    _bindResizers() {
      // Vertical resizer (Editor/Console column <-> Right API/Sensors sidebar)
      const vHandle = document.getElementById("ide-v-splitter");
      const splitRoot = document.getElementById("ide-split-root");
      if (vHandle && splitRoot) {
        const onDown = (e) => {
          e.preventDefault();
          const startX = e.clientX;
          const rightPane = document.getElementById("ide-side-pane");
          const startW = rightPane ? rightPane.getBoundingClientRect().width : 340;
          document.body.classList.add("resizing-col");
          const onMove = (ev) => {
            const delta = startX - ev.clientX;
            const nextW = Math.max(240, Math.min(540, startW + delta));
            splitRoot.style.setProperty("--ide-side-width", `${nextW}px`);
            if (this.cm) this.cm.refresh();
          };
          const onUp = () => {
            document.body.classList.remove("resizing-col");
            window.removeEventListener("mousemove", onMove);
            window.removeEventListener("mouseup", onUp);
          };
          window.addEventListener("mousemove", onMove);
          window.addEventListener("mouseup", onUp);
        };
        vHandle.addEventListener("mousedown", onDown);
        this._resizeCleanup.push(() => vHandle.removeEventListener("mousedown", onDown));
      }

      // Horizontal resizer (Editor <-> Bottom Console)
      const hHandle = document.getElementById("ide-h-splitter");
      const consolePane = document.getElementById("ide-console-pane");
      if (hHandle && consolePane) {
        const onDown = (e) => {
          e.preventDefault();
          const startY = e.clientY;
          const startH = consolePane.getBoundingClientRect().height;
          if (this.consoleCollapsed) {
            this.consoleCollapsed = false;
            consolePane.classList.remove("collapsed");
          }
          document.body.classList.add("resizing-row");
          const onMove = (ev) => {
            const delta = startY - ev.clientY;
            const nextH = Math.max(96, Math.min(360, startH + delta));
            consolePane.style.height = `${nextH}px`;
            if (this.cm) this.cm.refresh();
          };
          const onUp = () => {
            document.body.classList.remove("resizing-row");
            window.removeEventListener("mousemove", onMove);
            window.removeEventListener("mouseup", onUp);
          };
          window.addEventListener("mousemove", onMove);
          window.addEventListener("mouseup", onUp);
        };
        hHandle.addEventListener("mousedown", onDown);
        this._resizeCleanup.push(() => hHandle.removeEventListener("mousedown", onDown));
      }
    }

    // --- Actions (NEVER nuke editor DOM) ---
    selectDrone(droneId) {
      if (!this.app) return;
      const drones = this.app.teamDrones || [];
      const target = drones.find((d) => d.drone_id === droneId);
      if (!target) return;

      // Persist current drone's unsaved draft cleanly before switching
      if (this.app.team && this.activeDroneId) {
        this.saveDraft(this.app.team.team_id, this.activeDroneId, this.getCode());
      }

      this.activeDroneId = target.drone_id;
      this.app.uiState.ideDroneId = target.drone_id;
      this.savedCode = target.code || "";

      const teamId = this.app.team ? this.app.team.team_id : "";
      const draft = this.getDraft(teamId, this.activeDroneId);
      const nextCode = draft !== null ? draft : this.savedCode;

      this.validateRes = null;
      this.app.uiState.codeCheck = null;
      this.setCode(nextCode, true);
      this._refreshDroneContextHeader(target);
      this.syncDiagnosticsFromState();
      if (draft !== null && draft !== this.savedCode) {
        this.app.toast(`Restored local draft for ${target.config.name}`);
      }
    }

    syncLockState() {
      if (!this.app) return;
      const locked = this.app.isTeamSubmissionLocked();
      const drones = this.app.teamDrones || [];
      const atCap = drones.length >= this.app.getMaxDrones();

      if (this.cm) {
        this.cm.setOption("readOnly", locked);
      }
      if (this.fallbackTextarea) {
        this.fallbackTextarea.readOnly = locked;
      }

      const wrap = document.getElementById("ide-lock-banner-wrap");
      if (wrap) {
        wrap.innerHTML = this.app.renderSubmissionBanner();
      }

      const disableIds = [
        "example-picker",
        "ide-upload-btn",
        "ide-revert-btn",
        "ide-reset-btn",
        "ide-save-btn",
        "ide-apply-all-btn",
        "ide-save-run-btn",
      ];
      disableIds.forEach((id) => {
        const el = document.getElementById(id);
        if (el) el.disabled = locked;
      });
      const addBtn = document.getElementById("ide-add-drone-btn");
      if (addBtn) {
        addBtn.disabled = locked || atCap;
      }
      this._updateStatusBar();
    }

    syncDronePicker(switchIfMissing = false) {
      if (!this.app) return;
      const drones = this.app.teamDrones || [];
      const maxDrones = this.app.getMaxDrones();
      const atCap = drones.length >= maxDrones;
      const esc = this.app.esc;

      const currentExists = drones.some((d) => d.drone_id === this.activeDroneId);
      if (!currentExists && switchIfMissing && drones.length) {
        this.selectDrone(drones[0].drone_id);
      }

      const picker = document.getElementById("ide-drone-picker");
      if (picker) {
        picker.innerHTML = drones
          .map((d) => `<option value="${esc(d.drone_id)}" ${d.drone_id === this.activeDroneId ? "selected" : ""}>${esc(d.config.name)}</option>`)
          .join("");
      }

      const countEl = document.getElementById("ide-fleet-count");
      if (countEl) {
        countEl.textContent = `${drones.length} / ${maxDrones}`;
      }

      const addBtn = document.getElementById("ide-add-drone-btn");
      if (addBtn) {
        const locked = this.app.isTeamSubmissionLocked();
        addBtn.disabled = locked || atCap;
        addBtn.title = locked
          ? "Submission locked for Final arena"
          : atCap
            ? `Fleet limit reached (${this.app.plural(maxDrones, "drone")})`
            : "Add a drone to your team fleet";
      }

      const applyAllBtn = document.getElementById("ide-apply-all-btn");
      if (applyAllBtn) {
        applyAllBtn.classList.toggle("hidden", drones.length < 2);
        applyAllBtn.textContent = `Apply to all (${drones.length})`;
      }

      const activeDrone = drones.find((d) => d.drone_id === this.activeDroneId);
      if (activeDrone) {
        this._refreshDroneContextHeader(activeDrone);
      }
    }

    _refreshDroneContextHeader(drone) {
      const fn = document.getElementById("ide-filename");
      if (fn) fn.textContent = `autonomy_${drone.drone_id}.py`;
      const sensorCount = document.getElementById("ide-sensor-count");
      if (sensorCount) {
        sensorCount.textContent = String((drone.config.sensors || []).length + 1);
      }
      const sensorList = document.getElementById("ide-sensor-list");
      if (sensorList && this.app) {
        const esc = this.app.esc;
        const sensors = drone.config.sensors || [];
        sensorList.innerHTML = `
          <div class="sensor-chip"><span>IMU</span><span class="meta-text">onboard accel + gyro</span></div>
          ${sensors.map((s) => `<div class="sensor-chip"><span>${esc(this.app.getCatalogItemName("sensors", s.sensor_id))}</span><span class="meta-text">@ ${esc(s.mount_name)}</span></div>`).join("")}
          ${drone.config.gripper_id ? `<div class="sensor-chip sensor-chip-amber"><span>Gripper</span><span class="meta-text">${esc(this.app.getCatalogItemName("grippers", drone.config.gripper_id))}</span></div>` : ""}
        `;
      }
    }

    loadExample(fname) {
      if (!fname || !this.app || !this.app.examples[fname]) return;
      if (this.app.isTeamSubmissionLocked()) {
        this.app.toast("Submission is locked — unlock to edit code", "error");
        return;
      }
      this.setCode(this.app.examples[fname], true);
      this.validateRes = null;
      this.app.uiState.codeCheck = null;
      this.syncDiagnosticsFromState();
      const picker = document.getElementById("example-picker");
      if (picker) picker.value = "";
      this.app.toast(`Loaded ${fname}`);
    }

    resetToTrackStarter() {
      if (!this.app) return;
      const starterName = this.app.getDefaultTrackScriptName();
      if (starterName && this.app.examples[starterName]) {
        this.loadExample(starterName);
      } else {
        this.setCode("def step(drone):\n    obs = drone.get_observation()\n    cmds = drone.stabilize_motors(target_altitude=1.5)\n    drone.set_motor_commands(*cmds)\n", true);
      }
    }

    revertToSaved() {
      if (!this.app) return;
      if (this.app.team && this.activeDroneId) {
        this.clearDraft(this.app.team.team_id, this.activeDroneId);
      }
      this.setCode(this.savedCode, false);
      this.validateRes = null;
      this.syncDiagnosticsFromState();
      this.app.toast("Reverted to last saved team version");
    }

    downloadPy() {
      const code = this.getCode();
      const blob = new Blob([code], { type: "text/x-python;charset=utf-8" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `autonomy_${this.activeDroneId || "drone"}.py`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
    }

    triggerUpload() {
      const inp = document.getElementById("ide-upload-input");
      if (inp) inp.click();
    }

    async validate() {
      if (!this.app) return { valid: false, violations: [] };
      const code = this.getCode();
      try {
        const res = await this.app.api("api/code/validate", {
          method: "POST",
          body: JSON.stringify({ code }),
        });
        this.validateRes = res;
        this.app.uiState.codeCheck = res;
        this.syncDiagnosticsFromState();
        if (!res.valid) {
          this.setConsoleTab("problems");
          this.app.toast(`Validation found ${this.app.plural(this.diagnostics.length, "issue")}`, "error");
        } else {
          this.app.toast("Sandbox validation passed", "success");
        }
        return res;
      } catch (err) {
        this.app.toast(err.message, "error");
        return { valid: false, violations: [err.message] };
      }
    }

    async save(applyToAll = false) {
      if (!this.app) return false;
      if (this.app.isTeamSubmissionLocked()) {
        this.app.toast(
          this.app.isGlobalFreeze() ? "Submissions are frozen by the host" : "Team submission is locked — unlock to save changes",
          "error"
        );
        return false;
      }
      const code = this.getCode();
      const drones = this.app.teamDrones || [];
      const found = drones.find((d) => d.drone_id === this.activeDroneId) || drones[0];
      if (!found) {
        this.app.toast("No drone selected to save", "error");
        return false;
      }

      try {
        const res = await this.app.api("api/team/drones", {
          method: "POST",
          body: JSON.stringify({
            config: found.config,
            code,
            apply_to_all: !!applyToAll,
          }),
        });

        // Pre-merge backend compatibility: if applyToAll requested and backend didn't acknowledge bulk apply
        const serverBulkApplied = Boolean(
          res.applied_to_all ||
          res.applied_count > 1 ||
          (Array.isArray(res.updated_drones) && res.updated_drones.length > 1)
        );
        if (applyToAll && drones.length > 1 && !serverBulkApplied) {
          for (const d of drones) {
            if (d.drone_id === found.drone_id) continue;
            await this.app.api("api/team/drones", {
              method: "POST",
              body: JSON.stringify({ config: d.config, code }),
            });
          }
        }

        const violations = res.code_violations || [];
        const diagnostics = res.diagnostics || null;
        this.validateRes = {
          valid: violations.length === 0 && (!diagnostics || diagnostics.length === 0),
          violations,
          diagnostics,
        };
        this.app.uiState.codeCheck = this.validateRes;

        this.savedCode = code;
        this.dirty = false;
        if (this.app.team) {
          if (applyToAll) {
            drones.forEach((d) => this.clearDraft(this.app.team.team_id, d.drone_id));
          } else {
            this.clearDraft(this.app.team.team_id, found.drone_id);
          }
        }

        await this.app.refreshTeamDrones();
        this.syncDiagnosticsFromState();
        this._updateStatusBar();

        if (!this.validateRes.valid) {
          this.setConsoleTab("problems");
          this.app.toast("Saved with sandbox violations — fix errors before starting", "error");
          return false;
        }
        const restartNote = res.needs_restart ? " — reset running sim to apply" : "";
        this.app.toast(
          applyToAll
            ? `Saved script to all ${this.app.plural(drones.length, "drone")}${restartNote}`
            : `Saved script for ${found.config.name}${restartNote}`,
          "success"
        );
        return true;
      } catch (err) {
        this.app.toast(err.message, "error");
        return false;
      }
    }

    async saveAndRun() {
      const ok = await this.save(false);
      if (!ok || !this.app) return;
      this.app.navigate("sim");
      // Start simulation automatically after entering Lab
      await this.app.simAction("start");
    }

    getPermittedLibraries(app) {
      const fromHealth = window.ApiClient.serverInfo && window.ApiClient.serverInfo.permitted_libraries;
      if (Array.isArray(fromHealth) && fromHealth.length) return fromHealth;
      const fromComp = app && app.competition && app.competition.permitted_libraries;
      if (Array.isArray(fromComp) && fromComp.length) return fromComp;
      return DEFAULT_ALLOWED_LIBS;
    }

    destroy() {
      if (this._draftTimer) {
        clearTimeout(this._draftTimer);
        this._draftTimer = null;
      }
      this._resizeCleanup.forEach((fn) => fn());
      this._resizeCleanup = [];
      if (this.cm) {
        this.cm = null;
      }
      this.fallbackTextarea = null;
      this._errorMarkers = [];
    }
  }

  return new Workspace();
})();
