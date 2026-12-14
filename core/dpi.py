"""Per-monitor DPI awareness.

User setup: Display 1 (laptop) at 125% scale, Display 2 (tablet/main)
at 100%. Without DPI awareness Windows lies about coordinates on the
125% screen, so screenshots/clicks/window moves land at wrong places.
Setting per-monitor-v2 awareness makes every coordinate a physical
pixel on BOTH displays, matching mss screenshots and pyautogui clicks.
Must run before any window is created; safe to call repeatedly.
"""
import platform

_done = False
_status = "not set"


def ensure_dpi_awareness() -> str:
    global _done, _status
    if _done:
        return _status
    _done = True
    if platform.system() != "Windows":
        _status = "not windows"
        return _status
    try:
        import ctypes
        # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = -4
        try:
            ok = ctypes.windll.user32.SetProcessDpiAwarenessContext(
                ctypes.c_void_p(-4))
            if ok:
                _status = "per-monitor-v2"
                return _status
        except Exception:
            pass
        try:
            # PROCESS_PER_MONITOR_DPI_AWARE = 2
            hr = ctypes.windll.shcore.SetProcessDpiAwareness(2)
            if hr == 0:
                _status = "per-monitor"
                return _status
        except Exception:
            pass
        ctypes.windll.user32.SetProcessDPIAware()
        _status = "system-aware (fallback)"
    except Exception as e:
        _status = f"failed: {e}"
    return _status


def dpi_status() -> str:
    return _status
