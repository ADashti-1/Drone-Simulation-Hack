"""Main entry point for the Multiplayer MuJoCo Physical AI Drone Hackathon Simulator."""

from __future__ import annotations

import argparse
import os
import sys

from aiohttp import web

from dronesim.server.app import create_app


def main() -> None:
    parser = argparse.ArgumentParser(description="Multiplayer MuJoCo Physical AI Drone Hackathon Simulator")
    parser.add_argument("--host", default="127.0.0.1", help="Bind host (use 0.0.0.0 for LAN multiplayer)")
    parser.add_argument("--port", type=int, default=8080, help="HTTP/WebSocket server port")
    parser.add_argument("--db", default="data/hackathon.db", help="SQLite persistence database path")
    args = parser.parse_args()

    print("=" * 68)
    print("  MUJOCO PHYSICAL AI DRONE HACKATHON SIMULATOR")
    print("=" * 68)
    print(f"  Server URL     : http://{args.host}:{args.port}")
    print(f"  Host Admin     : username='host'  password='host123'")
    print(f"  Database       : {os.path.abspath(args.db)}")
    print("=" * 68)

    app = create_app(db_path=args.db, enable_camera_render=True)
    web.run_app(app, host=args.host, port=args.port, print=None)


if __name__ == "__main__":
    main()
