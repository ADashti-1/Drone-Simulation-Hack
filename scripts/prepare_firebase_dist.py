#!/usr/bin/env python3
"""Prepare static frontend bundle in dist-web/ for Firebase Hosting (or any static CDN)."""

from __future__ import annotations

import argparse
import json
import os
import shutil

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
FRONTEND_DIR = os.path.join(ROOT_DIR, "frontend")
DIST_DIR = os.path.join(ROOT_DIR, "dist-web")


def main() -> None:
    parser = argparse.ArgumentParser(description="Build dist-web/ static bundle from frontend/")
    parser.add_argument(
        "--backend",
        default=os.environ.get("DRONESIM_BACKEND_URL", ""),
        help="Public HTTPS URL of the MuJoCo Python backend (e.g. https://dronesim-api.example.com)",
    )
    parser.add_argument("--out", default=DIST_DIR, help="Output directory (default: dist-web)")
    args = parser.parse_args()

    out_dir = os.path.abspath(args.out)
    if os.path.exists(out_dir):
        shutil.rmtree(out_dir)
    shutil.copytree(FRONTEND_DIR, out_dir)

    backend_url = args.backend.strip().rstrip("/")
    cfg_path = os.path.join(out_dir, "app-config.json")
    with open(cfg_path, "w", encoding="utf-8") as f:
        json.dump({"defaultServerUrl": backend_url}, f, indent=2)
        f.write("\n")

    print(f"Prepared {out_dir} (defaultServerUrl={backend_url or '<same-origin>'})")


if __name__ == "__main__":
    main()
