"""Isolated subprocess worker executing untrusted participant Python autonomy code.

Communication protocol (newline-delimited JSON over stdin/stdout):
- Parent sends one init message with source code, permitted libraries, and hardware_info.
- Each autonomy tick, parent sends a step packet (with step_id, observation dict, and
  base64 RGB camera bytes); worker executes user step(drone) and replies with the echoed
  step_id, motor/gripper commands, logs, or structured error/traceback/line diagnostics.
- Defense-in-depth: strict AST audit (blocking private/dunder attrs, format escapes,
  file/pickle APIs, and disallowed imports/submodules), restricted __builtins__,
  whitelisted safe_import, and POSIX resource limits (no disk writes / core dumps).
"""

from __future__ import annotations

import ast
import base64
import builtins as _py_builtins
import io
import json
import sys
import traceback
from typing import Any, Dict, List, Optional, Set

import numpy as np

from dronesim.autonomy.api import DroneControllerAPI, Observation

try:
    import resource as _resource
except ImportError:
    _resource = None

DEFAULT_ALLOWED_MODULES: Set[str] = {
    "math",
    "cmath",
    "random",
    "statistics",
    "collections",
    "itertools",
    "functools",
    "dataclasses",
    "typing",
    "enum",
    "time",
    "numpy",
    "cv2",
    "scipy",
    "sklearn",
    "torch",
}

ALWAYS_FORBIDDEN_MODULES: Set[str] = {
    "os",
    "sys",
    "subprocess",
    "socket",
    "shutil",
    "pathlib",
    "ctypes",
    "mujoco",
    "dronesim",
    "importlib",
    "builtins",
    "io",
    "pickle",
    "marshal",
    "inspect",
    "gc",
    "signal",
    "threading",
    "multiprocessing",
    "urllib",
    "http",
    "ftplib",
    "smtplib",
    "ssl",
    "tempfile",
    "glob",
    "pty",
    "fcntl",
    "resource",
    "posix",
    "nt",
    "operator",
    "codecs",
    "webbrowser",
    "code",
    "runpy",
    "pkgutil",
    "sysconfig",
    "site",
    "atexit",
    "bdb",
    "pdb",
    "trace",
    "tracemalloc",
}

FORBIDDEN_SUBMODULE_PREFIXES: Set[str] = {
    "scipy.io",
    "numpy.testing",
    "numpy.distutils",
    "numpy.f2py",
    "numpy.ctypeslib",
    "torch.serialization",
    "torch.hub",
    "torch.jit",
    "torch.distributed",
    "torch.utils.cpp_extension",
    "cv2.gapi",
}

FORBIDDEN_DUNDER_ATTRS: Set[str] = {
    "__subclasses__",
    "__bases__",
    "__base__",
    "__mro__",
    "__globals__",
    "__code__",
    "__builtins__",
    "__import__",
    "__loader__",
    "__spec__",
    "__dict__",
    "__class__",
    "__closure__",
    "__traceback__",
    "__reduce__",
    "__reduce_ex__",
    "__getattribute__",
    "__setattr__",
    "__delattr__",
}

FORBIDDEN_ATTR_NAMES: Set[str] = {
    # String formatting attribute-traversal escapes
    "format",
    "format_map",
    # Filesystem / serialization / pickle / exec APIs exposed by numpy/cv2/torch/scipy
    "load",
    "loads",
    "save",
    "savez",
    "savez_compressed",
    "savetxt",
    "loadtxt",
    "genfromtxt",
    "fromfile",
    "tofile",
    "memmap",
    "imread",
    "imwrite",
    "imreadmulti",
    "imwritemulti",
    "VideoCapture",
    "VideoWriter",
    "FileStorage",
    "system",
    "popen",
    "open",
    "exec",
    "eval",
    "compile",
    "with_traceback",
    # Frame / coroutine / generator introspection
    "gi_frame",
    "gi_code",
    "cr_frame",
    "cr_code",
    "ag_frame",
    "ag_code",
    "f_globals",
    "f_locals",
    "f_builtins",
    "f_back",
    "tb_frame",
    "tb_next",
    "mro",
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
    "hasattr",
    "memoryview",
    "format",
}


def _is_forbidden_submodule(module_name: str) -> bool:
    for prefix in FORBIDDEN_SUBMODULE_PREFIXES:
        if module_name == prefix or module_name.startswith(prefix + "."):
            return True
    return False


