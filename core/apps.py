"""
core/apps.py — "pehle dekho, phir karo" app preflight for JARVIS.

THE BUG THIS FIXES
    "WhatsApp par Mexo ko message karo" — WhatsApp was NOT installed, yet
    Jarvis pressed Win, typed "WhatsApp", hit Enter, landed in Microsoft
    Store, and typed the receiver + message there, then claimed "sent".
    Nothing checked (a) is the app installed, (b) what actually opened.

RULES HERE
    1. is_app_installed() checks real signals before anything is typed:
       running window, Start Menu shortcuts, registry Uninstall entries,
       Appx/MSIX packages (WhatsApp/Telegram are Store apps), known exe
       paths, PATH. Not installed -> caller must STOP and tell the user.
    2. launch_app() launches via shortcut/exe/Appx — never blind Start
       search typing. Start search is a last resort only when the app IS
       installed but no launch target was found, and its result is
       verified; wrong window -> Esc + abort.
    3. wait_for_foreground() polls the real foreground window and only
       returns ok when title/exe match the target app. Microsoft Store /
       Search / any other app in front = NOT ok, typing must not happen.

All Windows-only code is guarded; importing on Linux is safe and the
matching logic is unit-testable by monkeypatching the _signal_* helpers.
"""
from __future__ import annotations

import glob
import os
import platform
import re
import shutil
import subprocess
import time
from dataclasses import dataclass, field

_IS_WINDOWS = platform.system() == "Windows"

