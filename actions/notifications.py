"""Call / notification announcer — phone ki khabar JARVIS bole.

Kaise kaam karta hai (honest limits ke saath):
1. Pehli koshish: Windows UserNotificationListener (winrt/winsdk package
   ho to). Iske liye Windows Settings me notification access allow karna
   pad sakta hai; access na mile to ye chup-chaap fallback par chala jata
   hai, crash kabhi nahi.
2. Fallback: Phone Link / WhatsApp / Telegram window titles watch (ctypes
   EnumWindows, sirf Windows). Incoming call wali window/title dikhte hi
   call alert. Toast notifications ka pura text bina winrt access ke
   Windows bahar nahi deta — ye limit saaf boli jati hai, jhooth nahi.
3. Announce: set_announcer(fn) hook (integrator main.py se self.speak
   jode) ya tool handler ko mila speak ctx. Hook na ho to events queue me
   rehte hain aur 'notification check karo' par mil jate hain.
4. Settings config me (memory/config_manager.py): notifications_enabled
   (default OFF), notification_quiet_hours {start,end} (default
   22:00-07:00), notification_announce_calls (default true — call quiet
   hours me bhi bole), notification_apps allowlist ([] = sab).
   Quiet hours me aam notification chup rehta hai, subah summary me milta
   hai; call tab bhi bolta hai jab tak announce_calls band na ho.
"""

from __future__ import annotations

import re
import sys
import threading
import time
from datetime import datetime, time as dtime

_announcer = None            # callable(str) — integrator/main speak hook
_lock = threading.Lock()
_events: list[dict] = []     # {time, app, title, text, kind, announced}
_seen: dict[str, float] = {} # dedupe key -> monotonic time
_thread: threading.Thread | None = None
_running = False
_last_source = "band hai"
_POLL_SECONDS = 5
_DEDUPE_SECONDS = 120

_CALL_HINTS = ("incoming call", "is calling", "calling you", "phone link",
               "whatsapp call", "video call", "voice call", "call aa raha",
               "incoming video")
_CALL_APPS = ("phone link", "whatsapp", "telegram", "skype", "teams",
              "your phone")


def set_announcer(fn) -> None:
    """Integrator hook: main.py se start_notifications(announce=self.speak)
    ya seedha set_announcer(self.speak). fn ko [SYSTEM_ALERT] wala text
    milta hai taaki model user ki bhasha me bole."""
    global _announcer
    _announcer = fn


# ── Quiet hours / announce decision (pure logic — fake clock test) ─────────

def _parse_hhmm(value: str, default: dtime) -> dtime:
    try:
        h, m = str(value).strip().split(":")
        return dtime(int(h) % 24, int(m) % 60)
    except Exception:
        return default


def in_quiet_hours(now: datetime, start: str = "22:00",
                   end: str = "07:00") -> bool:
    """Overnight wrap supported (22:00-07:00). start==end = quiet band."""
    s = _parse_hhmm(start, dtime(22, 0))
    e = _parse_hhmm(end, dtime(7, 0))
    if s == e:
        return False
    t = now.time()
    if s < e:
        return s <= t < e
    return t >= s or t < e


def classify_event(app: str, title: str, text: str = "") -> str:
    """'call' ya 'notification'."""
    hay = f"{app} {title} {text}".lower()
    if any(h in hay for h in _CALL_HINTS):
        return "call"
    if any(a in str(app or "").lower() for a in _CALL_APPS) and \
            "call" in hay:
        return "call"
    return "notification"


def decide_announce(event: dict, now: datetime, cfg: dict) -> tuple[bool, str]:
    """(bolna hai?, wajah). cfg = config_manager wale keys ka dict."""
    if not cfg.get("notifications_enabled", False):
        return False, "notifications band hain"
    apps = cfg.get("notification_apps") or []
    if apps and str(event.get("app", "")).lower() not in \
            [str(a).lower() for a in apps]:
        return False, "app allowlist me nahi hai"
    qh = cfg.get("notification_quiet_hours") or {}
    quiet = in_quiet_hours(now, qh.get("start", "22:00"),
                           qh.get("end", "07:00"))
    if event.get("kind") == "call":
        if quiet and not cfg.get("notification_announce_calls", True):
            return False, "quiet hours me call announce band hai"
        return True, "call hai"
    if quiet:
        return False, "quiet hours chal rahe hain"
    return True, "aam notification"


