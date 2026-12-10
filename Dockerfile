FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    MUJOCO_GL=osmesa \
    DRONESIM_HOST=0.0.0.0 \
    DRONESIM_PORT=8080 \
    DRONESIM_DB_PATH=/data/hackathon.db \
    DRONESIM_TRUST_PROXY=true \
    DRONESIM_RENDER_WIDTH=1280 \
    DRONESIM_RENDER_HEIGHT=720 \
    DRONESIM_JPEG_QUALITY=84 \
    DRONESIM_FPS=20

# Headless OpenGL/EGL/OSMesa + OpenCV runtime libraries for MuJoCo rendering without a display
RUN apt-get update && apt-get install -y --no-install-recommends \
    libegl1 \
    libgl1 \
    libgles2 \
    libosmesa6 \
    libglib2.0-0 \
    libgomp1 \
    curl \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY dronesim ./dronesim
COPY examples ./examples
COPY frontend ./frontend
COPY run_server.py ./

RUN mkdir -p /data && useradd -m -u 10001 dronesim && chown -R dronesim:dronesim /app /data
USER dronesim

EXPOSE 8080
VOLUME ["/data"]

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD curl -fsS "http://127.0.0.1:${PORT:-8080}/api/health" || exit 1

CMD ["python", "run_server.py"]
