"""Zeno ke asal honthon ki naap + jabda warp geometry.

Image 760x828 ko grid par naapa: honth ke kone x=38.8% aur 62.2%,
beech ki rekha (seam) y=75.8%, thuddi y=88.5%.
Alag lip nahi chipkaya jata — neeche wale asal honth + jabde ke
pixels hi bolne par neeche hilte hain, beech me munh khulta hai.
"""
import math

MOUTH_X = 0.505    # honth ka beech
SEAM_Y = 0.758     # dono honthon ke beech ki rekha
MOUTH_W = 0.234    # kone se kone tak chaudai
CHIN_Y = 0.885     # thuddi
MAX_DROP = 0.0185  # image unchai ke hisaab se


def falloff(y_frac):
    """Seam par poora hilna, thuddi tak dheere-dheere khatm."""
    if y_frac < SEAM_Y:
        return 0.0
    if y_frac < SEAM_Y + 0.003:
        return 0.55 + 0.45 * (y_frac - SEAM_Y) / 0.003
    t = (y_frac - SEAM_Y) / (CHIN_Y + 0.012 - SEAM_Y)
    if t >= 1:
        return 0.0
    return math.cos(t * math.pi / 2) ** 0.7


def dy_frac(x_frac, y_frac, open_):
    """Neeche hilna (image unchai ka hissa), honth ke beech sabse zyada."""
    gx = math.exp(-((x_frac - MOUTH_X) / (MOUTH_W * 0.52)) ** 2)
    return open_ * MAX_DROP * gx * falloff(y_frac)


def dx_frac(x_frac, y_frac, wide):
    """Chaura/gol munh: kone halke bahar/andar (image chaudai ka hissa)."""
    gx = math.exp(-((x_frac - MOUTH_X) / (MOUTH_W * 0.55)) ** 2)
    return (x_frac - MOUTH_X) * 0.07 * wide * gx * falloff(y_frac)
