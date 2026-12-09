"""Real Windows system telemetry collection using psutil and nvidia-smi."""

from __future__ import annotations

import platform
import subprocess
from datetime import datetime, timezone
from typing import Any, Optional

import psutil


def _read_nvidia_gpu() -> dict[str, Any]:
    """Query NVIDIA GPU telemetry via nvidia-smi if present."""
    try:
        completed = subprocess.run(
            [
                "nvidia-smi",
                "--query-gpu=name,utilization.gpu,memory.used,memory.total,temperature.gpu",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            text=True,
            timeout=1.5,
            check=False,
        )
        if completed.returncode != 0 or not completed.stdout.strip():
            return {"available": False, "gpus": [], "message": "No NVIDIA GPU telemetry reported."}
        gpus: list[dict[str, Any]] = []
        for idx, line in enumerate(completed.stdout.strip().splitlines()):
            parts = [part.strip() for part in line.split(",")]
            if len(parts) < 5:
                continue
            name, util_s, mem_used_s, mem_total_s, temp_s = parts[:5]
            util = _safe_float(util_s)
            mem_used = _safe_float(mem_used_s)
            mem_total = _safe_float(mem_total_s)
            temp_c = _safe_float(temp_s)
            mem_percent = round((mem_used / mem_total) * 100.0, 1) if (mem_used is not None and mem_total) else None
            gpus.append(
                {
                    "index": idx,
                    "name": name,
                    "utilization_percent": util,
                    "memory_used_mb": mem_used,
                    "memory_total_mb": mem_total,
                    "memory_percent": mem_percent,
                    "temperature_c": temp_c,
                }
            )
        if not gpus:
            return {"available": False, "gpus": [], "message": "No NVIDIA GPU entries parsed."}
        primary = gpus[0]
        return {
            "available": True,
            "name": primary["name"],
            "utilization_percent": primary["utilization_percent"],
            "memory_used_mb": primary["memory_used_mb"],
            "memory_total_mb": primary["memory_total_mb"],
            "memory_percent": primary["memory_percent"],
            "temperature_c": primary["temperature_c"],
            "gpus": gpus,
        }
    except Exception as exc:
        return {"available": False, "gpus": [], "message": f"GPU telemetry unavailable: {exc}"}


def _safe_float(raw: str) -> Optional[float]:
    try:
        if raw.lower() in {"", "n/a", "[n/a]", "not supported"}:
            return None
        return round(float(raw), 1)
    except ValueError:
        return None


def _read_temperatures(gpu_info: dict[str, Any]) -> dict[str, Any]:
    """Read exposed hardware temperature sensors via psutil or GPU telemetry."""
    sensors: list[dict[str, Any]] = []
    sensors_fn = getattr(psutil, "sensors_temperatures", None)
    if callable(sensors_fn):
        try:
            readings = sensors_fn() or {}
            for chip, entries in readings.items():
                for item in entries:
                    if item.current is not None:
                        sensors.append(
                            {
                                "sensor": chip,
                                "label": item.label or chip,
                                "current_c": round(float(item.current), 1),
                                "high_c": round(float(item.high), 1) if item.high else None,
                            }
                        )
        except Exception:
            pass

    for gpu in gpu_info.get("gpus", []):
        if gpu.get("temperature_c") is not None:
            sensors.append(
                {
                    "sensor": "nvidia-smi",
                    "label": gpu.get("name") or f"GPU {gpu.get('index', 0)}",
                    "current_c": gpu["temperature_c"],
                    "high_c": None,
                }
            )

    return {
        "available": len(sensors) > 0,
        "sensors": sensors,
        "message": None if sensors else "Hardware thermal sensors are not exposed by OS/drivers.",
    }


def list_processes(limit: int = 15, sort_by: str = "cpu") -> list[dict[str, Any]]:
    """Return top running OS processes sorted by CPU or memory."""
    rows: list[dict[str, Any]] = []
    for proc in psutil.process_iter(attrs=["pid", "name", "status", "cpu_percent", "memory_info"]):
        try:
            info = proc.info
            mem_info = info.get("memory_info")
            mem_mb = round(mem_info.rss / (1024 * 1024), 1) if mem_info else 0.0
            rows.append(
                {
                    "pid": int(info["pid"]),
                    "name": str(info.get("name") or "unknown"),
                    "status": str(info.get("status") or "unknown"),
                    "cpu_percent": round(float(info.get("cpu_percent") or 0.0), 1),
                    "memory_mb": mem_mb,
                }
            )
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
            continue

    key_name = "memory_mb" if sort_by == "memory" else "cpu_percent"
    rows.sort(key=lambda item: (item[key_name], item["memory_mb"]), reverse=True)
    return rows[: max(1, min(limit, 50))]


def collect_telemetry(include_processes: bool = True, process_limit: int = 12) -> dict[str, Any]:
    """Collect real-time Windows hardware, disk, network, GPU, thermal, and process telemetry."""
    cpu_percent = round(float(psutil.cpu_percent(interval=0.1)), 1)
    freq = psutil.cpu_freq()
    vm = psutil.virtual_memory()

    disks: list[dict[str, Any]] = []
    for part in psutil.disk_partitions(all=False):
        try:
            usage = psutil.disk_usage(part.mountpoint)
            disks.append(
                {
                    "device": part.device,
                    "mountpoint": part.mountpoint,
                    "fstype": part.fstype,
                    "total_gb": round(usage.total / (1024**3), 2),
                    "used_gb": round(usage.used / (1024**3), 2),
                    "free_gb": round(usage.free / (1024**3), 2),
                    "percent": round(float(usage.percent), 1),
                }
            )
        except (PermissionError, OSError):
            continue

    net_io = psutil.net_io_counters()
    if_stats = psutil.net_if_stats()
    active_interfaces = [
        {
            "name": name,
            "is_up": bool(stats.isup),
            "speed_mbps": int(stats.speed),
        }
        for name, stats in if_stats.items()
        if stats.isup
    ][:8]

    gpu_info = _read_nvidia_gpu()
    temps_info = _read_temperatures(gpu_info)
    uptime_seconds = max(0, int(datetime.now(timezone.utc).timestamp() - psutil.boot_time()))

    return {
        "captured_at": datetime.now(timezone.utc).isoformat(),
        "hostname": platform.node(),
        "os": f"{platform.system()} {platform.release()}",
        "uptime_seconds": uptime_seconds,
        "cpu": {
            "percent": cpu_percent,
            "logical_cores": psutil.cpu_count(logical=True) or 0,
            "physical_cores": psutil.cpu_count(logical=False) or 0,
            "frequency_mhz": round(float(freq.current), 1) if freq else None,
        },
        "memory": {
            "percent": round(float(vm.percent), 1),
            "used_gb": round(vm.used / (1024**3), 2),
            "available_gb": round(vm.available / (1024**3), 2),
            "total_gb": round(vm.total / (1024**3), 2),
        },
        "gpu": gpu_info,
        "disks": disks,
        "network": {
            "connected": len(active_interfaces) > 0,
            "bytes_sent_mb": round(net_io.bytes_sent / (1024**2), 2) if net_io else 0.0,
            "bytes_recv_mb": round(net_io.bytes_recv / (1024**2), 2) if net_io else 0.0,
            "packets_sent": int(net_io.packets_sent) if net_io else 0,
            "packets_recv": int(net_io.packets_recv) if net_io else 0,
            "active_interfaces": active_interfaces,
        },
        "temperatures": temps_info,
        "processes": list_processes(limit=process_limit) if include_processes else [],
    }