# canonical -> how to recognise / launch it on Windows.
#   exe:     process names (lowercase, no .exe)
#   names:   Start Menu / registry DisplayName fragments (lowercase)
#   appx:    Appx package name fragments (lowercase)
#   paths:   exe path globs (%ENV% expanded)
#   aumid:   shell:AppsFolder launch id for Store apps
KNOWN_APPS: dict[str, dict] = {
    "whatsapp": {"exe": {"whatsapp"}, "names": ["whatsapp"],
                 "appx": ["5319275a.whatsappdesktop", "whatsapp"],
                 "aumid": "5319275A.WhatsAppDesktop_cv1g1gvanyjgm!App",
                 "paths": [r"%LOCALAPPDATA%\WhatsApp\WhatsApp.exe"],
                 "web": "https://web.whatsapp.com/"},
    "telegram": {"exe": {"telegram"}, "names": ["telegram"],
                 "appx": ["telegram"],
                 "paths": [r"%APPDATA%\Telegram Desktop\Telegram.exe",
                           r"%LOCALAPPDATA%\Programs\Telegram Desktop\Telegram.exe"],
                 "web": "https://web.telegram.org/"},
    "signal":   {"exe": {"signal"}, "names": ["signal"], "appx": [],
                 "paths": [r"%LOCALAPPDATA%\Programs\signal-desktop\Signal.exe",
                           r"%LOCALAPPDATA%\Programs\Signal\Signal.exe"]},
    "discord":  {"exe": {"discord"}, "names": ["discord"], "appx": [],
                 "paths": [r"%LOCALAPPDATA%\Discord\Update.exe"],
                 "web": "https://discord.com/app"},
    "instagram": {"exe": {"instagram"}, "names": ["instagram"],
                  "appx": ["instagram"], "paths": [],
                  "web": "https://www.instagram.com/direct/inbox/"},
    "messenger": {"exe": {"messenger"}, "names": ["messenger"],
                  "appx": ["messenger"], "paths": [],
                  "web": "https://www.messenger.com/"},
    "google chrome": {"exe": {"chrome"}, "names": ["google chrome", "chrome"],
                      "appx": [],
                      "paths": [r"%ProgramFiles%\Google\Chrome\Application\chrome.exe",
                                r"%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe",
                                r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"]},
    "microsoft edge": {"exe": {"msedge"}, "names": ["microsoft edge", "edge"],
                       "appx": [],
                       "paths": [r"%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe",
                                 r"%ProgramFiles%\Microsoft\Edge\Application\msedge.exe"]},
    "firefox":  {"exe": {"firefox"}, "names": ["firefox", "mozilla firefox"],
                 "appx": [],
                 "paths": [r"%ProgramFiles%\Mozilla Firefox\firefox.exe"]},
    "photoshop": {"exe": {"photoshop"}, "names": ["adobe photoshop", "photoshop"],
                  "appx": [],
                  "paths": [r"%ProgramFiles%\Adobe\Adobe Photoshop*\Photoshop.exe"]},
    "illustrator": {"exe": {"illustrator"},
                    "names": ["adobe illustrator", "illustrator"], "appx": [],
                    "paths": [r"%ProgramFiles%\Adobe\Adobe Illustrator*\Support Files\Contents\Windows\Illustrator.exe"]},
    "vs code":  {"exe": {"code"}, "names": ["visual studio code", "vs code"],
                 "appx": [],
                 "paths": [r"%LOCALAPPDATA%\Programs\Microsoft VS Code\Code.exe",
                           r"%ProgramFiles%\Microsoft VS Code\Code.exe"]},
    "spotify":  {"exe": {"spotify"}, "names": ["spotify"],
                 "appx": ["spotifymusic", "spotify"],
                 "paths": [r"%APPDATA%\Spotify\Spotify.exe"],
                 "web": "https://open.spotify.com/"},
    "zoom":     {"exe": {"zoom"}, "names": ["zoom"], "appx": [],
                 "paths": [r"%APPDATA%\Zoom\bin\Zoom.exe"]},
    "vlc":      {"exe": {"vlc"}, "names": ["vlc"], "appx": [],
                 "paths": [r"%ProgramFiles%\VideoLAN\VLC\vlc.exe"]},
    "notepad":  {"exe": {"notepad"}, "names": ["notepad"], "appx": ["notepad"],
                 "paths": [r"%SystemRoot%\System32\notepad.exe"]},
    "file explorer": {"exe": {"explorer"}, "names": ["file explorer"],
                      "appx": [], "paths": [r"%SystemRoot%\explorer.exe"]},
    "word":     {"exe": {"winword"}, "names": ["microsoft word", "word"],
                 "appx": [],
                 "paths": [r"%ProgramFiles%\Microsoft Office\root\Office16\WINWORD.EXE"]},
    "excel":    {"exe": {"excel"}, "names": ["microsoft excel", "excel"],
                 "appx": [],
                 "paths": [r"%ProgramFiles%\Microsoft Office\root\Office16\EXCEL.EXE"]},
    "powerpoint": {"exe": {"powerpnt"}, "names": ["microsoft powerpoint", "powerpoint"],
                   "appx": [],
                   "paths": [r"%ProgramFiles%\Microsoft Office\root\Office16\POWERPNT.EXE"]},
    "paint":    {"exe": {"mspaint", "paintapp"}, "names": ["paint"],
                 "appx": ["paint"], "paths": [r"%SystemRoot%\System32\mspaint.exe"]},
    "calculator": {"exe": {"calculatorapp", "calculator", "calc"},
                   "names": ["calculator"], "appx": ["windowscalculator"],
                   "paths": []},
    "task manager": {"exe": {"taskmgr"}, "names": ["task manager"], "appx": [],
                     "paths": [r"%SystemRoot%\System32\Taskmgr.exe"]},
    "settings": {"exe": {"systemsettings"}, "names": ["settings"],
                 "appx": ["immersivecontrolpanel"], "paths": []},
    "blender":  {"exe": {"blender"}, "names": ["blender"], "appx": [],
                 "paths": [r"%ProgramFiles%\Blender Foundation\Blender*\blender.exe"]},
    "steam":    {"exe": {"steam"}, "names": ["steam"], "appx": [],
                 "paths": [r"%ProgramFiles(x86)%\Steam\steam.exe"]},
}

_SAY_ALIASES = {
    "chrome": "google chrome", "browser": "google chrome",
    "edge": "microsoft edge", "ms edge": "microsoft edge",
    "explorer": "file explorer", "folder": "file explorer",
    "folder wala": "file explorer", "my computer": "file explorer",
    "vscode": "vs code", "visual studio code": "vs code",
    "code": "vs code", "ps": "photoshop", "ai": "illustrator",
    "wp": "whatsapp", "wapp": "whatsapp", "tg": "telegram",
    "ig": "instagram", "insta": "instagram", "fb": "messenger",
    "facebook": "messenger", "ms word": "word", "ms excel": "excel",
    "ppt": "powerpoint", "calc": "calculator",
}

# Foreground windows that mean "launch went WRONG" — never type into these.
WRONG_FOREGROUND = ("microsoft store", "store", "search", "windows search",
                    "start", "get help", "tips")


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip().lower()
                  .replace("-", " ").replace("_", " "))


def canonical(name: str) -> str:
    q = _norm(name)
    if q in KNOWN_APPS:
        return q
    if q in _SAY_ALIASES:
        return _SAY_ALIASES[q]
    for alias, canon in sorted(_SAY_ALIASES.items(),
                               key=lambda kv: -len(kv[0])):
        if len(alias) > 2 and alias in q:
            return canon
    for canon in sorted(KNOWN_APPS, key=len, reverse=True):
        if canon in q:
            return canon
    return q


@dataclass
class AppStatus:
    name: str                       # canonical
    installed: bool = False
    running: bool = False
    evidence: str = ""              # which signal proved it
    launch_target: str = ""         # shortcut/exe path or shell:AppsFolder id
    web_url: str = ""

    def describe(self) -> str:
        if self.running:
            return f"{self.name.title()} chal raha hai ({self.evidence})."
        if self.installed:
            return f"{self.name.title()} install hai ({self.evidence})."
        return f"{self.name.title()} install NAHI hai."


# ── Signals (monkeypatchable in tests) ───────────────────────────────────────

def _signal_running(canon: str) -> bool:
    if not _IS_WINDOWS:
        return False
    try:
        from core import windows
        return bool(windows.find_windows(canon, windows.enumerate_windows()))
    except Exception:
        return False


def _start_menu_dirs() -> list[str]:
    dirs = []
    for env in ("ProgramData", "APPDATA"):
        base = os.environ.get(env, "")
        if base:
            dirs.append(os.path.join(
                base, "Microsoft", "Windows", "Start Menu", "Programs"))
    return dirs


def _signal_start_menu(canon: str, spec: dict) -> str:
    """Return shortcut path if a Start Menu .lnk matches, else ''."""
    if not _IS_WINDOWS:
        return ""
    names = spec.get("names") or [canon]
    for root in _start_menu_dirs():
        for path in glob.glob(os.path.join(root, "**", "*.lnk"),
                              recursive=True):
            stem = _norm(os.path.splitext(os.path.basename(path))[0])
            if any(n == stem or n in stem for n in names):
                return path
    return ""


def _signal_registry(canon: str, spec: dict) -> bool:
    if not _IS_WINDOWS:
        return False
    try:
        import winreg
    except ImportError:
        return False
    names = spec.get("names") or [canon]
    roots = [(winreg.HKEY_LOCAL_MACHINE,
              r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
             (winreg.HKEY_LOCAL_MACHINE,
              r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
             (winreg.HKEY_CURRENT_USER,
              r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall")]
    for hive, sub in roots:
        try:
            with winreg.OpenKey(hive, sub) as key:
                for i in range(winreg.QueryInfoKey(key)[0]):
                    try:
                        with winreg.OpenKey(key, winreg.EnumKey(key, i)) as e:
                            disp, _ = winreg.QueryValueEx(e, "DisplayName")
                    except OSError:
                        continue
                    if any(n in _norm(str(disp)) for n in names):
                        return True
        except OSError:
            continue
    return False


_appx_cache: list[str] | None = None


def _appx_packages() -> list[str]:
    """Installed Appx package folder names (cached). Folder scan first —
    fast and enough for WhatsApp; PowerShell only as a fallback."""
    global _appx_cache
    if _appx_cache is not None:
        return _appx_cache
    pkgs: list[str] = []
    local = os.environ.get("LOCALAPPDATA", "")
    pkg_dir = os.path.join(local, "Packages") if local else ""
    if pkg_dir and os.path.isdir(pkg_dir):
        try:
            pkgs = [d.lower() for d in os.listdir(pkg_dir)]
        except OSError:
            pkgs = []
    if not pkgs and _IS_WINDOWS:
        try:
            out = subprocess.run(
                ["powershell", "-NoProfile", "-Command",
                 "Get-AppxPackage | Select-Object -ExpandProperty Name"],
                capture_output=True, text=True, timeout=20)
            pkgs = [ln.strip().lower() for ln in out.stdout.splitlines()
                    if ln.strip()]
        except Exception:
            pkgs = []
    _appx_cache = pkgs
    return pkgs


def _signal_appx(canon: str, spec: dict) -> bool:
    frags = spec.get("appx") or []
    if not frags:
        return False
    pkgs = _appx_packages()
    return any(any(f in p for f in frags) for p in pkgs)


def _signal_paths(canon: str, spec: dict) -> str:
    for pat in spec.get("paths") or []:
        expanded = os.path.expandvars(pat)
        hits = sorted(glob.glob(expanded))
        if hits:
            return hits[-1]
    for exe in spec.get("exe") or set():
        found = shutil.which(exe) or shutil.which(exe + ".exe")
        if found:
            return found
    return ""


# ── Public preflight ─────────────────────────────────────────────────────────

def check_app(name: str) -> AppStatus:
    """Is this app installed / running? Check BEFORE opening or typing."""
    canon = canonical(name)
    spec = KNOWN_APPS.get(canon, {"exe": {canon.replace(" ", "")},
                                  "names": [canon], "appx": [],
                                  "paths": []})
    st = AppStatus(name=canon, web_url=spec.get("web", ""))
    if _signal_running(canon):
        st.installed = st.running = True
        st.evidence = "window khuli hai"
        return st
    lnk = _signal_start_menu(canon, spec)
    if lnk:
        st.installed, st.evidence, st.launch_target = True, "Start Menu", lnk
        return st
    exe_path = _signal_paths(canon, spec)
    if exe_path:
        st.installed, st.evidence = True, "exe mila"
        st.launch_target = exe_path
        return st
    if _signal_appx(canon, spec):
        st.installed, st.evidence = True, "Store app (Appx)"
        if spec.get("aumid"):
            st.launch_target = f"shell:AppsFolder\\{spec['aumid']}"
        return st
    if _signal_registry(canon, spec):
        st.installed, st.evidence = True, "registry"
        return st
    return st


def is_app_installed(name: str) -> bool:
    return check_app(name).installed


DISPLAY = {"whatsapp": "WhatsApp", "telegram": "Telegram",
           "google chrome": "Google Chrome", "microsoft edge": "Microsoft Edge",
           "vs code": "VS Code", "file explorer": "File Explorer"}


def display_name(canon: str) -> str:
    return DISPLAY.get(canon, canon.title())


def not_installed_message(name: str) -> str:
    canon = canonical(name)
    spec = KNOWN_APPS.get(canon, {})
    msg = (f"Sir, {display_name(canon)} aapke laptop me install nahi hai, "
           f"isliye main use khol/message nahi kar sakta. "
           f"Galat jagah (Microsoft Store/Search) type karna sahi nahi hoga.")
    if spec.get("web"):
        msg += (f" Kya main {display_name(canon)} Web browser me kholu, "
                f"ya install karne me madad karu?")
    else:
        msg += " Kya main ise install karne me madad karu?"
    return msg


# ── Foreground verification ──────────────────────────────────────────────────

def foreground_window():
    """Current foreground WindowInfo, or None (non-Windows / unknown)."""
    if not _IS_WINDOWS:
        return None
    try:
        import win32gui
        from core import windows
        hwnd = win32gui.GetForegroundWindow()
        wins = windows.enumerate_windows()
        hit = next((w for w in wins if w.hwnd == hwnd), None)
        if hit is not None:
            return hit
        title = win32gui.GetWindowText(hwnd) or ""
        if title:
            return windows.WindowInfo(hwnd=hwnd, title=title)
    except Exception:
        pass
    return None


def window_matches_app(win, name: str) -> bool:
    if win is None:
        return False
    canon = canonical(name)
    spec = KNOWN_APPS.get(canon, {})
    exe = (getattr(win, "exe", "") or "").lower()
    title = (getattr(win, "title", "") or "").lower()
    if exe and exe in (spec.get("exe") or set()):
        return True
    # Store/UWP apps often run under ApplicationFrameHost: title decides.
    if canon in title:
        return True
    return any(n in title for n in (spec.get("names") or []))


def is_wrong_foreground(win, name: str) -> bool:
    """Store/Search in front while we wanted `name` = launch went wrong."""
    if win is None or window_matches_app(win, name):
        return False
    title = (getattr(win, "title", "") or "").lower()
    exe = (getattr(win, "exe", "") or "").lower()
    if exe in ("winstore.app", "microsoftstore", "searchhost",
               "searchapp", "startmenuexperiencehost"):
        return True
    return any(w == title.strip() or w in title for w in WRONG_FOREGROUND)


def wait_for_foreground(name: str, timeout: float = 10.0,
                        poll: float = 0.4, _fg=None,
                        _sleep=time.sleep) -> tuple[bool, str]:
    """Poll until the target app is really in front. (ok, detail)"""
    fg = _fg or foreground_window
    waited = 0.0
    last = None
    while waited <= timeout:
        win = fg()
        last = win
        if window_matches_app(win, name):
            return True, f"'{win.title}' samne hai."
        if is_wrong_foreground(win, name):
            return False, (f"Galat window khul gayi: '{win.title}'. "
                           f"{display_name(canonical(name))} nahi khula, "
                           f"isliye type nahi kiya.")
        _sleep(poll)
        waited += poll
    seen = f"'{last.title}'" if last is not None and last.title else "koi window nahi"
    return False, (f"{display_name(canonical(name))} {int(timeout)} second me "
                   f"samne nahi aaya (abhi {seen} dikh raha hai). "
                   f"Type nahi kiya.")


# ── Launch (verified, no blind typing) ───────────────────────────────────────

def launch_app(name: str, timeout: float = 12.0) -> tuple[bool, str]:
    """Focus if running; else launch installed app and VERIFY foreground.
    Returns (ok, Hinglish detail). Not installed -> (False, message)."""
    canon = canonical(name)
    st = check_app(canon)
    if st.running:
        try:
            from core import windows
            ok, msg = windows.open_or_focus(canon)
            if ok:
                vok, vmsg = wait_for_foreground(canon, timeout=5.0)
                return vok, vmsg if vok else f"{canon.title()} khula tha par {vmsg}"
        except Exception as e:
            return False, f"{canon.title()} ko samne laane me error: {e}"
    if not st.installed:
        return False, not_installed_message(canon)
    if not _IS_WINDOWS:
        return False, "App launch verify sirf Windows par hota hai."

    launched = False
    target = st.launch_target
    try:
        if target.startswith("shell:"):
            subprocess.Popen(["explorer.exe", target])
            launched = True
        elif target:
            os.startfile(target)  # noqa: S606 - verified shortcut/exe path
            launched = True
    except Exception as e:
        return False, f"{canon.title()} launch fail: {e}"

    if not launched:
        # Installed (registry/Appx) but no direct target: Start search is
        # allowed ONLY now, and the result is verified below; on mismatch
        # we Esc out and report — nothing is typed into the wrong app.
        try:
            import pyautogui
            pyautogui.press("win")
            time.sleep(0.6)
            pyautogui.write(canon.title(), interval=0.04)
            time.sleep(0.9)
            pyautogui.press("enter")
            launched = True
        except Exception as e:
            return False, f"{canon.title()} launch fail: {e}"

    ok, msg = wait_for_foreground(canon, timeout=timeout)
    if not ok:
        try:
            import pyautogui
            pyautogui.press("esc")
        except Exception:
            pass
    return ok, msg
