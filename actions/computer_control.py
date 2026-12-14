#computer_control.py
import io
import json
import platform
import re
import string
import subprocess
import sys

if platform.system() == "Windows":
    _WIN_HIDE: dict = {"creationflags": subprocess.CREATE_NO_WINDOW}
else:
    _WIN_HIDE: dict = {}
import time
import random
from pathlib import Path

try:
    import pyautogui
    pyautogui.FAILSAFE = True
    pyautogui.PAUSE    = 0.05
    _PYAUTOGUI = True
except ImportError:
    _PYAUTOGUI = False

try:
    import pyperclip
    _PYPERCLIP = True
except ImportError:
    _PYPERCLIP = False

def _base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent


_BASE         = _base_dir()
_CONFIG_PATH  = _BASE / "config" / "api_keys.json"
_MEMORY_PATH  = _BASE / "memory" / "long_term.json"

def _load_config() -> dict:
    try:
        return json.loads(_CONFIG_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}

def _platform_os() -> str:
    return {"Windows": "windows", "Darwin": "mac", "Linux": "linux"}.get(
        platform.system(), "linux"
    )

def _get_os() -> str:
    return _load_config().get("os_system", _platform_os()).lower()


def _get_api_key() -> str:
    return _load_config().get("gemini_api_key", "")

_SAFE_SCREENSHOT_ROOTS = (
    Path.home(),
)

def _safe_screenshot_path(requested: str | None) -> Path:
    fallback = Path.home() / "Desktop" / "jarvis_screenshot.png"
    if not requested:
        return fallback
    try:
        p = Path(requested).expanduser().resolve()
        for root in _SAFE_SCREENSHOT_ROOTS:
            if p.is_relative_to(root.resolve()):
                p.parent.mkdir(parents=True, exist_ok=True)
                return p
    except Exception:
        pass
    return fallback

def _require_pyautogui():
    if not _PYAUTOGUI:
        raise RuntimeError("PyAutoGUI not installed. Run: pip install pyautogui")

_FIRST_NAMES = [
    "Alex", "Jordan", "Taylor", "Morgan", "Casey", "Riley", "Drew", "Quinn",
    "Avery", "Blake", "Cameron", "Dakota", "Emerson", "Finley", "Harper",
]
_LAST_NAMES = [
    "Smith", "Johnson", "Williams", "Brown", "Jones", "Garcia", "Miller",
    "Davis", "Wilson", "Moore", "Taylor", "Anderson", "Thomas", "Jackson",
]
_DOMAINS = ["gmail.com", "yahoo.com", "outlook.com", "proton.me", "mail.com"]


def _random_data(data_type: str) -> str:
    dt = data_type.lower().strip()

    if dt == "first_name":
        return random.choice(_FIRST_NAMES)

    if dt == "last_name":
        return random.choice(_LAST_NAMES)

    if dt == "name":
        return f"{random.choice(_FIRST_NAMES)} {random.choice(_LAST_NAMES)}"

    if dt == "email":
        first = random.choice(_FIRST_NAMES).lower()
        last  = random.choice(_LAST_NAMES).lower()
        num   = random.randint(10, 999)
        return f"{first}.{last}{num}@{random.choice(_DOMAINS)}"

    if dt == "username":
        return f"{random.choice(_FIRST_NAMES).lower()}{random.randint(100, 9999)}"

    if dt == "password":
        chars = string.ascii_letters + string.digits + "!@#$%"
        raw   = (
            random.choice(string.ascii_uppercase)
            + random.choice(string.digits)
            + random.choice("!@#$%")
            + "".join(random.choices(chars, k=9))
        )
        return "".join(random.sample(raw, len(raw)))

    if dt == "phone":
        return f"+1{random.randint(200,999)}{random.randint(1_000_000, 9_999_999)}"

    if dt == "birthday":
        y = random.randint(1980, 2000)
        m = random.randint(1, 12)
        d = random.randint(1, 28)
        return f"{m:02d}/{d:02d}/{y}"

    if dt == "address":
        num    = random.randint(100, 9999)
        street = random.choice(["Main St", "Oak Ave", "Park Blvd", "Elm St", "Cedar Ln"])
        return f"{num} {street}"

    if dt == "zip_code":
        return str(random.randint(10000, 99999))

    if dt == "city":
        return random.choice(["New York", "Los Angeles", "Chicago", "Houston", "Phoenix"])

    return f"random_{data_type}_{random.randint(1000, 9999)}"

