"""
Deterministic window manager for JARVIS (named windows, dual display).

Why this exists
---------------
The old minimize/maximize/close actions sent keyboard shortcuts
(Win+Down / Win+Up / Ctrl+W) to whatever window happened to be ACTIVE.
So "Microsoft Edge ko minimize kar do" shrank/closed the topmost window
on the main display instead of Edge, Win+Down first *restored* (shrank)
a maximized window instead of minimizing it, and Ctrl+W closed a tab,
not the window — multiple File Explorer windows could not be closed.

This module instead finds windows BY NAME (app alias, exe name or title)
and acts on exactly those HWNDs with Win32 calls:
  minimize  -> ShowWindow(SW_MINIMIZE)   true taskbar minimize
  maximize  -> ShowWindow(SW_MAXIMIZE)
  restore   -> ShowWindow(SW_RESTORE)
  close     -> PostMessage(WM_CLOSE)     graceful; never kills a process,
                                         so "Save changes?" dialogs still work
  focus     -> restore if minimized + SetForegroundWindow
  snap      -> SetWindowPos to a half of the display work area
  resize    -> SetWindowPos to a fraction (50% / 75% / full) of the work area

Scope rules (simple voice commands just work):
  minimize / maximize / restore / focus / snap / resize
      -> the most-recently-used matching window (topmost in Z-order),
         and the reply says how many matching windows exist.
  close -> ALL matching windows (e.g. every File Explorer window),
         unless scope="one" or an index is given.
  JARVIS's own window is never touched unless the user names "jarvis".

All Windows-only code is guarded; importing on Linux/macOS is safe and the
pure helpers (alias matching, scope selection, snap/resize geometry) are
unit-testable with fake windows/displays.
"""
from __future__ import annotations

import os
import platform
import re
import time
from dataclasses import dataclass, field

_IS_WINDOWS = platform.system() == "Windows"
try:
    from core.dpi import ensure_dpi_awareness as _ensure_dpi
    _ensure_dpi()
except Exception:
    try:
        from dpi import ensure_dpi_awareness as _ensure_dpi
        _ensure_dpi()
    except Exception:
        pass

# ── App aliases ──────────────────────────────────────────────────────────────
# canonical -> exe names (lowercase, no .exe) + words a user/model may say.
# Hindi/Hinglish spellings included ("folder wala", "browser wala"...).
APP_ALIASES: dict[str, dict] = {
    "microsoft edge": {"exe": {"msedge"},
                       "say": {"edge", "microsoft edge", "ms edge", "msedge"}},
    "google chrome":  {"exe": {"chrome"},
                       "say": {"chrome", "google chrome", "browser"}},
    "firefox":        {"exe": {"firefox"}, "say": {"firefox", "mozilla"}},
    "brave":          {"exe": {"brave"}, "say": {"brave"}},
    "file explorer":  {"exe": {"explorer"},
                       "say": {"explorer", "file explorer", "folder",
                               "folder wala", "folders", "my computer",
                               "this pc", "windows explorer", "saare folder",
                               "sab folder", "all folders"}},
    "photoshop":      {"exe": {"photoshop"}, "say": {"photoshop", "ps"}},
    "illustrator":    {"exe": {"illustrator"}, "say": {"illustrator", "ai"}},
    "vs code":        {"exe": {"code"},
                       "say": {"vs code", "vscode", "visual studio code",
                               "code editor"}},
    "notepad":        {"exe": {"notepad"}, "say": {"notepad"}},
    "settings":       {"exe": {"systemsettings", "applicationframehost"},
                       "say": {"settings", "windows settings", "setting"}},
    "whatsapp":       {"exe": {"whatsapp"}, "say": {"whatsapp"}},
    "telegram":       {"exe": {"telegram"}, "say": {"telegram"}},
    "spotify":        {"exe": {"spotify"}, "say": {"spotify"}},
    "vlc":            {"exe": {"vlc"}, "say": {"vlc", "vlc player"}},
    "word":           {"exe": {"winword"},
                       "say": {"word", "microsoft word", "ms word"}},
    "excel":          {"exe": {"excel"},
                       "say": {"excel", "microsoft excel", "ms excel"}},
    "powerpoint":     {"exe": {"powerpnt"},
                       "say": {"powerpoint", "power point", "ppt"}},
    "paint":          {"exe": {"mspaint", "paintapp", "paint"},
                       "say": {"paint", "ms paint"}},
    "calculator":     {"exe": {"calculatorapp", "calculator", "calc"},
                       "say": {"calculator", "calc"}},
    "task manager":   {"exe": {"taskmgr"},
                       "say": {"task manager", "taskmanager"}},
    "terminal":       {"exe": {"windowsterminal", "wt", "cmd", "powershell",
                               "conhost"},
                       "say": {"terminal", "cmd", "command prompt",
                               "powershell"}},
    "discord":        {"exe": {"discord"}, "say": {"discord"}},
    "zoom":           {"exe": {"zoom"}, "say": {"zoom"}},
    "blender":        {"exe": {"blender"}, "say": {"blender"}},
    "jarvis":         {"exe": {"python", "pythonw"},
                       "say": {"jarvis", "mark-liv", "mark liv", "tumhari window",
                               "apni window", "your window"}},
}

