"""Barge-in: user bolne lage to JARVIS wahi chup karke sune.

EchoGuard (core/echo.py) pehchanta hai ki mic me aayi awaaz hamari apni
speaker-echo hai ya asal user. Ye chhota wrapper usi ko speaking ke dauraan
chalata hai:

- Har mic block classify hota hai; lagatar `required_blocks` block user-speech
  aaye tabhi interrupt mana jata hai, taaki khaansi/keyboard ki awaaz se
  JARVIS khud ko na toke. Ek block ka chhota gap (syllable ke beech ki
  chuppi) run nahi todta.
- Tez, saaf awaaz (loud + echo se bilkul alag) double count hoti hai —
  "RUKO!" chillane par ~2 block (~128 ms) me ruk jata hai.
- `feed_text(text)`: jahan transcript milta hai (local STT / TTS-router
  mode), "ruko / stop / chup / bas" sunte hi turant interrupt — koi
  block-counting nahi. NOTE: Gemini Live mode me bolte waqt mic stream
  nahi hota, isliye wahan asli barge-in audio wale feed() se hi hoga;
  feed_text tab kaam aayega jab transcript uplabdh ho.
- Rolling pre-buffer: pichhle ~1.2 second ki mic audio hamesha rakhi jati
  hai. Interrupt hote hi ye buffer Gemini ko bhej diya jata hai, taaki
  "ruko, suno..." ke pehle shabd kho na jayen.
- Sensitivity: default ab "high" hai (Mexo: pehle bolta rehta tha, rukta
  nahi tha). "low" tez speaker / goonj wale kamre ke liye, jahan apni
  echo se khud ko tokne lage.

Endpointing helpers (aadha sentence = action mat lo) core/endpointing.py
me hain aur yahan se re-export hote hain:
    from core.barge_in import endpoint_decision, is_incomplete_sentence
"""

from __future__ import annotations

import re
from collections import deque

from core.echo import EchoGuard
from core.endpointing import (  # noqa: F401  (re-export for main.py)
    MAX_WAIT_MS,
    SILENCE_MS_ASK_CLARIFY,
    SILENCE_MS_COMPLETE,
    SILENCE_MS_INCOMPLETE,
    SILENCE_MS_SHORT_COMMAND,
    endpoint_decision,
    is_incomplete_sentence,
    recommended_silence_ms,
    sentence_completeness,
)

# Mic blocks: 1024 samples @16kHz = 64 ms. 20 blocks ≈ 1.28 s pre-buffer —
# itna ki "ruko" + agle shabd surakshit rahen, itna zyada nahi ki purani
# echo bhi saath chali jaye.
_PREBUFFER_BLOCKS = 20

_SENSITIVITY = ("low", "normal", "high")
DEFAULT_SENSITIVITY = "high"

# Turant rukne wale shabd — transcript me dikhte hi interrupt, behes nahi.
STOP_WORDS = (
    "ruko", "ruk", "ruk jao", "ruk ja", "chup", "chup karo", "chup ho jao",
    "bas karo", "bas", "band karo", "stop", "wait", "hold on", "quiet",
    "shut up", "रुको", "रुक", "चुप", "बस", "बंद करो",
)
_STOP_RE = re.compile(
    r"(?<![\w\u0900-\u097F])("
    + "|".join(re.escape(w) for w in sorted(STOP_WORDS, key=len, reverse=True))
    + r")(?![\w\u0900-\u097F])",
    re.IGNORECASE,
)


def is_stop_command(text: str) -> bool:
    """'ruko/stop/chup/bas...' — beech me tokne wala pakka shabd hai?"""
    return bool(_STOP_RE.search(text or ""))


def normalise_sensitivity(value) -> str:
    v = str(value or DEFAULT_SENSITIVITY).strip().lower()
    if v in ("zyada", "tez", "fast"):
        return "high"
    if v in ("kam", "slow", "dhire"):
        return "low"
    return v if v in _SENSITIVITY else DEFAULT_SENSITIVITY


