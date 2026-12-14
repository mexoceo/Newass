"""
Text-to-Speech engines + voice selection for Mexo's JARVIS.

Engines
-------
EdgeTTS     – free Microsoft TTS (internet required, no API key)
Kokoro      – fully offline neural TTS (~330 MB model)
ElevenLabs  – cloud API (API key required, best quality)
Ultron      – XTTS-v2 voice cloning from voice/ultron-reference.wav
              (offline after install-voice.bat; lazy-loaded)

Voice choice (config/api_keys.json -> "voice_choice")
-----------------------------------------------------
  "default_male"   Gemini Live ki apni male awaaz (Charon). TTS route
                   NAHI hota — sabse tez, koi extra latency nahi.
  "ultron"         XTTS clone; install na ho to male Edge fallback.
  "elevenlabs_1"   ElevenLabs "Voice 1"; key na ho to male Edge fallback.
  "elevenlabs_2"   ElevenLabs "Voice 2"; key na ho to male Edge fallback.

SACH YE HAI (routing): main voice Gemini Live native audio hai
(response_modalities=["AUDIO"], prebuilt Charon) — wo awaaz is file se
hoke NAHI jaati. Isliye Ultron/ElevenLabs tabhi sunai degi jab main.py
reply ko yahan route kare: voice_choice != default_male ho to Gemini
ki audio discard karke output_transcription ke sentence yahan bhejo
(VoiceRouter.feed_transcript / speak_reply). Hook ki poori detail
VoiceRouter ke docstring me hai. Bina us main.py hook ke selector sirf
config badlega, awaaz nahi — ye limit report me saaf likhi hai.

Female character "Zeno" ke liye soft female Hindi voice hai
(hi-IN-SwaraNeural, voice_choice="zeno_female"). Male character ke
fallback male hi rehte hain (hi-IN-MadhurNeural).
"""
from __future__ import annotations

import asyncio
import hashlib
import importlib.util
import json
import os
import queue as _queue
import re
import threading
from pathlib import Path
from typing import Callable, Optional

import numpy as np

try:
    import sounddevice as sd
except Exception:            # test/headless machine — import na toote
    sd = None                # type: ignore[assignment]



# USE_TF=0 stops transformers from importing TensorFlow (saves 4-8 s startup).
# Do NOT set USE_TORCH or USE_JAX explicitly — forcing those values breaks
# transformers' lazy-loader on certain versions, causing AutoModel and other
# classes to vanish from the public namespace.  Auto-detection is reliable.
os.environ.setdefault("USE_TF",                 "0")
os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")


# ---------------------------------------------------------------------------
# Audio playback helpers
# ---------------------------------------------------------------------------

def _to_numpy(samples) -> np.ndarray:
    """Convert samples to float32 numpy array.

    Handles both numpy arrays and PyTorch tensors (Kokoro >= 0.9).

    PyTorch built against numpy 1.x raises RuntimeError('Numpy is not available')
    when numpy 2.x is installed.  The .tolist() fallback always works regardless
    of PyTorch / numpy version pairing.
    """
    if hasattr(samples, "detach"):                  # PyTorch tensor
        t = samples.detach().cpu().float()
        try:
            return t.numpy()                        # fast path (compatible versions)
        except RuntimeError:
            # PyTorch/numpy version mismatch — convert via Python list (always safe)
            return np.asarray(t.tolist(), dtype=np.float32)
    return np.asarray(samples, dtype=np.float32)


def _compress_silence(
    arr: np.ndarray,
    sample_rate: int    = 24_000,
    max_silence_ms: int = 500,    # cap punctuation pauses — keeps natural rhythm
    threshold: float    = 0.003,  # RMS below this = silence; lower = less clipping
) -> np.ndarray:
    """
    Shorten Kokoro's very long punctuation pauses (1-2 s → ≤500 ms).
    Conservative settings preserve natural prosody; only trims extreme pauses.
    """
    max_samp  = int(max_silence_ms * sample_rate / 1000)
    frame_len = 240                   # ~10 ms at 24 kHz
    out: list[np.ndarray] = []
    silent_acc = 0

    for i in range(0, len(arr), frame_len):
        chunk = arr[i : i + frame_len]
        if np.sqrt(np.mean(chunk ** 2) + 1e-12) < threshold:
            silent_acc += len(chunk)
            if silent_acc <= max_samp:
                out.append(chunk)
        else:
            silent_acc = 0
            out.append(chunk)

    return np.concatenate(out) if out else arr


def _play_samples(samples, sample_rate: int, on_audio=None) -> None:
    """Play float32 audio; on_audio(samples, sr, level) pehle bulao taaki
    EchoGuard ko pata rahe hum kya baja rahe hain (barge-in ke liye)."""
    if sd is None:
        raise RuntimeError("sounddevice installed nahi hai — awaaz nahi bajegi")
    arr = _to_numpy(samples)
    if on_audio is not None:
        try:
            level = float(np.sqrt(np.mean(arr ** 2))) if arr.size else 0.0
            on_audio(arr, int(sample_rate), min(1.0, level * 3.0))
        except Exception:
            pass
    sd.play(arr, sample_rate)
    sd.wait()


