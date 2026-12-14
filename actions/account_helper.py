"""Account / login help — signup-login page kholo, madad karo, password par RUKO.

Mexo ke usool, bilkul saaf:
- Named site ka signup/login page browser me khulta hai (logged-in Chrome
  profile, browser_control wala session).
- Sirf wahi non-secret details bhari jati hain jo USER ne khud di hain
  (naam, email, username...). Kuch invent nahi hota — fake-data account
  kabhi nahi banta. Detail nahi di to poochha jata hai, guess nahi.
- Password / OTP / captcha / PIN / CVV field dikhte hi WAHI RUK jata hai
  aur Hindi me bolta hai: "sir, ye aap khud type karo". Password kabhi
  manga, type, store ya log nahi hota. Provided details bhi kahin save
  nahi hoti (memory me bhi nahi — memory_manager secret guard bhi hai).
- Signup/submit button tab tak nahi dabta jab tak password wala hissa
  user khud na bhar de; submit hamesha user ke confirm ke baad.
- Logout command par: pehle screen CONFIRM, phir logout click, phir
  screenshot + page title se verify ki login page aa gaya.
"""

from __future__ import annotations

import re
import sys
from datetime import datetime
from pathlib import Path


def _base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent


SHOTS_DIR = _base_dir() / "data" / "account_shots"

# Named sites -> (signup, login, logout-or-home) URLs. Unknown site: user se
# exact https URL manga jata hai; search result guess karke nahi khulta.
SITES = {
    "instagram": ("https://www.instagram.com/accounts/emailsignup/",
                  "https://www.instagram.com/accounts/login/",
                  "https://www.instagram.com/"),
    "facebook": ("https://www.facebook.com/reg/",
                 "https://www.facebook.com/login/",
                 "https://www.facebook.com/"),
    "youtube": ("https://accounts.google.com/signup",
                "https://accounts.google.com/signin",
                "https://www.youtube.com/"),
    "google": ("https://accounts.google.com/signup",
               "https://accounts.google.com/signin",
               "https://myaccount.google.com/"),
    "gmail": ("https://accounts.google.com/signup",
              "https://accounts.google.com/signin",
              "https://mail.google.com/"),
    "telegram": ("https://web.telegram.org/",
                 "https://web.telegram.org/",
                 "https://web.telegram.org/"),
    "whatsapp": ("https://web.whatsapp.com/",
                 "https://web.whatsapp.com/",
                 "https://web.whatsapp.com/"),
    "x": ("https://x.com/i/flow/signup", "https://x.com/i/flow/login",
          "https://x.com/home"),
    "twitter": ("https://x.com/i/flow/signup", "https://x.com/i/flow/login",
                "https://x.com/home"),
    "github": ("https://github.com/signup", "https://github.com/login",
               "https://github.com/"),
    "chatgpt": ("https://chatgpt.com/auth/login",
                "https://chatgpt.com/auth/login", "https://chatgpt.com/"),
    "claude": ("https://claude.ai/login", "https://claude.ai/login",
               "https://claude.ai/"),
}
_ALIASES = {"insta": "instagram", "ig": "instagram", "fb": "facebook",
            "yt": "youtube", "wa": "whatsapp", "tg": "telegram"}

# Field classification — the heart of "password par ruko". Pure function,
# mock page descriptors se test hoti hai.
_SECRET_HINTS = ("password", "passwd", "otp", "one-time", "one_time",
                 "verification code", "captcha", "recaptcha", "pin",
                 "cvv", "card number", "security code", "2fa",
                 "authenticator", "secret")
# User-provided non-secret fields we may fill, by canonical name.
_SAFE_FIELDS = {
    "name": ("name", "full name", "fullname", "first name", "firstname"),
    "first_name": ("first name", "firstname", "given name"),
    "last_name": ("last name", "lastname", "surname", "family name"),
    "email": ("email", "e-mail", "mail"),
    "username": ("username", "user name", "handle"),
    "phone": ("phone", "mobile", "telephone", "contact number"),
    "city": ("city", "location"),
    "website": ("website", "url", "site"),
}


