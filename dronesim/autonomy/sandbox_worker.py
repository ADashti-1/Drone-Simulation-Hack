"""Isolated subprocess worker executing untrusted participant Python autonomy code.

Communication protocol (length-prefixed JSON + raw image bytes over stdin/stdout):
- Parent sends init message with participant source code, permitted libraries, hardware_info.
- Each autonomy tick, parent sends observation packet; worker executes user step(drone)
  and replies with motor commands, gripper command, and stdout/log messages.
- Runs with AST security validation, restricted __builtins__, whitelisted imports only,
  no filesystem/network/subprocess/MuJoCo access.
"""

from __future__ import annotations

import ast
import base64
import builtins as _py_builtins
import io
import json
import sys
import traceback
from typing import Any, Dict, List, Set

import numpy as np

from dronesim.autonomy.api import DroneControllerAPI, Observation

DEFAULT_ALLOWED_MODULES: Set[str] = {
    "math",
    "cmath",
    "random",
    "statistics",
    "collections",
    "itertools",
    "functools",
    "operator",
    "dataclasses",
    "typing",
    "enum",
    "time",
    "numpy",
    "np",
    "cv2",
    "scipy",
    "sklearn",
    "torch",
}

FORBIDDEN_DUNDER_ATTRS: Set[str] = {
    "__subclasses__",
    "__bases__",
    "__mro__",
    "__globals__",
    "__code__",
    "__builtins__",
    "__import__",
    "__loader__",
    "__spec__",
    "__dict__",
    "__class__",
}

FORBIDDEN_CALL_NAMES: Set[str] = {
    "open",
    "exec",
    "eval",
    "compile",
    "__import__",
    "input",
    "breakpoint",
    "globals",
    "locals",
    "vars",
    "dir",
    "getattr",
    "setattr",
    "delattr",
    "memoryview",
}


def static_ast_audit(source: str, allowed_modules: Set[str]) -> List[str]:
    """Audit participant AST before execution to block forbidden imports, dunders, and escapes."""
    violations: List[str] = []
    try:
        tree = ast.parse(source)
    except SyntaxError as exc:
        return [f"SyntaxError at line {exc.lineno}: {exc.msg}"]

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root = alias.name.split(".")[0]
                if root not in allowed_modules:
                    violations.append(f"Disallowed import '{alias.name}' (line {node.lineno})")
        elif isinstance(node, ast.ImportFrom):
            mod = (node.module or "").split(".")[0]
            if mod not in allowed_modules:
                violations.append(f"Disallowed import from '{node.module}' (line {node.lineno})")
        elif isinstance(node, ast.Attribute):
            if node.attr in FORBIDDEN_DUNDER_ATTRS or (node.attr.startswith("__") and node.attr.endswith("__") and node.attr not in ("__init__", "__name__")):
                violations.append(f"Disallowed attribute access '{node.attr}' (line {node.lineno})")
        elif isinstance(node, ast.Name):
            if node.id in FORBIDDEN_CALL_NAMES or node.id in FORBIDDEN_DUNDER_ATTRS:
                violations.append(f"Disallowed identifier '{node.id}' (line {node.lineno})")
    return violations


def _build_safe_builtins(allowed_modules: Set[str]) -> Dict[str, Any]:
    real_import = _py_builtins.__import__

    def safe_import(name: str, globals_dict=None, locals_dict=None, fromlist=(), level=0):
        root = name.split(".")[0]
        if level != 0 or root not in allowed_modules:
            raise ImportError(f"Module '{name}' is blocked by competition sandbox policy.")
        return real_import(name, globals_dict, locals_dict, fromlist, level)

    safe_names = [
        "abs", "all", "any", "bool", "bytes", "bytearray", "callable", "chr",
        "complex", "dict", "divmod", "enumerate", "filter", "float", "format",
        "frozenset", "hash", "hex", "int", "isinstance", "issubclass", "iter",
        "len", "list", "map", "max", "min", "next", "object", "ord", "pow",
        "print", "range", "repr", "reversed", "round", "set", "slice", "sorted",
        "str", "sum", "tuple", "type", "zip",
        "Exception", "ValueError", "TypeError", "RuntimeError", "KeyError",
        "IndexError", "ZeroDivisionError", "AttributeError", "StopIteration",
        "True", "False", "None",
    ]
    bdict: Dict[str, Any] = {k: getattr(_py_builtins, k) for k in safe_names}
    bdict["__import__"] = safe_import
    bdict["__build_class__"] = _py_builtins.__build_class__
    return bdict