def _user_profile() -> dict:
    """Read identity fields from long-term memory."""
    try:
        if _MEMORY_PATH.exists():
            data     = json.loads(_MEMORY_PATH.read_text(encoding="utf-8"))
            identity = data.get("identity", {})
            return {k: v.get("value", "") for k, v in identity.items()}
    except Exception:
        pass
    return {}

def _type(text: str, interval: float = 0.03) -> str:
    _require_pyautogui()
    time.sleep(0.3)
    pyautogui.typewrite(text, interval=interval)
    return f"Typed: {text[:60]}{'…' if len(text) > 60 else ''}"


def _smart_type(text: str, clear_first: bool = True) -> str:
    _require_pyautogui()
    if clear_first:
        _clear_field()
        time.sleep(0.1)

    if len(text) > 20 and _PYPERCLIP:
        pyperclip.copy(text)
        time.sleep(0.1)
        paste_key = "command" if _get_os() == "mac" else "ctrl"
        pyautogui.hotkey(paste_key, "v")
        return f"Smart-typed (clipboard): {text[:60]}{'…' if len(text) > 60 else ''}"

    pyautogui.typewrite(text, interval=0.04)
    return f"Smart-typed: {text[:60]}{'…' if len(text) > 60 else ''}"


def _click(x=None, y=None, button: str = "left", clicks: int = 1) -> str:
    _require_pyautogui()
    if x is not None and y is not None:
        pyautogui.click(x, y, button=button, clicks=clicks)
        return f"{'Double-c' if clicks == 2 else 'C'}licked ({x}, {y}) [{button}]"
    pyautogui.click(button=button, clicks=clicks)
    return f"Clicked at current position [{button}]"


def _hotkey(*keys) -> str:
    _require_pyautogui()
    pyautogui.hotkey(*keys)
    return f"Hotkey: {'+'.join(keys)}"


def _press(key: str) -> str:
    _require_pyautogui()
    pyautogui.press(key)
    return f"Pressed: {key}"


def _scroll(direction: str = "down", amount: int = 3) -> str:
    _require_pyautogui()
    vertical   = direction in ("up", "down")
    clicks     = amount if direction in ("up", "right") else -amount
    pyautogui.scroll(clicks) if vertical else pyautogui.hscroll(clicks)
    return f"Scrolled {direction} ×{amount}"


def _move(x: int, y: int, duration: float = 0.3) -> str:
    _require_pyautogui()
    pyautogui.moveTo(x, y, duration=duration)
    return f"Mouse → ({x}, {y})"


def _drag(x1: int, y1: int, x2: int, y2: int, duration: float = 0.5) -> str:
    _require_pyautogui()
    pyautogui.moveTo(x1, y1, duration=0.2)
    pyautogui.dragTo(x2, y2, duration=duration, button="left")
    return f"Dragged ({x1},{y1}) → ({x2},{y2})"


def _clipboard_get() -> str:
    if _PYPERCLIP:
        return pyperclip.paste()
    _hotkey("ctrl", "c")
    time.sleep(0.2)
    return "(copied — pyperclip unavailable for read)"


def _clipboard_paste(text: str) -> str:
    if _PYPERCLIP:
        pyperclip.copy(text)
        time.sleep(0.1)
        _require_pyautogui()
        paste_key = "command" if _get_os() == "mac" else "ctrl"
        pyautogui.hotkey(paste_key, "v")
        return f"Pasted: {text[:60]}{'…' if len(text) > 60 else ''}"
    return "pyperclip not available"


