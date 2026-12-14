"""Zeno ka jeevant chehra: aankh jhapakna, halki sir harkat, saans,
baalon ki chamak, bhaunh ka bhaav, kabhi-kabhi halki muskurahat.
Sab bahut halka/natural — asal image ke pixels hi warp hote hain,
alag aankh/chehra chipkaya nahi jata.
Aankh naap (760x828 grid): bayein aankh beech x=38.5%, dayein 63%,
aankh rekha y=54.5%, bhaunh y=47.5%.
"""
import math

EYE_L_X, EYE_R_X = 0.385, 0.630
EYE_Y, BROW_Y = 0.545, 0.475
_BLINK_GAPS = (3.7, 4.6, 2.9, 5.2, 3.4, 4.1)


def _blink_pulse(local):
    if local < 0 or local > 0.24:
        return 0.0
    s = math.sin(math.pi * local / 0.24)
    return s * s


def blink_amount(t_sec):
    """0 = aankh khuli, 1 = poori band. Har kuch second me natural jhapak."""
    t = t_sec % sum(_BLINK_GAPS)
    start = 0.0
    for i, gap in enumerate(_BLINK_GAPS):
        if t < start + gap:
            local = t - start
            b = _blink_pulse(local)
            if i == 2:  # kabhi dohari jhapak
                b = max(b, _blink_pulse(local - 0.34))
            return b
        start += gap
    return 0.0


def head_tilt_deg(t_sec):
    """Sir ka halka jhukav (degree), bahut dheere."""
    return 0.35 * math.sin(t_sec * 0.45) + 0.15 * math.sin(t_sec * 0.23 + 1.7)


def head_sway_x(t_sec):
    """Sir ki halki idhar-udhar harkat (image chaudai ka hissa)."""
    return 0.0022 * math.sin(t_sec * 0.38 + 0.6)


def breath_scale(t_sec):
    """Saans: halka bada-chhota hona."""
    return 1.0 + 0.010 * math.sin(t_sec * 1.15)


def shimmer_phase(t_sec):
    """Baalon ki chamak ki patti kahan hai (0..1, dheere behti hai)."""
    return (t_sec * 0.07) % 1.4 - 0.2


def brow_amount(t_sec, speaking, listening):
    """Bhaunh ka bhaav: 0 shaant, 1 uthi hui (dhyaan/hairani)."""
    if listening:
        return 0.55
    if speaking:
        return 0.35 + 0.25 * math.sin(t_sec * 2.6)
    return 0.12 + 0.08 * math.sin(t_sec * 0.5)


def smile_amount(t_sec, speaking):
    """Halki muskurahat: kabhi-kabhi aati hai, bolte waqt thodi zyada."""
    phase = t_sec % 9.0
    pulse = math.exp(-((phase - 4.5) ** 2) / 1.8)
    return min(1.0, pulse * 0.8 + (0.25 if speaking else 0.0))


def _gauss(x, y, cx, cy, sx, sy):
    return math.exp(-((x - cx) / sx) ** 2 - ((y - cy) / sy) ** 2)


def dy_frac(x, y, blink, brow, smile):
    """Aankh/bhaunh/muskurahat warp: neeche hilna (unchai ka hissa)."""
    dy = 0.0
    for ex in (EYE_L_X, EYE_R_X):
        # Aankh jhapak: upar ki palak neeche, neeche ki upar
        dy += (EYE_Y - y) * 0.82 * blink * _gauss(x, y, ex, EYE_Y, 0.048, 0.030)
        dy -= 0.0045 * brow * _gauss(x, y, ex, BROW_Y, 0.062, 0.022)
    # Muskurahat: honth ke kone halke upar
    try:
        from core.mouthwarp import SEAM_Y
    except Exception:
        from mouthwarp import SEAM_Y
    dy -= 0.006 * smile * _gauss(x, y, 0.388, SEAM_Y, 0.032, 0.020)
    dy -= 0.006 * smile * _gauss(x, y, 0.622, SEAM_Y, 0.032, 0.020)
    return dy


def dx_frac(x, y, smile):
    """Muskurahat me kone halke bahar (chaudai ka hissa)."""
    try:
        from core.mouthwarp import SEAM_Y
    except Exception:
        from mouthwarp import SEAM_Y
    return (-0.003 * smile * _gauss(x, y, 0.388, SEAM_Y, 0.032, 0.020)
            + 0.003 * smile * _gauss(x, y, 0.622, SEAM_Y, 0.032, 0.020))
