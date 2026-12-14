"""Social media manager — scheduled posting + account dekh-bhaal.

Mexo ke liye logic, wahi purana usool: PEHLE DEKHO, PHIR KARO, PHIR CHECK.

- schedule_post: pehle media file + time verify, phir screen par CONFIRM
  (platform + caption + time dikha kar). Confirm ke baad hi queue me jata
  hai. Bina confirm kuch schedule/post nahi hota.
- Scheduler thread (main.py se start hota hai) due post ko time par chalata
  hai. Laptop/JARVIS band tha to khulte hi: 2 ghante se kam late hai to
  bata kar post kar deta hai, zyada late hai to pehle user se poochhta hai
  (needs_approval) — purani post bina poochhe kabhi nahi jati.
- Posting Playwright persistent profile se hoti hai (browser_control wala
  logged-in session). Login page dikhe to WAHI RUK jata hai: "login karo"
  bolta hai, password kabhi nahi mangta/type karta/store karta.
- Har step screenshot se verify hota hai (data/social_shots/). Post ke baad
  "shared/posted" ka saboot mile tabhi "post ho gaya" bolta hai, warna
  saaf kehta hai verify nahi hua.
- Notifications/comments/DM: sirf padh kar summary + reply draft. Bhejna,
  post, like, follow, comment — sab sirf user ke explicit confirm ke baad
  (prompt me bhi ye rule hai; send_message ka CONFIRM gate wahan lagta hai).
"""

from __future__ import annotations

import json
import threading
import time
import uuid
from datetime import datetime, timedelta
from pathlib import Path
import sys


def _base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent


QUEUE_PATH = _base_dir() / "data" / "social_queue.json"
SHOTS_DIR = _base_dir() / "data" / "social_shots"
_LATE_OK = timedelta(hours=2)     # itna late ho to bata kar post kar do
_lock = threading.Lock()

PLATFORMS = {
    "instagram": "Instagram", "insta": "Instagram", "ig": "Instagram",
    "facebook": "Facebook", "fb": "Facebook",
    "youtube": "YouTube", "yt": "YouTube",
    "x": "X", "twitter": "X",
}
_URLS = {
    "Instagram": "https://www.instagram.com/",
    "Facebook": "https://www.facebook.com/",
    "YouTube": "https://studio.youtube.com/",
    "X": "https://x.com/home",
}
_MEDIA_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".gif",
               ".mp4", ".mov", ".mkv", ".webm"}


def _platform(name: str) -> str:
    return PLATFORMS.get(str(name or "").strip().lower(), "")


# ── Queue (pure logic — fake clock se test hoti hai) ────────────────────────

def load_queue(path: Path | None = None) -> list[dict]:
    p = path or QUEUE_PATH
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []


def save_queue(items: list[dict], path: Path | None = None) -> None:
    p = path or QUEUE_PATH
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(items, indent=2, ensure_ascii=False),
                   encoding="utf-8")
    tmp.replace(p)


def parse_when(value: str) -> datetime | None:
    """ISO time samjho ('2026-12-14T19:00' / '2026-12-14 19:00'). Natural
    language ('kal shaam 7 baje') model ISO me badal kar deta hai."""
    v = str(value or "").strip()
    if not v:
        return None
    for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M:%S",
                "%Y-%m-%d %H:%M"):
        try:
            return datetime.strptime(v, fmt)
        except ValueError:
            continue
    try:
        return datetime.fromisoformat(v).replace(tzinfo=None)
    except ValueError:
        return None


def make_item(platform: str, media_path: str, caption: str,
              when: datetime) -> dict:
    return {
        "id": uuid.uuid4().hex[:8],
        "platform": platform,
        "media_path": str(media_path),
        "caption": caption or "",
        "when": when.isoformat(timespec="minutes"),
        "status": "scheduled",          # scheduled|posting|posted|failed|needs_approval|cancelled
        "created": datetime.now().isoformat(timespec="seconds"),
        "result": "",
        "notified_late": False,
    }


def due_items(items: list[dict], now: datetime) -> list[dict]:
    out = []
    for it in items:
        if it.get("status") != "scheduled":
            continue
        when = parse_when(it.get("when", ""))
        if when is not None and when <= now:
            out.append(it)
    return out


def late_decision(item: dict, now: datetime) -> str:
    """'post' = time par / thoda late, bata kar post karo.
    'ask'  = bahut late, pehle user se poochho."""
    when = parse_when(item.get("when", "")) or now
    return "post" if now - when <= _LATE_OK else "ask"


def _describe(it: dict) -> str:
    when = parse_when(it.get("when", ""))
    when_s = when.strftime("%d %b %Y, %I:%M %p") if when else it.get("when", "?")
    cap = (it.get("caption") or "").strip().replace("\n", " ")
    if len(cap) > 60:
        cap = cap[:60] + "…"
    return (f"[{it.get('id')}] {it.get('platform')} — {when_s} — "
            f"{Path(it.get('media_path', '')).name}"
            + (f" — \"{cap}\"" if cap else "")
            + f" ({it.get('status')})")


def _preflight(platform: str, media_path: str) -> str:
    """'' = sab theek. Warna rukne ki wajah, user ki bhasha me."""
    if not platform:
        return ("Platform samajh nahi aaya. Instagram, Facebook, YouTube ya "
                "X me se batao.")
    p = Path(str(media_path or "")).expanduser()
    if not str(media_path or "").strip():
        return "Kaunsi photo/video post karni hai, file ka path batao."
    if not p.exists():
        return f"Ye file mili hi nahi: {media_path}. Sahi path batao, post nahi kiya."
    if p.suffix.lower() not in _MEDIA_EXTS:
        return (f"Ye file photo/video nahi lagti ({p.suffix}). "
                f"JPG/PNG/MP4 jaisi file do.")
    return ""