def static_ast_audit_detailed(source: str, allowed_modules: Set[str]) -> List[Dict[str, Any]]:
    """Audit participant AST before execution and return structured line/col diagnostics."""
    effective_allowed = (set(allowed_modules) - ALWAYS_FORBIDDEN_MODULES)
    diagnostics: List[Dict[str, Any]] = []
    try:
        tree = ast.parse(source)
    except SyntaxError as exc:
        return [{
            "line": int(exc.lineno or 1),
            "col": int(exc.offset or 1),
            "message": f"SyntaxError: {exc.msg}",
        }]

    for node in ast.walk(tree):
        line = int(getattr(node, "lineno", 1) or 1)
        col = int(getattr(node, "col_offset", 0) or 0) + 1

        if isinstance(node, ast.Import):
            for alias in node.names:
                root = alias.name.split(".")[0]
                if root not in effective_allowed or _is_forbidden_submodule(alias.name):
                    diagnostics.append({
                        "line": line,
                        "col": col,
                        "message": f"Disallowed import '{alias.name}'",
                    })
        elif isinstance(node, ast.ImportFrom):
            mod_full = node.module or ""
            root = mod_full.split(".")[0]
            if node.level and node.level > 0:
                diagnostics.append({
                    "line": line,
                    "col": col,
                    "message": "Relative imports are disallowed",
                })
            elif root not in effective_allowed or _is_forbidden_submodule(mod_full):
                diagnostics.append({
                    "line": line,
                    "col": col,
                    "message": f"Disallowed import from '{node.module}'",
                })
            else:
                for alias in node.names:
                    full_target = f"{mod_full}.{alias.name}" if mod_full else alias.name
                    if (
                        alias.name == "*"
                        or alias.name.startswith("_")
                        or alias.name in FORBIDDEN_ATTR_NAMES
                        or _is_forbidden_submodule(full_target)
                    ):
                        diagnostics.append({
                            "line": line,
                            "col": col,
                            "message": f"Disallowed symbol import '{alias.name}' from '{mod_full}'",
                        })
        elif isinstance(node, ast.Attribute):
            attr = node.attr
            is_self_private = (
                isinstance(node.value, ast.Name)
                and node.value.id == "self"
                and attr.startswith("_")
                and not attr.startswith("__")
            )
            if attr in FORBIDDEN_DUNDER_ATTRS or attr in FORBIDDEN_ATTR_NAMES:
                diagnostics.append({
                    "line": line,
                    "col": col,
                    "message": f"Disallowed attribute access '{attr}'",
                })
            elif attr.startswith("__") and attr.endswith("__") and attr != "__init__":
                diagnostics.append({
                    "line": line,
                    "col": col,
                    "message": f"Disallowed dunder attribute '{attr}'",
                })
            elif attr.startswith("_") and not is_self_private:
                diagnostics.append({
                    "line": line,
                    "col": col,
                    "message": f"Disallowed private attribute access '{attr}'",
                })
        elif isinstance(node, ast.Name):
            if node.id in FORBIDDEN_CALL_NAMES or node.id in FORBIDDEN_DUNDER_ATTRS:
                diagnostics.append({
                    "line": line,
                    "col": col,
                    "message": f"Disallowed identifier '{node.id}'",
                })

    diagnostics.sort(key=lambda d: (d["line"], d["col"]))
    return diagnostics


def static_ast_audit(source: str, allowed_modules: Set[str]) -> List[str]:
    """Audit participant AST and return human-readable violation strings."""
    return [f"{d['message']} (line {d['line']})" for d in static_ast_audit_detailed(source, allowed_modules)]


def _apply_process_limits(max_memory_mb: int = 512) -> None:
    """Apply OS-level POSIX limits preventing disk writes and core dumps in the worker."""
    if _resource is None:
        return
    # Disallow creating or writing any files on disk (RLIMIT_FSIZE = 0 bytes)
    for lim_name, value in (
        ("RLIMIT_FSIZE", (0, 0)),
        ("RLIMIT_CORE", (0, 0)),
        ("RLIMIT_CPU", (300, 300)),
    ):
        lim = getattr(_resource, lim_name, None)
        if lim is not None:
            try:
                _resource.setrlimit(lim, value)
            except (ValueError, OSError):
                pass
    # Keep generous virtual address headroom for OpenBLAS/OpenCV while capping runaway allocs
    rlimit_as = getattr(_resource, "RLIMIT_AS", None)
    if rlimit_as is not None:
        as_bytes = max(2048, int(max_memory_mb) * 4) * 1024 * 1024
        try:
            soft, hard = _resource.getrlimit(rlimit_as)
            if hard == _resource.RLIM_INFINITY or as_bytes < hard:
                _resource.setrlimit(rlimit_as, (as_bytes, hard))
        except (ValueError, OSError):
            pass


