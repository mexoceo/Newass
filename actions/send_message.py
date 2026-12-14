"""
send_message — messaging with logic: pehle dekho, phir karo, phir verify.

Old flow (the bug): Win -> type "WhatsApp" -> Enter -> Ctrl+F -> type
receiver -> Enter -> type message -> Enter -> claim "sent", even when
WhatsApp was not installed and the typing landed in Microsoft Store.

New flow, every step verified, stop honestly at the first failure:
  1. PREFLIGHT  core.apps.check_app — installed? running? If not, STOP:
                "Sir, WhatsApp install nahi hai... Web kholu ya install
                karu?" Nothing is opened, nothing typed.
  2. OPEN       launch/focus via shortcut/exe/Appx, then poll the real
                foreground window. Store/Search/wrong app = abort typing.
  3. LOGIN      title hint for QR/login -> stop and tell the user; the
                model screenshot-verifies chat list vs QR (prompt).
  4. OPEN CHAT  receiver ki chat list me DIKH rahi hai to usi row par
                verified click (search bilkul nahi). Nahi dikhe tabhi
                Ctrl+F search, phir result row par verified click —
                andha Enter nahi. Message text search box me KABHI nahi.
  5. VERIFY+TYPE header me receiver ka naam screenshot-verify, phir
                message box (neeche wala) verified-focus karke paste
                (NOT sent yet). Header galat = type bilkul nahi, ek
                retry, phir ruk kar user se poochho.
  6. CONFIRM    core.confirm on-screen gate: "Mexo ko ye message bheju?"
                Only the user's CONFIRM press sends. No UI -> typed but
                NOT sent, reported honestly.
  7. SEND+VERIFY Enter, then foreground re-check; report truthfully.
Web platforms (Instagram/Messenger/WhatsApp Web): browser kholo, phir
model screenshot se login/chat verify kare — code andha type nahi karta.
"""
import json
import re
import sys
import time
from pathlib import Path

try:
    import pyautogui
    pyautogui.FAILSAFE = True
    pyautogui.PAUSE = 0.06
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


def _get_os() -> str:
    try:
        cfg = json.loads(
            (_base_dir() / "config" / "api_keys.json").read_text(encoding="utf-8"))
        return cfg.get("os_system", "windows").lower()
    except Exception:
        return "windows"


def _require_pyautogui():
    if not _PYAUTOGUI:
        raise RuntimeError("PyAutoGUI not installed. Run: pip install pyautogui")


def _paste_text(text: str) -> None:
    _require_pyautogui()
    paste_hotkey = ("command", "v") if _get_os() == "mac" else ("ctrl", "v")
    if _PYPERCLIP:
        pyperclip.copy(text)
        time.sleep(0.15)
        pyautogui.hotkey(*paste_hotkey)
        time.sleep(0.1)
    else:
        pyautogui.write(text, interval=0.03)


def _clear_and_paste(text: str) -> None:
    _require_pyautogui()
    select_all = ("command", "a") if _get_os() == "mac" else ("ctrl", "a")
    pyautogui.hotkey(*select_all)
    time.sleep(0.1)
    pyautogui.press("delete")
    time.sleep(0.1)
    _paste_text(text)


# ── Verification helpers (monkeypatchable in tests) ──────────────────────────

def _apps():
    from core import apps
    return apps


def _foreground_ok(app_name: str) -> tuple[bool, str]:
    """Is the target app really the foreground window right now?"""
    apps = _apps()
    win = apps.foreground_window()
    if win is None:
        return (_get_os() != "windows", "foreground window dikh nahi raha")
    if apps.window_matches_app(win, app_name):
        return True, f"'{win.title}' samne hai"
    return False, f"samne '{win.title}' hai, {app_name} nahi"


def _login_hint(app_name: str) -> str:
    win = _apps().foreground_window()
    title = (getattr(win, "title", "") or "").lower() if win else ""
    for hint in ("qr", "log in", "login", "sign in", "scan"):
        if hint in title:
            return hint
    return ""


