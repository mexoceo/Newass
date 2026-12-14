"""Dual character: Zeno (female, default) <-> JARVIS (male).

App start hote hi FEMALE "Zeno" pehle open hoti hai. Zeno ki personality
(love/care, emotional, jealous, gussa) alag file core/zeno.py me hai. Dono ki memory
alag file me hai — female_memory.json (care/mood/pasand) aur
male_memory.json (kaam wali baatein). Secret (password/OTP/key) kabhi
save nahi hota. Naam config/api_keys.json se badal sakta hai:
"female_name", "male_name", "character" ("female" default).
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
CONFIG_PATH = BASE_DIR / "config" / "api_keys.json"
MEMORY_FILES = {
    "female": BASE_DIR / "memory" / "female_memory.json",
    "male": BASE_DIR / "memory" / "male_memory.json",
}
_SECRET = re.compile(r"(password|passwd|otp|api[_ ]?key|secret|token|pin)\s*[:=]?\s*\S+",
                     re.IGNORECASE)


def _load_config(path: Path = CONFIG_PATH) -> dict:
    try:
        d = json.loads(Path(path).read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def _save_config(data: dict, path: Path = CONFIG_PATH) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(data, indent=2, ensure_ascii=False),
                          encoding="utf-8")


def get_character(path: Path = CONFIG_PATH) -> str:
    """Default FEMALE — app start hote hi Zeno open hogi."""
    v = str(_load_config(path).get("character", "female")).strip().lower()
    return "male" if v in ("male", "jarvis", "ultron") else "female"


def female_name(path: Path = CONFIG_PATH) -> str:
    # Migration: purana default naam "Love" tha, ab "Zeno" hai. User ne
    # khud koi aur naam rakha ho to wahi bachega.
    name = str(_load_config(path).get("female_name") or "").strip()
    if not name or name.lower() == "love":
        return "Zeno"
    return name


def male_name(path: Path = CONFIG_PATH) -> str:
    return str(_load_config(path).get("male_name") or "JARVIS").strip() or "JARVIS"


def character_name(who: str | None = None, path: Path = CONFIG_PATH) -> str:
    who = who or get_character(path)
    return female_name(path) if who == "female" else male_name(path)


def set_character(who: str, path: Path = CONFIG_PATH) -> dict:
    """Switch karo — look/naam/awaaz teeno badlenge. Config me save."""
    who = "male" if str(who).strip().lower() in ("male", "jarvis", "ultron") else "female"
    cfg = _load_config(path)
    cfg["character"] = who
    if who == "female":
        cfg["voice_choice"] = "zeno_female"   # soft female Hindi (Swara)
        cfg["voice_name"] = "Kore"            # Gemini Live female
    else:
        cfg["voice_choice"] = "default_male"
        cfg["voice_name"] = "Charon"          # Gemini Live male
    _save_config(cfg, path)
    return {"character": who, "name": character_name(who, path),
            "voice_choice": cfg["voice_choice"], "voice_name": cfg["voice_name"]}


def parse_switch(text: str) -> str | None:
    """'Jarvis ko bulao' -> male, 'Zeno ko bulao' -> female,
    'character badlo' -> dusra wala. Switch ki baat na ho to None."""
    t = re.sub(r"\s+", " ", (text or "").strip().lower())
    if any(k in t for k in ("zeno ko bulao", "zeno ko lao", "female",
                            "ladki ko bulao", "hey zeno")):
        return "female"
    if any(k in t for k in ("jarvis ko bulao", "ultron ko bulao",
                            "male ko bulao", "hey ultron", "hey jarvis")):
        return "male"
    if "character badlo" in t or "character change" in t:
        return "male" if get_character() == "female" else "female"
    return None


def status_text(state: str, who: str | None = None,
                path: Path = CONFIG_PATH) -> str:
    name = character_name(who, path).lower()
    s = (state or "").strip().upper()
    verb = {"SPEAKING": "is speaking", "THINKING": "is thinking",
            "LISTENING": "is listening"}.get(s, "is here")
    return f"{name} {verb}"


# --- alag memory files -------------------------------------------------------

def _load_memory(who: str) -> dict:
    p = MEMORY_FILES[who]
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
        if isinstance(d, dict):
            return d
    except Exception:
        pass
    return {"character": character_name(who), "facts": {}, "preferences": {},
            "mood_notes": [], "history": []}


def _save_memory(who: str, data: dict) -> None:
    p = MEMORY_FILES[who]
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(p)


def remember(who: str, key: str, value: str) -> bool:
    """Us character ki apni memory me yaad rakho. Secret kabhi nahi."""
    if _SECRET.search(f"{key} {value}"):
        return False
    data = _load_memory(who)
    data.setdefault("facts", {})[str(key).strip().lower()] = str(value).strip()
    _save_memory(who, data)
    return True


def recall(who: str, query: str) -> str | None:
    data = _load_memory(who)
    q = (query or "").strip().lower()
    for section in ("facts", "preferences"):
        for k, v in (data.get(section) or {}).items():
            if q and (q in k or k in q):
                return str(v)
    return None


def note_mood(text: str) -> None:
    try:
        from core import zeno as _zeno
        _zeno.note_mood(text)
    except Exception:
        pass


def care_reply(text: str) -> str | None:
    """Zeno ke personality jawab — offline, bina API.

    Asal dimaag core/zeno.py me hai (love/care, emotional mood, jealous,
    gussa + maan jana). Yahan sirf wahi bulaya jata hai.
    """
    try:
        from core import zeno as _zeno
    except Exception:
        try:
            import zeno as _zeno  # type: ignore
        except Exception:
            return None
    return _zeno.reply(text)