def _screenshot(save_path: str | None = None) -> str:
    """Screenshot of ALL displays combined (virtual desktop), not just the
    main screen. Falls back to pyautogui (primary only) if mss is missing."""
    path = _safe_screenshot_path(save_path)
    try:
        from core.displays import capture_virtual_png
        path.write_bytes(capture_virtual_png())
        return f"Screenshot saved (all displays): {path}"
    except Exception:
        _require_pyautogui()
        img = pyautogui.screenshot()
        img.save(str(path))
        return f"Screenshot saved: {path}"


def _clear_field() -> str:
    _require_pyautogui()
    select_key = "command" if _get_os() == "mac" else "ctrl"
    pyautogui.hotkey(select_key, "a")
    time.sleep(0.1)
    pyautogui.press("delete")
    return "Field cleared"

def _focus_window(title: str) -> str:
    os_name = _get_os()

    if os_name == "windows":
        try:
            script = f'(New-Object -ComObject WScript.Shell).AppActivate("{title}")'
            subprocess.run(
                ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                capture_output=True, timeout=5, **_WIN_HIDE,
            )
            time.sleep(0.3)
            return f"Focused window: {title}"
        except Exception as e:
            return f"focus_window (Windows) failed: {e}"

    if os_name == "mac":
        script = (
            f'tell application "System Events" to '
            f'set frontmost of (first process whose name contains "{title}") to true'
        )
        try:
            subprocess.run(
                ["osascript", "-e", script],
                capture_output=True, timeout=5,
            )
            time.sleep(0.3)
            return f"Focused window: {title}"
        except Exception as e:
            return f"focus_window (macOS) failed: {e}"

    if os_name == "linux":
        try:
            result = subprocess.run(
                ["wmctrl", "-a", title],
                capture_output=True, timeout=5,
            )
            if result.returncode == 0:
                time.sleep(0.3)
                return f"Focused window: {title}"
        except FileNotFoundError:
            pass
        try:
            result = subprocess.run(
                ["xdotool", "search", "--name", title, "windowactivate"],
                capture_output=True, timeout=5,
            )
            time.sleep(0.3)
            return f"Focused window: {title}"
        except FileNotFoundError:
            return "focus_window (Linux) requires wmctrl or xdotool"
        except Exception as e:
            return f"focus_window (Linux) failed: {e}"

    return f"focus_window: unknown OS '{os_name}'"

def _screen_find(description: str) -> tuple[int, int] | None:
    api_key = _get_api_key()
    if not api_key:
        print("[ComputerControl] ⚠️ No API key for screen_find")
        return None

    try:
        from google import genai
        from google.genai import types as gtypes

        from core.displays import capture_virtual_png, layout_text, virtual_bounds
        left, top, w, h = virtual_bounds()
        image_bytes = capture_virtual_png()

        prompt = (
            f"{layout_text()} "
            f"Locate the UI element described as: '{description}'. "
            f"IDENTITY RULES: a chat-list ROW (person's name + photo in the "
            f"list) is NOT the search box and NOT the message box. The "
            f"SEARCH box is the input at the top of the chat list (often "
            f"'Search' placeholder). The MESSAGE box is the input at the "
            f"BOTTOM of an open chat ('Type a message' / 'Message'). Never "
            f"return the search box when a chat row or message box is "
            f"asked for, or vice versa. If only a similar-looking element "
            f"exists, reply NOT_FOUND instead of guessing. "
            f"Reply with ONLY the exact CENTER of that element in "
            f"virtual-desktop pixel coordinates as: x,y (x may be between "
            f"{left} and {left + w}, y between {top} and {top + h}; "
            f"negative values are allowed). "
            f"If the element is not visible on any display, reply: NOT_FOUND"
        )

        from core import gemini
        response = gemini.call(
            [gtypes.Part.from_bytes(data=image_bytes, mime_type="image/png"), prompt],
            tier=gemini.FAST, timeout_ms=20_000,
        )
        if response is None:
            return None

        text = (response.text or "").strip()
        if "NOT_FOUND" in text.upper():
            return None

        match = re.search(r"(-?\d+)\s*,\s*(-?\d+)", text)
        if match:
            return int(match.group(1)), int(match.group(2))

    except Exception as e:
        print(f"[ComputerControl] ⚠️ screen_find failed: {e}")

    return None