def _config() -> dict:
    try:
        from memory import config_manager as cm
        return {
            "notifications_enabled": cm.get_notifications_enabled(),
            "notification_announce_calls":
                cm.get_notification_announce_calls(),
            "notification_quiet_hours": cm.get_notification_quiet_hours(),
            "notification_apps": cm.get_notification_apps(),
        }
    except Exception:
        return {"notifications_enabled": False,
                "notification_announce_calls": True,
                "notification_quiet_hours": {"start": "22:00", "end": "07:00"},
                "notification_apps": []}


def _announce_text(event: dict) -> str:
    if event["kind"] == "call":
        who = event.get("title") or event.get("app") or "koi"
        return (f"[SYSTEM_ALERT] Call aa raha hai: {who} "
                f"({event.get('app') or 'phone'}). User ko unki bhasha me "
                f"turant ek line me batao.")
    return (f"[SYSTEM_ALERT] Naya notification — {event.get('app') or 'app'}: "
            f"{event.get('title') or ''} {event.get('text') or ''}. "
            f"User ko unki bhasha me ek line me batao.")


def record_event(app: str, title: str, text: str = "",
                 now: datetime | None = None,
                 cfg: dict | None = None) -> dict | None:
    """Ek event lo, dedupe karo, decide karo, announce karo. Testable."""
    now = now or datetime.now()
    cfg = cfg if cfg is not None else _config()
    kind = classify_event(app, title, text)
    key = f"{kind}|{app}|{title}|{text}".lower()[:160]
    mono = time.monotonic()
    with _lock:
        if mono - _seen.get(key, -1e9) < _DEDUPE_SECONDS:
            return None
        _seen[key] = mono
        event = {"time": now.isoformat(timespec="seconds"), "app": app,
                 "title": title, "text": text, "kind": kind,
                 "announced": False, "reason": ""}
        announce, reason = decide_announce(event, now, cfg)
        event["reason"] = reason
        _events.append(event)
        del _events[:-100]
    if announce:
        event["announced"] = True
        msg = _announce_text(event)
        print(f"[Notifications] {msg}")
        if _announcer:
            try:
                _announcer(msg)
            except Exception as e:
                print(f"[Notifications] announce fail: {e}")
    return event


def get_events(limit: int = 10) -> list[dict]:
    with _lock:
        return list(_events[-limit:])


# ── Sources: winrt listener (guarded) + Phone Link title watch (fallback) ──

def _winrt_notifications() -> list[tuple[str, str, str]] | None:
    """Windows notification center se (app, title, text) list, ya None agar
    winrt package/access nahi hai. Har import guarded — missing package par
    fallback chalta hai, crash nahi."""
    if sys.platform != "win32":
        return None
    try:
        import asyncio

        async def _fetch():
            try:
                from winrt.windows.ui.notifications.management import (
                    UserNotificationListener,
                    UserNotificationListenerAccessStatus)
                from winrt.windows.ui.notifications import (
                    NotificationKinds, KnownNotificationBindings)
            except ImportError:
                from winsdk.windows.ui.notifications.management import (
                    UserNotificationListener,
                    UserNotificationListenerAccessStatus)
                from winsdk.windows.ui.notifications import (
                    NotificationKinds, KnownNotificationBindings)
            listener = UserNotificationListener.current
            status = await listener.request_access_async()
            if status != UserNotificationListenerAccessStatus.ALLOWED:
                return None
            notifs = await listener.get_notifications_async(
                NotificationKinds.TOAST)
            out = []
            for n in notifs:
                try:
                    app = n.app_info.display_info.display_name
                    binding = n.notification.visual.get_binding(
                        KnownNotificationBindings.TOAST_GENERIC)
                    texts = [t.text for t in binding.get_text_elements()]
                    out.append((str(app), texts[0] if texts else "",
                                " ".join(texts[1:]) if len(texts) > 1 else ""))
                except Exception:
                    continue
            return out

        return asyncio.run(_fetch())
    except Exception as e:
        print(f"[Notifications] winrt listener nahi chala ({e}) — "
              f"Phone Link title-watch fallback chalega")
        return None


