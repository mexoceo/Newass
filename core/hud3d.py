"""3D character panel (NEW look) — Zeno aur Jarvis dono, PC par.

Sir asal human face mesh hai (core/avatar.py HoloAvatar: shaded +
wireframe, jabda rig, blink, viseme lip-sync). Zeno ke lambe baal aur
Jarvis ke armor kandhe core/head3d.py ki asal 3D geometry hain.
Mouse drag se sir ghumao, chhodo to dheere kendra par wapas.
CLASSIC look me purana 2D image panel (zeno_hud/jarvis_hud) rehta hai.
"""
from __future__ import annotations

import math
import time
from collections import deque

try:
    from core.avatar import HoloAvatar
    from core import head3d
    from core.lipsync import LipSync, fallback as _lip_fallback
except Exception:
    from avatar import HoloAvatar
    import head3d
    from lipsync import LipSync, fallback as _lip_fallback

from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QPainter, QPen, QPolygonF
from PyQt6.QtCore import QPointF
from PyQt6.QtWidgets import (QHBoxLayout, QLabel, QPushButton,
                             QSizePolicy, QVBoxLayout, QWidget)

_THEMES = {
    True: {   # Zeno
        "bg": "#010a14", "primary": QColor(30, 190, 235),
        "accent": QColor(150, 240, 255), "extra": QColor(20, 150, 205, 150),
        "btn": ("#bff1ff", "#06283d", "#0d5a7a", "#00d4ff"),
        "switch": "⇄ JARVIS", "mic": ("#bff1ff", "#06283d", "#0d8ab5"),
    },
    False: {  # Jarvis
        "bg": "#0f0305", "primary": QColor(235, 70, 55),
        "accent": QColor(255, 180, 120), "extra": QColor(120, 32, 28, 225),
        "btn": ("#ffd9d9", "#2a0a10", "#7a2030", "#ff5566"),
        "switch": "⇄ ZENO", "mic": ("#ffd9d9", "#2a0a10", "#b53a2d"),
    },
}


