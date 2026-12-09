"""Sandboxed file and folder management for the Windows PC Agent."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Optional

from app.core.config import PROJECT_ROOT, Settings
from app.core.exceptions import JarvisError

ALLOWED_TEXT_EXTENSIONS = {
    ".txt",
    ".md",
    ".json",
    ".csv",
    ".log",
    ".py",
    ".ts",
    ".tsx",
    ".yaml",
    ".yml",
    ".ini",
    ".toml",
}

BLOCKED_FILENAMES = {".env", ".env.local", ".env.production", "id_rsa", "id_ed25519"}
BLOCKED_EXTENSIONS = {".pem", ".key", ".pfx", ".p12", ".db", ".sqlite", ".sqlite3", ".kdbx"}
SKIP_DIR_NAMES = {".git", "node_modules", ".venv", "__pycache__", ".pytest_cache", "dist"}


def get_allowed_roots(settings: Settings) -> list[Path]:
    """Resolve sandboxed base directories permitted for file operations."""
    candidates: list[Path] = [
        (PROJECT_ROOT / "data").resolve(),
        (PROJECT_ROOT / "scripts").resolve(),
        (Path.home() / "Documents").resolve(),
        (Path.home() / "Desktop").resolve(),
    ]
    for raw in settings.pc_allowed_dirs.split(","):
        cleaned = raw.strip()
        if cleaned:
            candidates.append(settings.resolve_project_path(cleaned))

    unique: list[Path] = []
    seen: set[str] = set()
    for path in candidates:
        key = str(path).lower()
        if key not in seen:
            seen.add(key)
            unique.append(path)
    return unique


def _resolve_sandboxed_path(raw_path: str, settings: Settings) -> Path:
    """Resolve a path and ensure it falls within an allowlisted root directory."""
    if not raw_path.strip():
        raise JarvisError("Path cannot be empty.", status_code=400, error_code="PC_PATH_EMPTY")
    candidate = settings.resolve_project_path(raw_path.strip())
    roots = get_allowed_roots(settings)
    if not any(candidate == root or root in candidate.parents for root in roots):
        raise JarvisError(
            "Access denied: path is outside PC Agent allowed directories.",
            status_code=403,
            error_code="PC_PATH_FORBIDDEN",
            details={"allowed_roots": [str(r) for r in roots]},
        )
    return candidate


def _assert_not_sensitive_file(path: Path) -> None:
    """Block access to credential, secret, key, or database files."""
    name_lower = path.name.lower()
    if (
        name_lower in BLOCKED_FILENAMES
        or name_lower.startswith(".env.")
        or path.suffix.lower() in BLOCKED_EXTENSIONS
        or any(token in name_lower for token in ("secret", "credential", "private_key", "token"))
    ):
        raise JarvisError(
            "Access denied: protected credential or database files cannot be accessed.",
            status_code=403,
            error_code="PC_PROTECTED_FILE",
        )


def search_paths(
    query: str,
    settings: Settings,
    *,
    kind: str = "all",
    directory: Optional[str] = None,
    limit: int = 30,
) -> list[dict[str, Any]]:
    """Search files or folders inside allowlisted directories."""
    needle = query.strip().lower()
    if not needle:
        raise JarvisError("Search query cannot be empty.", status_code=400, error_code="PC_SEARCH_EMPTY")

    search_roots = (
        [_resolve_sandboxed_path(directory, settings)]
        if directory and directory.strip()
        else [root for root in get_allowed_roots(settings) if root.exists()]
    )

    results: list[dict[str, Any]] = []
    capped = max(1, min(limit, 80))
    scanned = 0
    max_scan = 4000

    for root in search_roots:
        if not root.exists():
            continue
        for current_root, dirs, files in os.walk(root):
            dirs[:] = [d for d in dirs if d not in SKIP_DIR_NAMES and not d.startswith(".git")]
            current_path = Path(current_root)

            if kind in {"all", "folder", "folders", "dir"}:
                for dname in dirs:
                    if needle in dname.lower():
                        folder_path = current_path / dname
                        results.append({"name": dname, "path": str(folder_path), "type": "folder"})
                        if len(results) >= capped:
                            return results

            if kind in {"all", "file", "files"}:
                for fname in files:
                    scanned += 1
                    if scanned > max_scan:
                        return results
                    if needle in fname.lower():
                        file_path = current_path / fname
                        results.append(
                            {
                                "name": fname,
                                "path": str(file_path),
                                "type": "file",
                                "extension": file_path.suffix.lower(),
                            }
                        )
                        if len(results) >= capped:
                            return results
    return results


def create_folder(raw_path: str, settings: Settings) -> dict[str, Any]:
    """Create a folder inside an allowlisted directory."""
    target = _resolve_sandboxed_path(raw_path, settings)
    target.mkdir(parents=True, exist_ok=True)
    return {"path": str(target), "created": True}


def read_document(raw_path: str, settings: Settings, max_chars: int = 12000) -> dict[str, Any]:
    """Read a supported plain-text/code/config document inside allowlisted directories."""
    target = _resolve_sandboxed_path(raw_path, settings)
    _assert_not_sensitive_file(target)

    if not target.is_file():
        raise JarvisError(f"File not found: {target}", status_code=404, error_code="PC_FILE_NOT_FOUND")
    if target.suffix.lower() not in ALLOWED_TEXT_EXTENSIONS:
        raise JarvisError(
            f"Unsupported document extension '{target.suffix}'.",
            status_code=403,
            error_code="PC_UNSUPPORTED_FILE_TYPE",
            details={"supported_extensions": sorted(ALLOWED_TEXT_EXTENSIONS)},
        )
    size_bytes = target.stat().st_size
    if size_bytes > 2 * 1024 * 1024:
        raise JarvisError(
            "File exceeds the 2 MB read limit.",
            status_code=413,
            error_code="PC_FILE_TOO_LARGE",
        )

    content = target.read_text(encoding="utf-8", errors="replace")
    truncated = len(content) > max_chars
    return {
        "path": str(target),
        "name": target.name,
        "size_bytes": size_bytes,
        "truncated": truncated,
        "content": content[:max_chars],
    }


def rename_file(raw_path: str, new_name: str, settings: Settings) -> dict[str, Any]:
    """Rename a regular file inside the same allowlisted directory."""
    source = _resolve_sandboxed_path(raw_path, settings)
    _assert_not_sensitive_file(source)
    if not source.is_file():
        raise JarvisError(f"File not found: {source}", status_code=404, error_code="PC_FILE_NOT_FOUND")

    cleaned_name = new_name.strip()
    if not cleaned_name or "/" in cleaned_name or "\\" in cleaned_name or ".." in cleaned_name:
        raise JarvisError(
            "New file name must be a plain filename without directory separators.",
            status_code=400,
            error_code="PC_INVALID_FILENAME",
        )

    destination = source.with_name(cleaned_name)
    _assert_not_sensitive_file(destination)
    if destination.exists():
        raise JarvisError(
            f"Target file '{destination.name}' already exists.",
            status_code=409,
            error_code="PC_FILE_EXISTS",
        )

    source.rename(destination)
    return {"old_path": str(source), "new_path": str(destination)}


def delete_file(raw_path: str, settings: Settings) -> dict[str, Any]:
    """Delete a regular file inside allowlisted directories (must be explicitly confirmed first)."""
    target = _resolve_sandboxed_path(raw_path, settings)
    _assert_not_sensitive_file(target)
    if not target.exists():
        raise JarvisError(f"File not found: {target}", status_code=404, error_code="PC_FILE_NOT_FOUND")
    if not target.is_file():
        raise JarvisError(
            "Deleting directories is not permitted via PC Agent.",
            status_code=403,
            error_code="PC_DIR_DELETE_FORBIDDEN",
        )

    target.unlink()
    return {"deleted_path": str(target), "deleted": True}
