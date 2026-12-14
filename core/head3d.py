"""3D character geometry — Zeno ke lambe baal, Jarvis ke armor kandhe.

Sir khud core/avatar_mesh.py ka asal human face mesh hai; ye file uske
chaaron taraf ki asal 3D geometry banati hai (phone ke Head3D.java jaisi
hi naap, taaki dono jagah ek jaisa character lage).
Coordinate: +x dayein, +y upar, +z chehre se bahar. y=+1 taaj, -1 thuddi.
"""
from __future__ import annotations

import math

CAM_D = 4.6


def clamp_yaw(yaw: float) -> float:
    return max(-1.15, min(1.15, yaw))


def clamp_pitch(pitch: float) -> float:
    return max(-0.55, min(0.55, pitch))


def rotate_point(x, y, z, yaw, pitch):
    cy, sy = math.cos(yaw), math.sin(yaw)
    x1 = x * cy + z * sy
    z1 = -x * sy + z * cy
    cp, sp = math.cos(pitch), math.sin(pitch)
    return x1, y * cp - z1 * sp, y * sp + z1 * cp


def project(x, y, z, cx, cy, r):
    s = CAM_D / max(0.35, CAM_D - z)
    return cx + x * r * s, cy - y * r * s, z


def hair_geometry(t_sec: float = 0.0):
    """Lambe baal ki pattiyan: taaj se kandhon ke neeche, lehar ke saath.
    return (verts list[(x,y,z)], faces list[(a,b,c)])"""
    strands, segs = 26, 14
    verts = []
    for s_idx in range(strands):
        ang = math.pi * (0.42 + 1.16 * s_idx / (strands - 1.0))  # kinare+peeche, chehra khula
        dir_x, dir_z = math.sin(ang), math.cos(ang)
        px, pz = math.cos(ang), -math.sin(ang)
        for j in range(segs + 1):
            t = j / segs
            y = 0.92 - t * 2.45
            rad = 0.78 + 0.30 * math.sin(t * math.pi * 0.85) + 0.10 * t
            wave = 0.045 * math.sin(t * 9.0 + s_idx * 1.7 + t_sec * 1.6)
            cxp = dir_x * rad + wave * px
            czp = dir_z * rad * 0.92 - 0.10 + wave * pz
            w_half = 0.058 * (0.55 + 0.45 * t)
            verts.append((cxp - px * w_half, y, czp - pz * w_half))
            verts.append((cxp + px * w_half, y, czp + pz * w_half))
    faces = []
    for s_idx in range(strands):
        base = s_idx * (segs + 1) * 2
        for j in range(segs):
            a = base + j * 2
            faces.append((a, a + 1, a + 3))
            faces.append((a, a + 3, a + 2))
    return verts, faces


def armor_geometry():
    """Armor kandhe ki plates + chhaati. return (verts, faces)"""
    verts, faces = [], []

    def box(quad):
        base = len(verts)
        verts.extend(quad)
        for tri in ((0, 1, 2), (0, 2, 3), (4, 6, 5), (4, 7, 6),
                    (0, 4, 5), (0, 5, 1), (3, 2, 6), (3, 6, 7)):
            faces.append(tuple(base + i for i in tri))

    for side in (-1, 1):
        for plate in range(3):
            x0 = side * (0.34 + plate * 0.21)
            x1 = side * (0.56 + plate * 0.21)
            y_top = -1.28 - plate * 0.10
            y_bot = -1.62 - plate * 0.10
            box([(x0, y_top, 0.34), (x1, y_top - 0.10, 0.10),
                 (x1, y_bot - 0.10, -0.05), (x0, y_bot, 0.30),
                 (x0, y_top, -0.30), (x1, y_top - 0.10, -0.42),
                 (x1, y_bot - 0.10, -0.45), (x0, y_bot, -0.32)])
    box([(-0.42, -1.30, 0.38), (0.42, -1.30, 0.38),
         (0.30, -1.95, 0.30), (-0.30, -1.95, 0.30),
         (-0.42, -1.30, -0.30), (0.42, -1.30, -0.30),
         (0.30, -1.95, -0.30), (-0.30, -1.95, -0.30)])
    return verts, faces
