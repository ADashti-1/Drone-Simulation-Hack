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
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import psutil

from .sandbox_worker import (
    ALWAYS_FORBIDDEN_MODULES,
    DEFAULT_ALLOWED_MODULES,
    static_ast_audit,
    static_ast_audit_detailed,
)


class SandboxValidationError(ValueError):
    """Raised when participant code violates sandbox security rules."""


def _effective_allowed_modules(permitted_libraries: Optional[List[str]]) -> set[str]:
    allowed = set(permitted_libraries) if permitted_libraries else set(DEFAULT_ALLOWED_MODULES)
    return allowed - ALWAYS_FORBIDDEN_MODULES


def validate_participant_code_detailed(
    code: str, permitted_libraries: Optional[List[str]] = None
) -> List[Dict[str, Any]]:
    """Validate participant Python source and return structured [{line, col, message}] diagnostics."""
    return static_ast_audit_detailed(code, _effective_allowed_modules(permitted_libraries))


def validate_participant_code(
    code: str, permitted_libraries: Optional[List[str]] = None
) -> List[str]:
    """Validate participant Python source and return human-readable violation strings."""
    return static_ast_audit(code, _effective_allowed_modules(permitted_libraries))


def _build_sanitized_env() -> Dict[str, str]:
    """Build a minimal subprocess environment that leaks zero server secrets."""
    root_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
    env: Dict[str, str] = {
        "PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
        "PYTHONPATH": root_dir,
        "PYTHONUNBUFFERED": "1",
        "OPENBLAS_NUM_THREADS": "1",
        "OMP_NUM_THREADS": "1",
        "MKL_NUM_THREADS": "1",
        "NUMEXPR_NUM_THREADS": "1",
        "TMPDIR": "/tmp",
    }
    if os.name == "nt":
        for key in ("SYSTEMROOT", "WINDIR", "TEMP", "TMP"):
            if key in os.environ:
                env[key] = os.environ[key]
    return env