def classify_field(descriptor: dict) -> str:
    """'secret' (password/OTP/captcha — STOP, user types it) or 'safe'."""
    d = descriptor or {}
    ftype = str(d.get("type") or "").lower()
    if ftype in ("password",):
        return "secret"
    hay = " ".join(str(d.get(k) or "") for k in
                   ("name", "id", "autocomplete", "label", "placeholder",
                    "aria_label")).lower()
    if any(h in hay for h in _SECRET_HINTS):
        return "secret"
    # OTP boxes are often plain tel/text inputs named code/otp with maxlength.
    if re.search(r"\b(code|otp)\b", hay) and str(d.get("maxlength") or "") in (
            "4", "5", "6", "8"):
        return "secret"
    return "safe"


def canonical_field(name: str) -> str:
    """Map a user/model supplied field name to a safe canonical name, or ''
    if it is secret/unknown (unknown fields are never filled)."""
    n = re.sub(r"[^a-z ]", " ", str(name or "").lower()).strip()
    n = re.sub(r"\s+", " ", n)
    if not n or any(h in n for h in _SECRET_HINTS):
        return ""
    for canon, hints in _SAFE_FIELDS.items():
        if n == canon.replace("_", " ") or n in hints:
            return canon
    return ""


def plan_fill(page_fields: list[dict], provided: dict) -> dict:
    """Decide, BEFORE touching the page, what may be filled and where to stop.

    Returns {fill: {selector_index: value}, filled_names: [...],
             stop_at: [secret field labels], refused: [provided keys]}.
    Only user-provided, canonical-safe values are planned. A secret field on
    the page always lands in stop_at — the caller fills the safe fields,
    then stops and asks the user to type the secret themselves."""
    safe_provided: dict[str, str] = {}
    refused: list[str] = []
    for key, value in (provided or {}).items():
        canon = canonical_field(key)
        if not canon or not str(value or "").strip():
            if str(value or "").strip():
                refused.append(str(key))
            continue
        safe_provided[canon] = str(value).strip()
    fill: dict[int, str] = {}
    filled: list[str] = []
    stop_at: list[str] = []
    for i, field in enumerate(page_fields or []):
        label = str(field.get("label") or field.get("name")
                    or field.get("placeholder") or field.get("type")
                    or "field")
        if classify_field(field) == "secret":
            stop_at.append(label)
            continue
        hay = " ".join(str(field.get(k) or "") for k in
                       ("name", "id", "autocomplete", "label",
                        "placeholder", "aria_label")).lower()
        for canon, hints in _SAFE_FIELDS.items():
            if canon in safe_provided and canon not in filled and any(
                    h in hay for h in hints):
                fill[i] = safe_provided[canon]
                filled.append(canon)
                break
    return {"fill": fill, "filled_names": filled,
            "stop_at": stop_at, "refused": refused}


def site_urls(site: str, url: str = "") -> tuple[str, tuple | None]:
    """(canonical_name, (signup, login, home)) or ('', None) if unknown.
    An explicit https URL from the user is accepted as-is for all three."""
    name = _ALIASES.get(str(site or "").strip().lower(),
                        str(site or "").strip().lower())
    if name in SITES:
        return name, SITES[name]
    u = str(url or "").strip()
    if u.startswith("https://"):
        return (name or u), (u, u, u)
    return "", None


# ── Browser flow (Playwright persistent profile via browser_control) ────────

async def _shot(page, name: str) -> str:
    try:
        SHOTS_DIR.mkdir(parents=True, exist_ok=True)
        path = SHOTS_DIR / f"{name}-{datetime.now():%Y%m%d-%H%M%S}.png"
        await page.screenshot(path=str(path))
        return str(path)
    except Exception:
        return ""


async def _page_fields(page) -> list[dict]:
    try:
        return await page.evaluate(
            """() => Array.from(document.querySelectorAll('input,textarea'))
              .filter(e => e.offsetParent !== null)
              .map(e => ({type: e.type||'', name: e.name||'', id: e.id||'',
                autocomplete: e.autocomplete||'',
                placeholder: e.placeholder||'',
                aria_label: e.getAttribute('aria-label')||'',
                maxlength: e.maxLength>0 ? String(e.maxLength) : '',
                label: (e.labels && e.labels[0])
                  ? e.labels[0].innerText : ''}))""")
    except Exception:
        return []


