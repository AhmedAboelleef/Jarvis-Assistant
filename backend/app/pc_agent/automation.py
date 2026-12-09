"""Safe Windows PC automation: volume control, predefined PowerShell, approved scripts, and screenshots."""

from __future__ import annotations

import ctypes
import subprocess
import sys
from datetime import datetime, timezone
from typing import Any

from app.core.config import Settings
from app.core.exceptions import JarvisError

VK_VOLUME_MUTE = 0xAD
VK_VOLUME_DOWN = 0xAE
VK_VOLUME_UP = 0xAF
KEYEVENTF_KEYUP = 0x0002

PREDEFINED_POWERSHELL_COMMANDS: dict[str, dict[str, str]] = {
    "system_uptime": {
        "label": "System Uptime",
        "description": "Report Windows boot duration in days, hours, minutes, and seconds.",
        "script": (
            "$u = (Get-Date) - (Get-CimInstance Win32_OperatingSystem).LastBootUpTime; "
            "[PSCustomObject]@{Days=$u.Days;Hours=$u.Hours;Minutes=$u.Minutes;Seconds=$u.Seconds} | ConvertTo-Json"
        ),
    },
    "top_cpu_processes": {
        "label": "Top CPU Processes",
        "description": "List top 8 processes ranked by cumulative CPU time.",
        "script": (
            "Get-Process | Sort-Object CPU -Descending | Select-Object -First 8 Name, Id, "
            "@{Name='CPU_Sec';Expression={[math]::Round($_.CPU,2)}}, "
            "@{Name='RAM_MB';Expression={[math]::Round($_.WorkingSet64/1MB,1)}} | ConvertTo-Json"
        ),
    },
    "network_adapters": {
        "label": "Network Adapters",
        "description": "Inspect physical and virtual Windows network adapter link status.",
        "script": "Get-NetAdapter | Select-Object Name, Status, LinkSpeed | ConvertTo-Json",
    },
    "disk_health": {
        "label": "Volume Health",
        "description": "Inspect mounted Windows volumes, health status, and remaining capacity.",
        "script": (
            "Get-Volume | Where-Object {$_.DriveLetter} | Select-Object DriveLetter, FileSystemLabel, "
            "HealthStatus, @{Name='FreeGB';Expression={[math]::Round($_.SizeRemaining/1GB,2)}}, "
            "@{Name='TotalGB';Expression={[math]::Round($_.Size/1GB,2)}} | ConvertTo-Json"
        ),
    },
    "windows_version": {
        "label": "Windows OS Build",
        "description": "Report Windows edition, version, build number, and architecture.",
        "script": "Get-CimInstance Win32_OperatingSystem | Select-Object Caption, Version, BuildNumber, OSArchitecture | ConvertTo-Json",
    },
}


def list_predefined_powershell() -> list[dict[str, str]]:
    """Return predefined PowerShell commands (never executes arbitrary strings)."""
    return [
        {
            "id": cmd_id,
            "label": info["label"],
            "description": info["description"],
        }
        for cmd_id, info in PREDEFINED_POWERSHELL_COMMANDS.items()
    ]


def control_volume(action: str, steps: int = 2) -> dict[str, Any]:
    """Adjust or mute Windows master audio via Win32 virtual media keys."""
    normalized = action.strip().lower()
    if normalized not in {"mute", "up", "down"}:
        raise JarvisError(
            f"Unsupported volume action '{action}'. Use 'up', 'down', or 'mute'.",
            status_code=400,
            error_code="PC_INVALID_VOLUME_ACTION",
        )

    bounded_steps = max(1, min(int(steps), 10))
    vk_code = {
        "mute": VK_VOLUME_MUTE,
        "up": VK_VOLUME_UP,
        "down": VK_VOLUME_DOWN,
    }[normalized]
    presses = 1 if normalized == "mute" else bounded_steps

    try:
        user32 = ctypes.windll.user32
        for _ in range(presses):
            user32.keybd_event(vk_code, 0, 0, 0)
            user32.keybd_event(vk_code, 0, KEYEVENTF_KEYUP, 0)
    except Exception as exc:
        raise JarvisError(
            f"Failed to send Windows volume control event: {exc}",
            status_code=500,
            error_code="PC_VOLUME_CONTROL_FAILED",
        ) from exc

    return {"action": normalized, "presses": presses}


