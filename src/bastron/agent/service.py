"""
Managed local dashboard lifecycle.

The interactive CLI exposes `up`, `down` and `status` commands. They manage a
single background dashboard process belonging to the current Bastron data
directory. No system service is installed or modified; the state lives next
to the SQLite database and can be inspected or removed safely.
"""

from __future__ import annotations

import contextlib
import json
import os
import signal
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.error import URLError
from urllib.request import urlopen

from bastron.agent.config import Config, get_config


def _state_path(config: Config) -> Path:
    return config.data_dir / "dashboard.json"


def _log_path(config: Config) -> Path:
    return config.data_dir / "logs" / "dashboard.log"


def _write_private(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(content, encoding="utf-8")
    with contextlib.suppress(OSError):
        os.chmod(temporary, 0o600)
    temporary.replace(path)


def _read_state(config: Config) -> dict[str, Any] | None:
    path = _state_path(config)
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return payload if isinstance(payload, dict) else None


def _pid_exists(pid: int) -> bool:
    """Return True when a process with the given PID exists."""
    if pid <= 0:
        return False
    if os.name == "nt":  # pragma: no cover - exercised on Windows only
        import ctypes
        from ctypes import wintypes

        process_query_limited_information = 0x1000
        still_active = 259
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined]
        kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
        kernel32.GetExitCodeProcess.restype = wintypes.BOOL
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle.restype = wintypes.BOOL
        handle = kernel32.OpenProcess(process_query_limited_information, False, pid)
        if not handle:
            return False
        try:
            exit_code = wintypes.DWORD()
            if not kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
                return False
            return exit_code.value == still_active
        finally:
            kernel32.CloseHandle(handle)

    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def _is_bastron_process(pid: int) -> bool:
    """Check that a PID still belongs to a Bastron dashboard process.

    On Linux the command line is available in /proc. The check protects
    against stopping an unrelated process after PID reuse. On platforms
    without /proc we fall back to checking that the process exists, because
    the state file is private to the current user.
    """
    if not _pid_exists(pid):
        return False

    proc = Path(f"/proc/{pid}/cmdline")
    if proc.exists():
        try:
            cmdline = proc.read_bytes().replace(b"\x00", b" ").decode("utf-8", "replace")
        except OSError:
            return True
        return "bastron" in cmdline.lower() and "--serve" in cmdline
    return True


def _probe(host: str, port: int, path: str = "/ready", timeout: float = 1.0) -> tuple[bool, dict[str, Any]]:
    target_host = "127.0.0.1" if host in ("0.0.0.0", "::", "") else host  # noqa: S104
    if ":" in target_host and not target_host.startswith("["):
        target_host = f"[{target_host}]"
    try:
        with urlopen(f"http://{target_host}:{port}{path}", timeout=timeout) as response:
            body = response.read(4096).decode("utf-8", "replace")
            try:
                payload = json.loads(body)
            except json.JSONDecodeError:
                payload = {"body": body}
            return response.status == 200, payload if isinstance(payload, dict) else {}
    except (OSError, URLError, ValueError):
        return False, {}


def _tail(path: Path, lines: int = 8) -> str:
    try:
        content = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return ""
    return "\n".join(content[-lines:])


def dashboard_status(config: Config | None = None) -> dict[str, Any]:
    """Return the state of the managed dashboard without modifying files."""
    config = config or get_config()
    state = _read_state(config)
    if not state:
        return {"running": False, "reason": "not_started", "state_file": str(_state_path(config))}

    pid = int(state.get("pid") or 0)
    if not _is_bastron_process(pid):
        return {
            "running": False,
            "reason": "stale",
            "pid": pid,
            "state_file": str(_state_path(config)),
        }

    host = str(state.get("host") or config.host)
    port = int(state.get("port") or config.port)
    ready, payload = _probe(host, port)
    return {
        "running": True,
        "ready": ready,
        "pid": pid,
        "host": host,
        "port": port,
        "url": f"http://{host}:{port}",
        "started_at": state.get("started_at"),
        "log_file": str(state.get("log_file") or _log_path(config)),
        "probe": payload,
    }