class BargeInDetector:
    """Speaking ke dauraan mic blocks khilao; True mile to interrupt karo."""

    def __init__(self, echo: EchoGuard | None = None,
                 sensitivity: str = DEFAULT_SENSITIVITY) -> None:
        self.echo = echo if echo is not None else EchoGuard()
        self.sensitivity = normalise_sensitivity(sensitivity)
        self._run = 0                     # lagatar user-speech blocks
        self._misses = 0                  # run ke beech ka chhota gap
        self._prebuffer: deque[bytes] = deque(maxlen=_PREBUFFER_BLOCKS)
        self.triggered = False
        self.trigger_reason = ""          # 'voice' | 'stop_word'

    # ── kitne lagatar block chahiye ──────────────────────────────────────
    @property
    def required_blocks(self) -> int:
        base = self.echo.required_blocks        # 4 normal room, 9 noisy
        if self.sensitivity == "high":
            return max(2, base - 2)             # ~128-448 ms
        if self.sensitivity == "low":
            return base + 3                     # ~448-768 ms
        return max(3, base - 1)                 # ~192-512 ms

    def feed(self, pcm, sample_rate: int, level: float) -> bool:
        """Ek mic block do. True = user bol raha hai, abhi interrupt karo.

        Pre-buffer har block par bhar jata hai (echo samet) — interrupt par
        drain_prebuffer() se pehle shabd mil jate hain. Echo-only blocks par
        run reset ho jata hai, isliye apni awaaz se self-interrupt nahi hota.
        """
        try:
            self._prebuffer.append(bytes(pcm.tobytes())
                                   if hasattr(pcm, "tobytes") else bytes(pcm))
        except Exception:
            pass
        if self.triggered:
            return False
        try:
            speech = self.echo.is_user_speech(pcm, sample_rate, level)
        except Exception:
            speech = False                  # doubt hai to mat toko
        if not speech:
            # Ek block ka gap (do syllable ke beech) run nahi todta —
            # asli awaaz aisi hi hoti hai. Do lagatar gap = baat khatm.
            if self._run >= 2 and self._misses < 1:
                self._misses += 1
                return False
            self._run = 0
            self._misses = 0
            return False
        self._misses = 0
        # Tez + echo se saaf alag awaaz = pakka user, double count.
        # (level 0-1 HUD scale hai; similarity kam = hamari awaaz nahi.)
        weight = 2 if (level >= 0.65
                       and self.echo.last_similarity < 0.75) else 1
        self._run += weight
        if self._run >= self.required_blocks:
            self.triggered = True
            self.trigger_reason = "voice"
            self._run = 0
            return True
        return False

    def feed_text(self, text: str) -> bool:
        """Transcript mila ho to: 'ruko/stop/chup' = turant interrupt.

        Return True par main.py ko wahi karna hai jo feed() ke True par
        karta hai: interrupt() + TTS router ho to stop_speaking()."""
        if self.triggered:
            return False
        if is_stop_command(text):
            self.triggered = True
            self.trigger_reason = "stop_word"
            return True
        return False

    def drain_prebuffer(self) -> list[bytes]:
        """Interrupt par pehle shabdon wali audio nikalo (aur buffer saaf).

        Sirf aakhri ~640 ms bhejte hain: user ke pehle shabd usi me hain,
        usse purani audio zyadatar hamari apni echo hai jo Gemini ko
        confuse karegi."""
        blocks = list(self._prebuffer)[-10:]
        self._prebuffer.clear()
        return blocks

    def reset(self) -> None:
        """Nayi speech shuru hone par bulayo — run/trigger saaf, seekha hua
        room-calibration EchoGuard me rehta hai."""
        self._run = 0
        self._misses = 0
        self.triggered = False
        self.trigger_reason = ""
        self._prebuffer.clear()