# ── Verified screen click: pehchan -> centre click -> screenshot verify ────
# Old bug: screen_click clicked the first vision guess and claimed success
# (Telegram me search box me "hello" type ho gaya, chat khuli hi nahi).
# Now: (1) element identity verified BEFORE clicking, (2) click at centre,
# (3) screenshot-verified AFTER (right chat/header open?), (4) one retry,
# (5) still wrong -> stop and ask the user, never claim success.

def _classify_element(description: str) -> str:
    d = (description or "").lower()
    if any(k in d for k in ("search box", "search field", "search bar",
                            "khoj", "search karo wala")):
        return "search_box"
    if any(k in d for k in ("message box", "type a message", "message likhne",
                            "message input", "chat box", "likhne wala box")):
        return "message_box"
    if any(k in d for k in ("chat", "contact", "row")):
        return "chat_row"
    return "generic"


def _parse_verify_reply(text: str) -> bool | None:
    """Vision verify reply -> True/False/None(unclear)."""
    t = (text or "").strip().upper()
    if t.startswith("YES"):
        return True
    if t.startswith("NO"):
        return False
    if "NOT_FOUND" in t or "UNCLEAR" in t:
        return None
    return None


def _vision_ask(prompt: str) -> str | None:
    """One screenshot + one question to the vision model. None on failure."""
    if not _get_api_key():
        return None
    try:
        from google.genai import types as gtypes
        from core.displays import capture_virtual_png, layout_text
        from core import gemini
        response = gemini.call(
            [gtypes.Part.from_bytes(data=capture_virtual_png(),
                                    mime_type="image/png"),
             f"{layout_text()} {prompt}"],
            tier=gemini.FAST, timeout_ms=20_000)
        return (response.text or "").strip() if response else None
    except Exception as e:
        print(f"[ComputerControl] ⚠️ vision verify failed: {e}")
        return None


def _verify_identity_at(x: int, y: int, description: str):
    """Before clicking: is the element AT (x,y) really `description`?
    Returns (True|False|None, detail)."""
    kind = _classify_element(description)
    reply = _vision_ask(
        f"Look at virtual-desktop pixel ({x}, {y}). Is the UI element "
        f"exactly there the following: '{description}' (kind: {kind})? "
        f"A chat-list row, the search box (top input) and the message box "
        f"(bottom input of an open chat) are three DIFFERENT elements — "
        f"if the point is on a different one of these, answer NO. "
        f"Reply with ONLY 'YES' or 'NO: <what is actually there>'.")
    if reply is None:
        return None, "verify nahi ho paya (vision uplabdh nahi)"
    return _parse_verify_reply(reply), reply[:120]


def _verify_after_click(description: str, expected: str = ""):
    """After clicking: screenshot-check the expected result (e.g. right
    chat open, header shows the person's name). (True|False|None, detail)"""
    want = expected or f"'{description}' click hone ke baad ki sahi haalat"
    reply = _vision_ask(
        f"Check this screenshot: is the following true now: {want}? "
        f"For a chat, the open conversation header must show the exact "
        f"person's name and a message box at the bottom; a search box "
        f"containing text does NOT count. "
        f"Reply with ONLY 'YES' or 'NO: <what you actually see>'.")
    if reply is None:
        return None, "verify nahi ho paya (vision uplabdh nahi)"
    return _parse_verify_reply(reply), reply[:120]


