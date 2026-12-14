"""Speaker recognition — kaun bol raha hai, Mexo sir ya koi aur?

Bilkul local: koi audio kahin nahi jata, raw awaaz save bhi nahi hoti —
sirf number-wale embeddings `data/voiceprints.json` me rehte hain.

Kaise kaam karta hai
--------------------
- Enrollment: "meri awaaz seekho" par user 4-5 line bolta hai
  (ENROLLMENT_LINES). Har line se ek embedding banta hai.
- identify(pcm, sr) -> (name, confidence, known): nayi awaaz ko seekhi
  hui awaazon se cosine similarity se milata hai.
- Engine: `resemblyzer` installed ho to uska neural encoder (behtar),
  warna MFCC + cosine fallback jo sirf numpy se chalta hai (halka,
  hamesha available). Dono ke embeddings alag-alag method tag ke saath
  save hote hain; identify sirf usi method se milata hai jo abhi
  available hai — method badle to dobara enrollment maango.

HONEST LIMIT — ye taala (lock) NAHI hai:
MFCC voiceprint kamre, mic, sardi-jukaam aur recording replay se dhokha
kha sakta hai. Ye sirf itna karta hai: anjaan awaaz par JARVIS pehle
poochhe "aap kaun hain?" aur bina Mexo ki haan ke bade kaam (message
bhejna, file band/delete, post karna) na kare. Password/PIN ka badal
nahi hai. Enrollment hi na hua ho to feature band rehta hai aur sab
authorized mana jata hai — user apne hi JARVIS se bahar lock na ho jaye.

MAIN.PY INTEGRATION HOOKS (audio agent ne main.py nahi chhua):
    from core.speaker_id import (EnrollmentSession, identify,
                                  is_authorized, challenge_text)
    # 1) "meri awaaz seekho" command par:
    sess = EnrollmentSession("Mexo")
    prompt = sess.next_prompt()          # bolne wali line, Hinglish me
    sess.add_sample(pcm_int16, 16000)    # har line ke baad; True=ho gaya
    if sess.done: sess.save()
    # 2) Har naye command ki audio par (pre-buffer / utterance):
    name, conf, known = identify(pcm, 16000)
    if not known and enrolled():
        speak(challenge_text())          # "Awaaz match nahi hui, aap kaun?"
    # 3) Bada action chalane se pehle:
    if not is_authorized(action_name, known, conf):
        # Mexo se confirm lo, tabhi aage badho
"""

from __future__ import annotations

import json
import time
from pathlib import Path

import numpy as np

_BASE = Path(__file__).resolve().parent.parent
STORE_PATH = _BASE / "data" / "voiceprints.json"

# Isse upar cosine = wahi awaaz. MFCC par same-speaker aam taur par
# 0.85+ aur alag speaker 0.5-0.8 aata hai; 0.80 beech ka surakshit point
# hai. Resemblyzer ke embeddings zyada saaf hote hain, wahan 0.75 rakha.
THRESHOLD_MFCC = 0.80
THRESHOLD_RESEMBLYZER = 0.75

ENROLLMENT_LINES = [
    "Mera naam Mexo hai aur main Lucknow se hoon.",
    "Jarvis, aaj ka kaam shuru karo aur Photoshop kholo.",
    "Meri awaaz ko achhe se pehchano, main hi tumhara malik hoon.",
    "Kal subah mujhe jaldi uthana hai, alarm laga do.",
    "Ye meri awaaz ki pehchan ke liye aakhri line hai.",
]

UNKNOWN_CHALLENGE = (
    "Rukiye — ye awaaz Mexo sir ki awaaz se match nahi hui. "
    "Aap kaun hain? Bina Mexo sir ki ijazat ke main bada kaam nahi karunga."
)

# Bade kaam: anjaan awaaz ke kehne par bina Mexo ki haan ke NAHI honge.
MAJOR_ACTION_KEYWORDS = (
    "send_message", "message", "whatsapp", "telegram", "instagram",
    "post", "social", "delete", "file_delete", "close", "shutdown",
    "restart", "payment", "pay", "purchase", "buy", "email_send",
    "send_email", "upload", "share",
)


def challenge_text() -> str:
    """Anjaan awaaz ko sunaya jaane wala Hindi challenge."""
    return UNKNOWN_CHALLENGE


# ── Audio helpers ─────────────────────────────────────────────────────────

def _to_float(pcm, sample_rate: int) -> tuple[np.ndarray, int]:
    """int16/float array ya PCM16 bytes -> float32 mono [-1, 1]."""
    if isinstance(pcm, (bytes, bytearray)):
        x = np.frombuffer(bytes(pcm), dtype=np.int16).astype(np.float32)
        return x / 32768.0, int(sample_rate)
    x = np.asarray(pcm)
    if x.ndim > 1:
        x = x.mean(axis=1)
    if x.dtype == np.int16:
        return x.astype(np.float32) / 32768.0, int(sample_rate)
    if x.dtype == np.int32:
        return x.astype(np.float32) / 2147483648.0, int(sample_rate)
    return x.astype(np.float32), int(sample_rate)