def _decode_image(meta: Any) -> Any:
    if not meta:
        return None
    raw = base64.b64decode(meta["b64"])
    shape = tuple(meta["shape"])
    return np.frombuffer(raw, dtype=np.uint8).reshape(shape).copy()


def _send_msg(obj: Dict[str, Any]) -> None:
    line = json.dumps(obj, separators=(",", ":")) + "\n"
    sys.__stdout__.write(line)
    sys.__stdout__.flush()


def main() -> None:
    # Read init packet
    init_line = sys.stdin.readline()
    if not init_line:
        return
    init_msg = json.loads(init_line)
    source = init_msg.get("code", "")
    permitted = set(init_msg.get("permitted_libraries") or DEFAULT_ALLOWED_MODULES)
    # Never permit dangerous modules even if misconfigured
    permitted -= {"os", "sys", "subprocess", "socket", "shutil", "pathlib", "ctypes", "mujoco", "dronesim", "importlib", "builtins"}
    hardware_info = init_msg.get("hardware_info") or {}

    violations = static_ast_audit(source, permitted)
    if violations:
        _send_msg({"ok": False, "error": "Sandbox policy violation: " + "; ".join(violations)})
        return

    drone = DroneControllerAPI(hardware_info)
    user_ns: Dict[str, Any] = {
        "__builtins__": _build_safe_builtins(permitted),
        "__name__": "__participant__",
    }

    stdout_cap = io.StringIO()
    old_stdout = sys.stdout
    try:
        sys.stdout = stdout_cap
        exec(compile(source, "<participant_autonomy>", "exec"), user_ns, user_ns)
        # Resolve entry point: step(drone) or AutonomousDrone().step(drone)
        step_fn = None
        if callable(user_ns.get("step")):
            step_fn = user_ns["step"]
        elif "AutonomousDrone" in user_ns and callable(user_ns["AutonomousDrone"]):
            inst = user_ns["AutonomousDrone"]()
            if callable(getattr(inst, "step", None)):
                step_fn = inst.step
        elif callable(user_ns.get("on_step")):
            step_fn = user_ns["on_step"]

        if step_fn is None:
            sys.stdout = old_stdout
            _send_msg({
                "ok": False,
                "error": "Autonomy script must define `def step(drone):` or class `AutonomousDrone` with `def step(self, drone):`.",
            })
            return
    except Exception:
        sys.stdout = old_stdout
        _send_msg({"ok": False, "error": traceback.format_exc(limit=5)})
        return
    finally:
        sys.stdout = old_stdout

    _send_msg({"ok": True, "init_logs": stdout_cap.getvalue()[:500]})

    # Control loop
    for line in sys.stdin:
        if not line:
            break
        msg = json.loads(line)
        if msg.get("cmd") == "shutdown":
            break
        if msg.get("cmd") != "step":
            continue

        obs_dict = msg["obs"]
        cam0 = _decode_image(msg.get("cam0"))
        cam1 = _decode_image(msg.get("cam1"))
        obs = Observation.from_wire(obs_dict, cam0, cam1)
        drone._set_observation(obs)

        step_out = io.StringIO()
        try:
            sys.stdout = step_out
            step_fn(drone)
            sys.stdout = old_stdout
            action = drone._consume_action()
            printed = step_out.getvalue().strip()
            if printed:
                action["logs"].append(printed[:300])
            _send_msg({"ok": True, "action": action})
        except Exception as exc:
            sys.stdout = old_stdout
            _send_msg({
                "ok": False,
                "error": f"{type(exc).__name__}: {exc}",
                "traceback": traceback.format_exc(limit=4),
            })


if __name__ == "__main__":
    main()