# ── Posting (Playwright persistent profile, har step verify) ────────────────

async def _shot(page, name: str) -> str:
    try:
        SHOTS_DIR.mkdir(parents=True, exist_ok=True)
        path = SHOTS_DIR / f"{name}-{datetime.now():%Y%m%d-%H%M%S}.png"
        await page.screenshot(path=str(path))
        return str(path)
    except Exception:
        return ""


async def _login_wall(page, platform: str) -> bool:
    """Login page hai kya? Password kabhi type nahi hoga — sirf pehchan."""
    try:
        url = (page.url or "").lower()
        if any(s in url for s in ("/accounts/login", "/login", "signin",
                                  "accounts.google.com")):
            return True
        for sel in ("input[name='username']", "input[name='email']",
                    "input[type='password']"):
            loc = page.locator(sel).first
            if await loc.count() and await loc.is_visible():
                return True
    except Exception:
        pass
    return False


async def _click_text(page, texts: list[str], timeout=6000) -> bool:
    for t in texts:
        for getter in (lambda: page.get_by_role("button", name=t, exact=False),
                       lambda: page.get_by_text(t, exact=False)):
            try:
                loc = getter().first
                if await loc.count():
                    await loc.click(timeout=timeout)
                    return True
            except Exception:
                continue
    return False


async def _post_instagram(page, media: str, caption: str) -> str:
    await page.goto("https://www.instagram.com/", wait_until="domcontentloaded",
                    timeout=45000)
    await page.wait_for_timeout(2500)
    if await _login_wall(page, "Instagram"):
        await _shot(page, "instagram-login")
        return ("[NEEDS_LOGIN] Instagram login nahi hai. Sir, browser me "
                "Instagram khol kar pehle khud login kar lo (password main "
                "kabhi nahi mangunga/type karunga), phir bolo, main post "
                "kar dunga. Post NAHI hua.")
    # Create / New post
    opened = False
    for sel in ("svg[aria-label='New post']", "svg[aria-label='Create']",
                "a[href='/create/select/']"):
        try:
            loc = page.locator(sel).first
            if await loc.count():
                await loc.click(timeout=6000)
                opened = True
                break
        except Exception:
            continue
    if not opened:
        opened = await _click_text(page, ["Create", "New post"])
    if not opened:
        await _shot(page, "instagram-no-create")
        return ("[NEEDS_VERIFY] Instagram khula hai lekin Create/New post "
                "button nahi mila. Screenshot dekh lo — post NAHI hua, "
                "galat jagah click nahi kiya.")
    await page.wait_for_timeout(1500)
    file_input = page.locator("input[type='file']").first
    if not await file_input.count():
        await _click_text(page, ["Select from computer", "Select from device"])
        await page.wait_for_timeout(1000)
        file_input = page.locator("input[type='file']").first
    if not await file_input.count():
        await _shot(page, "instagram-no-upload")
        return ("[NEEDS_VERIFY] Upload wala hissa nahi mila. Post NAHI hua.")
    await file_input.set_input_files(media)
    await page.wait_for_timeout(3000)
    await _shot(page, "instagram-media-selected")
    # Next, Next (crop -> filter -> caption)
    for _ in range(2):
        if await _click_text(page, ["Next"]):
            await page.wait_for_timeout(1500)
    if caption:
        cap = page.locator(
            "textarea[aria-label*='caption' i], "
            "div[contenteditable='true'][aria-label*='caption' i], "
            "textarea").first
        if await cap.count():
            await cap.click(timeout=5000)
            if await cap.evaluate("e => e.tagName === 'TEXTAREA'"):
                await cap.fill(caption)
            else:
                await page.keyboard.type(caption)
            await page.wait_for_timeout(800)
    await _shot(page, "instagram-before-share")
    if not await _click_text(page, ["Share"]):
        return ("[NEEDS_VERIFY] Caption tak sab taiyaar hai lekin Share "
                "button nahi mila. Post NAHI hua — screen dekh lo.")
    # Verify: shared wala message ya dialog band
    for _ in range(15):
        await page.wait_for_timeout(1000)
        try:
            body = (await page.inner_text("body"))[:4000].lower()
        except Exception:
            body = ""
        if "your post has been shared" in body or "post shared" in body:
            await _shot(page, "instagram-shared")
            return "Instagram par post ho gaya — 'post shared' screen par verify bhi ho gaya."
    await _shot(page, "instagram-after-share")
    return ("[NEEDS_VERIFY] Share dabaa diya lekin 'post shared' wala saboot "
            "nahi mila. Profile khol kar screenshot se confirm karo post "
            "gaya ya nahi — bina saboot 'ho gaya' mat bolo.")