def _resample(x: np.ndarray, sr: int, target: int = 16000) -> np.ndarray:
    if sr == target or x.size == 0:
        return x
    n = max(1, int(round(x.size * target / sr)))
    return np.interp(np.linspace(0, x.size - 1, n),
                     np.arange(x.size), x).astype(np.float32)


# ── MFCC embedding (numpy only) ───────────────────────────────────────────

def _mfcc_embedding(x: np.ndarray, sr: int = 16000) -> np.ndarray:
    """13 MFCC (c0 chhod ke) ka mean+std -> 24-dim unit vector."""
    x = _resample(x, sr, 16000)
    if x.size < 1600:                       # 0.1 s se kam — bekaar
        raise ValueError("audio bahut chhota hai")
    peak = float(np.max(np.abs(x))) or 1.0
    x = (x / peak).astype(np.float64)
    x = np.append(x[0], x[1:] - 0.97 * x[:-1])          # pre-emphasis
    fl, hop, nfft = 400, 160, 512                        # 25 ms / 10 ms
    frames = []
    for s in range(0, max(1, len(x) - fl + 1), hop):
        f = x[s:s + fl]
        if len(f) < fl:
            f = np.pad(f, (0, fl - len(f)))
        frames.append(f * np.hamming(fl))
    F = np.asarray(frames)
    mag = np.abs(np.fft.rfft(F, n=nfft, axis=1)) ** 2
    # Mel filterbank 80-7600 Hz, 26 filters
    nf = 26
    mel = lambda f: 2595 * np.log10(1 + f / 700.0)
    inv = lambda m: 700 * (10 ** (m / 2595.0) - 1)
    pts = inv(np.linspace(mel(80), mel(7600), nf + 2))
    bins = np.floor((nfft + 1) * pts / 16000).astype(int)
    fb = np.zeros((nf, nfft // 2 + 1))
    for i in range(nf):
        a, b, c = bins[i], bins[i + 1], bins[i + 2]
        for j in range(a, max(a + 1, b)):
            fb[i, j] = (j - a) / max(1, b - a)
        for j in range(b, max(b + 1, c)):
            fb[i, j] = (c - j) / max(1, c - b)
    log_e = np.log(mag @ fb.T + 1e-10)
    k = np.arange(13)[:, None]
    n = np.arange(nf)[None, :]
    dct = np.cos(np.pi * k * (n + 0.5) / nf)
    dct[0] *= 1.0 / np.sqrt(2)
    coeffs = (log_e @ dct.T)[:, 1:]                      # c0 = energy, chhodo
    energy = np.log(np.mean(F ** 2, axis=1) + 1e-12)
    keep = energy > np.percentile(energy, 30)            # chup frames hatao
    if keep.sum() >= 5:
        coeffs = coeffs[keep]
    emb = np.concatenate([coeffs.mean(axis=0), 0.5 * coeffs.std(axis=0)])
    norm = float(np.linalg.norm(emb))
    if norm < 1e-9:
        raise ValueError("awaaz me kuch mila nahi")
    return (emb / norm).astype(np.float64)


# ── Resemblyzer (optional, behtar) ────────────────────────────────────────

_encoder = None
_encoder_tried = False


def _resemblyzer_embedding(x: np.ndarray, sr: int) -> np.ndarray | None:
    global _encoder, _encoder_tried
    if not _encoder_tried:
        _encoder_tried = True
        try:
            from resemblyzer import VoiceEncoder
            _encoder = VoiceEncoder(verbose=False)
        except Exception:
            _encoder = None
    if _encoder is None:
        return None
    try:
        from resemblyzer import preprocess_wav
        wav = preprocess_wav(_resample(x, sr, 16000), source_sr=16000)
        emb = np.asarray(_encoder.embed_utterance(wav), dtype=np.float64)
        n = float(np.linalg.norm(emb))
        return emb / n if n > 1e-9 else None
    except Exception:
        return None


def embed(pcm, sample_rate: int = 16000) -> tuple[np.ndarray, str]:
    """(embedding, method) — method 'resemblyzer' ya 'mfcc'."""
    x, sr = _to_float(pcm, sample_rate)
    emb = _resemblyzer_embedding(x, sr)
    if emb is not None:
        return emb, "resemblyzer"
    return _mfcc_embedding(x, sr), "mfcc"


def current_method() -> str:
    import importlib.util
    return "resemblyzer" if importlib.util.find_spec("resemblyzer") else "mfcc"


# ── Store ─────────────────────────────────────────────────────────────────

def _load_store(path: Path = STORE_PATH) -> dict:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("speakers"), dict):
            return data
    except Exception:
        pass
    return {"version": 1, "speakers": {}}


def enrolled(path: Path = STORE_PATH) -> bool:
    """Koi awaaz seekhi hui hai ya nahi (feature on/off ka faisla)."""
    return bool(_load_store(path)["speakers"])


def enroll(name: str, utterances, path: Path = STORE_PATH) -> dict:
    """utterances: [(pcm, sample_rate), ...] ya sirf pcm list (16 kHz).

    Raw audio save NAHI hota, sirf embeddings. Return summary dict.
    """
    embs, method = [], None
    for u in utterances:
        pcm, sr = u if isinstance(u, tuple) else (u, 16000)
        emb, method = embed(pcm, sr)
        embs.append([round(float(v), 6) for v in emb])
    if len(embs) < 3:
        raise ValueError("kam se kam 3 line chahiye awaaz seekhne ke liye")
    store = _load_store(path)
    store["speakers"][name] = {
        "method": method, "embeddings": embs,
        "samples": len(embs), "updated": int(time.time()),
    }
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(store), encoding="utf-8")
    return {"name": name, "method": method, "samples": len(embs),
            "message": f"{name} ki awaaz seekh li ({len(embs)} line, {method})."}