class AutonomyProcessRunner:
    """Manages one sandboxed subprocess for a single drone's participant Python code.

    Supports correlated step_id IPC, parallel scatter/gather stepping across multiple
    drones, memory & timeout enforcement (terminating hung workers), and stderr draining.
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
        self.permitted_libraries = sorted(_effective_allowed_modules(permitted_libraries))
        self.step_timeout_s = float(step_timeout_s)
        self.max_memory_mb = int(max_memory_mb)

        self._proc: Optional[subprocess.Popen] = None
        self._psutil_proc: Optional[psutil.Process] = None
        self._resp_q: queue.Queue = queue.Queue()
        self._reader_thread: Optional[threading.Thread] = None
        self._stderr_thread: Optional[threading.Thread] = None
        self._alive = False
        self._next_step_id = 0
        self._last_cam0_ref: Optional[np.ndarray] = None
        self._last_cam1_ref: Optional[np.ndarray] = None
        self.status: str = "idle"  # idle, running, error, timeout, stopped
        self.last_error: Optional[str] = None
        self.last_error_line: Optional[int] = None
        self.last_traceback: Optional[str] = None
        self.logs: List[str] = []
        self.stderr_tail: List[str] = []

    def start(self) -> bool:
        """Start the isolated worker subprocess and compile participant code."""
        diags = validate_participant_code_detailed(self.code, self.permitted_libraries)
        if diags:
            violations = [f"{d['message']} (line {d['line']})" for d in diags]
            self.last_error = "Sandbox policy violation: " + "; ".join(violations)
            self.last_error_line = diags[0]["line"]
            self.last_traceback = None
            self.status = "error"
            return False

        self._resp_q = queue.Queue()
        self._next_step_id = 0
        self._last_cam0_ref = None
        self._last_cam1_ref = None
        self._psutil_proc = None
        self.last_error = None
        self.last_error_line = None
        self.last_traceback = None
        self.stderr_tail.clear()

        self._proc = subprocess.Popen(
            [sys.executable, "-m", "dronesim.autonomy.sandbox_worker"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,
            env=_build_sanitized_env(),
        )
        self._alive = True
        try:
            self._psutil_proc = psutil.Process(self._proc.pid)
        except Exception:
            self._psutil_proc = None
        self._reader_thread = threading.Thread(target=self._read_loop, daemon=True)
        self._reader_thread.start()
        self._stderr_thread = threading.Thread(target=self._stderr_loop, daemon=True)
        self._stderr_thread.start()

        init_payload = {
            "code": self.code,
            "permitted_libraries": self.permitted_libraries,
            "hardware_info": self.hardware_info,
            "max_memory_mb": self.max_memory_mb,
        }
        assert self._proc.stdin is not None
        try:
            self._proc.stdin.write(json.dumps(init_payload) + "\n")
            self._proc.stdin.flush()
            resp = self._resp_q.get(timeout=8.0)
        except queue.Empty:
            self.last_error = "Autonomy worker initialization timed out."
            self.status = "timeout"
            self.stop(preserve_status=True)
            return False
        except Exception as exc:
            self.last_error = f"Autonomy worker startup IPC error: {exc}"
            self.status = "error"
            self.stop(preserve_status=True)
            return False

        if not resp.get("ok"):
            self.last_error = str(resp.get("error", "Unknown initialization error"))
            self.last_error_line = resp.get("error_line")
            self.last_traceback = resp.get("traceback")
            self.status = "error"
            self.stop(preserve_status=True)
            return False

        if resp.get("init_logs"):
            self.logs.append(resp["init_logs"])
        self.status = "running"
        return True

    def _read_loop(self) -> None:
        proc = self._proc
        if proc is None or proc.stdout is None:
            return
        try:
            for line in proc.stdout:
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

    def _stderr_loop(self) -> None:
        proc = self._proc
        if proc is None or proc.stderr is None:
            return
        try:
            for line in proc.stderr:
                stripped = line.rstrip()
                if stripped:
                    self.stderr_tail.append(stripped[:300])
                    if len(self.stderr_tail) > 20:
                        self.stderr_tail.pop(0)
        except Exception:
            pass

    @staticmethod
    def _encode_image(img: Optional[np.ndarray]) -> Optional[Dict[str, Any]]:
        if img is None:
            return None
        arr = np.ascontiguousarray(img, dtype=np.uint8)
        return {
            "shape": list(arr.shape),
            "b64": base64.b64encode(arr.tobytes()).decode("ascii"),
        }

    def send_step(self, obs_dict: Dict[str, Any]) -> Optional[int]:
        """Dispatch a sanitized observation without blocking; returns correlated step_id."""
        if not self._alive or self._proc is None or self._proc.poll() is not None:
            return None

        self._next_step_id += 1
        step_id = self._next_step_id

        # Memory limit enforcement (sampled every 16 steps using cached psutil handle)
        if self._psutil_proc is not None and (step_id & 15) == 1:
            try:
                rss_mb = self._psutil_proc.memory_info().rss / (1024 * 1024)
                if rss_mb > self.max_memory_mb:
                    self.last_error = f"Memory limit exceeded ({rss_mb:.0f} MB > {self.max_memory_mb} MB)."
                    self.status = "error"
                    self.stop(preserve_status=True)
                    return None
            except Exception:
                pass

        cam0 = obs_dict.get("camera")
        cam1 = obs_dict.get("camera_secondary")
        if cam0 is not None and cam0 is self._last_cam0_ref:
            cam0_wire: Any = "same"
        else:
            self._last_cam0_ref = cam0
            cam0_wire = self._encode_image(cam0)

        if cam1 is not None and cam1 is self._last_cam1_ref:
            cam1_wire: Any = "same"
        else:
            self._last_cam1_ref = cam1
            cam1_wire = self._encode_image(cam1)

        clean_obs = {k: v for k, v in obs_dict.items() if k not in ("camera", "camera_secondary")}
        payload = {
            "cmd": "step",
            "step_id": step_id,
            "obs": clean_obs,
            "cam0": cam0_wire,
            "cam1": cam1_wire,
        }
        try:
            assert self._proc.stdin is not None
            self._proc.stdin.write(json.dumps(payload, separators=(",", ":")) + "\n")
            self._proc.stdin.flush()
            return step_id
        except Exception as exc:
            self.last_error = f"IPC error: {exc}"
            self.status = "error"
            self.stop(preserve_status=True)
            return None

    def recv_step(self, expected_step_id: int, deadline: Optional[float] = None) -> Optional[Dict[str, Any]]:
        """Wait for the correlated step_id reply; kills hung worker on timeout."""
        if deadline is None:
            deadline = time.perf_counter() + self.step_timeout_s

        while True:
            remaining = deadline - time.perf_counter()
            if remaining <= 0.0:
                self.last_error = f"Autonomy step timed out (> {self.step_timeout_s*1000:.0f} ms)."
                self.status = "timeout"
                # Terminate hung worker immediately so infinite loops cannot burn CPU or desync
                self.stop(preserve_status=True)
                return None
            try:
                resp = self._resp_q.get(timeout=remaining)
            except queue.Empty:
                self.last_error = f"Autonomy step timed out (> {self.step_timeout_s*1000:.0f} ms)."
                self.status = "timeout"
                self.stop(preserve_status=True)
                return None

            resp_step = resp.get("step_id")
            if resp_step is not None and resp_step < expected_step_id:
                continue  # discard any stale response

            if not resp.get("ok"):
                self.last_error = str(resp.get("error", "Runtime error"))
                self.last_error_line = resp.get("error_line")
                self.last_traceback = resp.get("traceback")
                self.status = "error"
                return None

            self.status = "running"
            self.last_error = None
            self.last_error_line = None
            self.last_traceback = None
            action = resp["action"]
            for lg in action.get("logs", []):
                self.logs.append(lg)
                if len(self.logs) > 200:
                    self.logs.pop(0)
            return action

    def step(self, obs_dict: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """Send sanitized observation to sandboxed process and await motor/gripper commands."""
        step_id = self.send_step(obs_dict)
        if step_id is None:
            return None
        return self.recv_step(step_id)

    def stop(self, preserve_status: bool = False) -> None:
        self._alive = False
        self._psutil_proc = None
        self._last_cam0_ref = None
        self._last_cam1_ref = None
        if not preserve_status:
            self.status = "stopped"
        if self._proc is not None:
            proc = self._proc
            self._proc = None
            try:
                if proc.stdin and proc.poll() is None:
                    proc.stdin.write(json.dumps({"cmd": "shutdown"}) + "\n")
                    proc.stdin.flush()
            except Exception:
                pass
            try:
                proc.terminate()
                proc.wait(timeout=0.5)
            except Exception:
                try:
                    proc.kill()
                    proc.wait(timeout=0.5)
                except Exception:
                    pass
            for stream in (proc.stdin, proc.stdout, proc.stderr):
                if stream is not None:
                    try:
                        stream.close()
                    except Exception:
                        pass


def step_runners_parallel(
    items: List[Tuple[str, AutonomyProcessRunner, Dict[str, Any]]],
) -> Dict[str, Optional[Dict[str, Any]]]:
    """Scatter observations to all drone workers in parallel, then gather replies."""
    pending: List[Tuple[str, AutonomyProcessRunner, int, float]] = []
    results: Dict[str, Optional[Dict[str, Any]]] = {}
    now = time.perf_counter()

    for did, runner, obs in items:
        step_id = runner.send_step(obs)
        if step_id is None:
            results[did] = None
        else:
            pending.append((did, runner, step_id, now + runner.step_timeout_s))

    for did, runner, step_id, deadline in pending:
        results[did] = runner.recv_step(step_id, deadline=deadline)

    return results