async def _post_facebook(page, media: str, caption: str) -> str:
    await page.goto("https://www.facebook.com/", wait_until="domcontentloaded",
                    timeout=45000)
    await page.wait_for_timeout(2500)
    if await _login_wall(page, "Facebook"):
        await _shot(page, "facebook-login")
        return ("[NEEDS_LOGIN] Facebook login nahi hai. Browser me khud "
                "login kar lo, phir bolo. Post NAHI hua.")
    if not await _click_text(page, ["What's on your mind", "Create post",
                                     "Photo/video"]):
        await _shot(page, "facebook-no-composer")
        return ("[NEEDS_VERIFY] Facebook khula hai lekin post wala box nahi "
                "mila. Post NAHI hua.")
    await page.wait_for_timeout(1500)
    file_input = page.locator("input[type='file']").first
    if await file_input.count():
        await file_input.set_input_files(media)
        await page.wait_for_timeout(3000)
    if caption:
        box = page.locator("div[contenteditable='true']").first
        if await box.count():
            await box.click(timeout=5000)
            await page.keyboard.type(caption)
            await page.wait_for_timeout(800)
    await _shot(page, "facebook-before-post")
    if not await _click_text(page, ["Post"]):
        return "[NEEDS_VERIFY] Post button nahi mila. Post NAHI hua."
    await page.wait_for_timeout(4000)
    await _shot(page, "facebook-after-post")
    try:
        body = (await page.inner_text("body"))[:6000]
    except Exception:
        body = ""
    if caption and caption[:30] in body:
        return "Facebook par post ho gaya — caption feed me dikhna verify ho gaya."
    return ("[NEEDS_VERIFY] Post dabaa diya lekin feed me saboot nahi mila. "
            "Screenshot se confirm karo — bina saboot 'ho gaya' mat bolo.")


async def _post_youtube(page, media: str, caption: str) -> str:
    await page.goto("https://studio.youtube.com/", wait_until="domcontentloaded",
                    timeout=45000)
    await page.wait_for_timeout(3000)
    if await _login_wall(page, "YouTube"):
        await _shot(page, "youtube-login")
        return ("[NEEDS_LOGIN] YouTube Studio login nahi hai. Browser me "
                "khud login kar lo, phir bolo. Upload NAHI hua.")
    if not await _click_text(page, ["Create", "Upload videos", "Upload"]):
        await _shot(page, "youtube-no-upload")
        return "[NEEDS_VERIFY] YouTube Studio me Upload button nahi mila. Upload NAHI hua."
    await page.wait_for_timeout(1500)
    file_input = page.locator("input[type='file']").first
    if not await file_input.count():
        await _shot(page, "youtube-no-file")
        return "[NEEDS_VERIFY] File chunne wala hissa nahi mila. Upload NAHI hua."
    await file_input.set_input_files(media)
    await page.wait_for_timeout(5000)
    title = (caption or Path(media).stem)[:100]
    box = page.locator("div[contenteditable='true']").first
    if await box.count():
        await box.click(timeout=5000)
        await page.keyboard.press("Control+A")
        await page.keyboard.type(title)
    await _shot(page, "youtube-details")
    # Next x3, phir Public + Publish — har step par button mile tabhi aage
    for _ in range(3):
        if not await _click_text(page, ["Next"]):
            break
        await page.wait_for_timeout(1500)
    await _click_text(page, ["Public"])
    await page.wait_for_timeout(800)
    if not await _click_text(page, ["Publish", "Save"]):
        await _shot(page, "youtube-no-publish")
        return ("[NEEDS_VERIFY] Video upload/details tak ho gaya lekin "
                "Publish button nahi mila. Screen dekh kar khud Publish "
                "dabao — maine 'ho gaya' nahi bola hai.")
    await page.wait_for_timeout(4000)
    await _shot(page, "youtube-published")
    try:
        body = (await page.inner_text("body"))[:6000].lower()
    except Exception:
        body = ""
    if "video published" in body or "checks complete" in body:
        return "YouTube par video publish ho gaya — screen par verify bhi ho gaya."
    return ("[NEEDS_VERIFY] Publish dabaa diya lekin saboot nahi mila. "
            "YouTube Studio me screenshot se confirm karo.")


_POSTERS = {"Instagram": _post_instagram, "Facebook": _post_facebook,
            "YouTube": _post_youtube}


def post_now_sync(platform: str, media_path: str, caption: str,
                  poster=None) -> str:
    """Asli posting (confirm ke baad). poster inject ho to wahi chalta hai."""
    return _run_poster(platform, media_path, caption, poster=poster)


def _run_poster(platform, media, caption, poster=None) -> str:
    """poster/platform flow ko sahi tareeke se chalao (async page ke saath)."""
    err = _preflight(platform, media)
    if err:
        return err
    if poster is not None:
        return poster(platform, media, caption)
    if platform not in _POSTERS:
        return (f"{platform} par automatic posting abhi nahi hai. "
                f"[NEEDS_VERIFY] {_URLS.get(platform, '')} browser me khol "
                f"kar screenshot se login check karo, phir user ko dikha "
                f"kar confirm ke baad hi post karo. Post NAHI hua.")
    try:
        from actions.browser_control import _registry
        sess = _registry.get("chrome")

        async def _go():
            page = await sess._get_page()
            return await _POSTERS[platform](page, media, caption)

        return sess.run(_go(), timeout=240)
    except Exception as e:
        return (f"{platform} post nahi ho paya: {e}. Screen dekh lo — "
                f"aadha post to nahi gaya, verify karke batao.")


# ── Scheduler thread ────────────────────────────────────────────────────────

_notify = None
_scheduler_started = False


def _say(msg: str) -> None:
    print(f"[Social] {msg}")
    if _notify:
        try:
            _notify(msg)
        except Exception:
            pass