async def _open_and_fill(page, site: str, target_url: str, mode: str,
                         provided: dict) -> str:
    await page.goto(target_url, wait_until="domcontentloaded", timeout=45000)
    await page.wait_for_timeout(2500)
    title = ""
    try:
        title = await page.title()
    except Exception:
        pass
    fields = await _page_fields(page)
    plan = plan_fill(fields, provided)
    # Fill ONLY the planned safe fields, by index among visible inputs.
    inputs = page.locator("input:visible, textarea:visible")
    for idx, value in plan["fill"].items():
        try:
            await inputs.nth(idx).fill(value, timeout=5000)
        except Exception:
            pass
    await _shot(page, f"{site}-{mode}")
    filled_txt = (f" Maine ye details bhar di hain jo aapne di thi: "
                  f"{', '.join(plan['filled_names'])}."
                  if plan["filled_names"] else "")
    refused_txt = (f" Ye cheezein main nahi bharunga/store nahi karunga: "
                   f"{', '.join(plan['refused'])}."
                   if plan["refused"] else "")
    if plan["stop_at"]:
        return (f"[NEEDS_USER_INPUT] {site.title()} ka {mode} page khul gaya "
                f"hai (title: {title or '?'}).{filled_txt}{refused_txt} "
                f"Ab password/OTP/captcha wala hissa aa gaya hai — sir, ye "
                f"aap KHUD type karo, main password kabhi nahi mangunga, "
                f"type karunga ya store karunga. Bharne ke baad bolo "
                f"'ho gaya', phir main aage verify kar dunga. "
                f"Submit maine NAHI dabaya hai.")
    if mode == "signup" and not provided:
        return (f"[NEEDS_USER_INPUT] {site.title()} ka signup page khul gaya "
                f"hai (title: {title or '?'}). Account aapki asli details "
                f"se hi banega — fake naam/email main nahi dalunga. Naam, "
                f"email, username jo bharna hai wo batao, main bhar dunga; "
                f"password wala hissa aap khud type karna.")
    return (f"{site.title()} ka {mode} page khul gaya hai "
            f"(title: {title or '?'}).{filled_txt}{refused_txt} "
            f"Screen dekh lo — aage ka step (submit/login) aapke confirm "
            f"ke baad hi hoga.")


async def _logout(page, site: str, home_url: str) -> str:
    await page.goto(home_url, wait_until="domcontentloaded", timeout=45000)
    await page.wait_for_timeout(2500)
    async def _click_text(texts) -> bool:
        for t in texts:
            try:
                loc = page.get_by_text(t, exact=False).first
                if await loc.count() and await loc.is_visible():
                    await loc.click(timeout=5000)
                    await page.wait_for_timeout(1500)
                    return True
            except Exception:
                continue
        return False

    logout_texts = ["Log out", "Log Out", "Logout", "Sign out", "Sign Out"]
    if not await _click_text(logout_texts):
        # Logout aksar profile/menu ke andar hota hai.
        if await _click_text(["Profile", "Account", "Settings", "More"]):
            await _click_text(logout_texts)
    await page.wait_for_timeout(2000)
    shot = await _shot(page, f"{site}-logout")
    title = ""
    try:
        title = await page.title()
    except Exception:
        pass
    url = (page.url or "").lower()
    fields = await _page_fields(page)
    login_wall = (any(s in url for s in ("/login", "signin", "/accounts/login"))
                  or any(classify_field(f) == "secret" for f in fields))
    if login_wall:
        return (f"{site.title()} se logout ho gaya — login page wapas aa gaya "
                f"hai (title: {title or '?'}) screenshot se verify bhi ho "
                f"gaya{': ' + shot if shot else ''}.")
    return (f"[NEEDS_VERIFY] {site.title()} par logout click try kiya lekin "
            f"login page ka saboot nahi mila (title: {title or '?'}, "
            f"screenshot: {shot or 'nahi mila'}). Screen dekh kar confirm "
            f"karo — bina saboot 'logout ho gaya' mat bolo.")


def _run_browser(coro_fn) -> str:
    try:
        from actions.browser_control import _registry
        sess = _registry.get("chrome")

        async def _go():
            page = await sess._get_page()
            return await coro_fn(page)

        return sess.run(_go(), timeout=120)
    except Exception as e:
        return (f"Browser me page nahi khul paya: {e}. Chrome khula hai ya "
                f"nahi screen par dekh lo — kuch bhara/submit NAHI hua.")


