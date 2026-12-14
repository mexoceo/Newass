"""v8.9 LIVE screen kaam (PC): browser saamne khule, search dikhe,
aage ke command usi browser me (scroll/back/tab), sunna jaari.

Scroll/back/tab ke liye pyautogui ho to asal key dabti hai; na ho to
saaf bolta hai, jhootha daava nahi.
"""
from __future__ import annotations

import re
import urllib.parse
import webbrowser


def _clean(raw: str) -> str:
    s = re.sub(r"[?.!,]", " ", (raw or "").lower())
    return re.sub(r"\s+", " ", s).strip()


def parse(raw: str) -> tuple[str, str]:
    """(action, arg): browser_search/open_first/scroll_down/scroll_up/
    back/new_tab/copy_text/screenshot/tap_text/none."""
    s = _clean(raw)
    if not s:
        return ("none", "")
    if "browser" in s:
        q = s
        for w in ("browser me", "browser pe", "browser par", "browser kholo",
                  "browser khol ke", "browser", "search karo",
                  "search kar do", "search", "dhundho", "dikhao"):
            q = q.replace(w, " ")
        q = re.sub(r"\s+", " ", q).strip()
        return ("browser_search", q)
    if any(w in s for w in ("pehla wala kholo", "pehla kholo",
                            "first wala kholo", "pehla result")):
        return ("open_first", "")
    if any(w in s for w in ("naya tab", "new tab")):
        return ("new_tab", "")
    if any(w in s for w in ("upar scroll", "scroll up")) or s == "upar jao":
        return ("scroll_up", "")
    if any(w in s for w in ("neeche scroll", "scroll karo", "scroll down")) \
            or s == "neeche jao":
        return ("scroll_down", "")
    if s in ("back karo", "back") or "peeche jao" in s or "wapas jao" in s:
        return ("back", "")
    if "copy karo" in s or "text copy" in s:
        return ("copy_text", "")
    if "screenshot" in s:
        return ("screenshot", "")
    if "link dabao" in s or "par click karo" in s or "wala dabao" in s:
        target = s
        for w in ("link dabao", "par click karo", "wala dabao", "wala"):
            target = target.replace(w, " ")
        target = re.sub(r"\s+", " ", target).strip()
        if target:
            return ("tap_text", target)
    return ("none", "")


def _keys(*keys: str) -> bool:
    try:
        import pyautogui  # optional; na ho to saaf mana
        pyautogui.hotkey(*keys)
        return True
    except Exception:
        return False


def _scroll(clicks: int) -> bool:
    try:
        import pyautogui
        pyautogui.scroll(clicks)
        return True
    except Exception:
        return False


def do(action: str, arg: str = "") -> str:
    """Live kaam karke jawab wali line do."""
    if action == "browser_search":
        q = arg or "cricket score"
        webbrowser.open(
            "https://www.google.com/search?q=" + urllib.parse.quote(q))
        return (f'Browser me "{q}" search kar diya, Mexo. Dekho screen '
                "par. Aage bolo, main sun raha hu.")
    if action == "scroll_down":
        return ("Neeche scroll kar diya, Mexo." if _scroll(-600)
                else "Scroll ke liye pyautogui chahiye, Mexo: "
                     "pip install pyautogui")
    if action == "scroll_up":
        return ("Upar scroll kar diya, Mexo." if _scroll(600)
                else "Scroll ke liye pyautogui chahiye, Mexo: "
                     "pip install pyautogui")
    if action == "back":
        return ("Back kar diya, Mexo." if _keys("alt", "left")
                else "Back ke liye pyautogui chahiye, Mexo.")
    if action == "new_tab":
        return ("Naya tab khol diya, Mexo." if _keys("ctrl", "t")
                else "Naya tab ke liye pyautogui chahiye, Mexo.")
    if action == "open_first":
        # Tab se pehle result par jaakar Enter (browser ke hisaab se
        # kuch Tab aur lag sakte hain — saaf bataya gaya hai).
        ok = _keys("tab") and _keys("enter")
        return ("Pehla wala kholne ki koshish ki, Mexo. Na khule to "
                "phir bolo." if ok
                else "Pehla kholne ke liye pyautogui chahiye, Mexo.")
    if action == "copy_text":
        return ("Copy kar diya, Mexo." if _keys("ctrl", "c")
                else "Copy ke liye pyautogui chahiye, Mexo.")
    if action == "screenshot":
        return ("Screenshot le liya, Mexo." if _keys("printscreen")
                else "Screenshot ke liye pyautogui chahiye, Mexo.")
    if action == "tap_text":
        return (f'"{arg}" par click PC par pakka nahi hota, Mexo. '
                "Browser me dekh ke bolo, main scroll/search kar dunga.")
    return "Ye live kaam samajh nahi aaya, Mexo."