def _play_np(samples, sample_rate: int, on_audio=None) -> None:
    """Play float32 mono (or stereo) audio via sounddevice.
    Accepts numpy arrays or PyTorch tensors."""
    _play_samples(samples, sample_rate, on_audio=on_audio)


def _decode_audio_bytes(audio_bytes: bytes):
    import miniaudio
    decoded = miniaudio.decode(
        audio_bytes,
        output_format=miniaudio.SampleFormat.FLOAT32,
        nchannels=1,
    )
    return np.array(decoded.samples, dtype=np.float32), decoded.sample_rate


def _play_audio_bytes(audio_bytes: bytes, on_audio=None) -> None:
    """Decode MP3/WAV/OGG bytes and play via sounddevice (uses miniaudio)."""
    samples, sr = _decode_audio_bytes(audio_bytes)
    _play_samples(samples, sr, on_audio=on_audio)


def _play_wav_file(path, on_audio=None) -> None:
    """PCM WAV file bajao (stdlib wave; miniaudio fallback)."""
    import wave as _wave
    try:
        with _wave.open(str(path), "rb") as w:
            sr, nch, sw = w.getframerate(), w.getnchannels(), w.getsampwidth()
            raw = w.readframes(w.getnframes())
        dt = {1: np.uint8, 2: np.int16, 4: np.int32}[sw]
        arr = np.frombuffer(raw, dtype=dt).astype(np.float32)
        arr /= float(2 ** (8 * sw - 1))
        if nch > 1:
            arr = arr.reshape(-1, nch).mean(axis=1)
        _play_samples(arr, sr, on_audio=on_audio)
    except Exception:
        _play_audio_bytes(Path(path).read_bytes(), on_audio=on_audio)


# ---------------------------------------------------------------------------
# Engines
# ---------------------------------------------------------------------------

class EdgeTTSEngine:
    """Microsoft EdgeTTS – free, requires internet."""

    def __init__(self, voice: str = "hi-IN-MadhurNeural", rate: str = "+0%",
                 pitch: str = "+0Hz", allow_female: bool = False):
        self.voice = voice if allow_female else ensure_male_edge_voice(voice)
        self.rate = rate
        self.pitch = pitch
        self.on_audio = None        # EchoGuard hook, router set karta hai

    def speak(self, text: str) -> None:
        loop = asyncio.new_event_loop()
        try:
            audio_bytes = loop.run_until_complete(self._synth(text))
        finally:
            loop.close()
        if audio_bytes:
            _play_audio_bytes(audio_bytes, on_audio=self.on_audio)

    async def _synth(self, text: str) -> bytes:
        import edge_tts
        comm = edge_tts.Communicate(text, self.voice, rate=self.rate, pitch=self.pitch)
        buf  = bytearray()
        async for chunk in comm.stream():
            if chunk["type"] == "audio":
                buf.extend(chunk["data"])
        return bytes(buf)


# ---------------------------------------------------------------------------
# Kokoro import helper — auto-upgrades on version-mismatch errors
# ---------------------------------------------------------------------------

# Errors that indicate the installed kokoro uses old transformers classes
# (AlbertModel, AutoModel) that are no longer exported at the top level.
_KOKORO_COMPAT_ERRORS = ("AlbertModel", "AutoModel", "cannot import name")


def _import_kokoro_pipeline():
    """Import KPipeline, auto-upgrading kokoro if a version mismatch is found.

    Old kokoro (<0.9) imports AlbertModel / AutoModel from transformers.
    Newer transformers versions no longer export these at the top level,
    causing an ImportError.  kokoro>=0.9 removed these dependencies.

    When the error is detected we:
      1. Upgrade kokoro to >=0.9 via pip (silent, background)
      2. Flush stale kokoro entries from sys.modules
      3. Re-import — this time it should succeed
    """
    import sys

    def _try_import():
        from kokoro import KPipeline  # noqa: PLC0415
        return KPipeline

    try:
        return _try_import()
    except Exception as first_err:
        err_msg = str(first_err)
        if not any(marker in err_msg for marker in _KOKORO_COMPAT_ERRORS):
            # Unrelated error (kokoro not installed, etc.)
            raise RuntimeError(
                f"Kokoro import failed: {first_err}\n"
                "Run: pip install kokoro>=0.9 soundfile"
            ) from first_err

        # ── Version mismatch: upgrade kokoro silently and retry ──────────
        print("[TTS] Kokoro/transformers version mismatch detected — upgrading kokoro…")
        import subprocess
        result = subprocess.run(
            [sys.executable, "-m", "pip", "install", "kokoro>=0.9",
             "--upgrade", "--quiet", "--disable-pip-version-check"],
            capture_output=True,
        )
        if result.returncode != 0:
            stderr = result.stderr.decode(errors="replace").strip()
            raise RuntimeError(
                f"Kokoro auto-upgrade failed: {stderr[:200]}\n"
                "Run manually: pip install kokoro>=0.9 soundfile"
            ) from first_err

        # Flush any stale kokoro submodules from the import cache
        stale = [k for k in sys.modules if k == "kokoro" or k.startswith("kokoro.")]
        for key in stale:
            del sys.modules[key]

        print("[TTS] Kokoro upgraded — retrying import…")
        try:
            return _try_import()
        except Exception as retry_err:
            raise RuntimeError(
                f"Kokoro still broken after upgrade: {retry_err}\n"
                "Run manually: pip install --upgrade kokoro transformers"
            ) from retry_err


