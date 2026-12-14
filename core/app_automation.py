"""App automation PC par: AI site kholo + prompt, image download folder.

Phone par ye kaam Accessibility se hota hai (final send khud). PC par
browser automation ki seema hai: AI site prompt ke saath khulti hai
(jahan ?q= chalta hai wahan prompt bhara milta hai, baaki jagah prompt
clipboard par copy ho jata hai — paste karke Enter dabana hota hai).
Image download: Downloads folder ki sabse nayi image boli hui folder
(Pictures/<folder>) me rakh di jati hai.
"""
from __future__ import annotations

import re
import shutil
import time
import urllib.parse
import webbrowser
from pathlib import Path

AI_SITES = {
    "chatgpt": "https://chatgpt.com/?q={q}",
    "gemini": "https://gemini.google.com/app",
    "claude": "https://claude.ai/new?q={q}",
    "perplexity": "https://www.perplexity.ai/search?q={q}",
    "copilot": "https://copilot.microsoft.com/",
    "grok": "https://grok.com/",
    "deepseek": "https://chat.deepseek.com/",
    "poe": "https://poe.com/",
    "leonardo": "https://app.leonardo.ai/",
    "meta ai": "https://www.meta.ai/",
}


def _clean(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").lower().replace('"', " ")).strip()


def _image_subject(s: str) -> str:
    t = re.sub(r"\b(create|make|generate|banao|bana|do|karo|kar|image|"
               r"photo|tasveer|picture|drawing|poster|wallpaper|ki|ka|ke|"
               r"ek|a|an|the|of|please|jarvis|zeno|mujhe|mere|liye|"
               r"chahiye|wala|wali)\b", " ", f" {s} ")
    t = re.sub(r"\s+", " ", t).strip()
    return t or "a beautiful scene"


def parse_ai_task(cmd: str):
    """(app, prompt, image) ya None. Phone AppAutomation jaisa hi."""
    s = _clean(cmd)
    app, at = None, -1
    for a in AI_SITES:
        i = s.find(a)
        if i >= 0 and (at < 0 or i < at):
            app, at = a, i
    if app is None:
        return None
    rest = s[at + len(app):].strip()
    rest = re.sub(r"^(kholo|khol do|open karo|open|chalao|me|mein|par|pe|"
                  r"aur|and|,)+\s*", "", rest).strip()
    if not rest:
        return None
    image = any(w in rest for w in ("image", "photo", "tasveer", "picture",
                                    "drawing", "poster", "wallpaper"))
    ask = image or any(w in rest for w in ("likh", "bhej", "pooch", "puch",
                                           "ask", "prompt", "banao"))
    if not ask:
        return None
    if image:
        prompt = f"Create an image of {_image_subject(rest)}, high quality, detailed"
    else:
        prompt = re.sub(r"^(prompt likho|likh ke bhej do|likho|poochho|"
                        r"pucho|ask)\s+", "", rest).strip() or rest
    return app, prompt, image


def parse_download_folder(cmd: str):
    s = _clean(cmd)
    dl = ("download" in s or "save kar" in s or "gallery me" in s) and \
        any(w in s for w in ("image", "photo", "tasveer", "picture", "download"))
    if not dl:
        return None
    m = re.search(r"([a-z0-9][a-z0-9 _-]{0,28}?)\s+(folder|foldar)\b", s)
    if m:
        f = m.group(1).strip()
        for _ in range(6):
            g = re.sub(r"^(?:ab|image|photo|download|kar|lo|karo|save|me|"
                       r"mein|is|us|mere|meri|aur)\s+", "", f)
            if g == f:
                break
            f = g
        parts = f.split()
        if len(parts) > 2:
            f = " ".join(parts[-2:])
        if f and f not in ("image", "photo"):
            return f.title()
    return "JARVIS"


def open_ai_site(app: str, prompt: str) -> str:
    """AI site prompt ke saath kholo. Wapas Hinglish sandesh."""
    url_tpl = AI_SITES.get(app, "")
    if "{q}" in url_tpl:
        webbrowser.open(url_tpl.format(q=urllib.parse.quote(prompt)))
        return (f"{app.title()} khol diya, prompt bhara hua hai: "
                f"\"{prompt}\" — Enter dabate hi bhej jayega. "
                f"Login pehle se hona chahiye.")
    # ?q= nahi chalta: prompt clipboard par, site kholo
    copied = False
    try:
        import subprocess
        for cmd in (["xclip", "-selection", "clipboard"],
                    ["xsel", "--clipboard", "--input"],
                    ["clip.exe"]):
            try:
                subprocess.run(cmd, input=prompt.encode(), timeout=3,
                               check=True)
                copied = True
                break
            except Exception:
                continue
    except Exception:
        pass
    webbrowser.open(url_tpl)
    return (f"{app.title()} khol diya. Prompt "
            + ("clipboard par copy kar diya hai — paste karke Enter dabao: "
               if copied else "ye raha, likh ke bhej do: ")
            + f"\"{prompt}\" Login pehle se hona chahiye.")


def move_latest_image(folder: str, downloads: Path | None = None,
                      pictures: Path | None = None,
                      max_age_sec: int = 3600) -> str:
    """Downloads ki sabse nayi image Pictures/<folder> me rakho."""
    downloads = downloads or (Path.home() / "Downloads")
    pictures = pictures or (Path.home() / "Pictures")
    exts = {".jpg", ".jpeg", ".png", ".webp", ".gif"}
    now = time.time()
    cands = [p for p in downloads.glob("*")
             if p.is_file() and p.suffix.lower() in exts
             and now - p.stat().st_mtime < max_age_sec]
    if not cands:
        return ("Downloads me nayi image nahi mili, Sir. Pehle app/site se "
                "image download karo, phir bolo — main folder me rakh dunga.")
    src = max(cands, key=lambda p: p.stat().st_mtime)
    dst_dir = pictures / folder
    dst_dir.mkdir(parents=True, exist_ok=True)
    dst = dst_dir / src.name
    if dst.exists():
        dst = dst_dir / f"{src.stem}-{int(now)}{src.suffix}"
    shutil.copy2(src, dst)
    return f"Ho gaya, Sir. Image {dst} me save kar di."