def process_due(now: datetime | None = None, poster=None,
                queue_path: Path | None = None) -> list[str]:
    """Due posts chalao. Late-policy yahin hai; tests fake clock dete hain."""
    now = now or datetime.now()
    results: list[str] = []
    with _lock:
        items = load_queue(queue_path)
        due = due_items(items, now)
        for it in due:
            if late_decision(it, now) == "ask":
                it["status"] = "needs_approval"
                msg = (f"Sir, ek scheduled post bahut late ho gaya hai — "
                       f"{_describe(it)}. Laptop/JARVIS band tha. Kya ab "
                       f"post kar du? 'Haan post kar do' bolo ya cancel "
                       f"karne ko bolo.")
                it["result"] = msg
                results.append(msg)
                _say(msg)
                continue
            it["status"] = "posting"
        save_queue(items, queue_path)
        todo = [it for it in due if it["status"] == "posting"]

    for it in todo:
        when = parse_when(it["when"]) or now
        late_min = int((now - when).total_seconds() // 60)
        if late_min >= 5:
            _say(f"Scheduled post {late_min} minute late chal raha hai "
                 f"(laptop/JARVIS band tha): {_describe(it)}")
        result = _run_poster(it["platform"], it["media_path"],
                             it.get("caption", ""), poster=poster)
        with _lock:
            items = load_queue(queue_path)
            for cur in items:
                if cur["id"] == it["id"]:
                    cur["result"] = result
                    cur["status"] = ("posted" if "ho gaya" in result
                                     and "NAHI" not in result
                                     and "NEEDS" not in result else "failed")
            save_queue(items, queue_path)
        results.append(result)
        _say(result)
    return results


def start_scheduler(notify=None) -> None:
    """main.py se ek baar. Due post time par, band raha to khulte hi."""
    global _notify, _scheduler_started
    if notify is not None:
        _notify = notify
    if _scheduler_started:
        return
    _scheduler_started = True

    def _loop():
        time.sleep(20)          # session/UI taiyaar hone do
        while True:
            try:
                process_due()
            except Exception as e:
                print(f"[Social] scheduler error: {e}")
            try:
                process_daily()
            except Exception as e:
                print(f"[Social] daily AI post error: {e}")
            time.sleep(30)

    threading.Thread(target=_loop, daemon=True,
                     name="social-scheduler").start()
    print("[Social] 📅 Scheduled-posting scheduler chal raha hai")


# ── Tool handler ────────────────────────────────────────────────────────────

def _confirm(key: str, title: str, detail: str, run) -> str:
    try:
        from core import confirm
        return confirm.request(key=key, title=title, detail=detail, run=run)
    except Exception:
        return ("Confirm button nahi dikha paya, isliye kuch schedule/post "
                "NAHI kiya. Screen dekh kar batao.")


def social_manager(parameters: dict, response=None, player=None,
                   session_memory=None) -> str:
    params = parameters or {}
    action = str(params.get("action") or "").strip().lower()
    platform = _platform(params.get("platform") or "instagram")
    media = str(params.get("media_path") or "").strip()
    caption = str(params.get("caption") or "").strip()
    when_raw = str(params.get("when") or "").strip()

    if action in ("list_scheduled", "list", "dikhao"):
        items = [it for it in load_queue()
                 if it.get("status") in ("scheduled", "needs_approval",
                                         "posting")]
        if not items:
            return "Koi scheduled post nahi hai, sir."
        return "Scheduled posts:\n" + "\n".join(_describe(it) for it in items)

    if action in ("cancel_scheduled", "cancel"):
        target = str(params.get("post_id") or "").strip()
        with _lock:
            items = load_queue()
            hit = None
            for it in items:
                if it.get("status") in ("scheduled", "needs_approval") and (
                        not target or it["id"] == target
                        or (platform and it["platform"] == platform)):
                    it["status"] = "cancelled"
                    hit = it
                    if target:
                        break
            save_queue(items)
        return (f"Scheduled post cancel kar diya: {_describe(hit)}" if hit
                else "Cancel karne layak koi scheduled post nahi mila.")

    if action in ("approve_late", "post_late"):
        with _lock:
            items = load_queue()
            late = [it for it in items if it.get("status") == "needs_approval"]
            for it in late:
                it["status"] = "scheduled"
                it["when"] = datetime.now().isoformat(timespec="minutes")
            save_queue(items)
        if not late:
            return "Late wala koi post approval ke liye ruka nahi hai."
        threading.Thread(target=process_due, daemon=True).start()
        return f"{len(late)} late post abhi chala raha hu, ho jaye to bataunga."

    if action in ("schedule_post", "schedule"):
        err = _preflight(platform, media)
        if err:
            return err
        when = parse_when(when_raw)
        if when is None:
            return ("Time samajh nahi aaya. 'Kal shaam 7 baje' jaisa bolo, "
                    "main pakka time confirm karke schedule karunga.")
        if when <= datetime.now():
            return (f"Ye time to beet chuka hai ({when:%d %b %I:%M %p}). "
                    f"Aage ka time batao, ya 'abhi post karo' bolo.")
        item = make_item(platform, media, caption, when)

        def _enqueue() -> str:
            with _lock:
                items = load_queue()
                items.append(item)
                save_queue(items)
            return (f"Schedule ho gaya: {_describe(item)}. Us time par "
                    f"laptop aur JARVIS chalu rakhna, main khud post karke "
                    f"bata dunga.")

        return _confirm(
            "social_schedule",
            f"{platform} par {when:%d %b, %I:%M %p} ko post schedule karu?",
            f"{Path(media).name}\nCaption: {caption or '(koi caption nahi)'}",
            _enqueue)

    if action in ("post_now", "post"):
        err = _preflight(platform, media)
        if err:
            return err

        def _do_post() -> str:
            result = _run_poster(platform, media, caption)
            _say(result)
            return result

        return _confirm(
            "social_post_now",
            f"{platform} par abhi post karu?",
            f"{Path(media).name}\nCaption: {caption or '(koi caption nahi)'}",
            _do_post)

    if action in ("check_account", "notifications", "comments", "dm"):
        url = _URLS.get(platform or "Instagram", "")
        return (f"[NEEDS_VERIFY] {platform or 'Instagram'} browser me kholo "
                f"({url}), screenshot lo: login page hai to user ko bolo "
                f"khud login kare (password kabhi mat mango/type karo). "
                f"Login hai to notifications/comments/DM padh kar summary "
                f"batao aur reply ka draft banao — bhejna, like, follow ya "
                f"comment sirf user ke confirm ke baad, send_message ke "
                f"CONFIRM gate se.")

    # ── AI media + daily post (feature 12) ──────────────────────────────
    topic = str(params.get("topic") or "").strip()
    kind = str(params.get("media_type") or "image").strip().lower()
    style = str(params.get("style") or "").strip()
    plat_name = str(params.get("platform") or "instagram").strip().lower()

    if action in ("craft_prompt", "prompt"):
        if not topic:
            return "Kis topic par prompt banau, sir? Topic batao."
        return (f"{kind} prompt taiyaar hai:\n"
                f"{craft_prompt(topic, kind, style, plat_name)}\n"
                f"Caption draft:\n{make_caption(topic, plat_name, style)}")

    if action in ("make_caption", "caption"):
        if not topic:
            return "Caption kis topic/photo ke liye banau, sir?"
        return make_caption(topic, plat_name, style)

    if action in ("generate_media", "generate", "ai_banao"):
        if not topic:
            return ("Kya banau, sir? Topic batao — jaise 'Krishna leela "
                    "par ek AI video banao'.")
        prompt_txt = craft_prompt(topic, kind, style, plat_name)
        return _confirm(
            "ai_generate",
            f"AI {kind} banau? Topic: {topic}",
            f"Prompt: {prompt_txt}\n"
            f"Generation aapke account wali site se hogi (login aap khud "
            f"karoge); free-tier limit/queue lag sakti hai.",
            lambda: generate_media(kind, topic, style, plat_name))

    if action in ("daily_setup", "daily_on", "roz_post"):
        cfg = load_daily_config()
        cfg["enabled"] = True
        time_of_day = str(params.get("time_of_day") or "").strip()
        if time_of_day:
            cfg["time"] = time_of_day
        topics_raw = str(params.get("topics") or topic or "").strip()
        if topics_raw:
            cfg["topics"] = [t.strip() for t in
                             topics_raw.replace(";", ",").split(",")
                             if t.strip()]
            cfg["topic_index"] = 0
        platforms_raw = str(params.get("platforms") or plat_name).strip()
        cfg["platforms"] = [x.strip().lower() for x in
                            platforms_raw.split(",") if x.strip()] \
            or ["instagram"]
        if kind in _MEDIA_KINDS:
            cfg["media_type"] = kind
        if style:
            cfg["style"] = style
        confirm_raw = str(params.get("confirm_daily") or "").strip().lower()
        if confirm_raw in ("true", "yes", "haan", "1"):
            cfg["confirm_daily"] = True
        elif confirm_raw in ("false", "no", "nahi", "0"):
            cfg["confirm_daily"] = False
        if media:
            cfg["media_path"] = media

        def _save_daily() -> str:
            saved = save_daily_config(cfg)
            nxt = next_daily_run(saved, datetime.now())
            return (f"Roz ka AI post set ho gaya: roz {saved['time']} baje, "
                    f"{saved['media_type']}, "
                    f"{', '.join(saved['platforms'])} par. Topics: "
                    f"{', '.join(saved['topics']) or 'default (Krishna leela)'}"
                    f" (roz agla topic). "
                    + ("Har roz post se pehle screen par CONFIRM aayega."
                       if saved["confirm_daily"] else
                       "Aapne kaha hai roz confirm mat poochho — phir bhi "
                       "login/verify check lagega.")
                    + f" Agla run: {nxt:%d %b %I:%M %p}. Us time laptop aur "
                      f"JARVIS chalu rakhna; free-tier limit ki wajah se "
                      f"kabhi generation ruk sakti hai, tab main bata dunga, "
                      f"jhootha 'post ho gaya' nahi bolunga.")

        return _confirm(
            "daily_ai_setup",
            f"Roz {cfg['time']} baje AI {cfg['media_type']} post set karu?",
            f"Platform: {', '.join(cfg['platforms'])}\n"
            f"Topics: {', '.join(cfg['topics']) or 'default'}\n"
            f"Roz confirm: {'haan' if cfg['confirm_daily'] else 'nahi'}",
            _save_daily)

    if action in ("daily_status", "daily_dikhao"):
        cfg = load_daily_config()
        if not cfg.get("enabled"):
            return ("Roz wala AI post band hai, sir. 'Roz shaam 7 baje ek "
                    "AI video bana kar Instagram par post karo' bolo to "
                    "set kar dunga.")
        nxt = next_daily_run(cfg, datetime.now())
        return (f"Roz ka AI post CHALU hai: roz {cfg['time']} baje "
                f"{cfg['media_type']} -> {', '.join(cfg['platforms'])}. "
                f"Aaj ka agla topic: {daily_topic(cfg)}. Roz confirm: "
                f"{'haan' if cfg['confirm_daily'] else 'nahi'}. "
                f"Agla run: {nxt:%d %b %I:%M %p}. "
                f"Pichla result: {cfg.get('last_result') or 'abhi koi nahi'}")

    if action in ("daily_off", "daily_band"):
        cfg = load_daily_config()
        cfg["enabled"] = False
        save_daily_config(cfg)
        return "Roz wala AI post band kar diya, sir."

    if action in ("daily_run_now", "aaj_ka_post"):
        cfg = load_daily_config()
        cfg["enabled"] = True
        cfg["last_run_date"] = ""
        save_daily_config(cfg)
        results = process_daily()
        return results[0] if results else "Aaj ka daily post abhi due nahi hai."

    return ("Samajh nahi aaya. Bolo: 'kal shaam 7 baje ye photo Instagram "
            "par post kar dena', 'scheduled post dikhao', 'Instagram "
            "notification check karo', ya 'roz ek AI video bana kar post "
            "karo'.")


TOOL = {
    "name": "social_manager",
    "description": (
        "Social media manager: Instagram/Facebook/YouTube scheduled posting "
        "and account check. Examples: 'Kal shaam 7 baje ye photo Instagram "
        "par post kar dena, caption ye raha...', 'scheduled post dikhao', "
        "'Instagram notification check karo', 'abhi post kar do'. Convert "
        "natural time ('kal shaam 7 baje') to ISO 'when' yourself. SAFETY "
        "BUILT IN: media file + time preflight, on-screen CONFIRM before "
        "scheduling/posting, login-page par ruk jata hai (password kabhi "
        "nahi mangta/type karta), har step screenshot-verify, post ke baad "
        "saboot mile tabhi 'ho gaya'. Scheduled time par laptop+JARVIS "
        "chalu chahiye; band raha to khulte hi late-post ki khabar dega. "
        "Notifications/comments padh kar summary + draft banao; bhejna/"
        "like/follow/comment sirf user confirm ke baad. AI MEDIA: "
        "'Krishna leela par AI video/image/music banao' -> generate_media "
        "(prompt craft + caption/hashtags built in, generation user ke "
        "account wali AI site se, login check pehle, CONFIRM ke baad; "
        "free-tier limit/queue ho sakti hai). DAILY: 'roz shaam 7 baje ek "
        "AI video bana kar Instagram par post karo, topics ye rahe...' -> "
        "daily_setup with time_of_day HH:MM, topics comma-separated, "
        "confirm_daily true/false AS THE USER CHOSE (ask if unclear: roz "
        "confirm poochhu ya seedha post karu?). Daily time par laptop+"
        "JARVIS chalu chahiye. Report result truthfully in Hindi/English/"
        "Bhojpuri as user spoke."),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING",
                       "description": "schedule_post | list_scheduled | cancel_scheduled | post_now | approve_late | check_account | craft_prompt | make_caption | generate_media | daily_setup | daily_status | daily_off | daily_run_now"},
            "platform": {"type": "STRING",
                         "description": "instagram | facebook | youtube | x"},
            "media_path": {"type": "STRING",
                           "description": "Full path of photo/video file to post"},
            "caption": {"type": "STRING",
                        "description": "Exact caption/title for the post"},
            "when": {"type": "STRING",
                     "description": "ISO datetime for schedule_post, e.g. 2026-12-14T19:00"},
            "post_id": {"type": "STRING",
                        "description": "Scheduled post id for cancel_scheduled"},
            "topic": {"type": "STRING",
                      "description": "AI media / caption topic"},
            "media_type": {"type": "STRING",
                           "description": "image | video | music"},
            "style": {"type": "STRING",
                      "description": "Art style, e.g. Bundi miniature painting"},
            "time_of_day": {"type": "STRING",
                            "description": "Daily post time HH:MM 24h, e.g. 19:00"},
            "topics": {"type": "STRING",
                       "description": "Daily topics, comma-separated, rotation order"},
            "platforms": {"type": "STRING",
                          "description": "Daily platforms comma-separated, e.g. instagram,youtube"},
            "confirm_daily": {"type": "STRING",
                              "description": "true = roz post se pehle CONFIRM, false = user ne seedha post ki ijazat di"},
        },
        "required": ["action"],
    },
    "handler": social_manager,
}