_DESKTOP_APPS = {"whatsapp": "WhatsApp", "telegram": "Telegram",
                 "signal": "Signal", "discord": "Discord"}
_WEB_APPS = {"instagram": "https://www.instagram.com/direct/inbox/",
             "messenger": "https://www.messenger.com/",
             "whatsapp web": "https://web.whatsapp.com/",
             "telegram web": "https://web.telegram.org/"}



# ── Chat-open verification (chat row vs search box vs message box) ─────────
# Old bug (Telegram): chat list me "Mexo Singh" dikh raha tha, phir bhi
# search me naam likha aur "hello" bhi search box me type kar diya.
# Vision helpers computer_control se aate hain; tests inhe monkeypatch
# karte hain. Vision uplabdh na ho to (None) purana flow CONFIRM gate ke
# saath chalta hai, lekin header mismatch (False) par type HARGIZ nahi.

def _cc():
    from actions import computer_control
    return computer_control


def _vision_available() -> bool:
    try:
        return bool(_cc()._get_api_key())
    except Exception:
        return False


def _name_matches(header: str, receiver: str) -> bool:
    """Header text receiver se match karta hai? Token-wise, case-free."""
    norm = lambda t: re.findall(r"[a-z0-9]+", (t or "").lower())
    h, r = norm(header), norm(receiver)
    return bool(r) and all(tok in h for tok in r)


def _find_chat_row(receiver: str):
    """Chat list me receiver ki row dikhe to centre coords, warna None."""
    try:
        return _cc()._screen_find(
            f"'{receiver}' chat row in the chat list (person name + "
            f"photo in the list) — NOT the search box at the top and "
            f"NOT the message box at the bottom")
    except Exception:
        return None


def _click_chat_row(receiver: str) -> str:
    """Visible chat row par verified click; header verify ke saath."""
    return _cc()._screen_click_verified(
        f"'{receiver}' chat row in the chat list",
        expected=(f"'{receiver}' ki chat khuli hai, upar header me "
                  f"'{receiver}' naam hai aur neeche message box hai"))


def _verify_header(receiver: str) -> tuple[bool | None, str]:
    """Khuli chat ka header receiver hi hai? (True|False|None, detail).
    Search box me likha naam header NAHI mana jayega."""
    try:
        reply = _cc()._vision_ask(
            f"Is a chat conversation open whose HEADER (top of the chat "
            f"pane) shows exactly the name '{receiver}', with a message "
            f"box at the bottom? Text typed in a search box does NOT "
            f"count. Reply ONLY 'YES' or 'NO: <header name you see>'.")
    except Exception:
        reply = None
    if reply is None:
        return None, "header verify nahi ho paya (vision uplabdh nahi)"
    ok = _cc()._parse_verify_reply(reply)
    return ok, reply[:120]


def _focus_message_box(receiver: str) -> tuple[bool | None, str]:
    """Message box (chat ke NEECHE wala input) verified-focus karo.
    Search box par click ho jaye to False — wahan message kabhi nahi."""
    try:
        result = _cc()._screen_click_verified(
            "message box at the bottom of the open chat "
            "('Type a message' / 'Message' input) — NOT the search box",
            expected=(f"'{receiver}' chat ka message box focus me hai, "
                      f"header me '{receiver}' hai"))
    except Exception as e:
        return None, str(e)
    if result.startswith("Clicked"):
        return True, result
    if result.startswith("[UNVERIFIED]"):
        return None, result
    return False, result


def _verify_message_in_box(message: str) -> tuple[bool | None, str]:
    """Paste ke baad: text message box me hai, search box me to nahi?"""
    try:
        reply = _cc()._vision_ask(
            f"Is the text '{message[:60]}' visible inside the MESSAGE "
            f"box at the bottom of the open chat (not sent yet), and "
            f"NOT inside any search box? Reply ONLY 'YES' or "
            f"'NO: <where the text actually is>'.")
    except Exception:
        reply = None
    if reply is None:
        return None, "message-box verify nahi ho paya"
    return _cc()._parse_verify_reply(reply), reply[:120]