def _confirm(key: str, title: str, detail: str, run) -> str:
    try:
        from core import confirm
        return confirm.request(key=key, title=title, detail=detail, run=run)
    except Exception:
        return ("Confirm button nahi dikha paya, isliye kuch NAHI kiya. "
                "Screen dekh kar batao.")


def account_helper(parameters: dict, response=None, player=None,
                   session_memory=None, speak=None) -> str:
    params = parameters or {}
    action = str(params.get("action") or "").strip().lower()
    site_raw = str(params.get("site") or "").strip()
    url = str(params.get("url") or "").strip()
    provided = {}
    for key in ("name", "first_name", "last_name", "email", "username",
                "phone", "city", "website"):
        val = str(params.get(key) or "").strip()
        if val:
            provided[key] = val
    # Secret params are refused outright, never echoed back or stored.
    refused_secret = [k for k in ("password", "otp", "captcha", "pin")
                      if str(params.get(k) or "").strip()]

    if action in ("open_signup", "signup", "open_login", "login",
                  "fill_details", "logout", "check_login"):
        site, urls = site_urls(site_raw, url)
        if not urls:
            return (f"'{site_raw or '?'}' site pehchani nahi. Instagram, "
                    f"Facebook, YouTube, Telegram, WhatsApp, X, GitHub, "
                    f"ChatGPT, Claude me se batao, ya site ka exact "
                    f"https:// wala link do — guess karke galat site nahi "
                    f"kholunga.")
        signup_url, login_url, home_url = urls
        if action in ("open_signup", "signup"):
            result = _run_browser(
                lambda page: _open_and_fill(page, site, signup_url,
                                            "signup", provided))
        elif action in ("open_login", "login", "fill_details"):
            result = _run_browser(
                lambda page: _open_and_fill(page, site, login_url,
                                            "login", provided))
        elif action == "check_login":
            result = _run_browser(
                lambda page: _open_and_fill(page, site, home_url,
                                            "home", {}))
        else:  # logout — confirm gate first, always
            return _confirm(
                "account_logout",
                f"{site.title()} se logout karu?",
                "Logout ke baad dobara login aapko khud karna hoga "
                "(password main kabhi type nahi karta).",
                lambda: _run_browser(
                    lambda page: _logout(page, site, home_url)))
        if refused_secret:
            result += (" Aur haan — password/OTP mujhe mat bhejo, wo sirf "
                       "aap khud page par type karo; maine use store/log "
                       "nahi kiya.")
        return result

    return ("Samajh nahi aaya. Bolo: 'Instagram par account banao', "
            "'Facebook login page kholo', ya 'YouTube se logout kar do'.")


TOOL = {
    "name": "account_helper",
    "description": (
        "Account/login help: open signup or login page for a named site "
        "(Instagram/Facebook/YouTube/Telegram/WhatsApp/X/GitHub/ChatGPT/"
        "Claude), fill ONLY non-secret details the user themselves provided "
        "(name/email/username/phone/city/website params), and STOP at "
        "password/OTP/captcha with a Hindi instruction for the user to type "
        "it themselves. Examples: 'Instagram par account banao', 'Facebook "
        "login kholo, mera email ye hai...', 'YouTube se logout kar do'. "
        "HARD RULES BUILT IN: never ask for, type, store or log a password/"
        "OTP/captcha; never invent fake name/email/DOB for an account; "
        "submit only after user confirm; logout behind on-screen CONFIRM "
        "and verified by screenshot/title. If a detail is missing, ask the "
        "user — do not guess it."),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING",
                       "description": "open_signup | open_login | fill_details | logout | check_login"},
            "site": {"type": "STRING",
                     "description": "instagram | facebook | youtube | telegram | whatsapp | x | github | chatgpt | claude"},
            "url": {"type": "STRING",
                    "description": "Exact https URL, only if user gave one for an unlisted site"},
            "name": {"type": "STRING", "description": "User-provided full name only"},
            "email": {"type": "STRING", "description": "User-provided email only"},
            "username": {"type": "STRING", "description": "User-provided username only"},
            "phone": {"type": "STRING", "description": "User-provided phone only"},
            "city": {"type": "STRING", "description": "User-provided city only"},
            "website": {"type": "STRING", "description": "User-provided website only"},
        },
        "required": ["action", "site"],
    },
    "handler": account_helper,
}
