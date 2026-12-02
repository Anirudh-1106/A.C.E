"""Filesystem scope guard.

ACE may only touch folders the user explicitly granted. Every path coming from
the model goes through :func:`resolve_in_scope`, which defends against:

* ``..`` traversal and relative tricks (paths are fully resolved first)
* symlink / junction escapes (``Path.resolve`` follows links, then the check)
* NTFS alternate data streams (``file.txt:secret``)
* device and UNC paths (``\\\\?\\``, ``\\\\.\\``, ``\\\\server\\share``)
* reserved device names (CON, NUL, COM1, …)
* the ACE data directory itself (database, tokens, models)

Granting is also restricted: drive roots, the whole user profile and system
locations can never be granted.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

from app.core.errors import ValidationFailed

_RESERVED = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))}
_DRIVE = re.compile(r"^[A-Za-z]:\\?$")


class ScopeError(ValidationFailed):
    code = "out_of_scope"


def _system_dirs() -> list[Path]:
    env = os.environ
    candidates = [
        env.get("SystemRoot", r"C:\Windows"),
        env.get("ProgramFiles", r"C:\Program Files"),
        env.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),
        env.get("ProgramData", r"C:\ProgramData"),
        env.get("APPDATA", ""),
        env.get("LOCALAPPDATA", ""),
    ]
    return [Path(c).resolve() for c in candidates if c]


def _is_within(child: Path, parent: Path) -> bool:
    try:
        child.relative_to(parent)
        return True
    except ValueError:
        return False


def check_raw(path_str: str) -> None:
    """Reject dangerous path syntax before touching the filesystem."""
    if not path_str or len(path_str) > 1024:
        raise ScopeError("Invalid path")
    if "\x00" in path_str:
        raise ScopeError("Invalid path")
    norm = path_str.replace("/", "\\")
    if norm.startswith("\\\\"):
        raise ScopeError("Network and device paths are not allowed")
    # A ':' is only valid as the drive separator (C:\...). Anything else is an ADS.
    colon_free = norm[2:] if re.match(r"^[A-Za-z]:", norm) else norm
    if ":" in colon_free:
        raise ScopeError("Alternate data streams are not allowed")
    for part in norm.split("\\"):
        stem = part.split(".")[0].strip().lower()
        if stem in _RESERVED:
            raise ScopeError(f"Reserved device name '{part}' is not allowed")


def validate_grant(path_str: str, protected: list[Path], blocked: list[Path] | None = None) -> Path:
    """Validate a folder the user wants to grant. ``blocked`` defaults to the system locations."""
    check_raw(path_str)
    p = Path(path_str).expanduser()
    if not p.is_absolute():
        raise ScopeError("Grant an absolute folder path")
    p = p.resolve()
    if not p.is_dir():
        raise ScopeError(f"Folder does not exist: {p}")
    if _DRIVE.match(str(p)) or p.parent == p:
        raise ScopeError("A whole drive cannot be granted. Choose a specific folder.")
    home = Path.home().resolve()
    if blocked is None and p == home:
        raise ScopeError("The whole user profile cannot be granted. Choose a folder inside it.")
    for d in _system_dirs() if blocked is None else blocked:
        if p == d or _is_within(p, d) or _is_within(d, p):
            raise ScopeError(f"System location cannot be granted: {p}")
    for d in protected:
        if p == d or _is_within(p, d) or _is_within(d, p):
            raise ScopeError("ACE's own data folder cannot be granted")
    return p


def resolve_in_scope(path_str: str, roots: list[Path], protected: list[Path], *, must_exist: bool = False) -> Path:
    """Resolve a model-supplied path and verify it lies inside a granted root."""
    if not roots:
        raise ScopeError("No folders are granted to ACE yet. Grant one in System → Files.")
    check_raw(path_str)
    raw = Path(path_str).expanduser()
    if not raw.is_absolute():
        # Relative paths are relative to the first granted root.
        raw = roots[0] / raw
    p = raw.resolve()  # follows symlinks/junctions, collapses ".."
    if must_exist and not p.exists():
        raise ScopeError(f"Not found: {p}")
    for d in protected:
        if p == d or _is_within(p, d):
            raise ScopeError("ACE's own data cannot be accessed through file tools")
    if not any(p == r or _is_within(p, r) for r in roots):
        raise ScopeError(f"'{p}' is outside the folders granted to ACE")
    return p