def _screen_click_verified(description: str, expected: str = "",
                           find_fn=None, identity_fn=None,
                           click_fn=None, after_fn=None) -> str:
    """Find -> identity-verify -> centre-click -> result-verify.
    Mismatch at any stage: retry ONCE, then stop and ask the user.
    Injectable fns for mock tests."""
    find_fn = find_fn or _screen_find
    identity_fn = identity_fn or _verify_identity_at
    click_fn = click_fn or (lambda x, y: _click(x=x, y=y))
    after_fn = after_fn or _verify_after_click
    if not (description or "").strip():
        return "Kya click karna hai, description batao."
    last_detail = ""
    for attempt in (1, 2):                      # pehla try + ek retry
        coords = find_fn(description)
        if not coords:
            last_detail = "element screen par mila hi nahi"
            continue
        x, y = int(coords[0]), int(coords[1])   # find centre deta hai
        ok, detail = identity_fn(x, y, description)
        if ok is False:
            # Galat element (search box vs chat row) — click BILKUL nahi.
            last_detail = f"({x},{y}) par galat element tha: {detail}"
            print(f"[ComputerControl] ✋ identity mismatch, no click: "
                  f"{last_detail}")
            continue
        click_fn(x, y)
        time.sleep(0.8)
        ok_after, detail_after = after_fn(description, expected)
        if ok_after is True:
            return (f"Clicked '{description}' at centre ({x}, {y}) — "
                    f"screenshot se verify ho gaya"
                    + (f": {expected}" if expected else "") + ".")
        if ok_after is None:
            return (f"[UNVERIFIED] '{description}' par click kiya "
                    f"({x}, {y}) lekin screenshot-verify nahi ho paya "
                    f"({detail_after}). Screenshot lekar khud confirm "
                    f"karo ki sahi jagah khuli hai — bina dekhe 'ho gaya' "
                    f"mat bolo.")
        last_detail = f"click ke baad haalat galat: {detail_after}"
        print(f"[ComputerControl] ✋ after-click mismatch: {last_detail}")
    return (f"[NEEDS_VERIFY] '{description}' sahi se click nahi ho paya "
            f"(2 koshish). Aakhri dikkat: {last_detail}. Ruk gaya hu — "
            f"screenshot lekar dekho, aur user se poochho / sahi jagah "
            f"batao. Galat jagah type/click mat karo.")


def _list_displays() -> str:
    from core.displays import list_displays
    displays = list_displays()
    if not displays:
        return "Koi display detect nahi hua."
    return "\n".join(d.describe() for d in displays)


def _move_window(title: str, display) -> str:
    from core import windows
    from core.displays import move_window_to_display
    hits = windows.find_windows(title, windows.enumerate_windows())
    return move_window_to_display(hits[0].title if hits else (title or "active"),
                                  display)


def _move_to_other_display(title: str) -> str:
    from core.displays import move_window_to_other_display
    return move_window_to_other_display(title or "active")


# ── Named-window management (core/windows.py) ────────────────────────────────
# Deterministic: finds the window BY NAME and acts on that HWND. Never
# clicks minimize/close buttons visually, never hits the wrong window.

def _win_query(params) -> str:
    return (params.get("app") or params.get("app_name")
            or params.get("title") or params.get("window") or "")


def _window_action(action: str, params) -> str:
    from core import windows
    return windows.perform(
        action, _win_query(params),
        scope=params.get("scope"), index=params.get("index"),
        direction=params.get("direction", ""),
        fraction=params.get("fraction", params.get("value")),
    )


def _open_from_taskbar(params) -> str:
    """'taskbar se Chrome kholo': focus if running, else launch."""
    from core import windows
    app = _win_query(params)
    if not app:
        return "Kaunsa software kholna hai, naam batao."
    running, msg = windows.open_or_focus(app)
    if running:
        return f"{app} pehle se khula tha. {msg}"
    from actions.open_app import open_app
    return open_app({"app_name": app,
                     "display": params.get("display", "")})