def _desktop_send(app_name: str, receiver: str, message: str) -> str:
    apps = _apps()

    # 1) PREFLIGHT — installed hai ya nahi? Nahi to yahin ruk jao.
    status = apps.check_app(app_name)
    if not status.installed:
        return apps.not_installed_message(app_name)

    # 2) OPEN + VERIFY foreground (Store/Search aaya to type bilkul nahi).
    ok, detail = apps.launch_app(app_name)
    if not ok:
        return (f"{app_name} sahi se nahi khula — {detail} "
                f"Message NAHI bheja gaya.")
    time.sleep(1.0)

    # 3) LOGIN hint — QR/login dikhe to ruk kar batao.
    if _login_hint(app_name):
        return (f"Sir, {app_name} khula hai lekin login nahi lag raha "
                f"(QR/login screen). Pehle phone se QR scan karke login "
                f"kar lo, phir main message bhej dunga. "
                f"Message NAHI bheja gaya. [NEEDS_LOGIN] Screenshot lekar "
                f"confirm karo ki chat list dikh rahi hai ya QR code.")

    # 4) OPEN CHAT — pehle dekho: chat list me receiver dikh raha hai?
    ok, detail = _foreground_ok(app_name)
    if not ok:
        return (f"Ruk gaya: {detail}. Galat jagah type nahi karunga. "
                f"Message NAHI bheja gaya.")
    _require_pyautogui()

    def _open_via_search() -> str:
        """Search sirf tab jab chat dikh nahi rahi. Result row par
        verified click; andha Enter sirf vision na ho tab, header
        verify uske baad bhi hoga. '' = chat khul gayi (aage badho)."""
        ok_s, detail_s = _foreground_ok(app_name)
        if not ok_s:
            return f"Ruk gaya search se pehle: {detail_s}."
        search_hotkey = ("command", "f") if _get_os() == "mac" else ("ctrl", "f")
        pyautogui.hotkey(*search_hotkey)
        time.sleep(0.5)
        ok_s, detail_s = _foreground_ok(app_name)
        if not ok_s:
            return f"Ruk gaya search se pehle: {detail_s}."
        _clear_and_paste(receiver)          # search me sirf NAAM jayega
        time.sleep(1.2)
        ok_s, detail_s = _foreground_ok(app_name)
        if not ok_s:
            return f"Ruk gaya: {detail_s}."
        if _find_chat_row(receiver):
            result = _click_chat_row(receiver)
            if result.startswith("Clicked") or \
                    result.startswith("[UNVERIFIED]"):
                time.sleep(0.8)
                return ""
            return result
        if _vision_available():
            # Vision hai aur row nahi mili = contact nahi mila / galat
            # naam. Andha Enter karke galat chat mat kholo.
            pyautogui.press("escape")
            return (f"[NEEDS_VERIFY] Search me '{receiver}' ki chat nahi "
                    f"mili {app_name} par. Naam sahi hai? Screenshot "
                    f"dekh kar batao. Message NAHI bheja gaya.")
        pyautogui.press("enter")            # vision nahi: purana rasta,
        time.sleep(1.0)                     # header verify aage hoga
        return ""

    def _open_chat() -> str:
        """'' = sahi chat khuli (ya vision-na-hone par aage verify hoga)."""
        if _find_chat_row(receiver):
            # Chat DIKH rahi hai — seedha row click, search bilkul nahi.
            result = _click_chat_row(receiver)
            if result.startswith("Clicked") or \
                    result.startswith("[UNVERIFIED]"):
                time.sleep(0.8)
                return ""
            # Row click verify fail — ek baar search se koshish karo.
            print(f"[SendMessage] row click fail, search fallback: {result}")
        return _open_via_search()

    err = _open_chat()
    if err:
        return err if "NAHI" in err else f"{err} Message NAHI bheja gaya."

    # 5) HEADER VERIFY — galat chat khuli to type HARGIZ nahi.
    header_ok, header_detail = _verify_header(receiver)
    if header_ok is False:
        # Ek retry: dobara sahi chat kholne ki koshish.
        print(f"[SendMessage] header mismatch, retry: {header_detail}")
        err = _open_chat()
        if not err:
            header_ok, header_detail = _verify_header(receiver)
        if err or header_ok is False:
            return (f"[NEEDS_VERIFY] Khuli chat ka header '{receiver}' "
                    f"se match nahi hua ({header_detail}). Galat chat me "
                    f"message type NAHI kiya, bheja bhi nahi. Screen dekh "
                    f"kar sahi chat kholo ya naam confirm karo.")
    ok, detail = _foreground_ok(app_name)
    if not ok:
        return (f"Chat khulne ke baad {detail}. Message type NAHI kiya, "
                f"bheja bhi nahi.")

    # 5b) MESSAGE BOX focus verify — message sirf neeche wale box me.
    focus_ok, focus_detail = _focus_message_box(receiver)
    if focus_ok is False:
        return (f"[NEEDS_VERIFY] Message box sahi se focus nahi hua "
                f"({focus_detail}). Search box me message type nahi "
                f"karunga — message NAHI bheja gaya. Screen dekh kar "
                f"batao.")
    _paste_text(message)
    time.sleep(0.3)
    in_box, box_detail = _verify_message_in_box(message)
    if in_box is False:
        return (f"[NEEDS_VERIFY] Message sahi box me nahi gaya "
                f"({box_detail}). Bheja NAHI hai — screen dekh kar "
                f"galat jagah se hata do, phir mujhe bolo.")
    ok, detail = _foreground_ok(app_name)
    if not ok:
        return (f"Message type ho gaya tha lekin ab {detail}. "
                f"Bheja NAHI hai — screen dekh kar batao.")

    # 6) CONFIRM gate — user ke CONFIRM dabane par hi send hoga.
    def _send_now() -> str:
        # Bhejne se theek pehle header dobara verify — beech me chat
        # badal gayi ho to galat bande ko nahi jayega.
        h_ok, h_detail = _verify_header(receiver)
        if h_ok is False:
            return (f"Send nahi kiya: khuli chat ka header '{receiver}' "
                    f"nahi hai ({h_detail}). Sahi chat khol kar batao.")
        ok2, detail2 = _foreground_ok(app_name)
        if not ok2:
            return (f"Send nahi kiya: {detail2}. Message box me type hai, "
                    f"{app_name} samne laakar khud Enter dabao ya mujhe bolo.")
        pyautogui.press("enter")
        time.sleep(0.8)
        ok3, detail3 = _foreground_ok(app_name)
        if ok3:
            return (f"Message bhej diya {receiver} ko {app_name} par. "
                    f"Screenshot se verify kar lo ki chat me dikh raha hai.")
        return (f"Enter dabaa diya lekin verify nahi ho paya ({detail3}). "
                f"Screen dekh kar confirm karo message gaya ya nahi.")

    try:
        from core import confirm
        return confirm.request(
            key="send_message",
            title=f"{app_name} par {receiver} ko message bheju?",
            detail=message,
            run=_send_now)
    except Exception:
        return (f"Message {receiver} ki chat me type kar diya hai lekin "
                f"ABHI BHEJA NAHI hai. Screen par dekh kar Enter dabao, "
                f"ya mujhe bolo to main bhej dunga.")


