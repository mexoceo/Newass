"""v8.9 pure logic (PC): mic toggle, wake character, kami note txt.

Phone wale V89Engine.java ka PC barabar — ek hi vyavhaar dono jagah.
Kami wali file data/improvements.txt hai; purani improvements.md ki
list pehli baar txt me aa jati hai.
"""
from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
KAMI_TXT = DATA_DIR / "improvements.txt"
KAMI_MD = DATA_DIR / "improvements.md"

KAMI_HEADER = (
    "Mexo ki Kami Note — JARVIS + Zeno\n"
    'Voice se bolo: "ye kami hai ..." ya "note karo ..." — '
    "sari kami yahan tareekh ke saath note hogi.\n\n"
)

WAKE_LIMIT_TEXT = (
    "Sach ye hai: SYSTEM ON rahe to screen off par bhi "
    '"Hey Zeno" / "Hey Jarvis" sunega. Vivo par battery '
    "Unrestricted + Auto-start ON rakho, warna phone app ko "
    "maar dega. App ko force-stop kar diya to nahi chalega, "
    "aur phone poora band (power off) ho to koi app nahi chal "
    "sakta. Battery thodi zyada lagegi."
)


def _clean(raw: str) -> str:
    s = re.sub(r"[?.!,]", " ", (raw or "").lower())
    return re.sub(r"\s+", " ", s).strip()


# ---------- Mic toggle ----------
def mic_tap(state: str) -> str:
    """Sunte/bolte waqt dabao = mute; mute par dabao = sunna shuru."""
    return "muted" if state in ("listening", "speaking") else "listening"


def mic_label(state: str) -> str:
    return {
        "listening": "🎤 SUN RAHA HU — mute ke liye dabao",
        "speaking": "🔊 BOL RAHA HU — mute ke liye dabao",
    }.get(state, "🔇 MIC OFF / MUTE — sunne ke liye dabao")


# ---------- Wake ----------
def wake_character(raw: str) -> str | None:
    s = _clean(raw)
    if any(w in s for w in ("hey zeno", "hi zeno", "hello zeno", "zeno suno")) \
            or s == "zeno":
        return "zeno"
    if any(w in s for w in ("hey jarvis", "hi jarvis", "hello jarvis",
                            "jarvis suno", "hey ultron", "hi ultron",
                            "hello ultron", "ultron suno")):
        return "jarvis"
    return None


def command_after_wake(raw: str) -> str:
    low = (raw or "").lower()
    wakes = ("hey zeno", "hi zeno", "hello zeno", "zeno suno",
             "hey jarvis", "hi jarvis", "hello jarvis", "jarvis suno",
             "hey ultron", "hi ultron", "hello ultron", "ultron suno")
    best, best_len = -1, 0
    for w in wakes:
        i = low.find(w)
        if i >= 0 and (best < 0 or i < best):
            best, best_len = i, len(w)
    if best < 0:
        return ""
    return re.sub(r"^[\s,.:-]+", "", raw[best + best_len:]).strip()


# ---------- Kami note ----------
_MARKS = (
    "ye kami hai", "yeh kami hai", "ek kami hai", "kami hai",
    "kami note karo", "kami likho", "kami add karo",
    "ye note karo", "yeh note karo", "note karo",
    "improvement note karo", "improvement likho",
    "sudhaar note karo", "ye sudhaar hai",
    "kami bata raha hu", "kami bata raha hoon",
)


def kami_note(raw: str) -> str | None:
    after = command_after_wake(raw)
    s = _clean(after if after else raw)
    for mark in _MARKS:
        i = s.find(mark)
        if i >= 0:
            rest = re.sub(r"^[\s,.:-]+", "", s[i + len(mark):]).strip()
            return rest or None
    return None


def is_kami_list(raw: str) -> bool:
    s = _clean(raw)
    return any(w in s for w in (
        "kami list", "kami batao", "kami wali file", "improvement list",
        "improvements batao", "sudhaar list", "kya sudharna hai"))


def ensure_kami_txt(txt: Path = KAMI_TXT, md: Path = KAMI_MD) -> Path:
    """Purani md list txt me le aao (ek hi baar)."""
    try:
        if txt.exists() and txt.stat().st_size > 0:
            return txt
        lines = [KAMI_HEADER]
        if md.exists():
            for line in md.read_text(encoding="utf-8").splitlines():
                if line.strip().startswith("- ["):
                    lines.append(line.strip() + "\n")
        txt.parent.mkdir(parents=True, exist_ok=True)
        txt.write_text("".join(lines), encoding="utf-8")
    except Exception:
        pass
    return txt


def add_kami(note: str, txt: Path = KAMI_TXT, md: Path = KAMI_MD,
             stamp: str | None = None) -> bool:
    note = (note or "").strip().replace("\n", " ")
    if not note:
        return False
    try:
        ensure_kami_txt(txt, md)
        when = stamp or datetime.now().strftime("%Y-%m-%d %H:%M")
        with txt.open("a", encoding="utf-8") as fh:
            fh.write(f"- [ ] {note}  ({when})\n")
        return True
    except Exception:
        return False


def kami_text(txt: Path = KAMI_TXT, md: Path = KAMI_MD) -> str:
    ensure_kami_txt(txt, md)
    try:
        text = txt.read_text(encoding="utf-8").strip()
        return text or KAMI_HEADER.strip()
    except Exception:
        return KAMI_HEADER.strip()


def latency_label(millis: float) -> str:
    if millis < 0:
        return ""
    if millis < 1000:
        return f"⚡ {int(millis)}ms"
    return f"⚡ {millis / 1000.0:.1f}s"