def computer_control(
    parameters: dict,
    response=None,
    player=None,
    session_memory=None,
) -> str:
    """
    Dispatch table for all computer control actions.

    parameters keys (all optional unless noted):
      action        : (required) one of the actions listed below
      text          : text to type or paste
      x, y          : screen coordinates
      button        : 'left' | 'right' (default: left)
      keys          : hotkey string, e.g. 'ctrl+c'
      key           : single key name, e.g. 'enter'
      direction     : 'up' | 'down' | 'left' | 'right'
      amount        : scroll amount (default: 3)
      seconds       : wait duration
      title         : window title fragment for focus_window
      description   : natural-language element description for screen_find/click
      type          : data type for random_data
      field         : memory field name for user_data
      clear_first   : bool, clear field before typing (default: true)
      path          : save path for screenshot (must be inside home dir)

    Actions:
      type          — type text at cursor
      smart_type    — clear field + type (clipboard-backed)
      click         — left click
      double_click  — double left click
      right_click   — right click
      move          — move mouse
      drag          — click-drag between two points
      hotkey        — key combination
      press         — single key
      scroll        — scroll the wheel
      copy          — read clipboard
      paste         — write + paste clipboard
      screenshot    — capture screen (safe path only)
      wait          — sleep N seconds
      clear_field   — select-all + delete
      focus_window  — bring window to foreground
      screen_find   — AI element finder (returns x,y)
      screen_click  — AI element finder + click
      list_displays — list all displays with bounds (1=laptop, 2=tablet/main)
      move_window   — move a window to a display (title + display params)
      move_to_other_display — move a window to the other display
      random_data   — generate fake form data
      user_data     — pull real data from memory
    """
    params = parameters or {}
    action = params.get("action", "").lower().strip()

    if not action:
        return "No action specified for computer_control."

    if player:
        player.write_log(f"[Computer] {action}")

    print(f"[ComputerControl] ▶ {action}  {params}")

    try:

        if action == "type":
            return _type(params.get("text", ""))

        if action == "smart_type":
            return _smart_type(
                params.get("text", ""),
                clear_first=params.get("clear_first", True),
            )

        if action in ("click", "left_click"):
            return _click(params.get("x"), params.get("y"), "left", 1)

        if action == "double_click":
            return _click(params.get("x"), params.get("y"), "left", 2)

        if action == "right_click":
            return _click(params.get("x"), params.get("y"), "right", 1)

        if action == "move":
            return _move(int(params.get("x", 0)), int(params.get("y", 0)))

        if action == "drag":
            return _drag(
                int(params.get("x1", 0)), int(params.get("y1", 0)),
                int(params.get("x2", 0)), int(params.get("y2", 0)),
            )

        if action == "hotkey":
            raw  = params.get("keys", "")
            keys = [k.strip() for k in raw.split("+")] if isinstance(raw, str) else raw
            return _hotkey(*keys)

        if action == "press":
            return _press(params.get("key", "enter"))

        if action == "scroll":
            return _scroll(
                direction=params.get("direction", "down"),
                amount=int(params.get("amount", 3)),
            )

        if action == "copy":
            return _clipboard_get()

        if action == "paste":
            return _clipboard_paste(params.get("text", ""))

        if action == "screenshot":
            return _screenshot(params.get("path"))

        if action == "screen_find":
            coords = _screen_find(params.get("description", ""))
            return f"{coords[0]},{coords[1]}" if coords else "NOT_FOUND"

        if action == "screen_click":
            # Verified click: pehchan check -> centre click -> screenshot
            # verify -> ek retry -> phir user se poochho. 'expected' me
            # batao click ke baad kya dikhna chahiye (jaise "Mexo Singh
            # ki chat khuli hai, header me Mexo Singh hai").
            return _screen_click_verified(
                params.get("description", ""),
                expected=params.get("expected", "") or
                params.get("verify", ""))

        if action == "wait":
            secs = float(params.get("seconds", 1.0))
            secs = min(secs, 30.0)
            time.sleep(secs)
            return f"Waited {secs}s"

        if action == "clear_field":
            return _clear_field()

        if action == "focus_window":
            from core import windows
            q = _win_query(params)
            if windows.find_windows(q, windows.enumerate_windows()):
                return windows.perform("focus", q)
            return _focus_window(q)

        if action == "list_displays":
            return _list_displays()

        if action == "move_window":
            return _move_window(
                params.get("title", "") or params.get("app_name", ""),
                params.get("display", ""),
            )

        if action == "move_to_other_display":
            return _move_to_other_display(
                params.get("title", "") or params.get("app_name", "")
            )

        if action in ("show_desktop", "desktop_dikhao"):
            from core import windows
            return windows.show_desktop()

        if action in ("switch_app", "switch_window"):
            from core import windows
            return windows.switch_app()

        if action == "list_windows":
            from core import windows
            return windows.list_windows_text()

        if action in ("minimize_window", "minimize"):
            return _window_action("minimize", params)

        if action in ("maximize_window", "maximize"):
            return _window_action("maximize", params)

        if action in ("restore_window", "restore"):
            return _window_action("restore", params)

        if action in ("close_window", "close_app"):
            return _window_action("close", params)

        if action in ("focus_app", "bring_to_front", "open_from_taskbar",
                      "taskbar_open"):
            return _open_from_taskbar(params)

        if action in ("snap_window", "snap"):
            return _window_action("snap", params)

        if action in ("resize_window", "resize"):
            return _window_action("resize", params)

        if action in ("drag_drop", "drag_and_drop"):
            from core import windows
            return windows.drag_drop(
                int(params.get("x1", params.get("x", 0))),
                int(params.get("y1", params.get("y", 0))),
                int(params.get("x2", 0)), int(params.get("y2", 0)),
                duration=float(params.get("duration", 0.8) or 0.8),
            )

        if action == "drag_window":
            from core import windows
            return windows.drag_window(
                _win_query(params), display=params.get("display"),
                x=params.get("x"), y=params.get("y"),
            )

        if action == "random_data":
            dt     = params.get("type", "name")
            result = _random_data(dt)
            print(f"[ComputerControl] 🎲 random {dt} → {result}")
            return result

        if action == "user_data":
            field   = params.get("field", "name")
            profile = _user_profile()
            value   = profile.get(field, "")
            if not value:
                value = _random_data(field)
                print(f"[ComputerControl] ⚠️ No '{field}' in memory, using random: {value}")
            return value

        return f"Unknown action: '{action}'"

    except Exception as e:
        print(f"[ComputerControl] ❌ {action}: {e}")
        return f"computer_control '{action}' failed: {e}"


