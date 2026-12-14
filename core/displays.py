"""
Multi-monitor support for JARVIS (dual display: laptop + tablet monitor).

Coordinate system
-----------------
Everything here uses Windows *virtual desktop* coordinates: one big canvas
covering every display. The main display's top-left corner is (0, 0); other
displays may have negative or large offsets (e.g. a display stacked above the
main one has negative y). pyautogui accepts these coordinates on Windows, so
clicks computed on a combined virtual-desktop screenshot work on any display.

Display numbering
-----------------
On Windows the number comes from the device name (\\\\.\\DISPLAY1,
\\\\.\\DISPLAY2, ...) so "Display 1" / "Display 2" match what Windows
Settings shows. For this user: Display 1 = laptop screen,
Display 2 = Huion tablet monitor (the Windows MAIN display).
Aliases "laptop" (-> non-main display) and "tablet"/"main" (-> main display)
are also accepted anywhere a display is requested.

All Windows-only code is guarded; importing this module on Linux/macOS is safe
(geometry helpers still work, window moving reports it is Windows-only).
"""
from __future__ import annotations

import platform
import re
import time
from dataclasses import dataclass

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


@dataclass
class Display:
    index: int          # Windows display number (1, 2, ...)
    left: int
    top: int
    width: int
    height: int
    is_primary: bool = False

    @property
    def name(self) -> str:
        return f"Display {self.index}"

    @property
    def right(self) -> int:
        return self.left + self.width

    @property
    def bottom(self) -> int:
        return self.top + self.height

    def contains(self, x: int, y: int) -> bool:
        return self.left <= x < self.right and self.top <= y < self.bottom

    def describe(self) -> str:
        main = " (MAIN display)" if self.is_primary else ""
        return (f"{self.name}{main}: {self.width}x{self.height} at "
                f"virtual-desktop x={self.left}..{self.right}, "
                f"y={self.top}..{self.bottom}")


# ── Enumeration ──────────────────────────────────────────────────────────────

def _displays_from_win32() -> list[Display] | None:
    if not _IS_WINDOWS:
        return None
    try:
        import win32api
        import win32con
    except ImportError:
        return None
    try:
        out: list[Display] = []
        for hmon, _hdc, rect in win32api.EnumDisplayMonitors(None, None):
            info = win32api.GetMonitorInfo(hmon)
            device = str(info.get("Device", ""))
            m = re.search(r"DISPLAY(\d+)", device, re.IGNORECASE)
            left, top, right, bottom = rect
            out.append(Display(
                index=int(m.group(1)) if m else len(out) + 1,
                left=int(left), top=int(top),
                width=int(right - left), height=int(bottom - top),
                is_primary=bool(info.get("Flags", 0) & win32con.MONITORINFOF_PRIMARY),
            ))
        return sorted(out, key=lambda d: d.index) or None
    except Exception as e:
        print(f"[Displays] win32 enumeration failed: {e}")
        return None


def _displays_from_mss() -> list[Display] | None:
    try:
        import mss
    except ImportError:
        return None
    try:
        with mss.mss() as sct:
            mons = sct.monitors[1:] or sct.monitors[:1]
        out = []
        for i, mon in enumerate(mons, start=1):
            d = Display(index=i, left=int(mon["left"]), top=int(mon["top"]),
                        width=int(mon["width"]), height=int(mon["height"]))
            d.is_primary = d.contains(0, 0)
            out.append(d)
        return out or None
    except Exception as e:
        print(f"[Displays] mss enumeration failed: {e}")
        return None


def list_displays() -> list[Display]:
    """All displays, in Windows numbering order. Empty list if unknown."""
    return _displays_from_win32() or _displays_from_mss() or []


def virtual_bounds(displays: list[Display] | None = None) -> tuple[int, int, int, int]:
    """(left, top, width, height) of the whole virtual desktop."""
    displays = displays if displays is not None else list_displays()
    if not displays:
        return (0, 0, 0, 0)
    left = min(d.left for d in displays)
    top = min(d.top for d in displays)
    right = max(d.right for d in displays)
    bottom = max(d.bottom for d in displays)
    return (left, top, right - left, bottom - top)