def _window_titles() -> list[str]:
    """Visible window titles (Windows ctypes; dusre OS par khaali)."""
    if sys.platform != "win32":
        return []
    try:
        import ctypes
        from ctypes import wintypes
        titles: list[str] = []
        user32 = ctypes.windll.user32

        @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        def _cb(hwnd, _lparam):
            if user32.IsWindowVisible(hwnd):
                length = user32.GetWindowTextLengthW(hwnd)
                if length:
                    buf = ctypes.create_unicode_buffer(length + 1)
                    user32.GetWindowTextW(hwnd, buf, length + 1)
                    if buf.value.strip():
                        titles.append(buf.value.strip())
            return True

        user32.EnumWindows(_cb, 0)
        return titles
    except Exception:
        return []


def phone_link_present(titles: list[str] | None = None) -> bool:
    titles = _window_titles() if titles is None else titles
    return any("phone link" in t.lower() or "your phone" in t.lower()
               for t in titles)


def poll_once(titles: list[str] | None = None,
              winrt_items=None) -> list[dict]:
    """Ek poll: winrt mile to wahi, warna window titles se call watch."""
    global _last_source
    found: list[dict] = []
    items = _winrt_notifications() if winrt_items is None else winrt_items
    if items is not None:
        _last_source = "Windows notification listener (winrt)"
        for app, title, text in items:
            ev = record_event(app, title, text)
            if ev:
                found.append(ev)
        return found
    _last_source = "Phone Link / window-title watch (fallback)"
    for title in (_window_titles() if titles is None else titles):
        low = title.lower()
        if any(h in low for h in _CALL_HINTS) or (
                any(a in low for a in _CALL_APPS) and "call" in low):
            app = next((a.title() for a in _CALL_APPS if a in low),
                       "Phone Link")
            ev = record_event(app, title)
            if ev:
                found.append(ev)
    return found


def start_notifications(announce=None) -> str:
    """Integrator hook (main.py): start_notifications(announce=self.speak).
    Config me notifications_enabled false ho to thread nahi chalta."""
    global _thread, _running
    if announce is not None:
        set_announcer(announce)
    if not _config()["notifications_enabled"]:
        return ("Notifications band hain (config: notifications_enabled). "
                "'Notification sunao' bolo to chalu kar dunga.")
    if _running:
        return "Notification listener pehle se chal raha hai."
    _running = True

    def _loop():
        while _running:
            try:
                poll_once()
            except Exception as e:
                print(f"[Notifications] poll error: {e}")
            time.sleep(_POLL_SECONDS)

    _thread = threading.Thread(target=_loop, daemon=True,
                               name="notifications")
    _thread.start()
    return ("Notification/call listener chalu ho gaya. Phone Link khula ho "
            "to call par bolunga; pura notification text tabhi milega jab "
            "Windows notification access allow ho.")


def stop_notifications() -> str:
    global _running
    _running = False
    return "Notification listener band kar diya."


def notifications_status() -> str:
    cfg = _config()
    qh = cfg["notification_quiet_hours"]
    titles = _window_titles()
    return (
        f"Notifications: {'CHALU' if cfg['notifications_enabled'] else 'BAND'}"
        f" (listener {'chal raha hai' if _running else 'band hai'}, "
        f"source: {_last_source}). "
        f"Quiet hours: {qh['start']}-{qh['end']} "
        f"(call quiet hours me bhi "
        f"{'bolega' if cfg['notification_announce_calls'] else 'nahi bolega'}"
        f"). Phone Link window: "
        f"{'dikha' if phone_link_present(titles) else 'nahi dikha'}"
        f"{'' if sys.platform == 'win32' else ' (ye Windows par hi chalta hai)'}.")


# ── Tool handler ─────────────────────────────────────────────────────────────
# Improvement-list actions bhi yahin hain (feature 9 ka user-facing hissa):
# 'improvement list dikhao' / 'ye sudhaar note karo' — file data/improvements.md
# hai, JARVIS khud code kabhi nahi badalta.