# ── AI media + daily post (feature 12) ───────────────────────────────────────
# Prompt-crafting + caption/hashtags yahin bante hain. Generation user ke
# apne account wali AI sites se browser flow me hoti hai (login check pehle,
# password kabhi nahi) ya API key slots se (config media_generation.*_api_key
# — slots documented hain, provider-specific API wiring tab hogi jab Mexo
# koi provider chune; tab tak browser flow hi rasta hai, jhootha dawa nahi).
# HONEST LIMITS: free-tier sites par roz ki limit/queue/watermark ho sakta
# hai; generation me time lagta hai; daily job ke time laptop+JARVIS chalu
# chahiye; post hamesha existing verify+CONFIRM flow se jata hai.
# Daily config/state: data/daily_ai_post.json (config_manager ke
# daily_ai_post defaults se seed hota hai).

DAILY_PATH = _base_dir() / "data" / "daily_ai_post.json"

_GENERATION_SITES = {
    "image": ("Bing Image Creator", "https://www.bing.com/images/create"),
    "video": ("Runway", "https://app.runwayml.com/"),
    "music": ("Suno", "https://suno.com/create"),
}
_MEDIA_KINDS = ("image", "video", "music")


def craft_prompt(topic: str, media_type: str = "image",
                 style: str = "", platform: str = "") -> str:
    """Topic -> generation-ready prompt. Pure text, koi network nahi."""
    topic = (topic or "").strip() or "Indian miniature painting inspired art"
    kind = media_type if media_type in _MEDIA_KINDS else "image"
    style = (style or "").strip()
    if kind == "image":
        base = (f"{topic}, richly detailed digital artwork, vibrant colours, "
                f"sharp focus, balanced composition, soft cinematic light, "
                f"no text, no watermark")
        if platform.lower() in ("instagram", "insta", "ig"):
            base += ", square 1:1 format for Instagram"
        elif platform.lower() in ("youtube", "yt"):
            base += ", wide 16:9 format for YouTube thumbnail"
    elif kind == "video":
        base = (f"Short vertical video: {topic}. Smooth slow camera movement, "
                f"vivid colours, clear subject, gentle motion, no text, "
                f"no watermark, 9:16 format, about 10 seconds")
    else:  # music
        base = (f"{topic}, warm Indian instrumental mood, sitar and tabla "
                f"with soft ambient pads, calm and uplifting, no vocals "
                f"unless asked, clean studio mix")
    if style:
        base += f", style: {style}"
    return base