def layout_text(displays: list[Display] | None = None) -> str:
    """Human/model-readable layout + coordinate mapping for screenshots."""
    displays = displays if displays is not None else list_displays()
    if not displays:
        return "Display layout unknown."
    left, top, w, h = virtual_bounds(displays)
    lines = [
        f"The user has {len(displays)} display(s). This screenshot is ONE "
        f"combined image of the whole virtual desktop ({w}x{h} px, top-left "
        f"at virtual coordinates x={left}, y={top}). Every display is visible "
        f"in it. To click something, give virtual-desktop pixel coordinates "
        f"(they may be negative); do not rescale to a single screen."
    ]
    lines += [f"- {d.describe()}" for d in displays]
    if len(displays) == 2:
        lines.append(
            "Display 1 is the laptop screen; Display 2 is the tablet monitor "
            "and the Windows main display."
        )
    return "\n".join(lines)


def resolve_display(value, displays: list[Display] | None = None) -> Display | None:
    """Accept 1 / '1' / 'Display 1' / 'laptop' / 'tablet' / 'main' / 'other'."""
    displays = displays if displays is not None else list_displays()
    if not displays or value is None or value == "":
        return None
    if isinstance(value, Display):
        return value
    text = str(value).strip().lower()
    primary = next((d for d in displays if d.is_primary), displays[0])
    if text in ("main", "primary", "tablet", "huion", "monitor"):
        return primary
    if text in ("laptop", "notebook", "other", "dusri", "doosri"):
        others = [d for d in displays if d is not primary]
        return others[0] if others else primary
    m = re.search(r"(\d+)", text)
    if m:
        n = int(m.group(1))
        for d in displays:
            if d.index == n:
                return d
    return None


# ── Geometry (pure, unit-testable) ───────────────────────────────────────────

def display_for_point(x: int, y: int, displays: list[Display]) -> Display | None:
    for d in displays:
        if d.contains(x, y):
            return d
    return None


def display_for_rect(rect: tuple[int, int, int, int],
                     displays: list[Display]) -> Display | None:
    """Display holding the window's centre (fallback: largest overlap)."""
    left, top, right, bottom = rect
    cx, cy = (left + right) // 2, (top + bottom) // 2
    hit = display_for_point(cx, cy, displays)
    if hit:
        return hit
    best, best_area = None, 0
    for d in displays:
        ox = max(0, min(right, d.right) - max(left, d.left))
        oy = max(0, min(bottom, d.bottom) - max(top, d.top))
        if ox * oy > best_area:
            best, best_area = d, ox * oy
    return best


def target_rect_for_move(rect: tuple[int, int, int, int],
                         src: Display, dst: Display) -> tuple[int, int, int, int]:
    """Where a window should land on dst: same relative offset and size,
    clamped so the whole window fits inside dst."""
    left, top, right, bottom = rect
    w = min(right - left, dst.width)
    h = min(bottom - top, dst.height)
    new_left = dst.left + (left - src.left)
    new_top = dst.top + (top - src.top)
    new_left = max(dst.left, min(new_left, dst.right - w))
    new_top = max(dst.top, min(new_top, dst.bottom - h))
    return (new_left, new_top, new_left + w, new_top + h)


# ── Capture ──────────────────────────────────────────────────────────────────

def capture_virtual_png() -> bytes:
    """PNG of the ENTIRE virtual desktop (all displays in one image)."""
    import mss
    import mss.tools
    with mss.mss() as sct:
        shot = sct.grab(sct.monitors[0])   # [0] = all displays combined
        return mss.tools.to_png(shot.rgb, shot.size)


def capture_display_png(value) -> bytes:
    """PNG of one display (number or alias)."""
    d = resolve_display(value)
    if d is None:
        raise ValueError(f"Unknown display: {value!r}")
    import mss
    import mss.tools
    with mss.mss() as sct:
        shot = sct.grab({"left": d.left, "top": d.top,
                         "width": d.width, "height": d.height})
        return mss.tools.to_png(shot.rgb, shot.size)