def notifications(parameters: dict, response=None, player=None,
                  session_memory=None, speak=None) -> str:
    if speak is not None:
        set_announcer(speak)
    params = parameters or {}
    action = str(params.get("action") or "status").strip().lower()

    if action in ("enable", "start", "chalu"):
        try:
            from memory import config_manager as cm
            cm.save_notifications_enabled(True)
        except Exception:
            pass
        return start_notifications()
    if action in ("disable", "stop", "band"):
        try:
            from memory import config_manager as cm
            cm.save_notifications_enabled(False)
        except Exception:
            pass
        return stop_notifications() + " Config me bhi band kar diya."
    if action in ("set_quiet_hours", "quiet_hours"):
        start = str(params.get("quiet_start") or "22:00")
        end = str(params.get("quiet_end") or "07:00")
        try:
            from memory import config_manager as cm
            qh = cm.save_notification_quiet_hours(start, end)
        except Exception:
            qh = {"start": start, "end": end}
        return (f"Quiet hours set ho gaye: raat {qh['start']} se subah "
                f"{qh['end']} tak aam notification nahi bolunga, call "
                f"phir bhi bolunga (band karna ho to bolo).")
    if action in ("check", "check_now", "recent", "dikhao"):
        if _config()["notifications_enabled"]:
            poll_once()
        events = get_events(10)
        if not events:
            return ("Abhi koi naya notification/call nahi dikha, sir. "
                    + notifications_status())
        lines = [f"{e['time'][11:16]} [{e['kind']}] {e['app']}: "
                 f"{e['title']} {e['text']}".strip()
                 + ("" if e["announced"] else f" (chup raha: {e['reason']})")
                 for e in events]
        return "Recent notifications/calls:\n" + "\n".join(lines)
    if action in ("list_improvements", "improvements"):
        try:
            from memory.memory_manager import list_improvements
            return list_improvements()
        except Exception as e:
            return f"Improvement list nahi padh paya: {e}"
    if action in ("propose_improvement", "note_improvement"):
        title = str(params.get("title") or params.get("text") or "").strip()
        detail = str(params.get("detail") or "").strip()
        if not title:
            return "Kaunsa sudhaar note karu, sir? Ek line me batao."
        try:
            from memory.memory_manager import propose_change
            return propose_change(title, detail)
        except Exception as e:
            return f"Note nahi ho paya: {e}"
    if action in ("status", ""):
        return notifications_status()
    return ("Samajh nahi aaya. Bolo: 'notification sunao', 'call alert band "
            "karo', 'raat 10 se subah 7 tak chup raho', ya 'improvement "
            "list dikhao'.")


TOOL = {
    "name": "notifications",
    "description": (
        "Call/notification announcer + improvement list. Examples: "
        "'notification sunao / call alert chalu karo' (enable), 'call alert "
        "band karo' (disable), 'raat 10 baje se subah 7 tak chup raho' "
        "(set_quiet_hours quiet_start=22:00 quiet_end=07:00), 'koi "
        "notification aaya kya?' (check), 'improvement list dikhao' "
        "(list_improvements), 'ye sudhaar note karo...' "
        "(propose_improvement). HONEST LIMITS: full notification text only "
        "if Windows notification access is allowed (winrt); otherwise "
        "Phone Link/window-title call watch. Quiet hours me aam "
        "notification chup, call phir bhi bolta hai. JARVIS apna code khud "
        "kabhi nahi badalta — proposals data/improvements.md me jate hain, "
        "Mexo approve kare tab change hota hai."),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING",
                       "description": "enable | disable | status | check | set_quiet_hours | list_improvements | propose_improvement"},
            "quiet_start": {"type": "STRING",
                            "description": "Quiet hours start HH:MM 24h, e.g. 22:00"},
            "quiet_end": {"type": "STRING",
                          "description": "Quiet hours end HH:MM 24h, e.g. 07:00"},
            "title": {"type": "STRING",
                      "description": "Improvement title for propose_improvement"},
            "detail": {"type": "STRING",
                       "description": "Improvement detail for propose_improvement"},
        },
        "required": ["action"],
    },
    "handler": notifications,
}