class _Head3D(QWidget):
    def __init__(self, female: bool, parent=None):
        super().__init__(parent)
        self.female = female
        self.theme = _THEMES[female]
        self.state = "LISTENING"
        self._av = HoloAvatar()
        self._t0 = time.time()
        self._last = time.time()
        self._visemes = None
        self._lip_queue = deque()
        self._lip_current = None
        self._drag_yaw = 0.0
        self._drag_pitch = 0.0
        self._dragging = False
        self._last_drag = 0.0
        self._last_pos = None
        self.setMinimumSize(220, 240)
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        tmr = QTimer(self)
        tmr.timeout.connect(self.update)
        tmr.start(40)   # ~25fps

    # ---------- lip-sync (2D panel jaisa API) ----------
    def push_visemes(self, frames, hop, at):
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

    def _mouth(self):
        """(open, wide, level) — asal viseme, nahi to text timeline."""
        if self.state != "SPEAKING":
            return None
        now = time.time()
        sched = self._visemes
        if sched is not None:
            frames, t0, hop = sched
            i = int((now - t0) / hop)
            if 0 <= i < len(frames):
                lvl, o, w = frames[i]
                return (max(0.0, min(1.0, o)), max(-1.0, min(1.0, w)),
                        max(0.0, min(1.0, lvl)))
            if i >= len(frames):
                self._visemes = None
        if self._lip_current is not None:
            if now - (self._lip_current._start or now) > self._lip_current.total + 0.4:
                self._lip_current = (self._lip_queue.popleft()
                                     if self._lip_queue else None)
                if self._lip_current is not None:
                    self._lip_current.start(now + 0.06)
                else:
                    o, w = _lip_fallback(now)
                    return (o, w, o)
            if self._lip_current is not None:
                o, w = self._lip_current.sample(now)
                return (o, w, o)
        o, w = _lip_fallback(now)
        return (o, w, o)

    # ---------- mouse drag rotate ----------
    def mousePressEvent(self, e):
        self._dragging = True
        self._last_pos = e.position()
        self._last_drag = time.time()
        self.setCursor(Qt.CursorShape.ClosedHandCursor)

    def mouseMoveEvent(self, e):
        if self._dragging and self._last_pos is not None:
            pos = e.position()
            self._drag_yaw = head3d.clamp_yaw(
                self._drag_yaw + (pos.x() - self._last_pos.x()) * 0.008)
            self._drag_pitch = head3d.clamp_pitch(
                self._drag_pitch + (pos.y() - self._last_pos.y()) * 0.006)
            self._last_pos = pos
            self._last_drag = time.time()
            self.update()

    def mouseReleaseEvent(self, e):
        self._dragging = False
        self._last_drag = time.time()
        self.setCursor(Qt.CursorShape.OpenHandCursor)

    # ---------- drawing ----------
    def _draw_extra(self, p, yaw, pitch, cx, cy, r, back_only):
        t = time.time() - self._t0
        verts, faces = (head3d.hair_geometry(t) if self.female
                        else head3d.armor_geometry())
        proj = []
        for (x, y, z) in verts:
            rx, ry, rz = head3d.rotate_point(x, y, z, yaw, pitch)
            proj.append(head3d.project(rx, ry, rz, cx, cy, r))
        order = sorted(range(len(faces)),
                       key=lambda i: sum(proj[faces[i][j]][2] for j in range(3)))
        base = self.theme["extra"]
        p.setPen(Qt.PenStyle.NoPen)
        for i in order:
            depth = sum(proj[faces[i][j]][2] for j in range(3)) / 3.0
            if back_only and depth > 0.12:
                continue
            if not back_only and depth <= 0.12:
                continue
            light = 0.45 + 0.55 * max(0.0, min(1.0, (depth + 0.9) / 1.6))
            p.setBrush(QColor(int(base.red() * light), int(base.green() * light),
                              int(base.blue() * light),
                              int(base.alpha() * (0.55 + 0.45 * light))))
            p.drawPolygon(QPolygonF([QPointF(proj[faces[i][j]][0],
                                             proj[faces[i][j]][1])
                                     for j in range(3)]))

    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        now = time.time()
        dt = max(0.001, min(0.1, now - self._last))
        self._last = now
        p.fillRect(self.rect(), QColor(self.theme["bg"]))

        if not self._dragging and now - self._last_drag > 1.6:
            self._drag_yaw *= 0.94
            self._drag_pitch *= 0.94
        self._av.drag_yaw = self._drag_yaw
        self._av.drag_pitch = self._drag_pitch
        mouth = self._mouth()
        if mouth is not None:
            self._av.mouth_override = (mouth[0], mouth[1])
            amp = mouth[2]
        else:
            self._av.mouth_override = (0.0, 0.0)
            amp = 0.25 if self.state == "LISTENING" else 0.0
        self._av.step(dt, amp, speaking=self.state == "SPEAKING",
                      state=self.state)
        yaw, pitch = self._av._yaw, self._av._pitch

        cx, cy = w / 2, h * 0.44
        r = min(w, h) * 0.335
        # peeche glow rings
        p.setBrush(Qt.BrushStyle.NoBrush)
        for i in range(3):
            col = QColor(self.theme["primary"])
            col.setAlpha(46 + i * 30)
            p.setPen(QPen(col, 1.4))
            rr = r * (1.18 + i * 0.17)
            p.drawEllipse(int(cx - rr), int(cy - rr * 0.96),
                          int(2 * rr), int(2 * rr * 0.96))

        self._draw_extra(p, yaw, pitch, cx, cy, r, back_only=True)
        self._av.paint(p, cx, cy, r, self.theme["primary"],
                       self.theme["accent"], QColor(self.theme["bg"]))
        self._draw_extra(p, yaw, pitch, cx, cy, r, back_only=False)

        if not self.female:  # chhaati reactor glow
            rx, ry, rz = head3d.rotate_point(0, -1.62, 0.42, yaw, pitch)
            sx, sy, _ = head3d.project(rx, ry, rz, cx, cy, r)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(255, 140, 60, 80))
            p.drawEllipse(int(sx - r * 0.11), int(sy - r * 0.11),
                          int(r * 0.22), int(r * 0.22))
            p.setBrush(QColor(255, 190, 120, 240))
            p.drawEllipse(int(sx - r * 0.05), int(sy - r * 0.05),
                          int(r * 0.10), int(r * 0.10))

        if self.state == "LISTENING":
            col = QColor(self.theme["primary"]); col.setAlpha(200)
            p.setPen(QPen(col, 3))
            p.setBrush(Qt.BrushStyle.NoBrush)
            rr = int(min(w, h) * 0.40)
            start = int(((now - self._t0) * 90) % 360) * 16
            p.drawArc(int(cx - rr), int(cy - rr), 2 * rr, 2 * rr, start, 100 * 16)
            p.drawArc(int(cx - rr), int(cy - rr), 2 * rr, 2 * rr,
                      start + 180 * 16, 100 * 16)

        # scanlines + particles + 3D nishan
        col = QColor(self.theme["primary"]); col.setAlpha(20)
        p.setPen(QPen(col, 1))
        for y in range(0, h, 5):
            p.drawLine(0, y, w, y)
        p.setPen(Qt.PenStyle.NoPen)
        t = now - self._t0
        for i in range(22):
            x = (i * 67 + int(t * 14)) % max(w, 1)
            y = (i * 41 + int(math.sin(t + i) * 8)) % max(h, 1)
            c2 = QColor(self.theme["accent"]); c2.setAlpha(90)
            p.setBrush(c2)
            p.drawEllipse(x, y, 2, 2)
        p.setFont(QFont("Courier New", 11, QFont.Weight.Bold))
        c3 = QColor(self.theme["primary"]); c3.setAlpha(220)
        p.setPen(c3)
        p.drawText(w - 42, 24, "3D")
        p.end()


