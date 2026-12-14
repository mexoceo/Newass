"""Jarvis HUD — mardana holographic male panel (apni banayi image).

Mazboot jabda, laal glow aankhein, armor kandhe, crimson/narangi
HUD rang, scanline + reactor ring. Bolne par asal honth/jabda
hilta hai (alag lip nahi), aankh jhapakti hai, halki sir harkat.
Neeche "jarvis is speaking/thinking/listening", laal TERMINATE
gol mic, upar new/classic toggle aur ZENO switch button.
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


class _JarvisFace(QWidget):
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
        _img = os.path.join(os.path.dirname(os.path.abspath(__file__)), "jarvis.jpg")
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
        smile = faceanim.smile_amount(now, self.state == "SPEAKING") * 0.55
        # asal neeche-honth/jabde ke pixels warp karo (bareek cells, overlap)
        bw, bh = self._pix.width(), self._pix.height()
        step_x, step_y = 0.007, 0.0035
        fy = 0.30  # bhaunh/aankh se thuddi tak jeevant chehra warp
        while fy < 0.71:
            fx = 0.24
            while fx < 0.77:
                cx_f, cy_f = fx + step_x / 2, fy + step_y / 2
                ddy = (mouthwarp.dy_frac(cx_f, cy_f, o, mouthwarp.JARVIS)
                       + faceanim.dy_frac(cx_f, cy_f, blink, brow, smile, faceanim.JARVIS)) * dh
                ddx = (mouthwarp.dx_frac(cx_f, cy_f, self._mouth_wide, mouthwarp.JARVIS)
                       + faceanim.dx_frac(cx_f, cy_f, smile, faceanim.JARVIS)) * dw
                if abs(ddy) >= 0.08 or abs(ddx) >= 0.08:
                    stretch = (mouthwarp.dy_frac(cx_f, fy + step_y, o, mouthwarp.JARVIS)
                               - mouthwarp.dy_frac(cx_f, fy, o, mouthwarp.JARVIS)) * dh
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
        # munh ka andhera: kone se andar, naram paratein, gehra laal-bhoora
        mx = dx + mouthwarp.JARVIS.mouth_x * dw
        mw = mouthwarp.JARVIS.mouth_w * dw
        half = mw * mouthwarp.JARVIS.cavity_half * (1 + 0.08 * self._mouth_wide)
        p.setPen(Qt.PenStyle.NoPen)
        for layer in range(3):
            grow = 1 + layer * 0.06
            cavity = QPainterPath()
            for i in range(33):
                t = i / 32
                x = mx - half * grow + 2 * half * grow * t
                y = dy + mouthwarp.cavity_top_y(t, mouthwarp.JARVIS) * dh - layer * 0.8
                cavity.moveTo(x, y) if i == 0 else cavity.lineTo(x, y)
            for i in range(32, -1, -1):
                t = i / 32
                x = mx - half * grow + 2 * half * grow * t
                y = dy + mouthwarp.cavity_bottom_y(t, o, mouthwarp.JARVIS) * dh + layer * 0.8
                cavity.lineTo(x, y)
            cavity.closeSubpath()
            alpha = int((150 if layer == 0 else 45) * min(1.0, o / 0.7))
            p.setBrush(QColor(52, 18, 16, alpha))
            p.drawPath(cavity)

    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        p.fillRect(self.rect(), QColor("#0a0305"))
        if self._pix is not None and not self._pix.isNull():
            # Asal Jarvis image: center-crop, chehra upar-center, peeche reactor ring
            # peeche ghumta reactor ring
            _rcx, _rcy = w / 2, h * 0.42
            _rr = min(w, h) * 0.40
            p.setBrush(Qt.BrushStyle.NoBrush)
            for _i in range(3):
                _r = _rr * (1 - _i * 0.13)
                p.setPen(QPen(QColor(255, 38, 56, 120 if _i == 0 else 70),
                              3 if _i == 0 else 1.6))
                _start = int((self._t * (90 if _i % 2 == 0 else -70)) % 360) * 16
                p.drawArc(int(_rcx-_r), int(_rcy-_r), int(2*_r), int(2*_r), _start, 105*16)
                p.drawArc(int(_rcx-_r), int(_rcy-_r), int(2*_r), int(2*_r), _start+180*16, 105*16)
            pw, ph = self._pix.width(), self._pix.height()
            scale = w / pw * 1.02 * faceanim.breath_scale(time.time())
            if ph * scale < h: scale = h / ph
            dw, dh = pw * scale, ph * scale
            dx = (w - dw) / 2 + faceanim.head_sway_x(time.time()) * dw
            dy = -(dh - h) * 0.82
            p.save()
            p.translate(w / 2, h * 0.45)
            p.rotate(faceanim.head_tilt_deg(time.time()))
            p.translate(-w / 2, -h * 0.45)
            if self.state == "SPEAKING":
                p.setOpacity(0.88 + 0.12 * abs(math.sin(self._t * 6)))
            p.drawPixmap(int(dx), int(dy), int(dw), int(dh), self._pix)
            p.setOpacity(1.0)
            self._draw_mouth(p, dx, dy, dw, dh)
            # aankhon ka laal glow pulse
            if faceanim.blink_amount(time.time()) < 0.7:
                _ep = 0.75 + 0.45 * abs(math.sin(self._t * 6)) if self.state == "SPEAKING" else 0.55
                p.setPen(Qt.PenStyle.NoPen)
                for _ex in (faceanim.JARVIS.eye_l_x, faceanim.JARVIS.eye_r_x):
                    _r = dw * 0.045
                    p.setBrush(QColor(255, 70, 30, int(70 * _ep)))
                    p.drawEllipse(int(dx + _ex * dw - _r), int(dy + faceanim.JARVIS.eye_y * dh - _r),
                                  int(2 * _r), int(2 * _r))
            p.restore()
            # armor par behtee narangi chamak ki halki patti
            sh_x = faceanim.shimmer_phase(time.time()) * w
            grad = QLinearGradient(sh_x - w * 0.16, h, sh_x + w * 0.16, 0)
            grad.setColorAt(0, QColor(255, 140, 70, 0))
            grad.setColorAt(0.5, QColor(255, 140, 70, 24))
            grad.setColorAt(1, QColor(255, 140, 70, 0))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(grad)
            p.drawRect(self.rect())
            # scanlines + particles upar
            p.setPen(QPen(QColor(255, 120, 90, 22), 1))
            for y in range(0, h, 5):
                p.drawLine(0, y, w, y)
            p.setPen(Qt.PenStyle.NoPen)
            for i in range(22):
                x = (i * 67 + int(self._t * 14)) % max(w, 1)
                y = (i * 41 + int(math.sin(self._t + i) * 8)) % max(h, 1)
                p.setBrush(QColor(255, 190, 150, 85))
                p.drawEllipse(x, y, 2, 2)
            if self.state == "LISTENING":
                p.setPen(QPen(QColor(63, 224, 143, 200), 3))
                p.setBrush(Qt.BrushStyle.NoBrush)
                r = int(min(w, h) * 0.36)
                start = int((self._t * 90) % 360) * 16
                p.drawArc(int(w/2-r), int(h*0.42-r), 2*r, 2*r, start, 100*16)
                p.drawArc(int(w/2-r), int(h*0.42-r), 2*r, 2*r, start+180*16, 100*16)
            p.end()
            return
        cx, cy = w / 2, h * 0.46
        breathe = math.sin(self._t * 1.6) * 4
        pulse = 1.0 + (0.05 * math.sin(self._t * 7) if self.state == "SPEAKING" else 0)
        s = min(w, h) / 340.0 * pulse
        # image na mile to bhi mardana angular fallback (ladki silhouette nahi)
        for r, a in ((150, 45), (122, 75), (96, 105)):
            p.setPen(QPen(QColor(255, 38, 56, a), 1.4))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(int(cx - r * s), int(cy - r * s + breathe),
                          int(2 * r * s), int(2 * r * s))
        def poly(points):
            pp = QPainterPath()
            pp.moveTo(cx + points[0][0] * s, cy + points[0][1] * s + breathe)
            for x, y in points[1:]:
                pp.lineTo(cx + x * s, cy + y * s + breathe)
            pp.closeSubpath()
            return pp
        # armor kandhe
        p.setPen(QPen(QColor(255, 106, 61, 210), 2))
        p.setBrush(QColor(35, 12, 16, 220))
        p.drawPath(poly([(-118, 150), (-92, 92), (-42, 72), (42, 72),
                         (92, 92), (118, 150)]))
        # mazboot jabde wala chehra
        p.setPen(QPen(QColor(255, 150, 110, 230), 2))
        p.setBrush(QColor(70, 34, 34, 150))
        p.drawPath(poly([(-52, -92), (52, -92), (62, -28), (46, 42),
                         (24, 78), (-24, 78), (-46, 42), (-62, -28)]))
        # chhote baal
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(18, 20, 28, 235))
        p.drawPath(poly([(-54, -92), (54, -92), (58, -58), (34, -72),
                         (-34, -72), (-58, -58)]))
        # laal glow aankhein + bhaunh
        blink = faceanim.blink_amount(time.time())
        p.setPen(QPen(QColor(30, 18, 18, 255), max(2, int(5 * s))))
        p.drawLine(int(cx - 42 * s), int(cy - 38 * s + breathe),
                   int(cx - 14 * s), int(cy - 34 * s + breathe))
        p.drawLine(int(cx + 14 * s), int(cy - 34 * s + breathe),
                   int(cx + 42 * s), int(cy - 38 * s + breathe))
        if blink < 0.7:
            p.setPen(Qt.PenStyle.NoPen)
            for ex in (-28, 28):
                p.setBrush(QColor(255, 60, 25, 90))
                p.drawEllipse(int(cx + (ex - 13) * s), int(cy - 31 * s + breathe),
                              int(26 * s), int(13 * s))
                p.setBrush(QColor(255, 90, 35, 255))
                p.drawEllipse(int(cx + (ex - 5) * s), int(cy - 28 * s + breathe),
                              int(10 * s), int(7 * s))
        # naak + asal honth rekha (bolte khule)
        p.setPen(QPen(QColor(255, 170, 140, 170), max(1, int(2 * s))))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawLine(int(cx), int(cy - 18 * s + breathe),
                   int(cx - 7 * s), int(cy + 16 * s + breathe))
        _open = 3 + (10 * abs(math.sin(self._t * 9)) if self.state == "SPEAKING" else 0)
        p.setPen(QPen(QColor(255, 150, 125, 235), max(2, int(3 * s))))
        p.drawArc(int(cx - 24 * s), int(cy + 34 * s + breathe),
                  int(48 * s), int(_open * s), 180 * 16, 180 * 16)
        # scanlines
        p.setPen(QPen(QColor(255, 120, 90, 24), 1))
        for y in range(0, h, 5):
            p.drawLine(0, y, w, y)
        # particles
        p.setPen(Qt.PenStyle.NoPen)
        for i in range(26):
            x = (i * 67 + int(self._t * 14)) % max(w, 1)
            y = (i * 41 + int(math.sin(self._t + i) * 8)) % max(h, 1)
            p.setBrush(QColor(255, 190, 150, 85))
            p.drawEllipse(x, y, 2, 2)
        p.end()


class JarvisHud(QWidget):
    switch_requested = pyqtSignal()
    classic_requested = pyqtSignal()
    new_requested = pyqtSignal()
    terminate_requested = pyqtSignal()
    mic_requested = pyqtSignal()

    def __init__(self, name: str = "Jarvis", parent=None):
        super().__init__(parent)
        self._name = name or "Jarvis"
        self.setStyleSheet("background:#0a0305;")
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
                "QPushButton{color:#ffe2d6;background:#2a0d10;border:1px solid "
                "#7a2a30;border-radius:8px;padding:4px 10px;}"
                "QPushButton:hover{border-color:#ff5566;}")
        self._classic_btn.clicked.connect(self.classic_requested.emit)
        self._new_btn.clicked.connect(self.new_requested.emit)
        self._switch_btn = QPushButton("⇄ ZENO")
        self._switch_btn.setFont(QFont("Courier New", 9, QFont.Weight.Bold))
        self._switch_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._switch_btn.setStyleSheet(
            "QPushButton{color:#d6f4ff;background:#06283d;border:1px solid "
            "#0d5a7a;border-radius:8px;padding:4px 10px;}"
            "QPushButton:hover{border-color:#00d4ff;}")
        self._switch_btn.clicked.connect(self.switch_requested.emit)
        top.addStretch(); top.addWidget(self._new_btn)
        top.addWidget(self._classic_btn); top.addWidget(self._switch_btn)
        top.addStretch()
        lay.addLayout(top)

        self._face = _JarvisFace()
        self._face.setSizePolicy(QSizePolicy.Policy.Expanding,
                                 QSizePolicy.Policy.Expanding)
        lay.addWidget(self._face, stretch=1)

        self._status = QLabel(f"● {self._name.lower()} is listening")
        self._status.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._status.setWordWrap(True)
        self._status.setFont(QFont("Segoe UI", 13, QFont.Weight.Bold))
        self._status.setStyleSheet("color:#fff1e8;background:transparent;")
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
            "QPushButton{color:#ffe2d6;background:#2a0d10;border:2px solid "
            "#ff2638;border-radius:23px;font-size:18px;}")
        mic.clicked.connect(self.mic_requested.emit)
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
                "LISTENING": "is listening"}.get(s, "is online, Sir")
        self._status.setText(f"● {self._name.lower()} {verb}")
