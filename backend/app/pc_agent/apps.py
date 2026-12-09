"""Allowlisted Windows application launcher, closer, game launcher, websites, and window switcher."""

from __future__ import annotations

import json
import re
import subprocess
import webbrowser
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import psutil

from app.core.config import Settings
from app.core.exceptions import JarvisError


@dataclass(frozen=True)
class AllowedApp:
    """Allowlisted Windows application definition."""

    id: str
    label: str
    executable: str
    args: tuple[str, ...]
    process_names: tuple[str, ...]
    category: str
    safe_tier: str


SAFE_APP_ALLOWLIST: dict[str, AllowedApp] = {
    "notepad": AllowedApp(
        id="notepad",
        label="Notepad",
        executable="notepad.exe",
        args=(),
        process_names=("notepad.exe",),
        category="utility",
        safe_tier="primary_safe",
    ),
    "calculator": AllowedApp(
        id="calculator",
        label="Calculator",
        executable="calc.exe",
        args=(),
        process_names=("CalculatorApp.exe", "calc.exe"),
        category="utility",
        safe_tier="primary_safe",
    ),
    "paint": AllowedApp(
        id="paint",
        label="Paint",
        executable="mspaint.exe",
        args=(),
        process_names=("mspaint.exe",),
        category="utility",
        safe_tier="standard",
    ),
    "vscode": AllowedApp(
        id="vscode",
        label="Visual Studio Code",
        executable="code",
        args=(),
        process_names=("Code.exe",),
        category="development",
        safe_tier="standard",
    ),
    "chrome": AllowedApp(
        id="chrome",
        label="Google Chrome",
        executable="chrome.exe",
        args=(),
        process_names=("chrome.exe",),
        category="browser",
        safe_tier="standard",
    ),
    "edge": AllowedApp(
        id="edge",
        label="Microsoft Edge",
        executable="msedge.exe",
        args=(),
        process_names=("msedge.exe",),
        category="browser",
        safe_tier="standard",
    ),
    "explorer": AllowedApp(
        id="explorer",
        label="File Explorer",
        executable="explorer.exe",
        args=(),
        process_names=("explorer.exe",),
        category="system",
        safe_tier="standard",
    ),
    "spotify": AllowedApp(
        id="spotify",
        label="Spotify",
        executable="spotify.exe",
        args=(),
        process_names=("Spotify.exe",),
        category="media",
        safe_tier="standard",
    ),
}


def list_allowed_apps() -> list[dict[str, Any]]:
    """Return all allowlisted desktop applications."""
    return [
        {
            "id": item.id,
            "label": item.label,
            "executable": item.executable,
            "category": item.category,
            "safe_tier": item.safe_tier,
        }
        for item in SAFE_APP_ALLOWLIST.values()
    ]


def parse_configured_games(settings: Settings) -> dict[str, dict[str, str]]:
    """Parse configured games dictionary safely from settings."""
    raw = (settings.pc_configured_games_json or "{}").strip()
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        return {}
    if not isinstance(parsed, dict):
        return {}

    games: dict[str, dict[str, str]] = {}
    for key, val in parsed.items():
        game_id = str(key).strip().lower()
        if not game_id:
            continue
        if isinstance(val, str):
            games[game_id] = {"id": game_id, "name": str(key), "target": val.strip()}
        elif isinstance(val, dict):
            target = str(val.get("target") or val.get("path") or "").strip()
            name = str(val.get("name") or key).strip()
            if target:
                games[game_id] = {"id": game_id, "name": name, "target": target}
    return games


def open_app(app_id: str) -> dict[str, Any]:
    """Launch an allowlisted Windows application safely without shell=True."""
    normalized = app_id.strip().lower()
    app_def = SAFE_APP_ALLOWLIST.get(normalized)
    if app_def is None:
        raise JarvisError(
            f"Application '{app_id}' is not in the JARVIS allowlist.",
            status_code=403,
            error_code="PC_APP_NOT_ALLOWED",
            details={"allowed_apps": list(SAFE_APP_ALLOWLIST.keys())},
        )
    try:
        proc = subprocess.Popen([app_def.executable, *app_def.args], shell=False)
    except FileNotFoundError as exc:
        raise JarvisError(
            f"Executable '{app_def.executable}' could not be found on this PC.",
            status_code=404,
            error_code="PC_APP_NOT_FOUND",
        ) from exc
    except OSError as exc:
        raise JarvisError(
            f"Failed to launch '{app_def.label}': {exc}",
            status_code=500,
            error_code="PC_APP_LAUNCH_FAILED",
        ) from exc

    return {
        "app_id": app_def.id,
        "label": app_def.label,
        "executable": app_def.executable,
        "pid": proc.pid,
    }


def close_app(app_id: str) -> dict[str, Any]:
    """Terminate running instances of an allowlisted application (non-system apps only)."""
    normalized = app_id.strip().lower()
    app_def = SAFE_APP_ALLOWLIST.get(normalized)
    if app_def is None:
        raise JarvisError(
            f"Application '{app_id}' is not in the JARVIS allowlist.",
            status_code=403,
            error_code="PC_APP_NOT_ALLOWED",
        )
    if normalized == "explorer":
        raise JarvisError(
            "Refusing to terminate Windows Explorer shell for system stability.",
            status_code=403,
            error_code="PC_PROTECTED_PROCESS",
        )

    targets = {name.lower() for name in app_def.process_names}
    terminated: list[int] = []
    for proc in psutil.process_iter(attrs=["pid", "name"]):
        try:
            name = (proc.info.get("name") or "").lower()
            if name in targets:
                proc.terminate()
                terminated.append(int(proc.info["pid"]))
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
            continue

    return {
        "app_id": app_def.id,
        "label": app_def.label,
        "terminated_pids": terminated,
        "terminated_count": len(terminated),
    }