def _build_safe_builtins(allowed_modules: Set[str]) -> Dict[str, Any]:
    real_import = _py_builtins.__import__
    effective_allowed = set(allowed_modules) - ALWAYS_FORBIDDEN_MODULES

    def safe_import(name: str, globals_dict=None, locals_dict=None, fromlist=(), level=0):
        root = name.split(".")[0]
        if level != 0 or root not in effective_allowed or _is_forbidden_submodule(name):
            raise ImportError(f"Module '{name}' is blocked by competition sandbox policy.")
        if fromlist:
            for item in fromlist:
                if item == "*" or str(item).startswith("_") or str(item) in FORBIDDEN_ATTR_NAMES:
                    raise ImportError(f"Symbol '{item}' from '{name}' is blocked by sandbox policy.")
                if _is_forbidden_submodule(f"{name}.{item}"):
                    raise ImportError(f"Submodule '{name}.{item}' is blocked by sandbox policy.")
        return real_import(name, globals_dict, locals_dict, fromlist, level)

    def safe_type(obj):
        # Single-argument inspection only; blocks 3-argument dynamic class creation
        return _py_builtins.type(obj)

    safe_names = [
        "abs", "all", "any", "bool", "bytes", "bytearray", "callable", "chr",
        "complex", "dict", "divmod", "enumerate", "filter", "float",
        "frozenset", "hash", "hex", "int", "isinstance", "issubclass", "iter",
        "len", "list", "map", "max", "min", "next", "object", "ord", "pow",
        "print", "range", "repr", "reversed", "round", "set", "slice", "sorted",
        "str", "sum", "super", "tuple", "zip",
        "Exception", "ValueError", "TypeError", "RuntimeError", "KeyError",
        "IndexError", "ZeroDivisionError", "AttributeError", "StopIteration",
        "True", "False", "None",
    ]
    bdict: Dict[str, Any] = {k: getattr(_py_builtins, k) for k in safe_names}
    bdict["type"] = safe_type
    bdict["__import__"] = safe_import
    bdict["__build_class__"] = _py_builtins.__build_class__
    return bdict


def _extract_participant_error_line(exc: BaseException) -> Optional[int]:
    """Return the line number inside <participant_autonomy> from an exception traceback."""
    if isinstance(exc, SyntaxError) and exc.lineno:
        return int(exc.lineno)
    tb = exc.__traceback__
    last_line: Optional[int] = None
    while tb is not None:
        if tb.tb_frame.f_code.co_filename == "<participant_autonomy>":
            last_line = int(tb.tb_lineno)
        tb = tb.tb_next
    return last_line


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
    init_line = sys.stdin.readline()
    if not init_line:
        return
    init_msg = json.loads(init_line)
    source = init_msg.get("code", "")
    permitted = set(init_msg.get("permitted_libraries") or DEFAULT_ALLOWED_MODULES) - ALWAYS_FORBIDDEN_MODULES
    hardware_info = init_msg.get("hardware_info") or {}
    max_memory_mb = int(init_msg.get("max_memory_mb", 512))

    _apply_process_limits(max_memory_mb=max_memory_mb)

    diags = static_ast_audit_detailed(source, permitted)
    if diags:
        violations = [f"{d['message']} (line {d['line']})" for d in diags]
        _send_msg({
            "ok": False,
            "error": "Sandbox policy violation: " + "; ".join(violations),
            "error_line": diags[0]["line"],
            "diagnostics": diags,
        })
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
                "error_line": 1,
            })
            return
    except Exception as exc:
        sys.stdout = old_stdout
        _send_msg({
            "ok": False,
            "error": f"{type(exc).__name__}: {exc}",
            "error_line": _extract_participant_error_line(exc),
            "traceback": traceback.format_exc(limit=5),
        })
        return
    finally:
        sys.stdout = old_stdout

    _send_msg({"ok": True, "init_logs": stdout_cap.getvalue()[:500]})

    cached_cam0: Any = None
    cached_cam1: Any = None
    for line in sys.stdin:
        if not line:
            break
        msg = json.loads(line)
        if msg.get("cmd") == "shutdown":
            break
        if msg.get("cmd") != "step":
            continue

        step_id = msg.get("step_id", 0)
        obs_dict = msg["obs"]
        raw_cam0 = msg.get("cam0")
        raw_cam1 = msg.get("cam1")
        if raw_cam0 == "same":
            cam0 = cached_cam0.copy() if cached_cam0 is not None else None
        else:
            cached_cam0 = _decode_image(raw_cam0)
            cam0 = cached_cam0.copy() if cached_cam0 is not None else None
        if raw_cam1 == "same":
            cam1 = cached_cam1.copy() if cached_cam1 is not None else None
        else:
            cached_cam1 = _decode_image(raw_cam1)
            cam1 = cached_cam1.copy() if cached_cam1 is not None else None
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
            _send_msg({"ok": True, "step_id": step_id, "action": action})
        except Exception as exc:
            sys.stdout = old_stdout
            _send_msg({
                "ok": False,
                "step_id": step_id,
                "error": f"{type(exc).__name__}: {exc}",
                "error_line": _extract_participant_error_line(exc),
                "traceback": traceback.format_exc(limit=4),
            })


if __name__ == "__main__":
    main()