def start_dashboard(config: Config | None = None, timeout: float = 12.0) -> dict[str, Any]:
    """Start the dashboard in the background and wait until it is ready."""
    config = config or get_config()
    current = dashboard_status(config)
    if current.get("running"):
        current["already_running"] = True
        return current

    from bastron.web.app import ensure_safe_bind, is_available

    if not is_available():
        raise RuntimeError("The dashboard runtime is not installed. Install it with: pip install 'bastron[web]'")
    ensure_safe_bind(config)

    data_dir = config.data_dir
    data_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    log_path = _log_path(config)
    log_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)

    command = [
        sys.executable,
        "-m",
        "bastron.cli",
        "--serve",
        "--host",
        config.host,
        "--port",
        str(config.port),
    ]
    environment = os.environ.copy()
    environment.setdefault("BASTRON_DATA_DIR", str(config.data_dir))
    environment.setdefault("BASTRON_REPORTS_DIR", str(config.reports_dir))

    creationflags = 0
    if os.name == "nt":  # pragma: no cover - exercised on Windows only
        creationflags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) | getattr(subprocess, "DETACHED_PROCESS", 0)

    log_handle = open(log_path, "a", encoding="utf-8")
    try:
        process = subprocess.Popen(  # noqa: S603 - fixed argv, no shell
            command,
            stdin=subprocess.DEVNULL,
            stdout=log_handle,
            stderr=subprocess.STDOUT,
            cwd=str(Path.home()),
            env=environment,
            start_new_session=os.name != "nt",
            creationflags=creationflags,
        )
    except OSError as error:
        raise RuntimeError(f"Could not start the dashboard: {error}") from error
    finally:
        log_handle.close()

    state = {
        "pid": process.pid,
        "host": config.host,
        "port": config.port,
        "started_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "log_file": str(log_path),
    }
    _write_private(_state_path(config), json.dumps(state, indent=2) + "\n")

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if process.poll() is not None:
            _state_path(config).unlink(missing_ok=True)
            detail = _tail(log_path)
            message = f"The dashboard exited with code {process.returncode}."
            if detail:
                message += f"\nLast log lines:\n{detail}"
            raise RuntimeError(message)
        ready, _ = _probe(config.host, config.port, timeout=0.5)
        if ready:
            return {
                **state,
                "running": True,
                "ready": True,
                "url": f"http://{config.host}:{config.port}",
            }
        time.sleep(0.2)

    _terminate(process.pid)
    _state_path(config).unlink(missing_ok=True)
    detail = _tail(log_path)
    message = f"The dashboard did not become ready within {timeout:.0f}s."
    if detail:
        message += f"\nLast log lines:\n{detail}"
    raise RuntimeError(message)


def _terminate(pid: int, timeout: float = 6.0) -> bool:
    """Stop a previously verified background process."""
    if not _is_bastron_process(pid):
        return False
    try:
        if os.name == "nt":  # pragma: no cover - exercised on Windows only
            os.kill(pid, signal.SIGTERM)
        else:
            os.kill(pid, signal.SIGTERM)
    except ProcessLookupError:
        return True
    except OSError:
        return False

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not _is_bastron_process(pid):
            return True
        time.sleep(0.15)

    try:
        if os.name != "nt":
            os.kill(pid, signal.SIGKILL)
        else:  # pragma: no cover - exercised on Windows only
            os.kill(pid, signal.SIGTERM)
    except OSError:
        # The process exited between the check and the signal; verify below.
        pass
    return not _is_bastron_process(pid)


def stop_dashboard(config: Config | None = None) -> dict[str, Any]:
    """Stop the dashboard managed by this data directory."""
    config = config or get_config()
    state = _read_state(config)
    path = _state_path(config)
    if not state:
        return {"stopped": False, "reason": "not_started"}

    pid = int(state.get("pid") or 0)
    verified = _is_bastron_process(pid)
    if verified:
        stopped = _terminate(pid)
    else:
        stopped = False
    path.unlink(missing_ok=True)
    return {
        "stopped": bool(stopped),
        "was_running": verified,
        "reason": "stopped" if stopped else ("stale_state_removed" if not verified else "stop_failed"),
        "pid": pid,
    }