def make_caption(topic: str, platform: str = "instagram",
                 style: str = "") -> str:
    """Caption + hashtags draft. Model/user isse badal sakta hai; post se
    pehle CONFIRM par caption dikhta hi hai."""
    topic = (topic or "").strip() or "Aaj ki kala"
    words = [w.strip("#.,").lower() for w in topic.split()
             if len(w.strip("#.,")) > 2]
    tags = ["#" + "".join(words[:3])] if words else []
    tags += ["#indianart", "#miniaturepainting", "#artistsoninstagram",
             "#artdaily", "#lucknowartist"]
    seen, uniq = set(), []
    for t in tags:
        if t not in seen and len(t) > 2:
            seen.add(t)
            uniq.append(t)
    hook = {
        "instagram": "Aaj ki nayi rachna 🎨",
        "facebook": "Aaj ki nayi rachna doston ke liye 🎨",
        "youtube": "Aaj ki nayi AI art video 🎨",
    }.get(str(platform or "").lower(), "Aaj ki nayi rachna 🎨")
    style_line = f"\nStyle: {style}" if style.strip() else ""
    return (f"{hook}\n{topic}{style_line}\n"
            f"Kaisi lagi? Comment me batao 🙏\n" + " ".join(uniq[:8]))


# ── Daily recurring AI post ──────────────────────────────────────────────────