_ACTIVE_WORDS = {"", "active", "current", "foreground", "this window",
                 "is window", "ye window", "yeh window", "ye wali window",
                 "upar wali window", "samne wali window", "ee window", "ehi window",
                 "upar wala", "samne wala"}
_ALL_WORDS = {"all", "saare", "saari", "sab", "sare", "every", "both", "dono",
              "sabhe", "sabka", "jita ba", "jitna ba"}


@dataclass
class WindowInfo:
    hwnd: int
    title: str
    exe: str = ""                       # lowercase, no .exe
    rect: tuple = (0, 0, 0, 0)          # left, top, right, bottom (virtual)
    display_index: int | None = None
    minimized: bool = False
    maximized: bool = False
    z: int = 0                          # 0 = topmost (most recently used)

    @property
    def app_label(self) -> str:
        for name, spec in APP_ALIASES.items():
            if self.exe in spec["exe"]:
                return name.title()
        return self.exe or "app"

    def describe(self) -> str:
        state = "minimized" if self.minimized else (
            "maximized" if self.maximized else "normal")
        disp = f"Display {self.display_index}" if self.display_index else "?"
        return f"'{self.title}' ({self.app_label}, {disp}, {state})"


# ── Pure matching / selection (unit-testable) ────────────────────────────────

def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip().lower()
                  .replace("-", " ").replace("_", " "))


def canonical_app(query: str) -> str | None:
    """Map what the user said to a known app, or None."""
    q = _norm(query)
    if not q:
        return None
    # exact alias first, then alias contained in the query (longest wins so
    # "microsoft edge" beats "edge", "file explorer" beats "explorer")
    best, best_len = None, 0
    for name, spec in APP_ALIASES.items():
        for alias in spec["say"] | {name}:
            if q == alias:
                return name
            if len(alias) > 2 and alias in q and len(alias) > best_len:
                best, best_len = name, len(alias)
    return best


def _is_jarvis(win: WindowInfo) -> bool:
    t = win.title.lower()
    return ("jarvis" in t or "mark-liv" in t or "mark liv" in t)


def match_score(win: WindowInfo, query: str) -> int:
    """0 = no match. Higher = better. JARVIS itself only matches when named."""
    q = _norm(query)
    if not q or q in _ACTIVE_WORDS:
        return 0
    canon = canonical_app(q)
    if _is_jarvis(win) and canon != "jarvis":
        return 0
    if canon:
        spec = APP_ALIASES[canon]
        if canon == "jarvis" and not _is_jarvis(win):
            return 0   # other python.exe windows are not JARVIS
        if win.exe in spec["exe"]:
            # Settings shares ApplicationFrameHost with other UWP apps:
            # require the title to agree for that exe.
            if win.exe == "applicationframehost" and \
                    "settings" not in win.title.lower():
                return 0
            return 100
        if canon in win.title.lower():
            return 60
        return 0
    # Unknown app: match exe name or title words.
    if win.exe and (q == win.exe or q.replace(" ", "") == win.exe):
        return 90
    title = win.title.lower()
    if q == title:
        return 80
    if q in title:
        return 50
    words = [w for w in q.split() if len(w) > 2]
    if words and all(w in title for w in words):
        return 40
    return 0


