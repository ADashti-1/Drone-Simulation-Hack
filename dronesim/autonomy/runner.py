"""Parent-side manager for isolated participant Python autonomy subprocesses."""

from __future__ import annotations

import base64
import json
import os
import queue
import subprocess
import sys
import threading
import time
from typing import Any, Dict, List, Optional, Set

import numpy as np
import psutil

from .sandbox_worker import DEFAULT_ALLOWED_MODULES, static_ast_audit


class SandboxValidationError(ValueError):
    """Raised when participant code violates sandbox security rules."""


def validate_participant_code(
    code: str, permitted_libraries: Optional[List[str]] = None
) -> List[str]:
    allowed = set(permitted_libraries) if permitted_libraries else set(DEFAULT_ALLOWED_MODULES)
    allowed -= {"os", "sys", "subprocess", "socket", "shutil", "pathlib", "ctypes", "mujoco", "dronesim", "importlib", "builtins"}
    return static_ast_audit(code, allowed)


class AutonomyProcessRunner:
    """Manages one sandboxed subprocess for a single drone's participant Python code.
    Enforces execution timeouts, memory cap, crash isolation, and zero ground-truth leakage.
    """

    def __init__(
        self,
        drone_id: str,
        code: str,
        hardware_info: Dict[str, Any],
        permitted_libraries: Optional[List[str]] = None,
        step_timeout_s: float = 0.45,
        max_memory_mb: int = 512,
    ) -> None:
        self.drone_id = drone_id
        self.code = code
        self.hardware_info = hardware_info
        self.permitted_libraries = permitted_libraries or sorted(DEFAULT_ALLOWED_MODULES)
        self.step_timeout_s = float(step_timeout_s)
        self.max_memory_mb = int(max_memory_mb)

        self._proc: Optional[subprocess.Popen] = None
        self._resp_q: queue.Queue = queue.Queue()
        self._reader_thread: Optional[threading.Thread] = None
        self._alive = False
        self.last_error: Optional[str] = None
        self.logs: List[str] = []

    def start(self) -> bool:
        """Start the isolated worker subprocess and compile participant code."""
        violations = validate_participant_code(self.code, self.permitted_libraries)
        if violations:
            self.last_error = "Sandbox policy violation: " + "; ".join(violations)
            return False

        # Ensure workspace root is on PYTHONPATH so worker can import dronesim.autonomy.api only
        env = os.environ.copy()
        root_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
        env["PYTHONPATH"] = root_dir + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
        env["PYTHONUNBUFFERED"] = "1"

        self._proc = subprocess.Popen(
            [sys.executable, "-m", "dronesim.autonomy.sandbox_worker"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,
            env=env,
        )
        self._alive = True
        self._reader_thread = threading.Thread(target=self._read_loop, daemon=True)
        self._reader_thread.start()

        init_payload = {
            "code": self.code,
            "permitted_libraries": self.permitted_libraries,
            "hardware_info": self.hardware_info,
        }
        assert self._proc.stdin is not None
        self._proc.stdin.write(json.dumps(init_payload) + "\n")
        self._proc.stdin.flush()

        try:
            resp = self._resp_q.get(timeout=8.0)
        except queue.Empty:
            self.last_error = "Autonomy worker initialization timed out."
            self.stop()
            return False

        if not resp.get("ok"):
            self.last_error = str(resp.get("error", "Unknown initialization error"))
            self.stop()
            return False

        if resp.get("init_logs"):
            self.logs.append(resp["init_logs"])
        return True

    def _read_loop(self) -> None:
        assert self._proc is not None and self._proc.stdout is not None
        try:
            for line in self._proc.stdout:
                line = line.strip()
                if not line:
                    continue
                try:
                    self._resp_q.put(json.loads(line))
                except json.JSONDecodeError:
                    self._resp_q.put({"ok": False, "error": f"Malformed worker output: {line[:120]}"})
        except Exception:
            pass
        finally:
            self._alive = False

    @staticmethod
    def _encode_image(img: Optional[np.ndarray]) -> Optional[Dict[str, Any]]:
        if img is None:
            return None
        arr = np.ascontiguousarray(img, dtype=np.uint8)
        return {
            "shape": list(arr.shape),
            "b64": base64.b64encode(arr.tobytes()).decode("ascii"),
        }

    def step(self, obs_dict: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """Send sanitized observation to sandboxed process and await motor/gripper commands."""
        if not self._alive or self._proc is None or self._proc.poll() is not None:
            return None

        # Memory limit enforcement
        try:
            rss_mb = psutil.Process(self._proc.pid).memory_info().rss / (1024 * 1024)
            if rss_mb > self.max_memory_mb:
                self.last_error = f"Memory limit exceeded ({rss_mb:.0f} MB > {self.max_memory_mb} MB)."
                self.stop()
                return None
        except Exception:
            pass

        # Strip numpy arrays from JSON dict and send encoded separately
        clean_obs = {k: v for k, v in obs_dict.items() if k not in ("camera", "camera_secondary")}
        payload = {
            "cmd": "step",
            "obs": clean_obs,
            "cam0": self._encode_image(obs_dict.get("camera")),
            "cam1": self._encode_image(obs_dict.get("camera_secondary")),
        }
        try:
            assert self._proc.stdin is not None
            self._proc.stdin.write(json.dumps(payload, separators=(",", ":")) + "\n")
            self._proc.stdin.flush()
            resp = self._resp_q.get(timeout=self.step_timeout_s)
        except queue.Empty:
            self.last_error = f"Autonomy step timed out (> {self.step_timeout_s*1000:.0f} ms)."
            return None
        except Exception as exc:
            self.last_error = f"IPC error: {exc}"
            self.stop()
            return None

        if not resp.get("ok"):
            self.last_error = str(resp.get("error", "Runtime error"))
            return None

        action = resp["action"]
        for lg in action.get("logs", []):
            self.logs.append(lg)
            if len(self.logs) > 200:
                self.logs.pop(0)
        return action

    def stop(self) -> None:
        self._alive = False
        if self._proc is not None:
            try:
                if self._proc.stdin and self._proc.poll() is None:
                    self._proc.stdin.write(json.dumps({"cmd": "shutdown"}) + "\n")
                    self._proc.stdin.flush()
            except Exception:
                pass
            try:
                self._proc.terminate()
                self._proc.wait(timeout=1.5)
            except Exception:
                try:
                    self._proc.kill()
                except Exception:
                    pass
            for stream in (self._proc.stdin, self._proc.stdout, self._proc.stderr):
                if stream is not None:
                    try:
                        stream.close()
                    except Exception:
                        pass
            self._proc = None