def _open_browser_url(url: str) -> bool:
    import webbrowser
    try:
        webbrowser.open(url)
        time.sleep(4.0)
        return True
    except Exception as e:
        print(f"[SendMessage] ⚠️ Could not open browser: {e}")
        return False


def _web_send(platform: str, url: str, receiver: str, message: str) -> str:
    if not _open_browser_url(url):
        return f"Browser me {platform} nahi khul paya. Message NAHI bheja gaya."
    return (
        f"[NEEDS_VERIFY] {platform} browser me khol diya hai ({url}). "
        f"Ab screenshot lo aur dekho: (1) login hai ya login page hai — "
        f"login page hai to user ko bolo pehle login kare, message mat bhejo; "
        f"(2) '{receiver}' ki chat list me dikh rahi hai to usi row par "
        f"click karo (search mat karo); na dikhe tabhi search karo aur "
        f"result row click karo; (3) screenshot se confirm karo header "
        f"me '{receiver}' hi hai — search box me likha naam header nahi "
        f"hota; (4) message SIRF neeche wale message box me type karo, "
        f"search box me kabhi nahi; screenshot se verify karo text "
        f"message box me hai, user se confirm karke hi Enter dabao. "
        f"Header match na ho to ruk kar user se poochho. Bina verify "
        f"kiye 'bhej diya' mat bolo.")