def open_website(url_or_domain: str, allowed_domains_csv: str) -> dict[str, Any]:
    """Open an allowlisted HTTPS website in the default browser."""
    raw = url_or_domain.strip()
    if not raw:
        raise JarvisError("Website URL cannot be empty.", status_code=400, error_code="PC_INVALID_URL")
    if "://" not in raw:
        raw = f"https://{raw}"
    parsed = urlparse(raw)
    if parsed.scheme.lower() != "https" or not parsed.hostname:
        raise JarvisError(
            "Only valid https:// websites are permitted.",
            status_code=403,
            error_code="PC_DOMAIN_NOT_ALLOWED",
        )

    host = parsed.hostname.lower().rstrip(".")
    allowed_domains = [
        item.strip().lower().lstrip(".")
        for item in allowed_domains_csv.split(",")
        if item.strip()
    ]
    if not any(host == dom or host.endswith(f".{dom}") for dom in allowed_domains):
        raise JarvisError(
            f"Domain '{host}' is not in PC_ALLOWED_DOMAINS.",
            status_code=403,
            error_code="PC_DOMAIN_NOT_ALLOWED",
            details={"allowed_domains": allowed_domains},
        )

    opened = webbrowser.open(raw, new=2)
    return {"url": raw, "hostname": host, "opened": bool(opened)}


def launch_configured_game(game_id: str, settings: Settings) -> dict[str, Any]:
    """Launch an explicitly configured game from PC_CONFIGURED_GAMES_JSON."""
    games = parse_configured_games(settings)
    normalized = game_id.strip().lower()
    game = games.get(normalized)
    if game is None:
        raise JarvisError(
            f"Game '{game_id}' is not configured in PC_CONFIGURED_GAMES_JSON.",
            status_code=404,
            error_code="PC_GAME_NOT_CONFIGURED",
            details={"configured_games": list(games.keys())},
        )

    target = game["target"]
    if re.fullmatch(r"steam://rungameid/\d+", target):
        webbrowser.open(target)
        return {"game_id": game["id"], "name": game["name"], "target": target, "method": "steam_uri"}

    exe_path = Path(target)
    if exe_path.suffix.lower() not in {".exe", ".lnk", ".url"} or not exe_path.is_file():
        raise JarvisError(
            f"Configured game target for '{game['name']}' is invalid or missing.",
            status_code=400,
            error_code="PC_INVALID_GAME_TARGET",
        )

    proc = subprocess.Popen([str(exe_path)], cwd=str(exe_path.parent), shell=False)
    return {"game_id": game["id"], "name": game["name"], "target": str(exe_path), "pid": proc.pid}


def list_open_windows() -> list[dict[str, Any]]:
    """Enumerate visible top-level Windows desktop windows using pywin32."""
    windows: list[dict[str, Any]] = []
    try:
        import win32gui  # type: ignore
        import win32process  # type: ignore

        def _enum_cb(hwnd: int, _ctx: Any) -> None:
            if not win32gui.IsWindowVisible(hwnd):
                return
            title = (win32gui.GetWindowText(hwnd) or "").strip()
            if not title:
                return
            _, pid = win32process.GetWindowThreadProcessId(hwnd)
            proc_name = ""
            try:
                proc_name = psutil.Process(pid).name()
            except Exception:
                proc_name = "unknown"
            windows.append(
                {
                    "hwnd": int(hwnd),
                    "title": title[:160],
                    "pid": int(pid),
                    "process_name": proc_name,
                }
            )

        win32gui.EnumWindows(_enum_cb, None)
        return windows[:40]
    except Exception:
        import pygetwindow as gw  # type: ignore

        for win in gw.getAllWindows():
            title = (getattr(win, "title", "") or "").strip()
            if title:
                windows.append(
                    {
                        "hwnd": int(getattr(win, "_hWnd", 0) or 0),
                        "title": title[:160],
                        "pid": 0,
                        "process_name": "window",
                    }
                )
        return windows[:40]


def switch_window(target: str) -> dict[str, Any]:
    """Bring a visible window matching HWND or title substring to the foreground."""
    query = target.strip()
    if not query:
        raise JarvisError("Window target cannot be empty.", status_code=400, error_code="PC_WINDOW_INVALID")

    windows = list_open_windows()
    matched = None
    if query.isdigit():
        hwnd_num = int(query)
        matched = next((w for w in windows if w["hwnd"] == hwnd_num), None)
    if matched is None:
        lowered = query.lower()
        matched = next((w for w in windows if lowered in w["title"].lower()), None)
    if matched is None:
        raise JarvisError(
            f"No open window matching '{target}' was found.",
            status_code=404,
            error_code="PC_WINDOW_NOT_FOUND",
        )

    try:
        import win32con  # type: ignore
        import win32gui  # type: ignore

        hwnd = matched["hwnd"]
        if win32gui.IsIconic(hwnd):
            win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
        win32gui.SetForegroundWindow(hwnd)
    except Exception as exc:
        raise JarvisError(
            f"Could not focus window '{matched['title']}': {exc}",
            status_code=500,
            error_code="PC_WINDOW_FOCUS_FAILED",
        ) from exc

    return matched
