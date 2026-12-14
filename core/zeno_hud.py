"""Zeno HUD — cyan holographic female panel (reel jaisa look, apna drawing).

Lambe lehrate baal wali silhouette, dhundhla chamakta chehra, scanline
glow, saans leti movement, bolte time pulse. Neeche "<naam> is
speaking/thinking/listening", laal TERMINATE button, gol mic, upar
new/classic toggle aur JARVIS switch button.
"""
from __future__ import annotations

import math
import time
from collections import deque

try:
    from core.lipsync import LipSync, fallback as _lip_fallback
    from core import mouthwarp, faceanim
except Exception:  # seedha chalao to bhi kaam kare
    from lipsync import LipSync, fallback as _lip_fallback
    import mouthwarp, faceanim

from PyQt6.QtCore import QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import (QColor, QFont, QLinearGradient, QPainter,
                         QPainterPath, QPen, QPixmap)
import os
from PyQt6.QtWidgets import (QHBoxLayout, QLabel, QPushButton,
                             QSizePolicy, QVBoxLayout, QWidget)


# Asal honth ki naap core/mouthwarp.py me hai (grid se naapi hui)


class _Silhouette(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.state = "LISTENING"
        self._t = 0.0
        # Lip-sync: asal audio frames (Gemini Live) ya text timeline (TTS)
        self._visemes = None          # (frames, t0, hop)
        self._lip_queue = deque()
        self._lip_current = None
        self._mouth_open = 0.0
        self._mouth_wide = 0.0
        self._last_mouth_t = 0.0
        _img = os.path.join(os.path.dirname(os.path.abspath(__file__)), "zeno.jpg")
        self._pix = QPixmap(_img) if os.path.exists(_img) else None
        self.setMinimumSize(220, 240)  # center panel min window par ~332 chaura hota hai; 320 min se clip hota tha
        tmr = QTimer(self)
        tmr.timeout.connect(self._tick)
        tmr.start(50)

    def _tick(self):
        self._t += 0.05
        self.update()

    # ---------- lip-sync ----------
    def push_visemes(self, frames, hop, at):
        """Asal awaaz ke (level, openness, width) frames, awaaz ke samay par."""
        try:
            if not frames:
                return
            hop = max(1e-3, float(hop)); at = float(at)
            new = list(frames)
            cur = self._visemes
            if cur is not None:
                old, t0, ohop = cur
                if abs(ohop - hop) < 1e-6:
                    i = int(round((at - t0) / hop))
                    if 0 <= i <= len(old) + 1:
                        merged = old[:i] + new
                        played = int((time.time() - t0) / hop) - 2
                        if played > 60:
                            merged = merged[played:]
                            t0 += played * hop
                        self._visemes = (merged, t0, hop)
                        return
            self._visemes = (new, at, hop)
        except Exception:
            pass

    def speak_text(self, text):
        """TTS route: bole jaane wale text se lips chalao (queue me)."""
        if not text or not str(text).strip():
            return
        self._lip_queue.append(LipSync(str(text)))
        if self._lip_current is None:
            self._lip_current = self._lip_queue.popleft()
            self._lip_current.start(time.time() + 0.14)

    def clear_lips(self):
        self._visemes = None
        self._lip_queue.clear()
        self._lip_current = None

    def _mouth_target(self):
        if self.state != "SPEAKING":
            return (0.0, 0.0)
        now = time.time()
        sched = self._visemes
        if sched is not None:
            frames, t0, hop = sched
            i = int((now - t0) / hop)
            if 0 <= i < len(frames):
                _lvl, o, w = frames[i]
                return (max(0.0, min(1.0, o)), max(-1.0, min(1.0, w)))
            if i >= len(frames):
                self._visemes = None
        if self._lip_current is not None:
            if now - (self._lip_current._start or now) > self._lip_current.total + 0.4:
                # Line khatm: agli line, nahi to shaant
                self._lip_current = self._lip_queue.popleft() if self._lip_queue else None
                if self._lip_current is not None:
                    self._lip_current.start(now + 0.06)
                else:
                    return _lip_fallback(now)
            if self._lip_current is not None:
                return self._lip_current.sample(now)
        return _lip_fallback(now)

    def _draw_mouth(self, p, dx, dy, dw, dh):
        """Asal honth hi hilte hain: neeche-honth/jabde ke asal pixels
        bareek cells me warp hokar neeche jate hain, beech me naram
        andhera munh khulta hai. v8.5: seam falloff smoothstep (rekha/
        kone nahi phat-te), time-based easing (jhatka nahi), cavity
        warp ke baad parat-dar-parat naram. Band me asal image."""
        t_open, t_wide = self._mouth_target()
        now = time.time()
        dt = 0.05 if not self._last_mouth_t else now - self._last_mouth_t
        self._last_mouth_t = now
        self._mouth_open = mouthwarp.smooth(self._mouth_open, t_open, dt)
        self._mouth_wide = mouthwarp.smooth(self._mouth_wide, t_wide, dt)
        o = max(0.0, min(0.88, self._mouth_open))
        if self._pix is None:
            return
        blink = faceanim.blink_amount(now)
        brow = faceanim.brow_amount(now, self.state == "SPEAKING",
                                    self.state == "LISTENING")
        smile = faceanim.smile_amount(now, self.state == "SPEAKING")
        # asal neeche-honth/jabde ke pixels warp karo (bareek cells, overlap)
        bw, bh = self._pix.width(), self._pix.height()
        step_x, step_y = 0.007, 0.0035
        fy = 0.42  # bhaunh/aankh se thuddi tak jeevant chehra warp
        while fy < 0.905:
            fx = 0.30
            while fx < 0.71:
                cx_f, cy_f = fx + step_x / 2, fy + step_y / 2
                ddy = (mouthwarp.dy_frac(cx_f, cy_f, o)
                       + faceanim.dy_frac(cx_f, cy_f, blink, brow, smile)) * dh
                ddx = (mouthwarp.dx_frac(cx_f, cy_f, self._mouth_wide)
                       + faceanim.dx_frac(cx_f, cy_f, smile)) * dw
                if abs(ddy) >= 0.08 or abs(ddx) >= 0.08:
                    stretch = (mouthwarp.dy_frac(cx_f, fy + step_y, o)
                               - mouthwarp.dy_frac(cx_f, fy, o)) * dh
                    src = QRectF(fx * bw, fy * bh, step_x * bw + 1,
                                 step_y * bh + 1)
                    dst = QRectF(dx + fx * dw + ddx, dy + fy * dh + ddy,
                                 step_x * dw + 1.5,
                                 step_y * dh + stretch + 1.5)
                    p.drawPixmap(dst, self._pix, src)
                fx += step_x
            fy += step_y
        if o < 0.03:
            return  # band munh: cavity nahi, chehra jeevant
        # munh ka andhera: kone se andar, naram paratein, halka teal
        mx = dx + mouthwarp.MOUTH_X * dw
        mw = mouthwarp.MOUTH_W * dw
        half = mw * mouthwarp.CAVITY_HALF * (1 + 0.08 * self._mouth_wide)
        p.setPen(Qt.PenStyle.NoPen)
        for layer in range(3):
            grow = 1 + layer * 0.06
            cavity = QPainterPath()
            for i in range(33):
                t = i / 32
                x = mx - half * grow + 2 * half * grow * t
                y = dy + mouthwarp.cavity_top_y(t) * dh - layer * 0.8
                cavity.moveTo(x, y) if i == 0 else cavity.lineTo(x, y)
            for i in range(32, -1, -1):
                t = i / 32
                x = mx - half * grow + 2 * half * grow * t
                y = dy + mouthwarp.cavity_bottom_y(t, o) * dh + layer * 0.8
                cavity.lineTo(x, y)
            cavity.closeSubpath()
            alpha = int((150 if layer == 0 else 45) * min(1.0, o / 0.7))
            p.setBrush(QColor(18, 52, 68, alpha))
            p.drawPath(cavity)

    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        p.fillRect(self.rect(), QColor("#010a14"))
        if self._pix is not None and not self._pix.isNull():
            # Asal Zeno image: center-crop, chehra upar-center
            pw, ph = self._pix.width(), self._pix.height()
            scale = w / pw * 1.02 * faceanim.breath_scale(time.time())
            if ph * scale < h: scale = h / ph
            dw, dh = pw * scale, ph * scale
            dx = (w - dw) / 2 + faceanim.head_sway_x(time.time()) * dw
            dy = -(dh - h) * 0.85
            p.save()
            p.translate(w / 2, h * 0.45)
            p.rotate(faceanim.head_tilt_deg(time.time()))
            p.translate(-w / 2, -h * 0.45)
            if self.state == "SPEAKING":
                p.setOpacity(0.88 + 0.12 * abs(math.sin(self._t * 6)))
            p.drawPixmap(int(dx), int(dy), int(dw), int(dh), self._pix)
            p.setOpacity(1.0)
            self._draw_mouth(p, dx, dy, dw, dh)
            p.restore()
            # baalon me behtee chamak ki halki patti
            sh_x = faceanim.shimmer_phase(time.time()) * w
            grad = QLinearGradient(sh_x - w * 0.16, h, sh_x + w * 0.16, 0)
            grad.setColorAt(0, QColor(150, 235, 255, 0))
            grad.setColorAt(0.5, QColor(150, 235, 255, 26))
            grad.setColorAt(1, QColor(150, 235, 255, 0))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(grad)
            p.drawRect(self.rect())
            # scanlines + particles upar
            p.setPen(QPen(QColor(0, 210, 255, 24), 1))
            for y in range(0, h, 5):
                p.drawLine(0, y, w, y)
            p.setPen(Qt.PenStyle.NoPen)
            for i in range(22):
                x = (i * 67 + int(self._t * 14)) % max(w, 1)
                y = (i * 41 + int(math.sin(self._t + i) * 8)) % max(h, 1)
                p.setBrush(QColor(160, 240, 255, 90))
                p.drawEllipse(x, y, 2, 2)
            if self.state == "LISTENING":
                p.setPen(QPen(QColor(64, 224, 255, 200), 3))
                p.setBrush(Qt.BrushStyle.NoBrush)
                r = int(min(w, h) * 0.36)
                start = int((self._t * 90) % 360) * 16
                p.drawArc(int(w/2-r), int(h*0.44-r), 2*r, 2*r, start, 100*16)
                p.drawArc(int(w/2-r), int(h*0.44-r), 2*r, 2*r, start+180*16, 100*16)
            p.end()
            return
        cx, cy = w / 2, h * 0.46
        breathe = math.sin(self._t * 1.6) * 4
        pulse = 1.0 + (0.05 * math.sin(self._t * 7) if self.state == "SPEAKING" else 0)
        s = min(w, h) / 340.0 * pulse

        # peeche glow rings
        for r, a in ((150, 40), (122, 70), (96, 100)):
            p.setPen(QPen(QColor(0, 200, 255, a), 1.4))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(int(cx - r * s), int(cy - r * s + breathe),
                          int(2 * r * s), int(2 * r * s))

        def path(points):
            pp = QPainterPath()
            pp.moveTo(cx + points[0][0] * s, cy + points[0][1] * s + breathe)
            for i in range(1, len(points) - 1, 2):
                pp.quadTo(cx + points[i][0] * s, cy + points[i][1] * s + breathe,
                          cx + points[i + 1][0] * s, cy + points[i + 1][1] * s + breathe)
            return pp

        # lambe lehrate baal + kandhe (silhouette)
        hair = path([(-58, -88), (-96, -40), (-88, 30), (-104, 92), (-70, 128),
                     (-38, 96), (-46, 40), (-40, -30), (-30, -84), (0, -104),
                     (34, -92), (52, -40), (48, 34), (66, 92), (96, 124),
                     (104, 70), (84, 6), (78, -58), (48, -96), (0, -112),
                     (-58, -88)])
        p.setPen(QPen(QColor(90, 230, 255, 220), 2))
        p.setBrush(QColor(0, 170, 235, 70))
        p.drawPath(hair)
        # chehra — halka dhundhla chamakta
        p.setPen(Qt.PenStyle.NoPen)
        for r, a in ((52, 36), (42, 60), (32, 95)):
            p.setBrush(QColor(150, 240, 255, a))
            p.drawEllipse(int(cx - r * s * 0.78), int(cy - 88 * s + breathe),
                          int(2 * r * s * 0.78), int(2 * r * s))
        # baal ki lehren
        p.setPen(QPen(QColor(140, 240, 255, 150), 1.6))
        p.setBrush(Qt.BrushStyle.NoBrush)
        for off in (-64, -48, 52, 68):
            wave = math.sin(self._t * 2 + off) * 5
            p.drawPath(path([(off, -70), (off - 14 + wave, -10),
                             (off - 6, 52), (off - 18 + wave, 112),
                             (off - 4, 132)]))
        # scanlines
        p.setPen(QPen(QColor(0, 210, 255, 26), 1))
        for y in range(0, h, 5):
            p.drawLine(0, y, w, y)
        # particles
        p.setPen(Qt.PenStyle.NoPen)
        for i in range(26):
            x = (i * 67 + int(self._t * 14)) % max(w, 1)
            y = (i * 41 + int(math.sin(self._t + i) * 8)) % max(h, 1)
            p.setBrush(QColor(160, 240, 255, 90))
            p.drawEllipse(x, y, 2, 2)
        p.end()


class ZenoHud(QWidget):
    switch_requested = pyqtSignal()
    classic_requested = pyqtSignal()
    new_requested = pyqtSignal()
    terminate_requested = pyqtSignal()

    def __init__(self, name: str = "Zeno", parent=None):
        super().__init__(parent)
        self._name = name or "Zeno"
        self.setStyleSheet("background:#010a14;")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 8, 10, 10)
        lay.setSpacing(8)

        top = QHBoxLayout()
        self._new_btn = QPushButton("● new")
        self._classic_btn = QPushButton("● classic")
        for b in (self._new_btn, self._classic_btn):
            b.setFont(QFont("Courier New", 9, QFont.Weight.Bold))
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setStyleSheet(
                "QPushButton{color:#bff1ff;background:#06283d;border:1px solid "
                "#0d5a7a;border-radius:8px;padding:4px 10px;}"
                "QPushButton:hover{border-color:#00d4ff;}")
        self._classic_btn.clicked.connect(self.classic_requested.emit)
        self._new_btn.clicked.connect(self.new_requested.emit)
        self._switch_btn = QPushButton("⇄ JARVIS")
        self._switch_btn.setFont(QFont("Courier New", 9, QFont.Weight.Bold))
        self._switch_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._switch_btn.setStyleSheet(
            "QPushButton{color:#ffd9d9;background:#2a0a10;border:1px solid "
            "#7a2030;border-radius:8px;padding:4px 10px;}"
            "QPushButton:hover{border-color:#ff5566;}")
        self._switch_btn.clicked.connect(self.switch_requested.emit)
        top.addStretch(); top.addWidget(self._new_btn)
        top.addWidget(self._classic_btn); top.addWidget(self._switch_btn)
        top.addStretch()
        lay.addLayout(top)

        self._face = _Silhouette()
        self._face.setSizePolicy(QSizePolicy.Policy.Expanding,
                                 QSizePolicy.Policy.Expanding)
        lay.addWidget(self._face, stretch=1)

        self._status = QLabel(f"● {self._name.lower()} is listening")
        self._status.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._status.setWordWrap(True)
        self._status.setFont(QFont("Segoe UI", 13, QFont.Weight.Bold))
        self._status.setStyleSheet("color:#e8fbff;background:transparent;")
        lay.addWidget(self._status)

        bottom = QHBoxLayout()
        bottom.addStretch()
        term = QPushButton("TERMINATE")
        term.setFont(QFont("Courier New", 12, QFont.Weight.Bold))
        term.setCursor(Qt.CursorShape.PointingHandCursor)
        term.setStyleSheet(
            "QPushButton{color:#ffb3ba;background:#1a0508;border:2px solid "
            "#c22;border-radius:6px;padding:8px 18px;letter-spacing:2px;}"
            "QPushButton:hover{background:#330a10;}")
        term.clicked.connect(self.terminate_requested.emit)
        mic = QPushButton("🎤")
        mic.setFixedSize(46, 46)
        mic.setCursor(Qt.CursorShape.PointingHandCursor)
        mic.setStyleSheet(
            "QPushButton{color:#bff1ff;background:#06283d;border:2px solid "
            "#0d8ab5;border-radius:23px;font-size:18px;}")
        mic.clicked.connect(self.switch_requested.emit)
        bottom.addWidget(term); bottom.addWidget(mic); bottom.addStretch()
        lay.addLayout(bottom)

    def push_visemes(self, frames, hop, at):
        self._face.push_visemes(frames, hop, at)

    def speak_text(self, text):
        self._face.speak_text(text)

    def set_state(self, state: str):
        s = (state or "").strip().upper()
        self._face.state = s
        if s != "SPEAKING":
            self._face.clear_lips()   # bolna band: lips band, shaant chehra
        verb = {"SPEAKING": "is speaking", "THINKING": "is thinking",
                "LISTENING": "is listening"}.get(s, "is here")
        self._status.setText(f"● {self._name.lower()} {verb}")
