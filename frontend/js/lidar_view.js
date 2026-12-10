/* Real-time 360-degree Planar LiDAR Polar Visualizer (Graphite Palette, HiDPI) */
window.LidarRenderer = {
  draw(canvas, lidarData, meta = {}) {
    if (!canvas) return;
    const rect = canvas.getBoundingClientRect();
    const W = Math.max(200, Math.floor(rect.width || canvas.clientWidth || 600));
    const H = Math.max(160, Math.floor(rect.height || canvas.clientHeight || 360));
    const dpr = Math.min(window.devicePixelRatio || 1, 2);

    const targetW = Math.floor(W * dpr);
    const targetH = Math.floor(H * dpr);
    if (canvas.width !== targetW || canvas.height !== targetH) {
      canvas.width = targetW;
      canvas.height = targetH;
    }

    const ctx = canvas.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

    const cx = W * 0.5;
    const cy = H * 0.5;
    const maxPx = Math.min(W, H) * 0.42;

    ctx.fillStyle = "#0f0f10";
    ctx.fillRect(0, 0, W, H);

    const maxR = (lidarData && lidarData.max_range_m) ? lidarData.max_range_m : 12.0;

    // Range rings (Graphite hairline)
    ctx.strokeStyle = "rgba(237,237,237,0.08)";
    ctx.lineWidth = 1;
    ctx.font = "12px monospace";
    ctx.fillStyle = "#85858b";
    for (let ring = 1; ring <= 4; ring++) {
      const rPx = (ring / 4) * maxPx;
      ctx.beginPath();
      ctx.arc(cx, cy, rPx, 0, Math.PI * 2);
      ctx.stroke();
      ctx.fillText(`${((ring / 4) * maxR).toFixed(1)} m`, cx + rPx - 32, cy - 6);
    }

    // Crosshairs (+X forward is UP)
    ctx.beginPath();
    ctx.moveTo(cx - maxPx, cy); ctx.lineTo(cx + maxPx, cy);
    ctx.moveTo(cx, cy - maxPx); ctx.lineTo(cx, cy + maxPx);
    ctx.stroke();

    ctx.fillStyle = "#4cc38a";
    ctx.fillText("Forward +X", cx - 36, cy - maxPx - 8);

    if (!lidarData || !lidarData.ranges_m || !lidarData.ranges_m.length) {
      ctx.fillStyle = "#a1a1a6";
      ctx.font = "12px monospace";
      const msg = "No 360° LiDAR installed or awaiting scan";
      ctx.fillText(msg, cx - ctx.measureText(msg).width * 0.5, cy + 4);
      return;
    }

    const angles = lidarData.angles_rad || [];
    const ranges = lidarData.ranges_m;
    const count = ranges.length;
    const step = (Math.PI * 2) / Math.max(1, count);

    let minRange = maxR;
    // Visibility polygon
    ctx.beginPath();
    for (let i = 0; i < count; i++) {
      const rawR = ranges[i];
      if (rawR < minRange) minRange = rawR;
      const r = Math.min(rawR, maxR);
      const a = angles.length === count ? angles[i] : i * step;
      const px = cx - (r / maxR) * maxPx * Math.sin(a);
      const py = cy - (r / maxR) * maxPx * Math.cos(a);
      if (i === 0) ctx.moveTo(px, py);
      else ctx.lineTo(px, py);
    }
    ctx.closePath();
    ctx.fillStyle = "rgba(56,189,248,0.08)";
    ctx.fill();
    ctx.strokeStyle = "rgba(56,189,248,0.42)";
    ctx.lineWidth = 1;
    ctx.stroke();

    // Laser return points (toned semantic colors)
    for (let i = 0; i < count; i++) {
      const r = ranges[i];
      if (r >= maxR - 0.05) continue;
      const a = angles.length === count ? angles[i] : i * step;
      const px = cx - (r / maxR) * maxPx * Math.sin(a);
      const py = cy - (r / maxR) * maxPx * Math.cos(a);
      ctx.fillStyle = r < 1.2 ? "#e5484d" : (r < 2.5 ? "#e5a93c" : "#38bdf8");
      ctx.fillRect(px - 2, py - 2, 4, 4);
    }

    // Center drone marker
    ctx.fillStyle = "#4cc38a";
    ctx.beginPath();
    ctx.moveTo(cx, cy - 8);
    ctx.lineTo(cx - 5, cy + 6);
    ctx.lineTo(cx + 5, cy + 6);
    ctx.closePath();
    ctx.fill();

    // Bottom corner readout (sentence case, 12px mono)
    ctx.fillStyle = "#a1a1a6";
    ctx.font = "12px monospace";
    const label = `${meta.droneName ? meta.droneName + " · " : ""}Min ${minRange.toFixed(2)} m · Max ${maxR.toFixed(1)} m (${count} rays)`;
    ctx.fillText(label, 12, H - 12);
  },
};
