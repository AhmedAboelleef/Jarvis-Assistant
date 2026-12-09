"""Convenience runner for starting the FastAPI backend using .env configuration."""

import sys
from pathlib import Path

import uvicorn

BACKEND_DIR = Path(__file__).resolve().parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import get_settings  # noqa: E402


def main() -> None:
    settings = get_settings()
    uvicorn.run(
        "app.main:app",
        host=settings.backend_host,
        port=settings.backend_port,
        reload=settings.debug,
        reload_dirs=[str(BACKEND_DIR / "app")] if settings.debug else None,
        app_dir=str(BACKEND_DIR),
    )


if __name__ == "__main__":
    main()