_DAILY_DEFAULTS = {
    "enabled": False, "time": "19:00", "platforms": ["instagram"],
    "media_type": "video", "topics": [], "topic_index": 0,
    "confirm_daily": True, "style": "", "media_path": "",
    "last_run_date": "", "last_result": "",
}


def load_daily_config(path: Path | None = None) -> dict:
    p = path or DAILY_PATH
    cfg = dict(_DAILY_DEFAULTS)
    try:
        from memory.config_manager import get_daily_ai_post_config
        cfg.update(get_daily_ai_post_config())
    except Exception:
        pass
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            cfg.update({k: v for k, v in data.items() if k in cfg})
    except Exception:
        pass
    return cfg


def save_daily_config(cfg: dict, path: Path | None = None) -> dict:
    p = path or DAILY_PATH
    out = dict(_DAILY_DEFAULTS)
    out.update({k: v for k, v in (cfg or {}).items() if k in out})
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(out, indent=2, ensure_ascii=False),
                   encoding="utf-8")
    tmp.replace(p)
    return out


def _daily_time(cfg: dict) -> tuple[int, int]:
    try:
        h, m = str(cfg.get("time", "19:00")).split(":")
        return int(h) % 24, int(m) % 60
    except Exception:
        return 19, 0


def next_daily_run(cfg: dict, now: datetime) -> datetime:
    h, m = _daily_time(cfg)
    today_run = now.replace(hour=h, minute=m, second=0, microsecond=0)
    if now < today_run and cfg.get("last_run_date") != now.date().isoformat():
        return today_run
    return today_run + timedelta(days=1)


def daily_due(cfg: dict, now: datetime) -> bool:
    """Fake-clock testable. Laptop band raha to: aaj ka time nikal gaya ho
    ya pura ek din miss ho gaya ho, tab due — lekin din me ek hi baar."""
    if not cfg.get("enabled"):
        return False
    today = now.date().isoformat()
    if cfg.get("last_run_date") == today:
        return False
    h, m = _daily_time(cfg)
    if now >= now.replace(hour=h, minute=m, second=0, microsecond=0):
        return True
    last = str(cfg.get("last_run_date") or "")
    if last:
        try:
            last_date = datetime.strptime(last, "%Y-%m-%d").date()
            return (now.date() - last_date).days >= 2
        except ValueError:
            return False
    return False


def daily_topic(cfg: dict) -> str:
    topics = [str(t).strip() for t in (cfg.get("topics") or [])
              if str(t).strip()]
    if not topics:
        return "Krishna leela, Bundi miniature painting style"
    idx = int(cfg.get("topic_index") or 0) % len(topics)
    return topics[idx]


def _log_daily_failure(what: str, error: str) -> None:
    try:
        from memory.memory_manager import log_failure
        log_failure(what, error,
                    "Daily AI post flow dekho (generation/login/confirm).")
    except Exception:
        pass


