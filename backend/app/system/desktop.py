"""Windows desktop control: applications, windows and keyboard input.

* Apps are launched only from an index of Start Menu shortcuts plus a few built-in
  Windows tools, through ShellExecute (``os.startfile``). There is never a shell
  command string. Shells, interpreters, installers, uninstallers and registry or
  policy editors are excluded outright, so ACE cannot launch them.
* Window and keyboard control use user32 through ctypes. Typing always targets a
  specific window that is focused immediately before input, and the tool layer
  requires approval for it.
"""

from __future__ import annotations

import ctypes
import difflib
import os
import re
import sys
import time
from ctypes import wintypes
from dataclasses import dataclass
from pathlib import Path

IS_WINDOWS = sys.platform == "win32"

# Never launchable by ACE, whatever the user or model asks.
BLOCKED_APP = re.compile(
    r"(uninstall|setup|install|update|repair|regedit|registry|cmd\b|command prompt|powershell|terminal|windows\s*terminal|"
    r"\bwsl\b|bash|ubuntu|python|node\.?js|\bnode\b|ollama|git\b|git bash|policy|gpedit|services|task scheduler|"
    r"computer management|disk management|diskpart|format|recovery|reset|mmc|hyper-v|virtualbox|vmware|developer command)",
    re.IGNORECASE,
)

BUILTIN_APPS = {
    "Notepad": "notepad.exe",
    "Calculator": "calc.exe",
    "Paint": "mspaint.exe",
    "File Explorer": "explorer.exe",
    "Snipping Tool": "SnippingTool.exe",
    "Settings": "ms-settings:",
    "Task Manager": "taskmgr.exe",
}


@dataclass
class AppEntry:
    name: str
    target: str  # .lnk path, exe name or URI


class AppIndex:
    def __init__(self) -> None:
        self.apps: dict[str, AppEntry] = {}
        self.built_at = 0.0

    def _menus(self) -> list[Path]:
        dirs = [
            Path(os.environ.get("ProgramData", r"C:\ProgramData")) / "Microsoft/Windows/Start Menu/Programs",
            Path(os.environ.get("APPDATA", "")) / "Microsoft/Windows/Start Menu/Programs",
        ]
        return [d for d in dirs if d.is_dir()]

    def refresh(self) -> None:
        apps: dict[str, AppEntry] = {}
        for name, target in BUILTIN_APPS.items():
            apps[name.lower()] = AppEntry(name, target)
        for base in self._menus():
            for p in base.rglob("*"):
                if p.suffix.lower() not in (".lnk", ".url", ".appref-ms"):
                    continue
                name = p.stem
                if BLOCKED_APP.search(name) or BLOCKED_APP.search(p.parent.name if p.parent != base else ""):
                    continue
                apps.setdefault(name.lower(), AppEntry(name, str(p)))
        self.apps = apps
        self.built_at = time.monotonic()

    def ensure(self) -> None:
        if not self.apps or time.monotonic() - self.built_at > 600:
            self.refresh()

    def find(self, query: str) -> tuple[AppEntry | None, list[str]]:
        """Return (match, suggestions). Never returns a blocked app."""
        self.ensure()
        q = query.strip().lower().removesuffix(".exe")
        if not q or BLOCKED_APP.search(q):
            return None, []
        if q in self.apps:
            return self.apps[q], []
        starts = [a for k, a in self.apps.items() if k.startswith(q)]
        if len(starts) == 1:
            return starts[0], []
        contains = [a for k, a in self.apps.items() if q in k]
        if len(contains) == 1:
            return contains[0], []
        pool = starts or contains
        if pool:
            return None, sorted({a.name for a in pool})[:8]
        close = difflib.get_close_matches(q, list(self.apps), n=5, cutoff=0.6)
        if len(close) == 1:
            return self.apps[close[0]], []
        return None, [self.apps[c].name for c in close]

    def names(self) -> list[str]:
        self.ensure()
        return sorted(a.name for a in self.apps.values())


def launch(entry: AppEntry) -> None:
    os.startfile(entry.target)  # ShellExecute, no shell string interpretation  # noqa: S606


# ------------------------------------------------------------------ windows (user32)
if IS_WINDOWS:
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    EnumWindowsProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    user32.EnumWindows.argtypes = [EnumWindowsProc, wintypes.LPARAM]
    user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.GetWindow.argtypes = [wintypes.HWND, wintypes.UINT]
    user32.GetWindow.restype = wintypes.HWND
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.IsIconic.argtypes = [wintypes.HWND]
    user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    user32.IsWindow.argtypes = [wintypes.HWND]
    user32.IsHungAppWindow.argtypes = [wintypes.HWND]
    user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]

WM_CLOSE = 0x0010
GW_OWNER = 4
SW_RESTORE = 9


@dataclass
class WindowInfo:
    hwnd: int
    title: str


def list_windows() -> list[WindowInfo]:
    if not IS_WINDOWS:
        return []
    out: list[WindowInfo] = []

    def cb(hwnd, _lp):
        if user32.IsWindowVisible(hwnd) and not user32.GetWindow(hwnd, GW_OWNER):
            cls = ctypes.create_unicode_buffer(64)
            user32.GetClassNameW(hwnd, cls, 64)
            if cls.value == "Ghost":  # stand-in drawn by Windows for a hung app; never the real window
                return True
            n = user32.GetWindowTextLengthW(hwnd)
            if n:
                buf = ctypes.create_unicode_buffer(n + 1)
                user32.GetWindowTextW(hwnd, buf, n + 1)
                title = buf.value.strip()
                if title and title not in ("Program Manager", "Windows Input Experience"):
                    out.append(WindowInfo(int(hwnd), title))
        return True

    user32.EnumWindows(EnumWindowsProc(cb), 0)
    return out


