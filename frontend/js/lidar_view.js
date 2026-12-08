/* Real-time 360-degree Planar LiDAR Polar Visualizer */
window.LidarRenderer = {
  draw(canvas, lidarData) {
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    const W = canvas.width = canvas.clientWidth || 600;
    const H = canvas.height = canvas.clientHeight || 360;
    const cx = W * 0.5, cy = H * 0.5;
    const maxPx = Math.min(W, H) * 0.44;

    ctx.fillStyle = "#06090e";
    ctx.fillRect(0, 0, W, H);

    const maxR = (lidarData && lidarData.max_range_m) ? lidarData.max_range_m : 12.0;

    // Range rings
    ctx.strokeStyle = "rgba(56,189,248,0.16)";
    ctx.lineWidth = 1;
    ctx.font = "10px monospace";
    ctx.fillStyle = "#606e82";
    for (let ring = 1; ring <= 4; ring++) {
      const rPx = (ring / 4) * maxPx;
      ctx.beginPath();
      ctx.arc(cx, cy, rPx, 0, Math.PI * 2);
      ctx.stroke();
      ctx.fillText(`${((ring / 4) * maxR).toFixed(1)}m`, cx + rPx - 24, cy - 4);
    }

    // Crosshairs (+X forward is UP on radar screen)
    ctx.beginPath();
    ctx.moveTo(cx - maxPx, cy); ctx.lineTo(cx + maxPx, cy);
    ctx.moveTo(cx, cy - maxPx); ctx.lineTo(cx, cy + maxPx);
    ctx.stroke();

    ctx.fillStyle = "#22c55e";
    ctx.fillText("FWD (+X)", cx - 24, cy - maxPx - 6);

    if (!lidarData || !lidarData.ranges_m || !lidarData.ranges_m.length) {
      ctx.fillStyle = "#92a0b5";
      ctx.font = "12px monospace";
      ctx.fillText("No 360° LiDAR installed or awaiting scan...", cx - 135, cy + 4);
      return;
    }

    const angles = lidarData.angles_rad;
    const ranges = lidarData.ranges_m;

    // Draw filled visibility polygon
    ctx.beginPath();
    for (let i = 0; i < ranges.length; i++) {
      const r = Math.min(ranges[i], maxR);
      const a = angles[i];
      // Body +X (angle 0) maps to screen UP (-Y); Body +Y (angle +pi/2) maps to screen LEFT (-X)
      const px = cx - (r / maxR) * maxPx * Math.sin(a);
      const py = cy - (r / maxR) * maxPx * Math.cos(a);
      if (i === 0) ctx.moveTo(px, py);
      else ctx.lineTo(px, py);
    }
    ctx.closePath();
    ctx.fillStyle = "rgba(56,189,248,0.09)";
    ctx.fill();
    ctx.strokeStyle = "rgba(56,189,248,0.45)";
    ctx.lineWidth = 1;
    ctx.stroke();

    // Draw individual laser return points
    for (let i = 0; i < ranges.length; i++) {
      const r = ranges[i];
      if (r >= maxR - 0.05) continue; // dropout or out of range
      const a = angles[i];
      const px = cx - (r / maxR) * maxPx * Math.sin(a);
      const py = cy - (r / maxR) * maxPx * Math.cos(a);
      ctx.fillStyle = r < 1.2 ? "#ef4444" : (r < 2.5 ? "#f59e0b" : "#38bdf8");
      ctx.fillRect(px - 2, py - 2, 4, 4);
    }

    // Center drone triangle
    ctx.fillStyle = "#22c55e";
    ctx.beginPath();
    ctx.moveTo(cx, cy - 8);
    ctx.lineTo(cx - 5, cy + 6);
    ctx.lineTo(cx + 5, cy + 6);
    ctx.closePath();
    ctx.fill();
  },
};