def run_predefined_powershell(command_id: str, active_procs: set[subprocess.Popen[str]]) -> dict[str, Any]:
    """Execute a strictly predefined PowerShell diagnostic command (no arbitrary strings)."""
    normalized = command_id.strip().lower()
    entry = PREDEFINED_POWERSHELL_COMMANDS.get(normalized)
    if entry is None:
        raise JarvisError(
            f"Predefined PowerShell command '{command_id}' is not allowlisted.",
            status_code=403,
            error_code="PC_POWERSHELL_NOT_ALLOWED",
            details={"allowed_commands": list(PREDEFINED_POWERSHELL_COMMANDS.keys())},
        )

    proc = subprocess.Popen(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", entry["script"]],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        shell=False,
    )
    active_procs.add(proc)
    try:
        stdout, stderr = proc.communicate(timeout=12)
    except subprocess.TimeoutExpired as exc:
        proc.kill()
        raise JarvisError(
            f"Predefined PowerShell command '{normalized}' timed out.",
            status_code=504,
            error_code="PC_POWERSHELL_TIMEOUT",
        ) from exc
    finally:
        active_procs.discard(proc)

    return {
        "command_id": normalized,
        "label": entry["label"],
        "returncode": proc.returncode,
        "stdout": stdout.strip()[:8000],
        "stderr": stderr.strip()[:2000],
    }


def list_approved_scripts(settings: Settings) -> list[dict[str, str]]:
    """List approved .py and .ps1 scripts inside PC_APPROVED_SCRIPTS_DIR."""
    scripts_dir = settings.resolve_project_path(settings.pc_approved_scripts_dir)
    if not scripts_dir.exists():
        return []
    items: list[dict[str, str]] = []
    for path in sorted(scripts_dir.iterdir()):
        if path.is_file() and path.suffix.lower() in {".py", ".ps1"}:
            items.append(
                {
                    "name": path.name,
                    "extension": path.suffix.lower(),
                    "path": str(path),
                }
            )
    return items


def run_approved_script(
    script_name: str,
    settings: Settings,
    active_procs: set[subprocess.Popen[str]],
) -> dict[str, Any]:
    """Run an approved script located directly inside PC_APPROVED_SCRIPTS_DIR."""
    cleaned = script_name.strip()
    if not cleaned or "/" in cleaned or "\\" in cleaned or ".." in cleaned:
        raise JarvisError("Invalid script name.", status_code=400, error_code="PC_INVALID_SCRIPT_NAME")

    scripts_dir = settings.resolve_project_path(settings.pc_approved_scripts_dir)
    target = (scripts_dir / cleaned).resolve()
    if target.parent != scripts_dir or not target.is_file() or target.suffix.lower() not in {".py", ".ps1"}:
        raise JarvisError(
            f"Script '{script_name}' is not in the approved scripts directory.",
            status_code=403,
            error_code="PC_SCRIPT_NOT_APPROVED",
        )

    argv = (
        [sys.executable, str(target)]
        if target.suffix.lower() == ".py"
        else ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(target)]
    )

    proc = subprocess.Popen(
        argv,
        cwd=str(scripts_dir),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        shell=False,
    )
    active_procs.add(proc)
    try:
        stdout, stderr = proc.communicate(timeout=15)
    except subprocess.TimeoutExpired as exc:
        proc.kill()
        raise JarvisError(
            f"Approved script '{cleaned}' timed out.",
            status_code=504,
            error_code="PC_SCRIPT_TIMEOUT",
        ) from exc
    finally:
        active_procs.discard(proc)

    return {
        "script_name": target.name,
        "returncode": proc.returncode,
        "stdout": stdout.strip()[:8000],
        "stderr": stderr.strip()[:2000],
    }


def take_screenshot(settings: Settings) -> dict[str, Any]:
    """Capture an authorized Windows desktop screenshot into PC_SCREENSHOTS_DIR."""
    import pyautogui  # type: ignore

    shots_dir = settings.resolve_project_path(settings.pc_screenshots_dir)
    shots_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    out_path = shots_dir / f"jarvis_capture_{stamp}.png"

    image = pyautogui.screenshot()
    image.save(str(out_path))
    return {
        "path": str(out_path),
        "filename": out_path.name,
        "width": image.width,
        "height": image.height,
        "size_bytes": out_path.stat().st_size,
    }
