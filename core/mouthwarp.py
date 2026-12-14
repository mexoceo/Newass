"""Asal honthon ki naap + jabda warp geometry (Zeno aur Jarvis).

Alag lip nahi chipkaya jata — neeche wale asal honth + jabde ke
pixels hi bolne par neeche hilte hain, beech me munh khulta hai.

Zeno image 760x828 grid naap: kone x=38.8%/62.2%, seam y=75.8%,
thuddi y=88.5%. Jarvis image 760x828 grid naap: kone x=40%/60%,
seam y=57%, thuddi y=68.3%.

v8.5 glitch fix: seam par achanak jump tha, isse kaali seedhi rekha
aur kone phat-te the. Ab falloff smoothstep se dheere badhta hai,
cavity chhoti/naram/naapi hui rekha par hai, aur movement
time-based easing se chalta hai (frame jump nahi).
"""
import math
from collections import namedtuple

Geometry = namedtuple(
    "Geometry", "mouth_x seam_y mouth_w chin_y max_drop cavity_half")

ZENO = Geometry(0.505, 0.758, 0.234, 0.885, 0.019, 0.30)
JARVIS = Geometry(0.500, 0.570, 0.200, 0.683, 0.021, 0.30)

# Purane Zeno constants (tests/compat) — bilkul wahi values.
MOUTH_X = ZENO.mouth_x
SEAM_Y = ZENO.seam_y
MOUTH_W = ZENO.mouth_w
CHIN_Y = ZENO.chin_y
MAX_DROP = ZENO.max_drop
CAVITY_HALF = ZENO.cavity_half


def corner_l(g=ZENO):
    return g.mouth_x - g.mouth_w / 2


def corner_r(g=ZENO):
    return g.mouth_x + g.mouth_w / 2


def _smoothstep(t):
    t = max(0.0, min(1.0, t))
    return t * t * (3 - 2 * t)


def falloff(y_frac, g=ZENO):
    """Seam ke aas-paas naram chadhai, phir thuddi tak dheere khatm."""
    rise = _smoothstep((y_frac - (g.seam_y - 0.005)) / 0.016)
    if rise <= 0:
        return 0.0
    t = (y_frac - g.seam_y) / (g.chin_y + 0.014 - g.seam_y)
    decline = 1.0 if t <= 0 else 0.0 if t >= 1 else math.cos(t * math.pi / 2) ** 0.9
    return rise * decline


def dy_frac(x_frac, y_frac, open_, g=ZENO):
    """Neeche hilna (image unchai ka hissa), honth ke beech sabse zyada."""
    gx = math.exp(-((x_frac - g.mouth_x) / (g.mouth_w * 0.46)) ** 2)
    return open_ * g.max_drop * gx * falloff(y_frac, g)


def dx_frac(x_frac, y_frac, wide, g=ZENO):
    """Chaura/gol munh: kone halke bahar/andar (image chaudai ka hissa)."""
    gx = math.exp(-((x_frac - g.mouth_x) / (g.mouth_w * 0.50)) ** 2)
    return (x_frac - g.mouth_x) * 0.045 * wide * gx * falloff(y_frac, g)


def smooth(current, target, dt_sec):
    """Time-based easing: frame rate badle to bhi jhatka nahi."""
    dt = max(0.001, min(0.1, dt_sec))
    tau = 0.060 if target > current else 0.085
    nxt = current + (target - current) * (1 - math.exp(-dt / tau))
    max_step = 9 * dt
    return current + max(-max_step, min(max_step, nxt - current))


def cavity_top_y(t, g=ZENO):
    """Cavity ki upar wali rekha: asal seam jaisi halki rekha."""
    return g.seam_y + 0.0012 - (1 - math.sin(math.pi * t) ** 1.5) * 0.0045


def cavity_bottom_y(t, open_, g=ZENO):
    """Cavity ki neeche wali rekha: kone par band, beech me khuli."""
    return cavity_top_y(t, g) + open_ * g.max_drop * 0.80 * math.sin(math.pi * t) ** 1.6
