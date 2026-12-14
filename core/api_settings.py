"""API key settings — app ke andar se key dalna, config file haath se nahi.

Key kabhi print/log nahi hoti. Screen par sirf mask (aakhri 4 akshar) dikhta hai.
"""
import json
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
CONFIG_PATH = BASE_DIR / "config" / "api_keys.json"

_DEFAULTS = {
    "character": "female",
    "female_name": "Love",
    "male_name": "JARVIS",
    "user_name": "Mexo",
    "voice_choice": "love_female",
    "voice_name": "Kore",
}


def load_config(path=None) -> dict:
    p = Path(path) if path else CONFIG_PATH
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def mask_key(key: str) -> str:
    key = (key or "").strip()
    if not key:
        return ""
    if len(key) <= 4:
        return "••••"
    return "••••••••" + key[-4:]


def key_status(path=None) -> dict:
    cfg = load_config(path)
    g = (cfg.get("gemini_api_key") or "").strip()
    e = (cfg.get("elevenlabs_api_key") or "").strip()
    return {
        "gemini_set": bool(g),
        "gemini_mask": mask_key(g),
        "elevenlabs_set": bool(e),
        "elevenlabs_mask": mask_key(e),
    }


def validate_gemini_key(key: str) -> str:
    """'' agar theek lage, warna Hinglish error. Asal check Google se hota hai."""
    key = (key or "").strip()
    if not key:
        return "Gemini API key khaali hai, Mexo. Pehle key dalo."
    if len(key) < 20 or " " in key:
        return "Ye key sahi nahi lag rahi, Mexo. Poori key copy karke dalo."
    return ""


def save_api_keys(gemini_key=None, elevenlabs_key=None, path=None) -> dict:
    """Key save karo, baaki settings (female/Love/Mexo) bilkul na udein.

    gemini_key/elevenlabs_key None ho to purani value rehti hai.
    Return: status dict (mask ke saath, asal key kabhi nahi).
    """
    p = Path(path) if path else CONFIG_PATH
    cfg = load_config(p)
    for k, v in _DEFAULTS.items():
        cfg.setdefault(k, v)
    if gemini_key is not None:
        cfg["gemini_api_key"] = gemini_key.strip()
    if elevenlabs_key is not None:
        cfg["elevenlabs_api_key"] = elevenlabs_key.strip()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(cfg, indent=4), encoding="utf-8")
    os.replace(tmp, p)
    return key_status(p)
