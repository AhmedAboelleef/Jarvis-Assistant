"""Approved harmless diagnostic script for JARVIS Phase 7 PC Agent verification."""

from __future__ import annotations

import json
import platform
from datetime import datetime, timezone

import psutil


def main() -> None:
    vm = psutil.virtual_memory()
    payload = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "hostname": platform.node(),
        "os": platform.platform(),
        "cpu_percent": psutil.cpu_percent(interval=0.1),
        "ram_percent": vm.percent,
    }
    print(json.dumps(payload, indent=2))


if __name__ == "__main__":
    main()