class EnrollmentSession:
    """'Meri awaaz seekho' ka step-by-step flow main.py ke liye."""

    def __init__(self, name: str = "Mexo", path: Path = STORE_PATH):
        self.name, self.path = name, path
        self.lines = list(ENROLLMENT_LINES)
        self._samples: list[tuple] = []

    @property
    def done(self) -> bool:
        return len(self._samples) >= len(self.lines)

    def next_prompt(self) -> str | None:
        if self.done:
            return None
        i = len(self._samples)
        return (f"Line {i + 1}/{len(self.lines)} boliye: "
                f"\"{self.lines[i]}\"")

    def add_sample(self, pcm, sample_rate: int = 16000) -> bool:
        """Ek line ki audio do. True = saari line ho gayi, save() karo."""
        x, _ = _to_float(pcm, sample_rate)
        if x.size < sample_rate // 2:
            raise ValueError("line bahut chhoti suni — phir se boliye")
        self._samples.append((pcm, sample_rate))
        return self.done

    def save(self) -> dict:
        return enroll(self.name, self._samples, self.path)


# ── Identify + authorization ──────────────────────────────────────────────

def identify(pcm, sample_rate: int = 16000,
             path: Path = STORE_PATH) -> tuple[str | None, float, bool]:
    """(name, confidence 0-1, known). Enrollment na ho to (None, 0, False)."""
    detail = identify_detail(pcm, sample_rate, path)
    return detail["name"], detail["confidence"], detail["known"]


def identify_detail(pcm, sample_rate: int = 16000,
                    path: Path = STORE_PATH) -> dict:
    store = _load_store(path)
    if not store["speakers"]:
        return {"name": None, "confidence": 0.0, "known": False,
                "enrolled": False, "method": None,
                "message": "Awaaz seekhi hi nahi hai — 'meri awaaz seekho' bolo."}
    try:
        emb, method = embed(pcm, sample_rate)
    except Exception as e:
        return {"name": None, "confidence": 0.0, "known": False,
                "enrolled": True, "method": None, "message": str(e)}
    thr = THRESHOLD_RESEMBLYZER if method == "resemblyzer" else THRESHOLD_MFCC
    best_name, best_sim = None, -1.0
    for name, rec in store["speakers"].items():
        if rec.get("method") != method:
            continue                    # purana method — dobara enroll karo
        for saved in rec.get("embeddings", []):
            v = np.asarray(saved, dtype=np.float64)
            if v.shape != emb.shape:
                continue
            sim = float(np.dot(emb, v))
            if sim > best_sim:
                best_name, best_sim = name, sim
    if best_name is None:
        return {"name": None, "confidence": 0.0, "known": False,
                "enrolled": True, "method": method,
                "message": "Seekhi awaaz purane method ki hai — dobara "
                           "'meri awaaz seekho' bolo."}
    known = best_sim >= thr
    return {"name": best_name if known else None,
            "confidence": round(max(0.0, min(1.0, best_sim)), 3),
            "known": known, "enrolled": True, "method": method,
            "message": (f"Awaaz {best_name} ki lagi." if known
                        else challenge_text())}


def is_major_action(action: str) -> bool:
    a = str(action or "").strip().lower()
    return any(k in a for k in MAJOR_ACTION_KEYWORDS)


def is_authorized(action: str, known: bool | None = None,
                  confidence: float = 0.0,
                  path: Path = STORE_PATH) -> bool:
    """Bada kaam anjaan awaaz se mat karo.

    - Enrollment hi nahi hua -> True (feature band, user lock-out nahi).
    - known=True             -> True.
    - known=False + bada kaam -> False (Mexo se confirm lo).
    - known=False + chhota kaam (time batana, gaana) -> True.
    """
    if not enrolled(path):
        return True
    if known:
        return True
    return not is_major_action(action)
