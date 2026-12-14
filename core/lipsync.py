"""Zeno lip-sync engine (shudh logic, Qt nahi — test ho sakta hai).

Phone wale LipSync.java ka Python jodidaar. Bole jaane wale text ko
viseme timeline me badalta hai: vowel par munh bada khulta hai, m/b/p
par honth band, shabd ke beech halka rukna, viram par band. Gemini Live
ki asal awaaz ke frames (level, openness, width) milen to ZenoHud unhe
seedha use karta hai; ye timeline TTS route ke liye hai jahan sirf text
milta hai.
"""
from __future__ import annotations

import math
import time

# (open, wide, dur_ms)
_DIGRAPH = {
    "aa": (0.92, -0.05, 150), "ee": (0.30, 0.65, 140),
    "ii": (0.30, 0.65, 140), "oo": (0.34, -0.75, 150),
    "uu": (0.34, -0.75, 150), "ai": (0.70, 0.30, 150),
    "au": (0.72, -0.45, 150), "ou": (0.72, -0.45, 150),
    "sh": (0.18, 0.40, 85), "ch": (0.18, 0.40, 85), "jh": (0.18, 0.40, 85),
    "th": (0.30, 0.15, 80), "dh": (0.30, 0.15, 80),
    "ph": (0.02, 0.05, 85), "bh": (0.02, 0.05, 85),
    "kh": (0.34, -0.05, 80), "gh": (0.34, -0.05, 80),
}
_LETTER = {
    "a": (0.85, -0.02, 105), "e": (0.52, 0.42, 100),
    "i": (0.24, 0.62, 90), "y": (0.24, 0.62, 90),
    "o": (0.60, -0.52, 110), "u": (0.30, -0.72, 100),
    "w": (0.30, -0.72, 100),
    "m": (0.0, 0.0, 80), "b": (0.0, 0.0, 80), "p": (0.0, 0.0, 80),
    "f": (0.12, 0.22, 75), "v": (0.12, 0.22, 75),
    "s": (0.17, 0.42, 75), "z": (0.17, 0.42, 75),
    "c": (0.17, 0.42, 75), "j": (0.17, 0.42, 75), "x": (0.17, 0.42, 75),
    "l": (0.38, 0.18, 65), "t": (0.30, 0.12, 60),
    "d": (0.30, 0.12, 60), "n": (0.30, 0.12, 60),
    "k": (0.34, -0.04, 65), "g": (0.34, -0.04, 65),
    "h": (0.34, -0.04, 65), "q": (0.34, -0.04, 65),
    "r": (0.30, -0.16, 60),
}


class LipSync:
    """Ek boli jaane wali line ki viseme timeline."""

    def __init__(self, text: str = ""):
        self.segs: list[tuple[float, float, float, int]] = []  # open,wide,dur_s,char
        self.total = 0.0
        self._start: float | None = None
        if text:
            self.set_text(text)

    def _add(self, o: float, w: float, dur_ms: float, pos: int):
        if self.segs and o > 0.05:
            lo, lw, ld, lp = self.segs[-1]
            if abs(lo - o) < 0.03 and abs(lw - w) < 0.03:
                self.segs[-1] = (o, w, ld + dur_ms / 2000.0, lp)
                self.total += dur_ms / 2000.0
                return
        self.segs.append((o, w, dur_ms / 1000.0, pos))
        self.total += dur_ms / 1000.0

    def set_text(self, text: str):
        self.segs, self.total, self._start = [], 0.0, None
        s = (text or "").lower()
        i, n = 0, len(s)
        while i < n:
            two = s[i:i + 2]
            if two in _DIGRAPH:
                o, w, d = _DIGRAPH[two]
                self._add(o, w, d, i)
                i += 2
                continue
            c = s[i]
            if c.isspace():
                self._add(0.05, 0.05, 55, i)
            elif c in ".!?":
                self._add(0.0, 0.0, 260, i)
            elif c in ",;:":
                self._add(0.0, 0.0, 170, i)
            elif c in _LETTER:
                o, w, d = _LETTER[c]
                self._add(o, w, d, i)
            i += 1
        self._add(0.0, 0.0, 120, n)   # aakhir me munh band

    def start(self, at: float | None = None):
        self._start = time.time() if at is None else at

    def stop(self):
        self._start = None

    @property
    def running(self) -> bool:
        return self._start is not None

    def sample(self, now: float | None = None) -> tuple[float, float]:
        """Is pal ka (open, wide). Timeline khatm par halka pattern."""
        if self._start is None or not self.segs:
            return (0.0, 0.0)
        now = time.time() if now is None else now
        t = now - self._start
        if t < 0:
            return (0.0, 0.0)
        if t >= self.total:
            return fallback(now)
        acc = 0.0
        for k, (o, w, d, _pos) in enumerate(self.segs):
            if t < acc + d:
                frac = (t - acc) / d if d > 0 else 1.0
                if frac > 0.62 and k + 1 < len(self.segs):
                    no, nw = self.segs[k + 1][0], self.segs[k + 1][1]
                    b = (frac - 0.62) / 0.38 * 0.55
                    return (o + (no - o) * b, w + (nw - w) * b)
                wob = 1.0 + 0.07 * math.sin(frac * math.pi)
                return (min(1.0, o * wob), w)
            acc += d
        return fallback(now)


def _pseudo(seed: int) -> float:
    x = (seed * 2654435761) & 0xFFFFFFFFFFFFFFFF
    x ^= x >> 13
    x = (x * 1274126177) & 0xFFFFFFFFFFFFFFFF
    x ^= x >> 16
    v = (x & 0xFFFF) / 65535.0
    return 0.02 if v < 0.16 else 0.14 + v * 0.62


def fallback(now: float) -> tuple[float, float]:
    """Bina text ke natural badalta pattern, beech me kabhi band."""
    ms = int(now * 1000)
    step, frac = ms // 115, (ms % 115) / 115.0
    a, b = _pseudo(step), _pseudo(step + 1)
    return (a + (b - a) * frac, (_pseudo(step * 7 + 3) - 0.5) * 1.1)
