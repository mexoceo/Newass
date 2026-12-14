"""Zeno ke asal honthon ki naap + jabda warp geometry.

Image 760x828 ko grid par naapa: honth ke kone x=38.8% aur 62.2%,
beech ki rekha (seam) y=75.8%, thuddi y=88.5%.
Alag lip nahi chipkaya jata — neeche wale asal honth + jabde ke
pixels hi bolne par neeche hilte hain, beech me munh khulta hai.

v8.5 glitch fix: seam par achanak 0->0.55 jump tha, isse kaali seedhi
rekha aur kone phat-te the. Ab falloff smoothstep se dheere badhta
hai, cavity chhoti/naram/naapi hui rekha par hai, aur movement
time-based easing se chalta hai (frame jump nahi).
"""
import math

MOUTH_X = 0.505    # honth ka beech
SEAM_Y = 0.758     # dono honthon ke beech ki rekha
MOUTH_W = 0.234    # kone se kone tak chaudai
CHIN_Y = 0.885     # thuddi
MAX_DROP = 0.019   # image unchai ke hisaab se
CAVITY_HALF = 0.30  # munh ka andhera kone se andar


def _smoothstep(t):
    t = max(0.0, min(1.0, t))
    return t * t * (3 - 2 * t)


def falloff(y_frac):
    """Seam ke aas-paas naram chadhai, phir thuddi tak dheere khatm.
    Koi achanak jump nahi — yahi seam-phatne wala glitch tha."""
    rise = _smoothstep((y_frac - (SEAM_Y - 0.005)) / 0.016)
    if rise <= 0:
        return 0.0
    t = (y_frac - SEAM_Y) / (CHIN_Y + 0.014 - SEAM_Y)
    decline = 1.0 if t <= 0 else 0.0 if t >= 1 else math.cos(t * math.pi / 2) ** 0.9
    return rise * decline


def dy_frac(x_frac, y_frac, open_):
    """Neeche hilna (image unchai ka hissa), honth ke beech sabse zyada."""
    gx = math.exp(-((x_frac - MOUTH_X) / (MOUTH_W * 0.46)) ** 2)
    return open_ * MAX_DROP * gx * falloff(y_frac)


def dx_frac(x_frac, y_frac, wide):
    """Chaura/gol munh: kone halke bahar/andar (image chaudai ka hissa)."""
    gx = math.exp(-((x_frac - MOUTH_X) / (MOUTH_W * 0.50)) ** 2)
    return (x_frac - MOUTH_X) * 0.045 * wide * gx * falloff(y_frac)


def smooth(current, target, dt_sec):
    """Time-based easing: frame rate badle to bhi jhatka nahi."""
    dt = max(0.001, min(0.1, dt_sec))
    tau = 0.060 if target > current else 0.085
    nxt = current + (target - current) * (1 - math.exp(-dt / tau))
    max_step = 9 * dt  # ek frame me zyada se zyada itna badle
    return current + max(-max_step, min(max_step, nxt - current))


def cavity_top_y(t):
    """Cavity ki upar wali rekha: asal seam jaisi halki muskurahat wali."""
    return SEAM_Y + 0.0012 - (1 - math.sin(math.pi * t) ** 1.5) * 0.0045


def cavity_bottom_y(t, open_):
    """Cavity ki neeche wali rekha: kone par band, beech me khuli."""
    return cavity_top_y(t) + open_ * MAX_DROP * 0.80 * math.sin(math.pi * t) ** 1.6