def _resolve(platform_str: str):
    key = (platform_str or "").lower().strip()
    for alias, canon in (("wp", "whatsapp"), ("wapp", "whatsapp"),
                         ("tg", "telegram"), ("ig", "instagram"),
                         ("insta", "instagram"), ("fb", "messenger"),
                         ("facebook", "messenger")):
        if key == alias:
            key = canon
    if key in _WEB_APPS:
        return ("web", key, _WEB_APPS[key])
    for canon, display in _DESKTOP_APPS.items():
        if canon in key:
            return ("desktop", display, "")
    if key in ("instagram", "messenger"):
        return ("web", key, _WEB_APPS[key])
    return ("desktop", platform_str.strip().title() or "WhatsApp", "")


def send_message(parameters: dict, response=None, player=None,
                 session_memory=None) -> str:
    params = parameters or {}
    receiver = (params.get("receiver") or "").strip()
    message_text = (params.get("message_text") or "").strip()
    platform = (params.get("platform") or "whatsapp").strip()
    if not receiver:
        return "Kise message bhejna hai, naam batao."
    if not message_text:
        return "Message me kya likhna hai, wo batao."
    if not _PYAUTOGUI:
        return "PyAutoGUI install nahi hai — desktop control nahi kar sakta."
    preview = message_text[:50] + ("…" if len(message_text) > 50 else "")
    print(f"[SendMessage] 📨 {platform} → {receiver}: {preview}")
    if player:
        player.write_log(f"[msg] {platform} → {receiver}")
    try:
        kind, name, url = _resolve(platform)
        result = (_desktop_send(name, receiver, message_text)
                  if kind == "desktop"
                  else _web_send(name, url, receiver, message_text))
    except Exception as e:
        result = (f"Message nahi bhej paya: {e}. "
                  f"Screen dekh lo, kuch galat jagah type to nahi hua.")
    print(f"[SendMessage] {result}")
    if player:
        player.write_log(f"[msg] {result}")
    return result


TOOL = {
    "name": "send_message",
    "description": (
        "Send a message to a person on WhatsApp/Telegram/Signal/Discord "
        "(desktop app) or Instagram/Messenger/WhatsApp Web (browser). "
        "Examples: 'WhatsApp par Mexo ko message karo ki kal aa raha hu', "
        "'Telegram par Rahul ko bhej da'. SAFETY/LOGIC BUILT IN: it first "
        "checks the app is INSTALLED — if WhatsApp is not installed it "
        "stops and says so (offering WhatsApp Web/install), it never types "
        "into Microsoft Store/Search. It verifies the real app window is "
        "in front before typing, checks login/QR, clicks the visible "
        "chat row first (search only if not visible), screenshot-verifies "
        "the chat header matches the receiver and that the message went "
        "into the message box (never the search box), then "
        "puts a CONFIRM button on screen — the message is sent only when "
        "the user presses CONFIRM. If the result contains [NEEDS_VERIFY] "
        "or [NEEDS_LOGIN], take a screenshot, check login/chat yourself, "
        "and only then continue; never claim 'bhej diya' without evidence. "
        "Report the tool result truthfully in the user's language "
        "(Hindi/English/Bhojpuri)."),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "receiver": {"type": "STRING",
                         "description": "Recipient contact name, e.g. 'Mexo'"},
            "message_text": {"type": "STRING",
                             "description": "Exact message to send"},
            "platform": {"type": "STRING",
                         "description": "whatsapp | telegram | signal | discord | instagram | messenger | whatsapp web"},
        },
        "required": ["receiver", "message_text", "platform"],
    },
    "handler": send_message,
}