def find_windows(query: str, windows: list[WindowInfo]) -> list[WindowInfo]:
    """Matching windows, most-recently-used (topmost Z) first."""
    scored = [(match_score(w, query), w) for w in windows]
    hits = [w for s, w in scored if s > 0]
    hits.sort(key=lambda w: w.z)
    return hits


def select_windows(query: str, windows: list[WindowInfo], action: str,
                   scope: str | None = None,
                   index: int | None = None) -> list[WindowInfo]:
    """Which matching windows an action applies to.

    close defaults to ALL matches; everything else to the MRU one.
    scope='all'/'saare' forces all, scope='one' forces one,
    index=N (1-based, MRU order) picks a specific window.
    """
    hits = find_windows(query, windows)
    if not hits:
        return []
    if index:
        i = int(index) - 1
        return [hits[i]] if 0 <= i < len(hits) else []
    s = _norm(scope or "")
    if not s and any(w in _norm(query).split() for w in _ALL_WORDS):
        s = "all"
    if s in _ALL_WORDS or (not s and action == "close"):
        return hits
    return hits[:1]


# ── Pure geometry (unit-testable) ────────────────────────────────────────────

def snap_rect(work: tuple, direction: str) -> tuple:
    """Half of a work area: left/right/top/bottom (aadha screen)."""
    left, top, right, bottom = work
    w, h = right - left, bottom - top
    d = _norm(direction)
    if d in ("left", "baayein", "bayein", "left half"):
        return (left, top, left + w // 2, bottom)
    if d in ("right", "daayein", "dayein", "right half"):
        return (left + w // 2, top, right, bottom)
    if d in ("top", "upar", "upper"):
        return (left, top, right, top + h // 2)
    if d in ("bottom", "neeche", "niche", "lower"):
        return (left, top + h // 2, right, bottom)
    return work


_FRACTION_WORDS = {
    "full": 1.0, "poora": 1.0, "pura": 1.0, "maximum": 1.0,
    "aadha": 0.5, "half": 0.5, "chhota": 0.5, "chota": 0.5, "small": 0.5,
    "bada": 0.75, "big": 0.75, "large": 0.75,
    "teen chauthai": 0.75, "three quarter": 0.75,
    "ek chauthai": 0.25, "quarter": 0.25,
}


def parse_fraction(value, default: float = 0.75) -> float:
    if value is None or value == "":
        return default
    if isinstance(value, (int, float)):
        f = float(value)
        return f / 100.0 if f > 1 else f
    text = _norm(str(value))
    m = re.search(r"(\d+(?:\.\d+)?)\s*%", text)
    if m:
        return float(m.group(1)) / 100.0
    for word, f in _FRACTION_WORDS.items():
        if word in text:
            return f
    m = re.search(r"0?\.\d+", text)
    return float(m.group(0)) if m else default


def resize_rect(work: tuple, fraction: float) -> tuple:
    """Window rect = fraction of the work area, centred in it."""
    left, top, right, bottom = work
    w, h = right - left, bottom - top
    f = max(0.15, min(1.0, fraction))
    nw, nh = int(w * f), int(h * f)
    nl, nt = left + (w - nw) // 2, top + (h - nh) // 2
    return (nl, nt, nl + nw, nt + nh)


# ── Windows enumeration ──────────────────────────────────────────────────────

def _exe_for_hwnd(hwnd) -> str:
    try:
        import win32process
        _tid, pid = win32process.GetWindowThreadProcessId(hwnd)
    except Exception:
        return ""
    try:
        import psutil
        name = psutil.Process(pid).name()
    except Exception:
        try:
            import win32api
            import win32con
            handle = win32api.OpenProcess(
                win32con.PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
            try:
                name = os.path.basename(
                    win32process.GetModuleFileNameEx(handle, 0))
            finally:
                win32api.CloseHandle(handle)
        except Exception:
            return ""
    return name.lower().removesuffix(".exe")


def enumerate_windows() -> list[WindowInfo]:
    """Visible top-level windows with titles, topmost (MRU) first."""
    if not _IS_WINDOWS:
        return []
    try:
        import win32con
        import win32gui
    except ImportError:
        return []
    from core.displays import display_for_rect, list_displays
    displays = list_displays()
    out: list[WindowInfo] = []

    def _cb(hwnd, _):
        if not win32gui.IsWindowVisible(hwnd):
            return
        title = win32gui.GetWindowText(hwnd)
        if not title.strip():
            return
        # Skip tool windows (tray helpers, overlays) — not real app windows.
        ex = win32gui.GetWindowLong(hwnd, win32con.GWL_EXSTYLE)
        if ex & win32con.WS_EX_TOOLWINDOW:
            return
        rect = tuple(win32gui.GetWindowRect(hwnd))
        disp = display_for_rect(rect, displays) if displays else None
        out.append(WindowInfo(
            hwnd=hwnd, title=title, exe=_exe_for_hwnd(hwnd), rect=rect,
            display_index=disp.index if disp else None,
            minimized=bool(win32gui.IsIconic(hwnd)),
            maximized=win32gui.GetWindowPlacement(hwnd)[1] == 3,
            z=len(out),
        ))

    win32gui.EnumWindows(_cb, None)   # EnumWindows walks in Z-order
    return out


def list_windows_text() -> str:
    wins = enumerate_windows()
    if not wins:
        return ("Koi khuli window nahi mili (ya ye Windows nahi hai).")
    lines = [f"{len(wins)} window(s) khuli hain:"]
    for i, w in enumerate(wins, 1):
        lines.append(f"{i}. {w.describe()}")
    return "\n".join(lines)


def _work_area(win: WindowInfo) -> tuple:
    """Work area (screen minus taskbar) of the window's display."""
    from core.displays import display_for_rect, list_displays
    displays = list_displays()
    disp = None
    if win.display_index:
        disp = next((d for d in displays if d.index == win.display_index),
                    None)
    disp = disp or display_for_rect(win.rect, displays)
    if disp is None:
        return (0, 0, 1920, 1080)
    if _IS_WINDOWS:
        try:
            import win32api
            import win32con
            for hmon, _hdc, rect in win32api.EnumDisplayMonitors(None, None):
                if tuple(rect) == (disp.left, disp.top, disp.right,
                                   disp.bottom):
                    work = win32api.GetMonitorInfo(hmon).get("Work")
                    if work:
                        return tuple(work)
        except Exception:
            pass
    return (disp.left, disp.top, disp.right, disp.bottom)


def _foreground_window(windows: list[WindowInfo]) -> WindowInfo | None:
    if not _IS_WINDOWS:
        return None
    try:
        import win32gui
        hwnd = win32gui.GetForegroundWindow()
    except Exception:
        return None
    return next((w for w in windows if w.hwnd == hwnd), None)


# ── Actions on one HWND ──────────────────────────────────────────────────────

def _focus_hwnd(hwnd) -> bool:
    import win32con
    import win32gui
    if win32gui.IsIconic(hwnd):
        win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
    try:
        win32gui.SetForegroundWindow(hwnd)
        return True
    except Exception:
        pass
    # Windows blocks foreground steals; attaching to the foreground
    # thread's input queue is the standard workaround.
    try:
        import win32api
        import win32process
        fg = win32gui.GetForegroundWindow()
        fg_thread, _ = win32process.GetWindowThreadProcessId(fg)
        my_thread = win32api.GetCurrentThreadId()
        win32process.AttachThreadInput(my_thread, fg_thread, True)
        try:
            win32gui.BringWindowToTop(hwnd)
            win32gui.SetForegroundWindow(hwnd)
        finally:
            win32process.AttachThreadInput(my_thread, fg_thread, False)
        return win32gui.GetForegroundWindow() == hwnd
    except Exception:
        return False


def _set_rect(hwnd, rect: tuple) -> None:
    import win32con
    import win32gui
    if win32gui.IsIconic(hwnd) or win32gui.GetWindowPlacement(hwnd)[1] == 3:
        win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
    left, top, right, bottom = rect
    win32gui.SetWindowPos(hwnd, win32con.HWND_TOP, left, top,
                          right - left, bottom - top,
                          win32con.SWP_SHOWWINDOW)
    _focus_hwnd(hwnd)


def _apply(action: str, win: WindowInfo, direction: str = "",
           fraction=None) -> str:
    import win32con
    import win32gui
    hwnd = win.hwnd
    if action == "minimize":
        win32gui.ShowWindow(hwnd, win32con.SW_MINIMIZE)
        return f"Minimized {win.describe()} to the taskbar."
    if action == "maximize":
        win32gui.ShowWindow(hwnd, win32con.SW_MAXIMIZE)
        _focus_hwnd(hwnd)
        return f"Maximized {win.describe()}."
    if action == "restore":
        win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
        _focus_hwnd(hwnd)
        return f"Restored {win.describe()}."
    if action == "focus":
        ok = _focus_hwnd(hwnd)
        return (f"Brought {win.describe()} to the front." if ok else
                f"{win.describe()} ko front par laane ki koshish ki, "
                f"Windows ne focus nahi diya — taskbar icon blink hoga.")
    if action == "close":
        # Graceful close only — never kill the process, so save dialogs work.
        win32gui.PostMessage(hwnd, win32con.WM_CLOSE, 0, 0)
        return f"Close bheja: {win.describe()}."
    if action == "snap":
        rect = snap_rect(_work_area(win), direction or "left")
        _set_rect(hwnd, rect)
        return f"Snapped {win.describe()} to the {direction or 'left'} half."
    if action == "resize":
        f = parse_fraction(fraction)
        if f >= 1.0:
            return _apply("maximize", win)
        _set_rect(hwnd, resize_rect(_work_area(win), f))
        return f"Resized {win.describe()} to {int(f * 100)}% of its screen."
    return f"Unknown window action: {action}"


def perform(action: str, query: str = "", scope: str | None = None,
            index: int | None = None, direction: str = "",
            fraction=None) -> str:
    """Minimize/maximize/restore/close/focus/snap/resize a NAMED window.

    Empty/'active' query = the foreground window (only then)."""
    if not _IS_WINDOWS:
        return "Named-window control sirf Windows par hota hai."
    windows = enumerate_windows()
    q = _norm(query)
    if q in _ACTIVE_WORDS:
        fg = _foreground_window(windows)
        if fg is None:
            return "Active window nahi mili."
        targets, total = [fg], 1
    else:
        targets = select_windows(query, windows, action, scope, index)
        total = len(find_windows(query, windows))
        if not targets:
            open_apps = sorted({w.app_label for w in windows})
            return (f"'{query}' ki koi khuli window nahi mili. "
                    f"Khule software: {', '.join(open_apps) or 'koi nahi'}.")
    results = []
    for win in targets:
        try:
            results.append(_apply(action, win, direction, fraction))
        except Exception as e:
            results.append(f"'{win.title}' par {action} fail: {e}")
    if action == "close":
        time.sleep(0.6)
        still = [w for w in targets
                 if _window_still_open(w.hwnd)]
        if still:
            results.append(
                f"{len(still)} window abhi bhi khuli hai — shayad "
                f"'Save changes?' dialog aaya hai, use pehle jawab do.")
        else:
            results.append(f"Band ho gayi: {len(targets)} window(s).")
    elif total > len(targets):
        results.append(
            f"('{query}' ki kul {total} windows khuli hain; sabse upar "
            f"wali par kaam kiya. Saari ke liye bolo 'saare {query} ...'.)")
    msg = " ".join(results)
    print(f"[Windows] {action} '{query}' -> {msg}")
    return msg


def _window_still_open(hwnd) -> bool:
    try:
        import win32gui
        return bool(win32gui.IsWindow(hwnd)
                    and win32gui.IsWindowVisible(hwnd)
                    and win32gui.GetWindowText(hwnd))
    except Exception:
        return False


def open_or_focus(query: str) -> tuple[bool, str]:
    """Taskbar behaviour: if the app is already running, bring its window
    to the front instead of launching a second copy."""
    if not _IS_WINDOWS:
        return False, ""
    hits = find_windows(query, enumerate_windows())
    if not hits:
        return False, ""
    return True, perform("focus", query)


# ── Drag and drop ────────────────────────────────────────────────────────────

def drag_drop(x1: int, y1: int, x2: int, y2: int,
              duration: float = 0.8) -> str:
    """Real mouse drag in virtual-desktop coordinates (both displays).
    Smooth stepped movement so apps register the drag properly."""
    try:
        import pyautogui
    except ImportError:
        return "pyautogui nahi hai, drag nahi kar paya."
    duration = max(0.2, min(3.0, float(duration or 0.8)))
    steps = max(10, int(duration / 0.02))
    try:
        pyautogui.moveTo(x1, y1, duration=0.25)
        time.sleep(0.15)
        pyautogui.mouseDown(button="left")
        try:
            for i in range(1, steps + 1):
                t = i / steps
                # ease in-out so the pickup/drop register cleanly
                e = t * t * (3 - 2 * t)
                pyautogui.moveTo(int(x1 + (x2 - x1) * e),
                                 int(y1 + (y2 - y1) * e), duration=0)
                time.sleep(duration / steps)
            time.sleep(0.2)
        finally:
            pyautogui.mouseUp(button="left")
        return f"Dragged ({x1},{y1}) -> ({x2},{y2}). Screenshot se verify karo."
    except Exception as e:
        try:
            pyautogui.mouseUp(button="left")
        except Exception:
            pass
        return f"Drag fail ho gaya: {e}"


def drag_window(query: str, display=None, x=None, y=None) -> str:
    """Move a named window to a display or position. SetWindowPos first
    (reliable); a real title-bar drag only as fallback."""
    if display not in (None, ""):
        from core.displays import move_window_to_display
        hits = find_windows(query, enumerate_windows())
        title = hits[0].title if hits else query
        return move_window_to_display(title, display)
    if x is None or y is None:
        return "drag_window ke liye display ya x,y chahiye."
    if not _IS_WINDOWS:
        return "Window drag sirf Windows par hota hai."
    hits = find_windows(query, enumerate_windows())
    if not hits:
        return f"'{query}' ki koi khuli window nahi mili."
    win = hits[0]
    left, top, right, bottom = win.rect
    try:
        _set_rect(win.hwnd, (int(x), int(y),
                             int(x) + (right - left),
                             int(y) + (bottom - top)))
        return f"Moved {win.describe()} to ({x},{y})."
    except Exception:
        # Fallback: physically drag by the title bar.
        return drag_drop((left + right) // 2, top + 15,
                         int(x) + (right - left) // 2, int(y) + 15)


def show_desktop() -> str:
    """Minimize every app window (Jarvis's own stays) — 'desktop dikhao'."""
    wins = [w for w in enumerate_windows()
            if not _is_jarvis(w) and not w.minimized]
    if not wins:
        return "Desktop pehle se saaf hai, koi window khuli nahi dikhi."
    done = 0
    for w in wins:
        try:
            _apply("minimize", w)
            done += 1
        except Exception:
            pass
    return f"{done} window minimize kar di, desktop dikh raha hai."


def switch_app() -> str:
    """Focus the next app window (Alt+Tab jaisa) — 'dusra software lao'."""
    wins = [w for w in enumerate_windows() if not _is_jarvis(w)]
    if len(wins) < 2:
        return "Switch karne ke liye dusri khuli window nahi hai."
    target = wins[1]  # z-order: [0] current, [1] previous
    msg = perform("focus", target.title)
    return f"Switch kiya: {target.describe()}. {msg}"
