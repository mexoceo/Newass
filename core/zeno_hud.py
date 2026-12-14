"""Zeno HUD — cyan holographic female panel (reel jaisa look, apna drawing).

Lambe lehrate baal wali silhouette, dhundhla chamakta chehra, scanline
glow, saans leti movement, bolte time pulse. Neeche "<naam> is
speaking/thinking/listening", laal TERMINATE button, gol mic, upar
new/classic toggle aur JARVIS switch button.
"""
from __future__ import annotations

import math

from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen, QPixmap
import os
from PyQt6.QtWidgets import (QHBoxLayout, QLabel, QPushButton,
                             QSizePolicy, QVBoxLayout, QWidget)


class _Silhouette(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.state = "LISTENING"
        self._t = 0.0
        _img = os.path.join(os.path.dirname(os.path.abspath(__file__)), "zeno.jpg")
        self._pix = QPixmap(_img) if os.path.exists(_img) else None
        self.setMinimumSize(220, 240)  # center panel min window par ~332 chaura hota hai; 320 min se clip hota tha
        tmr = QTimer(self)
        tmr.timeout.connect(self._tick)
        tmr.start(50)

    def _tick(self):
        self._t += 0.05
        self.update()

    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        p.fillRect(self.rect(), QColor("#010a14"))
        if self._pix is not None and not self._pix.isNull():
            # Asal Zeno image: center-crop, chehra upar-center
            breathe_i = math.sin(self._t * 1.4) * 3
            pw, ph = self._pix.width(), self._pix.height()
            scale = w / pw * 1.02
            if ph * scale < h: scale = h / ph
            dw, dh = pw * scale, ph * scale
            dx, dy = (w - dw) / 2, -(dh - h) * 0.85 + breathe_i
            if self.state == "SPEAKING":
                p.setOpacity(0.88 + 0.12 * abs(math.sin(self._t * 6)))
            p.drawPixmap(int(dx), int(dy), int(dw), int(dh), self._pix)
            p.setOpacity(1.0)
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

    def set_state(self, state: str):
        s = (state or "").strip().upper()
        self._face.state = s
        verb = {"SPEAKING": "is speaking", "THINKING": "is thinking",
                "LISTENING": "is listening"}.get(s, "is here")
        self._status.setText(f"● {self._name.lower()} {verb}")