# Kokoro voice prefix → KPipeline lang_code mapping
_KOKORO_LANG_CODES = {
    "a": "a",   # American English  (af_*, am_*)
    "b": "b",   # British English   (bf_*, bm_*)
    "j": "j",   # Japanese          (jf_*, jm_*)
    "z": "z",   # Mandarin Chinese  (zf_*, zm_*)
    "s": "s",   # Spanish           (sf_*, sm_*)
    "f": "f",   # French            (ff_*, fm_*)
    "h": "h",   # Hindi             (hf_*, hm_*)
    "i": "i",   # Italian           (if_*, im_*)
    "p": "p",   # Brazilian Portuguese
    "r": "r",   # Russian           (rf_*, rm_*)
    "e": "e",   # German            (ef_*, em_*)
}


class KokoroTTSEngine:
    """Fully offline Kokoro neural TTS.

    Model (~330 MB) is downloaded from HuggingFace on first use,
    then cached locally — subsequent starts load from disk.

    Warmup strategy: _init() runs synchronously in the background
    _do_tts() thread (not the UI thread).  After the pipeline loads,
    a dummy inference compiles the PyTorch JIT graph immediately so
    the first real speak() call has zero compilation overhead.
    """

    def __init__(self, voice: str = "hm_omega", speed: float = 1.0):  # Hindi male; female kabhi nahi
        self.voice     = voice
        self.speed     = speed
        self._pipeline = None
        self._lock     = threading.Lock()
        self.on_audio  = None
        self._init()   # blocking, but called from background thread

    @property
    def _lang_code(self) -> str:
        prefix = self.voice[0].lower() if self.voice else "a"
        return _KOKORO_LANG_CODES.get(prefix, "a")

    def _init(self) -> None:
        if self._pipeline is not None:
            return

        lang = self._lang_code

        # Prefer GPU — Kokoro on CUDA is ~10x faster than CPU.
        try:
            import torch
            device = "cuda" if torch.cuda.is_available() else "cpu"
            if device == "cpu":
                import os as _os
                n_threads = max(1, min(4, (_os.cpu_count() or 4) // 2))
                try:
                    torch.set_num_threads(n_threads)
                    torch.set_num_interop_threads(2)
                except RuntimeError:
                    pass
                print(
                    f"[TTS] Kokoro on CPU — for faster speech install CUDA PyTorch:\n"
                    "      pip install torch --index-url https://download.pytorch.org/whl/cu118"
                )
        except Exception:
            device = "cpu"

        print(f"[TTS] Kokoro — loading (lang='{lang}', device='{device}')…")

        KPipeline = _import_kokoro_pipeline()

        def _create_pipeline():
            try:
                return KPipeline(lang_code=lang, device=device)
            except TypeError:
                return KPipeline(lang_code=lang)   # older build — no device param

        try:
            self._pipeline = _create_pipeline()
        except Exception as _first_err:
            # Offline flag set but model not cached yet → clear flags and download once.
            # Keywords cover multiple huggingface_hub error message variants across versions.
            _e = str(_first_err).lower()
            _offline_keywords = (
                "offline", "not found", "cache", "localentry",
                "does not exist", "outgoing", "local_files_only",
            )
            if any(k in _e for k in _offline_keywords):
                print("[TTS] Kokoro model not in local cache — downloading (one-time, internet required)…")
                os.environ.pop("HF_HUB_OFFLINE",      None)
                os.environ.pop("TRANSFORMERS_OFFLINE", None)
                os.environ.pop("HF_DATASETS_OFFLINE",  None)
                try:
                    self._pipeline = _create_pipeline()
                except Exception as _dl_err:
                    raise RuntimeError(
                        f"Kokoro model download failed.\n"
                        f"Internet access is required the first time to download the voice model (~330 MB).\n"
                        f"After the first download it runs fully offline.\n"
                        f"Tip: Switch to EdgeTTS (free, no download) in the Configure panel if offline.\n"
                        f"Details: {_dl_err}"
                    ) from _dl_err
            else:
                raise

        print("[TTS] Kokoro compiling (first-time only)…")
        # Warmup: compiles PyTorch JIT graph so first real speak() call is instant.
        try:
            for _ in self._pipeline("hello", voice=self.voice, speed=self.speed):
                pass
            print("[TTS] Kokoro ready.")
        except Exception as e:
            print(f"[TTS] Kokoro warmup warning: {e}")

    def speak(self, text: str) -> None:
        with self._lock:
            if self._pipeline is None:
                self._init()

        # ── Concurrent synthesise + playback ────────────────────────────────
        # Kokoro generates audio chunks lazily.  Without threading, we:
        #   synthesise chunk N → play N → synthesise N+1 → play N+1 …
        # With a producer/consumer pair, chunk N+1 synthesises WHILE chunk N
        # plays, cutting perceived latency by the playback duration of all but
        # the last chunk (typically 1-3 s on multi-sentence responses).
        audio_q: "_queue.Queue[np.ndarray | None]" = _queue.Queue(maxsize=4)
        synth_error: list[Exception] = []

        def _synth():
            try:
                for _, _, audio in self._pipeline(text, voice=self.voice, speed=self.speed):
                    if audio is not None:
                        arr = _to_numpy(audio)
                        arr = _compress_silence(arr)
                        if arr.size > 0:
                            audio_q.put(arr)          # blocks if player is slow (backpressure)
            except Exception as exc:
                synth_error.append(exc)
            finally:
                audio_q.put(None)                     # sentinel → player exits

        synth_thread = threading.Thread(target=_synth, daemon=True)
        synth_thread.start()

        # Player runs in this thread so sd.wait() doesn't block the synth thread.
        while True:
            arr = audio_q.get()
            if arr is None:
                break
            _play_np(arr, 24000, on_audio=self.on_audio)

        synth_thread.join()

        if synth_error:
            raise synth_error[0]


class ElevenLabsTTSEngine:
    """ElevenLabs cloud TTS – API key required."""

    def __init__(self, api_key: str, voice_id: str = "4lxVZaT02EygbY54Kk1x"):
        self.api_key  = (api_key or "").strip()
        self.voice_id = voice_id
        self.on_audio = None

    def speak(self, text: str) -> None:
        if not self.api_key:
            raise VoiceConfigError(
                "ElevenLabs ki API key nahi mili sir. config/api_keys.json me "
                "\"elevenlabs_api_key\" me apni key daalo (elevenlabs.io se "
                "milegi) — tab tak male awaaz me bol raha hu.")
        import requests
        headers = {
            "xi-api-key":   self.api_key,
            "Content-Type": "application/json",
        }
        payload = {
            "text":     text,
            "model_id": "eleven_multilingual_v2",
            "voice_settings": {"stability": 0.5, "similarity_boost": 0.75},
        }
        resp = requests.post(
            f"https://api.elevenlabs.io/v1/text-to-speech/{self.voice_id}",
            json=payload, headers=headers, timeout=30,
        )
        if resp.status_code in (401, 403):
            raise VoiceConfigError(
                "ElevenLabs key galat ya expire lagti hai sir — "
                "config/api_keys.json me \"elevenlabs_api_key\" check karo. "
                "Tab tak male awaaz me bol raha hu.")
        resp.raise_for_status()
        _play_audio_bytes(resp.content, on_audio=self.on_audio)


# ---------------------------------------------------------------------------
# Voice choice layer — Ultron / ElevenLabs Voice 1-2 / Default Male
# ---------------------------------------------------------------------------

_BASE_DIR = Path(__file__).resolve().parent.parent
CONFIG_PATH = _BASE_DIR / "config" / "api_keys.json"
VOICE_DIR = _BASE_DIR / "voice"
ULTRON_REFERENCE = VOICE_DIR / "ultron-reference.wav"
ULTRON_FULL = VOICE_DIR / "ultron-voice.wav"
PHRASE_CACHE_DIR = VOICE_DIR / "cache"

FALLBACK_EDGE_VOICE = "hi-IN-MadhurNeural"     # male, Hindi — hamesha yahi fallback

VOICE_CHOICES = ("zeno_female", "default_male", "ultron", "elevenlabs_1", "elevenlabs_2")
ZENO_EDGE_VOICE = "hi-IN-SwaraNeural"   # Zeno: soft female Hindi
VOICE_LABELS = {
    "zeno_female": "Zeno (Female)",
    "default_male": "Default Male",
    "ultron": "Ultron",
    "elevenlabs_1": "Voice 1",
    "elevenlabs_2": "Voice 2",
}
# Mexo ke diye ElevenLabs voice IDs (key user apni daalega, yahan nahi hai)
ELEVENLABS_VOICES = {
    "elevenlabs_1": ("4lxVZaT02EygbY54Kk1x", "Voice 1"),
    "elevenlabs_2": ("XpWhFChLhdM64KsIXUlT", "Voice 2"),
}

_FEMALE_EDGE_MARKERS = (
    "swara", "neerja", "aria", "jenny", "zira", "samantha", "female",
    "kajal", "ananya", "priya", "heera", "kalpana",
)


class VoiceConfigError(RuntimeError):
    """Key/install missing — message user ko Hinglish me dikhane layak hai."""


def ensure_male_edge_voice(voice: str) -> str:
    """Female voice naam aa jaye to male fallback se badal do. Kabhi female nahi."""
    v = (voice or "").strip()
    if not v or any(m in v.lower() for m in _FEMALE_EDGE_MARKERS):
        return FALLBACK_EDGE_VOICE
    return v


def _load_config(path: Path = CONFIG_PATH) -> dict:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save_config_key(key: str, value, path: Path = CONFIG_PATH) -> None:
    data = _load_config(path)
    data[key] = value
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(data, indent=2, ensure_ascii=False),
                          encoding="utf-8")


_ALIASES = {
    "zeno": "zeno_female", "zeno_female": "zeno_female",
    "love_female": "zeno_female",  # purana naam, migration
    "female": "zeno_female", "female voice": "zeno_female",
    "ladki wali": "zeno_female", "zeno wali": "zeno_female",
    "swara": "zeno_female",
    "ultron": "ultron", "ultron wali": "ultron", "ultron voice": "ultron",
    "voice 1": "elevenlabs_1", "voice1": "elevenlabs_1", "voice one": "elevenlabs_1",
    "pehli": "elevenlabs_1", "pehli awaaz": "elevenlabs_1", "1": "elevenlabs_1",
    "elevenlabs 1": "elevenlabs_1", "elevenlabs_1": "elevenlabs_1",
    "voice 2": "elevenlabs_2", "voice2": "elevenlabs_2", "voice two": "elevenlabs_2",
    "dusri": "elevenlabs_2", "doosri": "elevenlabs_2", "dusri awaaz": "elevenlabs_2",
    "doosri awaaz": "elevenlabs_2", "second": "elevenlabs_2", "2": "elevenlabs_2",
    "elevenlabs 2": "elevenlabs_2", "elevenlabs_2": "elevenlabs_2",
    "default": "default_male", "default male": "default_male",
    "default_male": "default_male", "normal": "default_male",
    "normal awaaz": "default_male", "madhur": "default_male",
    "male": "default_male", "gemini": "default_male", "charon": "default_male",
    "purani": "default_male", "purani awaaz": "default_male",
}


def normalise_voice_choice(name) -> str | None:
    """Naam/alias -> canonical voice_choice, ya None agar samajh na aaye."""
    v = re.sub(r"\s+", " ", str(name or "").strip().lower())
    if v in VOICE_CHOICES:
        return v
    return _ALIASES.get(v)


def parse_voice_command(text: str) -> str | None:
    """Voice command se awaaz pehchano.

    'Ultron wali awaaz me bolo' -> 'ultron'
    'dusri awaaz lagao'         -> 'elevenlabs_2'
    'Voice 1 lagao'             -> 'elevenlabs_1'
    'normal awaaz kar do'       -> 'default_male'
    Awaaz badalne ki baat hi na ho to None (galti se switch na ho)."""
    t = re.sub(r"\s+", " ", (text or "").strip().lower())
    if not any(k in t for k in ("awaaz", "awaz", "voice", "bolo", "bolna",
                                "lagao", "laga do", "badal", "change")):
        return None
    if "zeno" in t or "female" in t or "ladki" in t or "swara" in t:
        return "zeno_female"
    if "ultron" in t:
        return "ultron"
    if re.search(r"voice\s*(1|one)\b", t) or "pehli" in t:
        return "elevenlabs_1"
    if re.search(r"voice\s*(2|two)\b", t) or "dusri" in t or "doosri" in t:
        return "elevenlabs_2"
    if any(k in t for k in ("normal", "default", "purani", "madhur",
                            "gemini", "charon")):
        return "default_male"
    return None


def get_voice_choice(config: dict | None = None,
                     path: Path = CONFIG_PATH) -> str:
    cfg = config if config is not None else _load_config(path)
    return normalise_voice_choice(cfg.get("voice_choice")) or "zeno_female"


def should_route_via_tts(config: dict | None = None,
                         path: Path = CONFIG_PATH) -> bool:
    """True = Gemini ki native audio discard karke reply yahan se bolo.
    default_male par False — Gemini Charon hi bolta rahe, zero latency."""
    return get_voice_choice(config, path) != "default_male"


def xtts_installed() -> bool:
    return importlib.util.find_spec("TTS") is not None


def voice_status(path: Path = CONFIG_PATH) -> dict:
    """UI/test ke liye: kya chuna hai, kya ready hai (key ki value kabhi nahi)."""
    cfg = _load_config(path)
    choice = get_voice_choice(cfg)
    return {
        "voice_choice": choice,
        "label": VOICE_LABELS[choice],
        "route": "tts" if choice != "default_male" else "gemini_native",
        "ultron_reference_exists": ULTRON_REFERENCE.exists(),
        "xtts_installed": xtts_installed(),
        "elevenlabs_key_present": bool(
            str(cfg.get("elevenlabs_api_key") or "").strip()),
        "fallback_voice": FALLBACK_EDGE_VOICE,
    }


def set_voice(name, path: Path = CONFIG_PATH) -> dict:
    """HOOK — awaaz badlo (Settings UI aur voice command dono yahi bulayen).

        from core.tts import set_voice
        result = set_voice("ultron")          # ya "Voice 1", "dusri awaaz"
        result["message"]                     # Hinglish, bolne/dikhane layak

    Config me voice_choice persist hota hai; agli reply se asar (router
    har baar config padhta hai, restart nahi chahiye). Key/install missing
    ho to bhi choice save hoti hai, message me saaf bataya jata hai aur
    tab tak male fallback chalega."""
    choice = normalise_voice_choice(name) or parse_voice_command(str(name))
    if choice is None:
        return {"ok": False, "voice_choice": get_voice_choice(path=path),
                "message": "Kaun si awaaz lagau sir? Zeno, Ultron, Voice 1, "
                           "Voice 2, ya Default Male boliye."}
    _save_config_key("voice_choice", choice, path)
    label = VOICE_LABELS[choice]
    status = voice_status(path)
    if choice == "default_male":
        msg = "Theek hai sir, Default Male awaaz laga di."
    elif choice == "ultron" and not status["xtts_installed"]:
        msg = ("Ultron awaaz chun li sir, lekin XTTS abhi install nahi hai. "
               "Mark-LIV folder me install-voice.bat ek baar chalao — "
               "tab tak male awaaz me bol raha hu.")
    elif choice == "ultron" and not status["ultron_reference_exists"]:
        msg = ("Ultron ki reference file voice/ultron-reference.wav nahi "
               "mili sir — tab tak male awaaz me bol raha hu.")
    elif choice in ELEVENLABS_VOICES and not status["elevenlabs_key_present"]:
        msg = (f"{label} chun li sir, lekin ElevenLabs ki API key nahi mili. "
               "config/api_keys.json me \"elevenlabs_api_key\" me apni key "
               "daalo — tab tak male awaaz me bol raha hu.")
    else:
        msg = f"Theek hai sir, {label} awaaz laga di."
    return {"ok": True, "voice_choice": choice, "label": label,
            "route": status["route"], "message": msg}


# ── Ultron: XTTS-v2 cloning, lazy load + phrase cache ─────────────────────

class UltronXTTSEngine:
    """voice/ultron-reference.wav se Ultron ki awaaz clone karke bolta hai.

    - Lazy: model pehli baar bolne par load hota hai (import bhi tabhi),
      app start slow nahi hota.
    - Phrase cache: ek baar bola gaya sentence voice/cache/ me WAV ban ke
      reh jata hai, dobara turant bajta hai (CPU par XTTS slow hota hai).
    - Install na ho to VoiceConfigError — router male fallback par jayega.
    """

    def __init__(self, reference: Path = ULTRON_REFERENCE,
                 cache_dir: Path = PHRASE_CACHE_DIR):
        self.reference = Path(reference)
        self.cache_dir = Path(cache_dir)
        self.on_audio = None
        self._model = None
        self._lock = threading.Lock()

    @property
    def available(self) -> bool:
        return xtts_installed() and self.reference.exists()

    def _load(self):
        if self._model is not None:
            return self._model
        if not self.reference.exists():
            raise VoiceConfigError(
                "Ultron reference file voice/ultron-reference.wav nahi mili sir.")
        if not xtts_installed():
            raise VoiceConfigError(
                "Ultron ke liye XTTS install nahi hai sir — "
                "install-voice.bat chalao. Tab tak male awaaz me bol raha hu.")
        # XTTS license prompt par atke nahi (non-commercial model hai)
        os.environ.setdefault("COQUI_TOS_AGREED", "1")
        from TTS.api import TTS as _XTTS
        print("[TTS] Ultron XTTS model load ho raha hai (pehli baar time lagega)…")
        self._model = _XTTS(
            "tts_models/multilingual/multi-dataset/xtts_v2", gpu=False)
        print("[TTS] Ultron awaaz taiyaar hai.")
        return self._model

    @staticmethod
    def _language(text: str) -> str:
        if re.search(r"[\u0900-\u097F]", text):
            return "hi"
        hinglish = (" hai", " karo", " sir", " nahi", " bolo", " kholo",
                    " theek", " aap", " mujhe", " raha", " gaya")
        t = " " + text.lower() + " "
        return "hi" if any(w in t for w in hinglish) else "en"

    def _cache_path(self, text: str, lang: str) -> Path:
        h = hashlib.sha1(f"{lang}|{text.strip()}".encode("utf-8")).hexdigest()
        return self.cache_dir / f"ultron-{h}.wav"

    def synthesize_to_file(self, text: str) -> Path:
        lang = self._language(text)
        out = self._cache_path(text, lang)
        if out.exists() and out.stat().st_size > 1000:
            return out
        with self._lock:
            if out.exists() and out.stat().st_size > 1000:
                return out
            model = self._load()
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            model.tts_to_file(text=text.strip(),
                              speaker_wav=str(self.reference),
                              language=lang, file_path=str(out))
        return out

    def speak(self, text: str) -> None:
        _play_wav_file(self.synthesize_to_file(text), on_audio=self.on_audio)


# ── Router: chuni awaaz, warna male fallback, sentence-by-sentence ───────

_SENTENCE_RE = re.compile(r"[^.!?।\n]+[.!?।]?|\n+")


def split_sentences(text: str, max_chars: int = 240) -> list[str]:
    parts = [p.strip() for p in _SENTENCE_RE.findall(text or "") if p.strip()]
    out: list[str] = []
    for part in parts:
        while len(part) > max_chars:            # XTTS lamba text pasand nahi karta
            cut = part.rfind(" ", 0, max_chars)
            cut = cut if cut > 40 else max_chars
            out.append(part[:cut].strip())
            part = part[cut:].strip()
        if part:
            out.append(part)
    return out


class VoiceRouter:
    """Reply ko chuni hui awaaz me bolta hai; dikkat ho to male fallback.

    MAIN.PY INTEGRATION HOOK (audio agent ne main.py nahi chhua):
        from core.tts import (get_voice_router, should_route_via_tts,
                              set_voice, parse_voice_command, stop_speaking)
        # 1) response.data (Gemini audio) par:
        if should_route_via_tts():
            pass            # Gemini ki awaaz discard — hum apni bolenge
        else:
            ... purana audio_in_queue wala raasta ...
        # 2) output_transcription chunks par (sentence bante hi bolna
        #    shuru, poori reply ka wait nahi):
        if should_route_via_tts():
            get_voice_router(on_audio=echo.note_output).feed_transcript(txt)
        # 3) turn_complete par:
        get_voice_router().feed_transcript("", final=True)
        # 4) barge-in / interrupt() par:
        stop_speaking()     # turant chup, queue saaf
        # 5) input_transcription par awaaz badalne ka command:
        choice = parse_voice_command(full_in)
        if choice: speak/set_voice(choice)["message"] log+bolo
    LIMIT: transcript aane ke baad TTS banta hai, isliye Ultron/ElevenLabs
    mode me Gemini native se zyada latency hogi (ElevenLabs ~1 s/sentence,
    XTTS CPU par kai second/sentence, cache wala sentence turant).
    """

    def __init__(self, config: dict | None = None, on_log=None,
                 on_audio=None, path: Path = CONFIG_PATH):
        self._config = config
        self._path = path
        self.on_log = on_log or (lambda msg: print(f"[TTS] {msg}"))
        self.on_audio = on_audio
        self._ultron: UltronXTTSEngine | None = None
        self._stop = threading.Event()
        self._speaking = False
        self._lock = threading.Lock()
        self._queue: "_queue.Queue[str | None]" = _queue.Queue()
        self._worker: threading.Thread | None = None
        self._buf = ""

    @property
    def is_speaking(self) -> bool:
        return self._speaking

    def _cfg(self) -> dict:
        # Har reply par fresh config — UI/voice se badli awaaz turant lage.
        return self._config if self._config is not None else _load_config(self._path)

    def _engine_for(self, choice: str, cfg: dict):
        if choice == "zeno_female":
            engine = EdgeTTSEngine(ZENO_EDGE_VOICE, rate="-8%", pitch="+4Hz",
                                   allow_female=True)
        elif choice == "ultron":
            if self._ultron is None:
                self._ultron = UltronXTTSEngine()
            engine = self._ultron
        elif choice in ELEVENLABS_VOICES:
            engine = ElevenLabsTTSEngine(
                api_key=str(cfg.get("elevenlabs_api_key") or ""),
                voice_id=ELEVENLABS_VOICES[choice][0])
        else:
            engine = EdgeTTSEngine(FALLBACK_EDGE_VOICE)
        engine.on_audio = self.on_audio
        return engine

    def speak(self, text: str) -> bool:
        """Blocking. True = kuch bola gaya. Sentence-by-sentence, taaki
        barge-in beech me rok sake aur pehla sentence jaldi sunai de."""
        sentences = split_sentences(text)
        if not sentences:
            return False
        self._stop.clear()
        cfg = self._cfg()
        choice = get_voice_choice(cfg)
        engine = self._engine_for(choice, cfg)
        fallback = None
        warned = False
        spoke = False
        with self._lock:
            self._speaking = True
        try:
            for sentence in sentences:
                if self._stop.is_set():
                    break
                try:
                    engine.speak(sentence)
                    spoke = True
                except Exception as e:
                    if choice == "default_male":
                        self.on_log(f"Awaaz nahi baj payi: {e}")
                        return spoke
                    if not warned:
                        self.on_log(str(e) if isinstance(e, VoiceConfigError)
                                    else f"{VOICE_LABELS[choice]} awaaz fail "
                                         f"({e}) — male awaaz me bol raha hu.")
                        warned = True
                    if fallback is None:
                        fallback = (EdgeTTSEngine(ZENO_EDGE_VOICE, rate="-8%",
                                                  pitch="+4Hz", allow_female=True)
                                    if choice == "zeno_female"
                                    else EdgeTTSEngine(FALLBACK_EDGE_VOICE))
                        fallback.on_audio = self.on_audio
                    if self._stop.is_set():
                        break
                    try:
                        fallback.speak(sentence)
                        spoke = True
                    except Exception as e2:
                        self.on_log(f"Male fallback bhi fail: {e2} "
                                    "(internet check karo sir)")
                        return spoke
            return spoke
        finally:
            with self._lock:
                self._speaking = False

    # Streaming transcript -> sentence queue (main.py hook)
    def feed_transcript(self, text: str, final: bool = False) -> None:
        self._buf += text or ""
        if final:
            chunk, self._buf = self._buf.strip(), ""
            if chunk:
                self._enqueue(chunk)
            return
        # Aakhri adhoora hissa buffer me rakho, poore sentence bhej do
        m = list(re.finditer(r"[.!?।]\s", self._buf))
        if m:
            cut = m[-1].end()
            chunk, self._buf = self._buf[:cut].strip(), self._buf[cut:]
            if chunk:
                self._enqueue(chunk)

    def _enqueue(self, text: str) -> None:
        if self._worker is None or not self._worker.is_alive():
            self._worker = threading.Thread(target=self._work, daemon=True,
                                            name="voice-router")
            self._worker.start()
        self._queue.put(text)

    def _work(self) -> None:
        while True:
            item = self._queue.get()
            if item is None:
                return
            if not self._stop.is_set():
                self.speak(item)

    def speak_async(self, text: str) -> None:
        self._stop.clear()
        self._enqueue(text)

    def stop(self) -> None:
        """Barge-in: turant chup. Bajti awaaz kat ti hai, queue saaf,
        agla sentence nahi bolta. (Synthesis chal raha ho to wo ek
        sentence ban ke reh jayega, bajega nahi.)"""
        self._stop.set()
        while True:
            try:
                self._queue.get_nowait()
            except Exception:
                break
        self._buf = ""
        if sd is not None:
            try:
                sd.stop()
            except Exception:
                pass
        with self._lock:
            self._speaking = False


_router: VoiceRouter | None = None
_router_lock = threading.Lock()


def get_voice_router(on_log=None, on_audio=None) -> VoiceRouter:
    """Ek hi router poori app ke liye (Ultron model dobara load na ho)."""
    global _router
    with _router_lock:
        if _router is None:
            _router = VoiceRouter(on_log=on_log, on_audio=on_audio)
        else:
            if on_log is not None:
                _router.on_log = on_log
            if on_audio is not None:
                _router.on_audio = on_audio
        return _router


def speak_reply(text: str, blocking: bool = False) -> None:
    """HOOK: reply chuni awaaz me bolo (default_male par bhi male Edge —
    sirf tab bulayo jab TTS route chahiye; warna Gemini native rehne do)."""
    router = get_voice_router()
    if blocking:
        router.speak(text)
    else:
        router.speak_async(text)


def stop_speaking() -> None:
    """HOOK: barge-in/interrupt par turant chup karo."""
    if _router is not None:
        _router.stop()


# ---------------------------------------------------------------------------
# Thread-safe player wrapper
# ---------------------------------------------------------------------------

class TTSPlayer:
    """
    Wraps any *Engine. Exposes a blocking speak() method
    meant to be called from a dedicated background thread.
    """

    def __init__(self, engine):
        self._engine  = engine
        self._playing = False
        self._lock    = threading.Lock()

    @property
    def is_playing(self) -> bool:
        return self._playing

    def speak(
        self,
        text:     str,
        on_start: Optional[Callable] = None,
        on_done:  Optional[Callable] = None,
    ) -> None:
        """Synthesise and play text. BLOCKING – call from a dedicated thread."""
        try:
            with self._lock:
                self._playing = True
            if on_start:
                on_start()
            self._engine.speak(text)
        except Exception as e:
            print(f"[TTS] Error: {e}")
        finally:
            with self._lock:
                self._playing = False
            if on_done:
                on_done()

    def stop(self) -> None:
        if sd is not None:
            try:
                sd.stop()
            except Exception:
                pass
        with self._lock:
            self._playing = False


# ---------------------------------------------------------------------------
# Factory
# ---------------------------------------------------------------------------

def create_tts_player(config: dict) -> TTSPlayer:
    """voice_choice set ho to VoiceRouter (Ultron/ElevenLabs/fallback chain);
    warna purana tts_engine wala raasta, male defaults ke saath."""
    config = config or {}
    if config.get("voice_choice"):
        return TTSPlayer(VoiceRouter(config=config))
    engine_name = str(config.get("tts_engine", "edgetts")).lower()
    if engine_name == "kokoro":
        voice  = config.get("tts_voice", "hm_omega")
        if str(voice)[1:2] == "f":          # af_/bf_/hf_ = female, kabhi nahi
            voice = "hm_omega"
        speed  = float(config.get("tts_speed", 1.0))
        engine = KokoroTTSEngine(voice=voice, speed=speed)
    elif engine_name == "elevenlabs":
        api_key  = config.get("elevenlabs_api_key", "")
        voice_id = config.get("tts_voice", ELEVENLABS_VOICES["elevenlabs_1"][0])
        engine   = ElevenLabsTTSEngine(api_key=api_key, voice_id=voice_id)
    else:   # edgetts (default) — male Hindi
        voice  = config.get("tts_voice", FALLBACK_EDGE_VOICE)
        engine = EdgeTTSEngine(voice=voice)
    return TTSPlayer(engine)