class Hud3D(QWidget):
    """Zeno/Jarvis 3D panel — 2D panel jaisa hi interface."""
    switch_requested = pyqtSignal()
    classic_requested = pyqtSignal()
    new_requested = pyqtSignal()
    terminate_requested = pyqtSignal()

    def __init__(self, female: bool, name: str = "", parent=None):
        super().__init__(parent)
        self.female = female
        self._name = name or ("Zeno" if female else "Jarvis")
        theme = _THEMES[female]
        self.setStyleSheet(f"background:{theme['bg']};")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 8, 10, 10)
        lay.setSpacing(8)

        top = QHBoxLayout()
        fg, bgc, bd, hov = theme["btn"]
        btn_style = (f"QPushButton{{color:{fg};background:{bgc};border:1px solid "
                     f"{bd};border-radius:8px;padding:4px 10px;}}"
                     f"QPushButton:hover{{border-color:{hov};}}")
        self._new_btn = QPushButton("● new 3D")
        self._classic_btn = QPushButton("○ classic")
        for b in (self._new_btn, self._classic_btn):
            b.setFont(QFont("Courier New", 9, QFont.Weight.Bold))
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setStyleSheet(btn_style)
        self._classic_btn.clicked.connect(self.classic_requested.emit)
        self._new_btn.clicked.connect(self.new_requested.emit)
        self._switch_btn = QPushButton(theme["switch"])
        self._switch_btn.setFont(QFont("Courier New", 9, QFont.Weight.Bold))
        self._switch_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._switch_btn.setStyleSheet(btn_style)
        self._switch_btn.clicked.connect(self.switch_requested.emit)
        top.addStretch(); top.addWidget(self._new_btn)
        top.addWidget(self._classic_btn); top.addWidget(self._switch_btn)
        top.addStretch()
        lay.addLayout(top)

        self._face = _Head3D(female)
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
        mfg, mbg, mbd = theme["mic"]
        mic.setStyleSheet(
            f"QPushButton{{color:{mfg};background:{mbg};border:2px solid "
            f"{mbd};border-radius:23px;font-size:18px;}}")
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
            self._face.clear_lips()
        verb = {"SPEAKING": "is speaking", "THINKING": "is thinking",
                "LISTENING": "is listening"}.get(s, "is here")
        self._status.setText(f"● {self._name.lower()} {verb}")