def find_window(title: str) -> tuple[WindowInfo | None, list[str]]:
    wins = list_windows()
    q = title.strip().lower()
    exact = [w for w in wins if w.title.lower() == q]
    if exact:
        return exact[0], []
    part = [w for w in wins if q in w.title.lower()]
    if len(part) == 1:
        return part[0], []
    return None, [w.title for w in (part or wins)][:10]


def is_responding(w: WindowInfo) -> bool:
    return bool(IS_WINDOWS and user32.IsWindow(w.hwnd) and not user32.IsHungAppWindow(w.hwnd))


def wait_responsive(w: WindowInfo, timeout_s: float = 15.0) -> bool:
    """Apps that are still starting (or busy) don't process input; wait for them."""
    end = time.monotonic() + timeout_s
    while time.monotonic() < end:
        if is_responding(w):
            return True
        time.sleep(0.2)
    return False


def focus_window(w: WindowInfo) -> bool:
    if not IS_WINDOWS:
        return False
    if user32.IsIconic(w.hwnd):
        user32.ShowWindow(w.hwnd, SW_RESTORE)
    # Windows only lets the foreground process change focus. A harmless ALT tap
    # satisfies the foreground-lock rule for automation.
    _key(0x12, False)
    _key(0x12, True)
    user32.SetForegroundWindow(w.hwnd)
    time.sleep(0.15)
    return int(user32.GetForegroundWindow() or 0) == w.hwnd


def foreground_title() -> str:
    if not IS_WINDOWS:
        return ""
    hwnd = user32.GetForegroundWindow()
    n = user32.GetWindowTextLengthW(hwnd)
    buf = ctypes.create_unicode_buffer(n + 1)
    user32.GetWindowTextW(hwnd, buf, n + 1)
    return buf.value


def close_window(w: WindowInfo, timeout_s: float = 8.0) -> bool:
    """Politely ask the window to close (like clicking X). The app may prompt to save.
    Returns True only once the window is verifiably gone."""
    if not IS_WINDOWS:
        return False
    user32.PostMessageW(w.hwnd, WM_CLOSE, 0, 0)
    # Modern apps (e.g. Windows 11 Notepad saving its session) can take a while,
    # much longer on a memory-starved machine.
    for _ in range(int(timeout_s * 10)):
        time.sleep(0.1)
        if not user32.IsWindow(w.hwnd) or not user32.IsWindowVisible(w.hwnd):
            return True
    return False


# ------------------------------------------------------------------ keyboard (SendInput)
if IS_WINDOWS:
    ULONG_PTR = ctypes.c_size_t

    class KEYBDINPUT(ctypes.Structure):
        _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                    ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]

    class MOUSEINPUT(ctypes.Structure):
        _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                    ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]

    class _U(ctypes.Union):
        _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT)]

    class INPUT(ctypes.Structure):
        _fields_ = [("type", wintypes.DWORD), ("u", _U)]

    user32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int]

KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004
VK = {
    "ctrl": 0x11, "control": 0x11, "shift": 0x10, "alt": 0x12, "win": 0x5B, "enter": 0x0D, "return": 0x0D,
    "tab": 0x09, "esc": 0x1B, "escape": 0x1B, "backspace": 0x08, "delete": 0x2E, "space": 0x20,
    "up": 0x26, "down": 0x28, "left": 0x25, "right": 0x27, "home": 0x24, "end": 0x23, "pageup": 0x21, "pagedown": 0x22,
    **{f"f{i}": 0x6F + i for i in range(1, 13)},
}
# Combos ACE may never send (system-level or destructive shortcuts).
BLOCKED_COMBOS = {frozenset({"ctrl", "alt", "delete"}), frozenset({"win", "l"}), frozenset({"win", "r"}),
                  frozenset({"win", "x"}), frozenset({"alt", "f4"}), frozenset({"shift", "delete"})}


def _key(vk: int, up: bool) -> None:
    if not IS_WINDOWS:
        return
    inp = INPUT(type=1)
    inp.u.ki = KEYBDINPUT(vk, 0, KEYEVENTF_KEYUP if up else 0, 0, 0)
    user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))


def type_text(text: str) -> None:
    if not IS_WINDOWS:
        raise RuntimeError("Keyboard control is only supported on Windows")
    for ch in text:
        if ch == "\n":
            _key(0x0D, False)
            _key(0x0D, True)
            continue
        data = ch.encode("utf-16-le")  # SendInput takes UTF-16 code units (surrogate pairs for emoji)
        for i in range(0, len(data), 2):
            unit = int.from_bytes(data[i : i + 2], "little")
            for up in (False, True):
                inp = INPUT(type=1)
                inp.u.ki = KEYBDINPUT(0, unit, KEYEVENTF_UNICODE | (KEYEVENTF_KEYUP if up else 0), 0, 0)
                user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))
        time.sleep(0.004)


def parse_combo(combo: str) -> list[int]:
    parts = [p.strip().lower() for p in re.split(r"[+\s]+", combo) if p.strip()]
    if not parts or len(parts) > 4:
        raise ValueError("Use a shortcut like 'ctrl+s'")
    if frozenset(parts) in BLOCKED_COMBOS:
        raise ValueError(f"The shortcut '{combo}' is not allowed")
    codes = []
    for p in parts:
        if p in VK:
            codes.append(VK[p])
        elif len(p) == 1 and p.isalnum():
            codes.append(ord(p.upper()))
        else:
            raise ValueError(f"Unknown key '{p}'")
    return codes


def press_combo(combo: str) -> None:
    codes = parse_combo(combo)
    for c in codes:
        _key(c, False)
    for c in reversed(codes):
        _key(c, True)
