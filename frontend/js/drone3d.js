/* Interactive 3D Drone & Wiring Preview Renderer (HiDPI + Depth-Sorted Faces + Leak-Free) */
window.Drone3DViewer = (function () {
  class Viewer {
    constructor(canvas) {
      this.canvas = canvas;
      this.ctx = canvas.getContext("2d");
      this.yaw = 0.65;
      this.pitch = 0.48;
      this.zoom = 1.0;
      this.dragging = false;
      this.lastX = 0;
      this.lastY = 0;
      this.showWiring = true;
      this.config = null;
      this.catalog = null;
      this.specs = null;
      this.propAngle = 0;
      this._raf = null;
      this._destroyed = false;

      this._onMouseDown = (e) => {
        this.dragging = true;
        this.lastX = e.clientX;
        this.lastY = e.clientY;
      };
      this._onMouseUp = () => {
        this.dragging = false;
      };
      this._onMouseMove = (e) => {
        if (!this.dragging) return;
        this.yaw += (e.clientX - this.lastX) * 0.012;
        this.pitch = Math.max(-1.2, Math.min(1.4, this.pitch + (e.clientY - this.lastY) * 0.01));
        this.lastX = e.clientX;
        this.lastY = e.clientY;
      };
      this._onWheel = (e) => {
        e.preventDefault();
        this.zoom = Math.max(0.55, Math.min(2.2, this.zoom * (e.deltaY > 0 ? 0.92 : 1.08)));
      };

      canvas.addEventListener("mousedown", this._onMouseDown);
      window.addEventListener("mouseup", this._onMouseUp);
      window.addEventListener("mousemove", this._onMouseMove);
      canvas.addEventListener("wheel", this._onWheel, { passive: false });

      this._loop();
    }

    setData(config, catalog, specs) {
      this.config = config;
      this.catalog = catalog;
      this.specs = specs;
    }

    destroy() {
      if (this._destroyed) return;
      this._destroyed = true;
      if (this._raf) cancelAnimationFrame(this._raf);
      this._raf = null;
      this.canvas.removeEventListener("mousedown", this._onMouseDown);
      window.removeEventListener("mouseup", this._onMouseUp);
      window.removeEventListener("mousemove", this._onMouseMove);
      this.canvas.removeEventListener("wheel", this._onWheel);
    }

    _project(x, y, z, scale, cx, cy) {
      const cyw = Math.cos(this.yaw), syw = Math.sin(this.yaw);
      const x1 = x * cyw - y * syw;
      const y1 = x * syw + y * cyw;
      const cp = Math.cos(this.pitch), sp = Math.sin(this.pitch);
      const y2 = y1 * cp - z * sp;
      const z2 = y1 * sp + z * cp;
      const persp = 2.6 / (2.6 + y2 * 0.65);
      return {
        sx: cx + x1 * scale * persp,
        sy: cy - z2 * scale * persp,
        depth: y2,
        persp,
      };
    }

    _line3d(a, b, color, width, scale, cx, cy, dash = null) {
      const p1 = this._project(a[0], a[1], a[2], scale, cx, cy);
      const p2 = this._project(b[0], b[1], b[2], scale, cx, cy);
      const ctx = this.ctx;
      ctx.save();
      if (dash) ctx.setLineDash(dash);
      ctx.strokeStyle = color;
      ctx.lineWidth = width;
      ctx.beginPath();
      ctx.moveTo(p1.sx, p1.sy);
      ctx.lineTo(p2.sx, p2.sy);
      ctx.stroke();
      ctx.restore();
    }

    _circle3d(center, r, color, fill, scale, cx, cy, segs = 28) {
      const ctx = this.ctx;
      ctx.beginPath();
      for (let i = 0; i <= segs; i++) {
        const a = (i / segs) * Math.PI * 2;
        const p = this._project(center[0] + r * Math.cos(a), center[1] + r * Math.sin(a), center[2], scale, cx, cy);
        if (i === 0) ctx.moveTo(p.sx, p.sy);
        else ctx.lineTo(p.sx, p.sy);
      }
      if (fill) {
        ctx.fillStyle = fill;
        ctx.fill();
      }
      ctx.strokeStyle = color;
      ctx.lineWidth = 1.4;
      ctx.stroke();
    }

    _box3d(center, size, color, stroke, scale, cx, cy) {
      const [x, y, z] = center;
      const [hx, hy, hz] = [size[0] * 0.5, size[1] * 0.5, size[2] * 0.5];
      const corners = [
        [x - hx, y - hy, z - hz], [x + hx, y - hy, z - hz],
        [x + hx, y + hy, z - hz], [x - hx, y + hy, z - hz],
        [x - hx, y - hy, z + hz], [x + hx, y - hy, z + hz],
        [x + hx, y + hy, z + hz], [x - hx, y + hy, z + hz],
      ].map((c) => this._project(c[0], c[1], c[2], scale, cx, cy));

      const faces = [
        [4, 5, 6, 7],
        [0, 1, 2, 3],
        [0, 1, 5, 4],
        [2, 3, 7, 6],
        [1, 2, 6, 5],
        [0, 3, 7, 4],
      ].map((indices) => {
        const avgDepth = indices.reduce((sum, idx) => sum + corners[idx].depth, 0) / indices.length;
        return { indices, avgDepth };
      });

      // Painter's algorithm: draw farthest faces first (larger depth is further from camera)
      faces.sort((a, b) => b.avgDepth - a.avgDepth);

      const ctx = this.ctx;
      faces.forEach((f) => {
        ctx.beginPath();
        f.indices.forEach((idx, k) => (
          k === 0 ? ctx.moveTo(corners[idx].sx, corners[idx].sy) : ctx.lineTo(corners[idx].sx, corners[idx].sy)
        ));
        ctx.closePath();
        ctx.fillStyle = color;
        ctx.fill();
        ctx.strokeStyle = stroke;
        ctx.lineWidth = 1;
        ctx.stroke();
      });
    }

    _loop() {
      if (this._destroyed) return;
      this._raf = requestAnimationFrame(() => this._loop());
      if (!this.canvas.isConnected) {
        this.destroy();
        return;
      }
      this.propAngle += 0.16;
      const rect = this.canvas.getBoundingClientRect();
      if (rect.width < 20 || rect.height < 20) return;

      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      const targetW = Math.floor(rect.width * dpr);
      const targetH = Math.floor(rect.height * dpr);
      if (this.canvas.width !== targetW || this.canvas.height !== targetH) {
        this.canvas.width = targetW;
        this.canvas.height = targetH;
      }
      this.ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      this.render(rect.width, rect.height);
    }

    render(W, H) {
      const ctx = this.ctx;
      ctx.clearRect(0, 0, W, H);
      const cx = W * 0.5, cy = H * 0.52;

      if (!this.config || !this.catalog) {
        ctx.fillStyle = "#7c8ba1";
        ctx.font = "12px monospace";
        ctx.fillText("Loading 3D drone model...", cx - 75, cy);
        return;
      }

      const frame = this.catalog.frames.find((f) => f.id === this.config.frame_id) || this.catalog.frames[1];
      const prop = this.catalog.propellers.find((p) => p.id === this.config.propeller_id) || this.catalog.propellers[1];
      const bat = this.catalog.batteries.find((b) => b.id === this.config.battery_id) || this.catalog.batteries[3];
      const grip = this.config.gripper_id ? this.catalog.grippers.find((g) => g.id === this.config.gripper_id) : null;

      const span = Math.max(0.28, frame.arm_length_m * 2.2 + prop.diameter_inch * 0.0254);
      const scale = (Math.min(W, H) * 0.72 / span) * this.zoom;

      // Ground reference grid
      const gridR = span * 0.55;
      for (let g = -3; g <= 3; g++) {
        const v = (g / 3) * gridR;
        this._line3d([-gridR, v, -0.10], [gridR, v, -0.10], "rgba(148,163,184,0.10)", 1, scale, cx, cy);
        this._line3d([v, -gridR, -0.10], [v, gridR, -0.10], "rgba(148,163,184,0.10)", 1, scale, cx, cy);
      }
      // Forward +X axis indicator
      this._line3d([0, 0, 0], [frame.arm_length_m * 1.45, 0, 0], "rgba(34,197,94,0.7)", 1.5, scale, cx, cy, [4, 4]);

      // Central carbon chassis
      this._box3d([0, 0, 0], frame.body_size_m, "rgba(24,31,43,0.95)", "#475569", scale, cx, cy);
      // Battery pack
      const bo = this.config.battery_offset_m || [0, 0, 0.02];
      this._box3d(bo, bat.dimensions_m, "rgba(59,130,246,0.22)", "#3b82f6", scale, cx, cy);

      // 4 Arms + Motors + Propellers
      const propR = (prop.diameter_inch * 0.0254) * 0.5;
      const propCollide = this.specs && this.specs.prop_tip_clearance_m < 0.008;
      const mPos = frame.motor_positions;
      mPos.forEach((mp, idx) => {
        this._line3d([0, 0, 0], mp, "#334155", 5, scale, cx, cy);
        this._line3d([0, 0, 0], mp, "#64748b", 1.5, scale, cx, cy);
        if (this.showWiring) {
          this._line3d([0, 0, -0.008], [mp[0], mp[1], mp[2] - 0.005], "rgba(245,158,11,0.75)", 1.2, scale, cx, cy, [3, 2]);
        }
        this._circle3d([mp[0], mp[1], mp[2] + 0.006], 0.016, "#94a3b8", "#1e293b", scale, cx, cy, 14);
        const propCol = propCollide ? "#ef4444" : (this.config.color_hex || "#3b82f6");
        const propFill = propCollide ? "rgba(239,68,68,0.18)" : "rgba(59,130,246,0.10)";
        this._circle3d([mp[0], mp[1], mp[2] + 0.020], propR, propCol, propFill, scale, cx, cy, 28);
        const ang = this.propAngle * (idx === 0 || idx === 3 ? 1 : -1) + idx;
        this._line3d(
          [mp[0] - propR * Math.cos(ang), mp[1] - propR * Math.sin(ang), mp[2] + 0.020],
          [mp[0] + propR * Math.cos(ang), mp[1] + propR * Math.sin(ang), mp[2] + 0.020],
          propCol, 1.8, scale, cx, cy
        );
      });

      // Sensors + wiring traces
      (this.config.sensors || []).forEach((s) => {
        const spec = this.catalog.sensors.find((x) => x.id === s.sensor_id);
        if (!spec) return;
        const off = s.offset_m || [0, 0, 0];
        const col = spec.category === "camera" ? "#22c55e" : spec.category === "lidar" ? "#38bdf8" : "#a78bfa";
        if (spec.category === "lidar") {
          this._circle3d(off, 0.028, col, "rgba(56,189,248,0.28)", scale, cx, cy, 18);
        } else {
          this._box3d(off, [0.022, 0.024, 0.018], "rgba(15,23,42,0.92)", col, scale, cx, cy);
        }
        if (this.showWiring) {
          this._line3d([0, 0, 0.01], off, col, 1.1, scale, cx, cy, [2, 2]);
        }
      });

      // Gripper
      if (grip) {
        const gz = -(frame.body_size_m[2] * 0.5 + 0.016);
        const hw = grip.max_open_width_m * 0.42;
        const fl = grip.finger_length_m;
        this._box3d([0, 0, gz], [0.04, hw * 2.2, 0.018], "#1e293b", "#f59e0b", scale, cx, cy);
        this._line3d([0, hw, gz], [0, hw, gz - fl], "#f59e0b", 3.2, scale, cx, cy);
        this._line3d([0, -hw, gz], [0, -hw, gz - fl], "#f59e0b", 3.2, scale, cx, cy);
        if (this.showWiring) {
          this._line3d([0, 0, 0.005], [0, 0, gz], "#f59e0b", 1.3, scale, cx, cy, [3, 2]);
        }
      }

      // Center of Mass crosshair
      if (this.specs && this.specs.center_of_mass_m) {
        const com = this.specs.center_of_mass_m;
        const p = this._project(com[0], com[1], com[2], scale, cx, cy);
        ctx.strokeStyle = "#f43f5e";
        ctx.lineWidth = 1.6;
        ctx.beginPath();
        ctx.arc(p.sx, p.sy, 5, 0, Math.PI * 2);
        ctx.moveTo(p.sx - 8, p.sy); ctx.lineTo(p.sx + 8, p.sy);
        ctx.moveTo(p.sx, p.sy - 8); ctx.lineTo(p.sx, p.sy + 8);
        ctx.stroke();
      }

      // Overlay legend
      ctx.fillStyle = "rgba(148,163,184,0.88)";
      ctx.font = "10.5px monospace";
      ctx.fillText(`FRAME ${frame.size_inch}" · PROP ${prop.diameter_inch}" · ${bat.cells}S ${bat.capacity_mah}mAh · DRAG TO ORBIT`, 10, 18);
      ctx.fillStyle = "#f43f5e";
      ctx.fillText("+ CoM", 10, H - 10);
      ctx.fillStyle = "#22c55e";
      ctx.fillText("-- +X FWD", 66, H - 10);
      if (this.showWiring) {
        ctx.fillStyle = "#f59e0b";
        ctx.fillText("-- WIRING", 142, H - 10);
      }
    }
  }

  return { create: (canvas) => new Viewer(canvas) };
})();
