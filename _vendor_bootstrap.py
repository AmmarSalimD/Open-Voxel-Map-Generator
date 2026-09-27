"""Offline fallback loader for the Python wheels bundled with OVMG.

Blender normally exposes extension wheels automatically.  Some portable
installations can retain a stale extension-wheel environment after an update,
leaving packages such as Shapely unavailable even though their wheels are in
the installed extension.  This module provides a deterministic, offline
fallback without invoking pip or modifying Blender's Python installation.
"""

from __future__ import annotations

import importlib
import importlib.util
import os
from pathlib import Path
import shutil
import sys
import tempfile
import zipfile

_CACHE_VERSION = "2.0.5-cp313-win64"
_DLL_HANDLES: list[object] = []


def _missing_required_modules() -> tuple[str, ...]:
    return tuple(
        name for name in ("shapely", "pyarrow")
        if importlib.util.find_spec(name) is None
    )


def _cache_root() -> Path:
    base = os.environ.get("LOCALAPPDATA")
    if base:
        return Path(base) / "OpenVoxelMapGenerator" / "python" / _CACHE_VERSION
    return Path(tempfile.gettempdir()) / "OpenVoxelMapGenerator" / _CACHE_VERSION


def _wheel_files() -> tuple[Path, ...]:
    wheel_dir = Path(__file__).resolve().parent / "wheels"
    return tuple(sorted(wheel_dir.glob("*.whl")))


def _cache_is_complete(target: Path, wheels: tuple[Path, ...]) -> bool:
    marker = target / ".complete"
    if not marker.is_file():
        return False
    expected = "\n".join(f"{wheel.name}:{wheel.stat().st_size}" for wheel in wheels)
    try:
        return marker.read_text(encoding="utf-8") == expected
    except OSError:
        return False


def _extract_wheels(target: Path, wheels: tuple[Path, ...]) -> None:
    if not wheels:
        raise RuntimeError("OVMG bundled wheel directory is empty.")
    target.parent.mkdir(parents=True, exist_ok=True)
    staging = target.with_name(f"{target.name}.staging-{os.getpid()}")
    if staging.exists():
        shutil.rmtree(staging)
    staging.mkdir(parents=True)
    try:
        for wheel in wheels:
            with zipfile.ZipFile(wheel) as archive:
                archive.extractall(staging)
        marker_text = "\n".join(
            f"{wheel.name}:{wheel.stat().st_size}" for wheel in wheels
        )
        (staging / ".complete").write_text(marker_text, encoding="utf-8")
        if target.exists():
            shutil.rmtree(target)
        staging.replace(target)
    except Exception:
        if staging.exists():
            shutil.rmtree(staging)
        raise


def _activate(target: Path) -> None:
    target_text = str(target)
    if target_text not in sys.path:
        sys.path.insert(0, target_text)
    if os.name == "nt" and hasattr(os, "add_dll_directory"):
        dll_dirs = [target, *sorted(target.glob("*.libs"))]
        for dll_dir in dll_dirs:
            if dll_dir.is_dir():
                try:
                    _DLL_HANDLES.append(os.add_dll_directory(str(dll_dir)))
                except OSError:
                    pass
    importlib.invalidate_caches()


def ensure_bundled_dependencies() -> tuple[str, ...]:
    """Expose bundled wheels when Blender's extension wheel loader did not.

    Returns the module names that originally required the fallback.  Raises a
    concise RuntimeError only when the offline recovery itself cannot restore
    all required modules.
    """
    missing = _missing_required_modules()
    if not missing:
        return ()
    wheels = _wheel_files()
    target = _cache_root()
    if not _cache_is_complete(target, wheels):
        _extract_wheels(target, wheels)
    _activate(target)
    still_missing = _missing_required_modules()
    if still_missing:
        names = ", ".join(still_missing)
        raise RuntimeError(
            f"OVMG could not activate bundled Python dependencies: {names}. "
            f"Reinstall the extension ZIP. Fallback cache: {target}"
        )
    return missing