# ── Tool declaration (auto-discovered by core/action_loader.py) ──────────────
TOOL = {
    "name": "computer_control",
    "description": "Direct computer control: SHORTCUTS: Win+D desktop, Win+E explorer, Win+I settings, Win+L lock, Win+Tab task view, Alt+Tab switch, Alt+F4 close, Win+arrows snap, Win+Shift+arrows move to other display, Win+V clipboard, Win+Shift+S snip, Ctrl+Shift+Esc task manager, Ctrl+C/V/X/Z/Y/A/S/F, F2 rename, F5 refresh, browser Ctrl+T/W/Tab/L. VERIFY RULE: pehle precondition check karo (app install? sahi window samne?), kaam ke baad screenshot/list_windows se verify karo; galat window (Store/Search) me kabhi type mat karo; bina saboot 'ho gaya' mat bolo.  type, click, hotkeys, scroll, move mouse, screenshots, find elements on screen, AND named-window management. WINDOW RULES: for minimize/maximize/close/focus/snap/resize of a NAMED app ALWAYS use minimize_window/maximize_window/close_window/focus_app/snap_window/resize_window with app=<name> — never click the minimize/close buttons visually and never use hotkeys, they hit the wrong window. Examples: 'Microsoft Edge ko minimize kar do' -> minimize_window app='Microsoft Edge'; 'File Explorer band kar do' / 'saare folder band karo' -> close_window app='File Explorer' (closes ALL its windows); 'Photoshop ko bada karo' -> maximize_window app='Photoshop'; 'is window ko aadha screen karo' -> snap_window direction='left'; 'kaun kaun se software khule hain?' -> list_windows; 'taskbar se Chrome kholo' -> open_from_taskbar app='Chrome' (focuses if already running, else launches). User speaks Hindi, English and Bhojpuri: 'ka ho, Photoshop khol da' = open Photoshop; 'Edge band kar da' = close_window app='Microsoft Edge'; 'chhota kar da' = resize/minimize the named app; 'desktop dikha da' = show_desktop; 'dusra software laava' = switch_app. Drag and drop: drag_drop with x1,y1,x2,y2 for files/icons/sliders; drag_window to move a named window. The user has TWO displays (Display 1 = laptop screen, Display 2 = tablet monitor, the Windows main display) and screenshots/clicks cover BOTH. To move a window between screens use action=move_window with title and display (1, 2, 'laptop' or 'tablet'); e.g. user says 'is window ko laptop wali screen par bhejo' -> move_window title='active' display='laptop'; 'Photoshop ko display 1 par move karo' -> move_window title='Photoshop' display=1; 'dono screen dekho' -> screenshot/screen_find already see both displays.",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "description": "type | smart_type | click | double_click | right_click | hotkey | press | scroll | move | copy | paste | screenshot | wait | clear_field | focus_window | screen_find | screen_click | list_displays | list_windows | show_desktop | switch_app | minimize_window | maximize_window | restore_window | close_window | focus_app | open_from_taskbar | snap_window | resize_window | drag_drop | drag_window | move_window | move_to_other_display | random_data | user_data"
            },
            "text": {
                "type": "STRING",
                "description": "Text to type or paste"
            },
            "x": {
                "type": "INTEGER",
                "description": "X coordinate"
            },
            "y": {
                "type": "INTEGER",
                "description": "Y coordinate"
            },
            "keys": {
                "type": "STRING",
                "description": "Key combination e.g. 'ctrl+c'"
            },
            "key": {
                "type": "STRING",
                "description": "Single key e.g. 'enter'"
            },
            "direction": {
                "type": "STRING",
                "description": "up | down | left | right"
            },
            "amount": {
                "type": "INTEGER",
                "description": "Scroll amount (default: 3)"
            },
            "seconds": {
                "type": "NUMBER",
                "description": "Seconds to wait"
            },
            "title": {
                "type": "STRING",
                "description": "Window title for focus_window/move_window; use 'active' for the current window ('is window ko laptop screen par bhejo')"
            },
            "description": {
                "type": "STRING",
                "description": "Element description for screen_find/screen_click. For a chat row say e.g. 'Mexo Singh chat row in the chat list' — never confuse chat row vs search box (top) vs message box (bottom). screen_click verifies identity before clicking and screenshot-verifies after, retries once, then asks the user."
            },
            "type": {
                "type": "STRING",
                "description": "Data type for random_data"
            },
            "field": {
                "type": "STRING",
                "description": "Field for user_data: name|email|city"
            },
            "clear_first": {
                "type": "BOOLEAN",
                "description": "Clear field before typing (default: true)"
            },
            "path": {
                "type": "STRING",
                "description": "Save path for screenshot"
            },
            "display": {
                "type": "STRING",
                "description": "Target display for move_window: '1' (laptop), '2' (tablet/main), 'laptop' or 'tablet'"
            },
            "app_name": {
                "type": "STRING",
                "description": "App/window name for move_window if title is not known, e.g. 'Photoshop'"
            },
            "app": {
                "type": "STRING",
                "description": "App name for minimize_window/maximize_window/close_window/focus_app/snap_window/resize_window/drag_window, e.g. 'Microsoft Edge', 'File Explorer', 'Photoshop'. Empty = active window."
            },
            "scope": {
                "type": "STRING",
                "description": "'all' = every matching window (saare), 'one' = only the topmost. Default: close=all, others=one."
            },
            "index": {
                "type": "INTEGER",
                "description": "Which matching window (1 = most recently used) when several are open"
            },
            "fraction": {
                "type": "STRING",
                "description": "resize_window size: '50%', '75%', 'full', 'aadha', 'chhota', 'bada'"
            },
            "x1": {"type": "INTEGER", "description": "drag_drop start X (virtual-desktop)"},
            "y1": {"type": "INTEGER", "description": "drag_drop start Y (virtual-desktop)"},
            "x2": {"type": "INTEGER", "description": "drag_drop end X (virtual-desktop)"},
            "y2": {"type": "INTEGER", "description": "drag_drop end Y (virtual-desktop)"},
            "duration": {"type": "NUMBER", "description": "drag_drop seconds (default 0.8)"},
            "expected": {"type": "STRING", "description": "screen_click: what must be true after the click, e.g. 'Mexo Singh chat is open, header shows Mexo Singh'"}
        },
        "required": [
            "action"
        ]
    },
    "handler": computer_control,
}