# ── Window finding / moving (Windows) ────────────────────────────────────────

def find_window(title: str | None):
    """HWND of a visible window whose title contains `title` (best match),
    or the foreground window for '', 'active', 'current', 'yeh window'."""
    if not _IS_WINDOWS:
        return None
    try:
        import win32gui
    except ImportError:
        return None
    text = (title or "").strip().lower()
    if text in ("", "active", "current", "foreground", "yeh window",
                "ye window", "is window", "this window"):
        hwnd = win32gui.GetForegroundWindow()
        return hwnd or None
    matches: list[tuple[int, int]] = []   # (score, hwnd)

    def _cb(hwnd, _):
        if not win32gui.IsWindowVisible(hwnd):
            return
        wt = win32gui.GetWindowText(hwnd)
        if not wt:
            return
        low = wt.lower()
        if low == text:
            matches.append((3, hwnd))
        elif low.startswith(text):
            matches.append((2, hwnd))
        elif text in low:
            matches.append((1, hwnd))

    win32gui.EnumWindows(_cb, None)
    if not matches:
        return None
    matches.sort(key=lambda t: -t[0])
    return matches[0][1]


def move_window_to_display(title: str | None, display_value) -> str:
    """Move a window to another display. Reversible, so no confirmation;
    every move is logged. Returns a plain-language result."""
    if not _IS_WINDOWS:
        return "Window ko dusri display par move karna sirf Windows par hota hai."
    displays = list_displays()
    dst = resolve_display(display_value, displays)
    if dst is None:
        known = ", ".join(d.name for d in displays) or "none found"
        return f"Display samajh nahi aaya: {display_value!r}. Available: {known}."
    hwnd = find_window(title)
    if not hwnd:
        return (f"'{title}' naam ki koi khuli window nahi mili, "
                f"isliye move nahi kar paya.")
    try:
        import win32con
        import win32gui
        wt = win32gui.GetWindowText(hwnd) or str(title)
        rect = win32gui.GetWindowRect(hwnd)
        src = display_for_rect(rect, displays) or dst
        if src.index == dst.index:
            return f"'{wt}' pehle se hi {dst.name} par hai."
        was_max = win32gui.GetWindowPlacement(hwnd)[1] == 3
        if was_max:
            win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
            rect = win32gui.GetWindowRect(hwnd)
        nl, nt, nr, nb = target_rect_for_move(rect, src, dst)
        win32gui.SetWindowPos(
            hwnd, win32con.HWND_TOP, nl, nt, nr - nl, nb - nt,
            win32con.SWP_NOACTIVATE | win32con.SWP_SHOWWINDOW,
        )
        if was_max:
            win32gui.ShowWindow(hwnd, win32con.SW_MAXIMIZE)
        try:
            win32gui.SetForegroundWindow(hwnd)
        except Exception:
            pass
        msg = f"Moved '{wt}' from {src.name} to {dst.name}."
        print(f"[Displays] {msg}")
        return msg
    except Exception as e:
        return f"Window move nahi ho payi: {e}"


def move_window_to_other_display(title: str | None) -> str:
    displays = list_displays()
    if len(displays) < 2:
        return "Sirf ek hi display mila, dusri screen hai hi nahi."
    hwnd = find_window(title)
    if not hwnd:
        return f"'{title}' naam ki koi khuli window nahi mili."
    try:
        import win32gui
        src = display_for_rect(win32gui.GetWindowRect(hwnd), displays)
    except Exception:
        src = None
    dst = next((d for d in displays if src is None or d.index != src.index),
               displays[0])
    return move_window_to_display(title, dst.index)


def wait_and_move(title: str, display_value, timeout: float = 10.0) -> str:
    """After launching an app, wait for its window then move it."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        if find_window(title):
            time.sleep(0.4)   # let the window settle before moving
            return move_window_to_display(title, display_value)
        time.sleep(0.5)
    return (f"App khul gaya hoga, lekin '{title}' ki window {int(timeout)} "
            f"second me nahi mili, isliye display par move nahi kar paya.")