def process_daily(now: datetime | None = None, generator=None, poster=None,
                  confirm_fn=None, path: Path | None = None) -> list[str]:
    """Due ho to aaj ka AI post chalao. confirm_daily true ho to pehle
    screen CONFIRM (user ki chuni setting); false ho to user ne pehle se
    roz ki ijazat di hai — phir bhi login/verify checks lagte hain.
    generator(cfg, topic, prompt, caption) -> media_path ya '[...] wajah'.
    Default generator: cfg media_path ho to wahi, warna generation ke liye
    ruk kar saaf bolta hai (file bani hi nahi to post ka jhooth nahi)."""
    now = now or datetime.now()
    cfg = load_daily_config(path)
    if not daily_due(cfg, now):
        return []
    topic = daily_topic(cfg)
    kind = cfg.get("media_type") if cfg.get("media_type") in _MEDIA_KINDS \
        else "video"
    prompt = craft_prompt(topic, kind, cfg.get("style", ""),
                          (cfg.get("platforms") or ["instagram"])[0])
    caption = make_caption(topic, (cfg.get("platforms") or ["instagram"])[0],
                           cfg.get("style", ""))

    def _run() -> str:
        if generator is not None:
            media = generator(cfg, topic, prompt, caption)
        elif str(cfg.get("media_path") or "").strip():
            media = str(cfg["media_path"]).strip()
        else:
            site, _url = _GENERATION_SITES[kind]
            media = (f"[NEEDS_VERIFY] Aaj ka topic taiyaar hai: {topic}. "
                     f"Prompt: {prompt} — {site} par generation user ke "
                     f"account/login se hoga; file ban jaye to path batao, "
                     f"phir caption ke saath post kar dunga. Bina file ke "
                     f"post NAHI kiya.")
        results = []
        if isinstance(media, str) and media.startswith("["):
            results.append(media)
            _log_daily_failure(f"Daily AI {kind} post ruka ({topic})", media)
        else:
            for plat_name in (cfg.get("platforms") or ["instagram"]):
                plat = _platform(plat_name) or "Instagram"
                results.append(_run_poster(plat, str(media), caption,
                                           poster=poster))
        result = " ".join(results)
        fresh = load_daily_config(path)
        fresh["last_run_date"] = now.date().isoformat()
        fresh["last_result"] = result[:500]
        fresh["topic_index"] = int(fresh.get("topic_index") or 0) + 1
        save_daily_config(fresh, path)
        _say(result)
        return result

    if cfg.get("confirm_daily", True):
        ask = confirm_fn or (
            lambda title, detail, run: _confirm("daily_ai_post", title,
                                                detail, run))
        msg = ask(
            f"Aaj ka AI {kind} post karu? Topic: {topic}",
            f"Platform: {', '.join(cfg.get('platforms') or ['instagram'])}\n"
            f"Prompt: {prompt}\nCaption: {caption}",
            _run)
        # Confirm pending hai to aaj ka run 'ho gaya' mat mano — user
        # CONFIRM dabaye tab _run chalega aur last_run tabhi lagega.
        # Dobara-dobara banner na aaye isliye aaj ke liye mark kar do,
        # lekin result me saaf likho ki confirm baki hai.
        fresh = load_daily_config(path)
        if fresh.get("last_run_date") != now.date().isoformat():
            fresh["last_run_date"] = now.date().isoformat()
            fresh["last_result"] = "CONFIRM ka intezaar (user ne abhi dabaya nahi)"
            save_daily_config(fresh, path)
        _say(f"Aaj ka daily AI post CONFIRM ke liye taiyaar hai: {topic}")
        return [msg]
    return [_run()]


# ── Generation via user-account AI site (browser flow) ───────────────────────

async def _generate_on_site(page, kind: str, prompt: str) -> str:
    site, url = _GENERATION_SITES[kind]
    await page.goto(url, wait_until="domcontentloaded", timeout=45000)
    await page.wait_for_timeout(3000)
    if await _login_wall(page, site):
        await _shot(page, f"generate-{kind}-login")
        return (f"[NEEDS_LOGIN] {site} login nahi hai. Sir, browser me "
                f"{site} khol kar pehle khud login kar lo (password main "
                f"kabhi nahi mangunga/type karunga; free account se roz "
                f"ki limit ho sakti hai). Login ke baad bolo, prompt "
                f"taiyaar hai: {prompt}")
    box = page.locator(
        "textarea:visible, input[type='text']:visible, "
        "div[contenteditable='true']:visible").first
    if not await box.count():
        await _shot(page, f"generate-{kind}-no-box")
        return (f"[NEEDS_VERIFY] {site} khula hai lekin prompt likhne wala "
                f"box nahi mila. Screenshot dekh lo. Prompt ye raha, haath "
                f"se paste kar sakte ho: {prompt}")
    try:
        await box.click(timeout=5000)
        await page.keyboard.type(prompt)
    except Exception:
        pass
    await _shot(page, f"generate-{kind}-prompt")
    return (f"[NEEDS_VERIFY] {site} par prompt bhar diya hai: {prompt} — "
            f"ab Generate/Create button screen par dekh kar confirm karo "
            f"(free credits/limit lag sakti hai), file ban jaye to "
            f"download karke path batao, phir main caption ke saath "
            f"CONFIRM lekar post kar dunga. Generation abhi 'ho gaya' "
            f"nahi hai.")


def generate_media(kind: str, topic: str, style: str = "",
                   platform: str = "") -> str:
    kind = kind if kind in _MEDIA_KINDS else "image"
    prompt = craft_prompt(topic, kind, style, platform)
    try:
        from memory.config_manager import has_media_api_key
        if has_media_api_key(kind):
            return (f"[NEEDS_VERIFY] {kind} API key slot bhara hai, lekin "
                    f"provider-specific API wiring abhi nahi hui — key main "
                    f"kabhi dikhaunga/log nahi karunga. Tab tak browser "
                    f"flow use karo ya Muse se provider wiring karwao. "
                    f"Prompt taiyaar hai: {prompt}")
    except Exception:
        pass
    try:
        from actions.browser_control import _registry
        sess = _registry.get("chrome")

        async def _go():
            page = await sess._get_page()
            return await _generate_on_site(page, kind, prompt)

        return sess.run(_go(), timeout=180)
    except Exception as e:
        _log_daily_failure(f"AI {kind} generation nahi khula", str(e))
        return (f"Generation site nahi khul paya: {e}. Prompt taiyaar hai, "
                f"khud paste kar sakte ho: {prompt}")
