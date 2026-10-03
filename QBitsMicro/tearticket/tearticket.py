# -*- coding: utf-8 -*-
"""
TearTicketWidget: a tear-off ticket, ported from React Bits "TearTicket" (Micro).
- Grab the stub and pull: it hinges at the corner nearest the pointer, resisting while perforation bridges
  hold; each bridge stretches two paper fibres and snaps when bent past `stretch` px (the body jolts).
  When every bridge has snapped the stub hangs free from the pointer; let go to drop it (gravity, spin,
  fade). Released early, it springs back. Enter / Space tears it instantly.
- The ticket sits in a slightly rotated plane that tilts toward the pointer with parallax on the art.
- Once torn, the body recentres, dims and the art turns greyscale.
Faces are painted by renderContent(painter, rect, torn) and renderStub(painter, rect, torn).
"""
from ManyQt.QtCore import Qt, QRectF, QPointF, QSize, QTimer, QElapsedTimer, QEasingCurve, pyqtSignal, pyqtSlot, \
    Q_ENUMS, pyqtProperty
from ManyQt.QtGui import QPainter, QColor, QPen, QPainterPath, QFont, QImage, QPixmap, QTransform, QPolygonF, \
    QLinearGradient, QFontMetricsF
from ManyQt.QtWidgets import QWidget
from math import sin, cos, atan2, hypot, pi, exp, radians, sqrt, ceil, tan
from re import findall, match
from enum import IntEnum
from os import environ

TILT_SPRING = (220.0, 24.0, 0.6)  # type: tuple
GRAVITY = 2400.0  # type: float
ART_INSET = 8.0  # type: float
ART_SPAN = 0.78  # type: float
RETRACT = 0.17  # type: float
MARGIN = 160.0  # type: float

def clamp(x, a, b):
    """
    :param x: float | int
    :param a: float | int
    :param b: float | int
    :return: float | int
    """
    return a if x < a else b if x > b else x


def clamp01(v):
    """
    :param v: float | int
    :return: float | int
    """
    return 0.0 if v < 0.0 else 1.0 if v > 1.0 else float(v)


def lerp(a, b, t):
    """
    :param a: float | int
    :param b: float | int
    :param t: float | int
    :return: float | int
    """
    return a + (b - a) * t


def mixColor(a, b, p):
    """
    CSS color-mix(in srgb, a p, b).
    :param a: QColor
    :param b: QColor
    :param p: (float | int) weight of a, 0..1.
    :return: QColor
    """
    p = 0.0 if p < 0.0 else 1.0 if p > 1.0 else float(p)
    q = 1.0 - p
    return QColor(int(round(a.red() * p + b.red() * q)), int(round(a.green() * p + b.green() * q)),
                  int(round(a.blue() * p + b.blue() * q)), int(round(a.alpha() * p + b.alpha() * q)))


def withAlpha(c, alpha):
    """
    :param c: QColor
    :param alpha: (float | int) 0..1, multiplied with the color's own alpha.
    :return: QColor
    """
    r = QColor(c)  # type: QColor
    r.setAlphaF(max(0.0, min(1.0, c.alphaF() * float(alpha))))
    return r


def prefersReducedMotionEnv():
    """
    Equivalent of the prefers-reduced-motion media query: PREFER_REDUCED_MOTION=1 env var.
    :return: bool
    """
    return environ.get('PREFER_REDUCED_MOTION', '0').strip().lower() in ('1', 'true', 'yes', 'on')


def findSpring(duration, bounce, mass=1.0):
    """
    Motion's findSpring(): stiffness / damping that settle a spring in duration seconds.
    :param duration: (float | int) s.
    :param bounce: (float | int) 0..1.
    :param mass: float | int
    :return: (tuple) (stiffness, damping, mass)
    """
    d = min(10.0, max(0.01, float(duration)))  # type: float
    zeta = min(1.0, max(0.05, 1.0 - float(bounce)))  # type: float
    safe = 0.001  # type: float

    def env(f):
        """
        :param f: float | int
        :return: float | int
        """
        if zeta < 1.0:
            e = f * zeta  # type: float
            b = f * sqrt(1.0 - zeta * zeta)  # type: float
            return safe - (e / b) * exp(-e * d)
        return -safe + exp(-f * d) * (f * d + 1.0)

    f = 5.0 / d  # type: float
    for _ in range(12):
        h = max(1e-6, f * 1e-4)  # type: float
        dv = (env(f + h) - env(f - h)) / (2.0 * h)  # type: float
        if dv == 0:
            break
        f = max(0.01, f - env(f) / dv)
    stiffness = f * f * mass  # type: float
    return stiffness, zeta * 2.0 * sqrt(mass * stiffness), mass


def sampleKeyframes(keys, times, t, easing=None):
    """
    :param keys: list[float]
    :param times: (list[float]) offsets 0..1, same length as keys.
    :param t: (float | int) progress 0..1.
    :param easing: (QEasingCurve | None) per-segment easing.
    :return: float | int
    """
    if len(keys) == 1 or t <= times[0]:
        return keys[0]
    for i in range(1, len(keys)):
        if t <= times[i] or i == len(keys) - 1:
            span = times[i] - times[i - 1]  # type: float
            lt = 1.0 if span <= 0 else min(1.0, max(0.0, (t - times[i - 1]) / span))  # type: float
            e = easing.valueForProgress(lt) if easing is not None else lt  # type: float
            return keys[i - 1] + (keys[i] - keys[i - 1]) * e
    return keys[-1]


class MotionValue(object):
    """
    Minimal Motion motionValue: a value animated by springs (duration + bounce, or stiffness /
    damping / mass) or tweens (duration + easing), with optional delay. Driven by step(now, dt).
    """

    def __init__(self, value=0.0):
        """
        :param value: float | int
        """
        self.value = float(value)  # type: float
        self.velocity = 0.0  # type: float
        self.target = float(value)  # type: float
        self.mode = None  # type: str | None
        self.start = 0.0  # type: float
        self.origin = float(value)  # type: float
        self.duration = 0.3  # type: float
        self.k = 100.0  # type: float
        self.c = 10.0  # type: float
        self.m = 1.0  # type: float
        self.restDelta = 0.005  # type: float
        self.restSpeed = 0.01  # type: float
        self.easing = None  # type: QEasingCurve | None
        self.onDone = None  # type: callable | None
        self.keys = None  # type: list | None
        self.times = None  # type: list | None

    def get(self):
        """
        :return: float | int
        """
        return self.value

    def isAnimating(self):
        """
        :return: bool
        """
        return self.mode is not None

    def jump(self, v):
        """
        Set the value immediately and stop any animation.
        :param v: float | int
        :return:
        """
        self.value = float(v)  # type: float
        self.target = float(v)  # type: float
        self.velocity = 0.0  # type: float
        self.mode = None  # type: str | None
        self.onDone = None  # type: callable | None

    def stop(self):
        """
        :return:
        """
        self.mode = None  # type: str | None
        self.onDone = None  # type: callable | None

    def _rest(self, to):
        """
        :param to: float | int
        :return:
        """
        granular = abs(to - self.value) < 5.0  # type: bool
        self.restDelta = 0.005 if granular else 0.5  # type: float
        self.restSpeed = 0.01 if granular else 2.0  # type: float

    def springTo(self, to, now, duration=0.3, bounce=0.25, delay=0.0, velocity=None, onDone=None):
        """
        Spring defined by duration (s) and bounce (0..1), like animate(mv, to, {type: 'spring'}).
        :param to: float | int
        :param now: (float | int) clock, s.
        :param duration: float | int
        :param bounce: float | int
        :param delay: (float | int) s.
        :param velocity: (float | None) initial velocity, units/s.
        :param onDone: callable | None
        :return:
        """
        k, c, m = findSpring(duration, bounce)
        self.physicsTo(to, now, k, c, m, delay, velocity, onDone)

    def physicsTo(self, to, now, stiffness=100.0, damping=10.0, mass=1.0, delay=0.0, velocity=None, onDone=None):
        """
        Spring defined by stiffness / damping / mass (Motion defaults 100 / 10 / 1).
        :param to: float | int
        :param now: (float | int) clock, s.
        :param stiffness: float | int
        :param damping: float | int
        :param mass: float | int
        :param delay: (float | int) s.
        :param velocity: (float | None) units/s.
        :param onDone: callable | None
        :return:
        """
        self.mode = 'spring'  # type: str
        self.target = float(to)  # type: float
        self.start = now + max(0.0, float(delay))  # type: float
        self.k = max(0.01, float(stiffness))  # type: float
        self.c = max(0.0, float(damping))  # type: float
        self.m = max(0.01, float(mass))  # type: float
        if velocity is not None:
            self.velocity = float(velocity)  # type: float
        self.onDone = onDone  # type: callable | None
        self._rest(self.target)

    def tweenTo(self, to, now, duration=0.3, easing=None, delay=0.0, onDone=None):
        """
        :param to: float | int
        :param now: (float | int) clock, s.
        :param duration: (float | int) s.
        :param easing: QEasingCurve | None
        :param delay: (float | int) s.
        :param onDone: callable | None
        :return:
        """
        self.mode = 'tweenWait'  # type: str
        self.target = float(to)  # type: float
        self.start = now + max(0.0, float(delay))  # type: float
        self.duration = max(0.0, float(duration))  # type: float
        self.easing = easing  # type: QEasingCurve | None
        self.onDone = onDone  # type: callable | None
        self.keys = None  # type: list | None

    def keyframesTo(self, keys, now, duration=0.3, easing=None, delay=0.0, onDone=None, times=None):
        """
        Keyframes over duration (Motion animate(mv, [a, b, c]) / element.animate()); each segment
        uses easing. times are offsets 0..1 (evenly spaced when None).
        :param keys: list[float]
        :param now: (float | int) clock, s.
        :param duration: (float | int) s.
        :param easing: QEasingCurve | None
        :param delay: (float | int) s.
        :param onDone: callable | None
        :param times: list[float] | None
        :return:
        """
        self.tweenTo(keys[-1], now, duration, easing, delay, onDone)
        self.keys = [float(k) for k in keys]  # type: list
        n = len(self.keys) - 1  # type: int
        self.times = list(times) if times else [i / float(max(1, n)) for i in range(n + 1)]  # type: list

    def step(self, now, dt):
        """
        :param now: (float | int) clock, s.
        :param dt: (float | int) seconds since the last step.
        :return: (bool) True while animating.
        """
        if self.mode is None:
            return False
        if now < self.start:
            return True
        if self.mode == 'tweenWait':
            self.origin = self.value  # type: float
            self.mode = 'tween'  # type: str
        if self.mode == 'tween':
            t = 1.0 if self.duration <= 0 else min(1.0, (now - self.start) / self.duration)  # type: float
            if self.keys:
                self.value = sampleKeyframes(self.keys, self.times, t, self.easing)  # type: float
            else:
                e = self.easing.valueForProgress(t) if self.easing is not None else t  # type: float
                self.value = self.origin + (self.target - self.origin) * e  # type: float
            if t >= 1.0:
                self._finish()
                return False
            return True
        sub = 8  # type: int
        h = min(0.05, max(0.0, dt)) / sub  # type: float
        k, c, m, x0 = self.k, self.c, self.m, self.target
        for _ in range(sub):
            a = (-k * (self.value - x0) - c * self.velocity) / m  # type: float
            self.velocity += a * h
            self.value += self.velocity * h
        if abs(self.value - x0) <= self.restDelta and abs(self.velocity) <= self.restSpeed:
            self._finish()
            return False
        return True

    def _finish(self):
        """
        :return:
        """
        self.value = self.target  # type: float
        self.velocity = 0.0  # type: float
        self.mode = None  # type: str | None
        cb = self.onDone  # type: callable | None
        self.onDone = None  # type: callable | None
        if callable(cb):
            cb()


def pxFont(widget, px, weight=50, letterSpacingEm=0.0, family=None):
    """
    QFont sized in CSS pixels.
    :param widget: QWidget
    :param px: (float | int) CSS font-size.
    :param weight: (int) QFont weight (Normal 50, Medium 57, DemiBold 63, Bold 75).
    :param letterSpacingEm: (float | int) CSS letter-spacing in em.
    :param family: str | None
    :return: QFont
    """
    f = QFont(widget.font())  # type: QFont
    if family:
        f.setFamily(family)
    dpi = widget.logicalDpiY() if widget is not None else 96  # type: int
    f.setPointSizeF(max(1.0, px * 72.0 / max(1, dpi)))
    f.setWeight(weight)
    f.setStyleStrategy(QFont.PreferAntialias)
    if letterSpacingEm:
        f.setLetterSpacing(QFont.AbsoluteSpacing, letterSpacingEm * px)
    return f


def textWidth(font, text):
    """
    :param font: QFont
    :param text: str | unicode | QString
    :return: float | int
    """
    m = QFontMetricsF(font)  # type: QFontMetricsF
    return m.horizontalAdvance(text) if hasattr(m, 'horizontalAdvance') else m.width(text)


def _arcTo(path, x1, y1, rx, ry, phi, large, sweep, x2, y2):
    """
    SVG elliptical arc (endpoint form) appended to path as cubic segments.
    :param path: QPainterPath
    :param x1: float | int
    :param y1: float | int
    :param rx: float | int
    :param ry: float | int
    :param phi: (float | int) x-axis rotation, degrees.
    :param large: bool
    :param sweep: bool
    :param x2: float | int
    :param y2: float | int
    :return: None
    """
    if rx == 0 or ry == 0:
        path.lineTo(x2, y2)
        return
    p = radians(phi)  # type: float
    cp, sp = cos(p), sin(p)
    dx, dy = (x1 - x2) / 2.0, (y1 - y2) / 2.0
    x1p, y1p = cp * dx + sp * dy, -sp * dx + cp * dy
    lam = (x1p * x1p) / (rx * rx) + (y1p * y1p) / (ry * ry)  # type: float
    if lam > 1:
        rx, ry = rx * sqrt(lam), ry * sqrt(lam)
    num_ = rx * rx * ry * ry - rx * rx * y1p * y1p - ry * ry * x1p * x1p  # type: float
    den = rx * rx * y1p * y1p + ry * ry * x1p * x1p  # type: float
    co = sqrt(max(0.0, num_ / den)) if den else 0.0  # type: float
    if large == sweep:
        co = -co
    cxp, cyp = co * rx * y1p / ry, -co * ry * x1p / rx
    ccx = cp * cxp - sp * cyp + (x1 + x2) / 2.0  # type: float
    ccy = sp * cxp + cp * cyp + (y1 + y2) / 2.0  # type: float

    def ang(ux, uy, vx, vy):
        """
        :return: float | int
        """
        return atan2(ux * vy - uy * vx, ux * vx + uy * vy)

    t1 = ang(1, 0, (x1p - cxp) / rx, (y1p - cyp) / ry)  # type: float
    dt = ang((x1p - cxp) / rx, (y1p - cyp) / ry, (-x1p - cxp) / rx, (-y1p - cyp) / ry)  # type: float
    if not sweep and dt > 0:
        dt -= 2 * pi
    elif sweep and dt < 0:
        dt += 2 * pi
    segs = max(1, int(ceil(abs(dt) / (pi / 2))))  # type: int
    delta = dt / segs  # type: float
    k = 4.0 / 3.0 * tan(delta / 4.0)  # type: float
    t = t1  # type: float
    for _ in range(segs):
        c1, s1, c2, s2 = cos(t), sin(t), cos(t + delta), sin(t + delta)
        pts = [(c1 - k * s1, s1 + k * c1), (c2 + k * s2, s2 - k * c2), (c2, s2)]
        out = []
        for ex, ey in pts:
            ex, ey = ex * rx, ey * ry
            out.append((cp * ex - sp * ey + ccx, sp * ex + cp * ey + ccy))
        path.cubicTo(out[0][0], out[0][1], out[1][0], out[1][1], out[2][0], out[2][1])
        t += delta


def svgPath(d):
    """
    Parse an SVG path "d" string (M L H V C S Q T Z, absolute and relative) into a QPainterPath.
    :param d: str | unicode | QString
    :return: QPainterPath
    """
    tokens = findall(r'[MmLlHhVvCcSsQqTtZzAa]|-?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?', d)  # type: list
    path = QPainterPath()  # type: QPainterPath
    i, cmd = 0, 'M'
    cx = cy = sx = sy = 0.0
    lc = None  # type: QPointF | None

    def num():
        """
        :return: float | int
        """
        return float(tokens.pop(0))

    while tokens:
        if match(r'[A-Za-z]', tokens[0]):
            cmd = tokens.pop(0)
            if cmd in 'Zz':
                path.closeSubpath()
                cx, cy = sx, sy
                lc = None
                continue
        rel = cmd.islower()  # type: bool
        ox, oy = (cx, cy) if rel else (0.0, 0.0)
        c = cmd.upper()  # type: str
        if c == 'M':
            cx, cy = ox + num(), oy + num()
            path.moveTo(cx, cy)
            sx, sy = cx, cy
            cmd = 'l' if rel else 'L'
            lc = None
        elif c == 'L':
            cx, cy = ox + num(), oy + num()
            path.lineTo(cx, cy)
            lc = None
        elif c == 'H':
            cx = ox + num()
            path.lineTo(cx, cy)
            lc = None
        elif c == 'V':
            cy = (cy if rel else 0.0) + num()
            path.lineTo(cx, cy)
            lc = None
        elif c == 'C':
            x1, y1, x2, y2 = ox + num(), oy + num(), ox + num(), oy + num()
            cx, cy = ox + num(), oy + num()
            path.cubicTo(x1, y1, x2, y2, cx, cy)
            lc = QPointF(x2, y2)
        elif c == 'S':
            x1, y1 = (2 * cx - lc.x(), 2 * cy - lc.y()) if lc is not None else (cx, cy)
            x2, y2 = ox + num(), oy + num()
            cx, cy = ox + num(), oy + num()
            path.cubicTo(x1, y1, x2, y2, cx, cy)
            lc = QPointF(x2, y2)
        elif c == 'Q':
            x1, y1 = ox + num(), oy + num()
            cx, cy = ox + num(), oy + num()
            path.quadTo(x1, y1, cx, cy)
            lc = QPointF(x1, y1)
        elif c == 'T':
            x1, y1 = (2 * cx - lc.x(), 2 * cy - lc.y()) if lc is not None else (cx, cy)
            cx, cy = ox + num(), oy + num()
            path.quadTo(x1, y1, cx, cy)
            lc = QPointF(x1, y1)
        elif c == 'A':
            rx, ry, phi, fa, fs = abs(num()), abs(num()), num(), num(), num()
            x2, y2 = ox + num(), oy + num()
            _arcTo(path, cx, cy, rx, ry, phi, fa != 0, fs != 0, x2, y2)
            cx, cy = x2, y2
            lc = None
        else:
            tokens.pop(0)
    return path


def wrapAngle(a):
    """
    :param a: float | int
    :return: float | int
    """
    return atan2(sin(a), cos(a))


def noiseSource(seed):
    """
    mulberry32 (same sequence as the source).
    :param seed: int
    :return: callable
    """
    st = [seed & 0xffffffff]

    def imul(a, b):
        """
        :return: int
        """
        return (a * b) & 0xffffffff

    def r():
        """
        :return: float | int
        """
        v = (st[0] + 0x6D2B79F5) & 0xffffffff
        st[0] = v
        t = imul(v ^ (v >> 15), 1 | v)
        t = ((t + imul(t ^ (t >> 7), 61 | t)) & 0xffffffff) ^ t
        return ((t ^ (t >> 14)) & 0xffffffff) / 4294967296.0

    return r


def buildGeometry(W, H, S, R, holes, hole, notch, rough, vertical):
    """
    Port of the source buildGeometry(): perforated body / stub outlines and bridge positions.
    :return: dict
    """
    main, cross = (H, W) if vertical else (W, H)
    x = main - S  # type: float
    hr = hole / 2.0  # type: float
    n = max(1, int(round(holes)))  # type: int
    span = cross - 2 * notch  # type: float
    bridge = max(2.0, (span - n * hole) / (n + 1))  # type: float
    random = noiseSource(n * 7919 + int(round(cross)))

    def at(u, v):
        """
        :return: tuple
        """
        return (v, u) if vertical else (u, v)

    def pt(u, v):
        """
        :return: str | unicode | QString
        """
        a, b = at(u, v)
        return '{:.2f},{:.2f}'.format(a, b)

    def arc(r, sweep, u, v):
        """
        :return: str | unicode | QString
        """
        return 'A{0:.2f},{0:.2f} 0 0 {1} {2}'.format(r, (1 - sweep) if vertical else sweep, pt(u, v))

    bridges = []  # type: list
    for i in range(n + 1):
        y0 = notch + i * (bridge + hole)  # type: float
        y1 = y0 + bridge  # type: float
        steps = max(2, int(round(bridge / 2.2)))  # type: int
        pts = [(x + (random() - 0.5) * 2 * rough, y0 + bridge * k / float(steps)) for k in range(1, steps)]
        bx, by = at(x, (y0 + y1) / 2.0)
        bridges.append(dict(y0=y0, y1=y1, mid=(y0 + y1) / 2.0, pts=pts, x=bx, y=by))
    body = 'M{}L{}{}'.format(pt(R, 0), pt(x - notch, 0), arc(notch, 0, x, notch))
    for i, b in enumerate(bridges):
        for q in b['pts']:
            body += 'L' + pt(q[0], q[1])
        body += 'L' + pt(x, b['y1'])
        if i < n:
            body += arc(hr, 0, x, b['y1'] + hole)
    body += '{}L{}{}L{}{}Z'.format(arc(notch, 0, x - notch, cross), pt(R, cross), arc(R, 1, 0, cross - R), pt(0, R),
                                   arc(R, 1, R, 0))
    stub = 'M{}L{}{}L{}{}L{}{}'.format(pt(x + notch, 0), pt(main - R, 0), arc(R, 1, main, R), pt(main, cross - R),
                                       arc(R, 1, main - R, cross), pt(x + notch, cross), arc(notch, 0, x, cross - notch))
    for i in range(n, -1, -1):
        b = bridges[i]
        for q in reversed(b['pts']):
            stub += 'L' + pt(q[0], q[1])
        stub += 'L' + pt(x, b['y0'])
        if i > 0:
            stub += arc(hr, 0, x, b['y0'] - hole)
    stub += arc(notch, 0, x + notch, 0) + 'Z'
    e0, e1 = at(x, notch), at(x, cross - notch)
    ends = [dict(x=e0[0], y=e0[1], v=notch), dict(x=e1[0], y=e1[1], v=cross - notch)]
    bodyOutline = 'M{}{}L{}{}L{}{}L{}{}'.format(pt(x, cross - notch), arc(notch, 0, x - notch, cross), pt(R, cross),
                                                arc(R, 1, 0, cross - R), pt(0, R), arc(R, 1, R, 0), pt(x - notch, 0),
                                                arc(notch, 0, x, notch))
    stubOutline = 'M{}{}L{}{}L{}{}L{}{}'.format(pt(x, notch), arc(notch, 0, x + notch, 0), pt(main - R, 0),
                                                arc(R, 1, main, R), pt(main, cross - R), arc(R, 1, main - R, cross),
                                                pt(x + notch, cross), arc(notch, 0, x, cross - notch))
    return dict(vertical=vertical, cross=cross, body=svgPath(body), stub=svgPath(stub), bridges=bridges, ends=ends,
                bodyOutline=svgPath(bodyOutline), stubOutline=svgPath(stubOutline))


def rotXY(v, ax, ay):
    """
    CSS rotateX(ax) rotateY(ay) applied to v (rotateY first).
    :param v: tuple
    :param ax: (float | int) degrees.
    :param ay: (float | int) degrees.
    :return: tuple
    """
    x, y, z = v
    b = radians(ay)  # type: float
    x, z = x * cos(b) + z * sin(b), -x * sin(b) + z * cos(b)
    a = radians(ax)  # type: float
    y, z = y * cos(a) - z * sin(a), y * sin(a) + z * cos(a)
    return x, y, z


class TearTicketWidget(QWidget):
    """
    TearTicketWidget class.
    """

    class Orientation(IntEnum):
        """
        Orientation enumeration class.
        """
        Horizontal = 0  # type: int
        Vertical = 1  # type: int

    Horizontal = Orientation.Horizontal  # type: int
    Vertical = Orientation.Vertical  # type: int

    torn = pyqtSignal()  # type: pyqtSignal

    def __init__(self, *args, **kwargs):
        """
        :param renderContent: (any) callable(painter, rect, torn) for the main face.
        :param renderStub: (any) callable(painter, rect, torn) for the stub.
        :param image: (any) QImage | QPixmap | path | None: art on the main face.
        :param scrim: bool
        :param imageRadius: int
        :param orientation: Orientation | int | str
        :param width: int
        :param height: int
        :param stubSize: int
        :param radius: int
        :param holes: int
        :param holeSize: float | int
        :param notch: float | int
        :param roughness: float | int
        :param tearAngle: (float | int) degrees.
        :param stretch: (float | int) px a fibre stretches before it snaps.
        :param resistance: float | int
        :param rotate: (float | int) degrees.
        :param tilt: bool
        :param tiltMax: float | int
        :param tiltReach: float | int
        :param parallax: float | int
        :param perspective: float | int
        :param background: QColor | Qt.GlobalColor | int | str | QString
        :param color: QColor | Qt.GlobalColor | int | str | QString
        :param border: bool
        :param borderColor: (QColor | Qt.GlobalColor | int | str | QString) '' = color at 16 %.
        :param borderWidth: float | int
        :param stubBackground: (QColor | Qt.GlobalColor | int | str | QString) '' = background.
        :param recenter: bool
        :param disabled: bool
        :param ariaLabel: str | unicode | QString
        :param torn: callable | None (alias: onTear)
        :param defaultTorn: bool
        :param args: any
        :param kwargs: any
        """
        renderContent = kwargs.pop('renderContent', None)  # type: any
        renderStub = kwargs.pop('renderStub', None)  # type: any
        image = kwargs.pop('image', None)  # type: any
        scrim = kwargs.pop('scrim', True)  # type: bool
        imageRadius = kwargs.pop('imageRadius', 8)  # type: int
        orientation = kwargs.pop('orientation', 'horizontal')  # type: Orientation
        width = kwargs.pop('width', 460)  # type: int
        height = kwargs.pop('height', 250)  # type: int
        stubSize = kwargs.pop('stubSize', 150)  # type: int
        radius = kwargs.pop('radius', 16)  # type: int
        holes = kwargs.pop('holes', 12)  # type: int
        holeSize = kwargs.pop('holeSize', 6)  # type: float
        notch = kwargs.pop('notch', 3)  # type: float
        roughness = kwargs.pop('roughness', 0)  # type: float
        tearAngle = kwargs.pop('tearAngle', 30)  # type: float
        stretch = kwargs.pop('stretch', 30)  # type: float
        resistance = kwargs.pop('resistance', 0.45)  # type: float
        rotate = kwargs.pop('rotate', 4)  # type: float
        tilt = kwargs.pop('tilt', True)  # type: bool
        tiltMax = kwargs.pop('tiltMax', 9)  # type: float
        tiltReach = kwargs.pop('tiltReach', 260)  # type: float
        parallax = kwargs.pop('parallax', 6)  # type: float
        perspective = kwargs.pop('perspective', 1000)  # type: float
        background = kwargs.pop('background', '#27272a')  # type: QColor
        color = kwargs.pop('color', '#f5f5f5')  # type: QColor
        border = kwargs.pop('border', True)  # type: bool
        borderColor = kwargs.pop('borderColor', '')  # type: QColor
        borderWidth = kwargs.pop('borderWidth', 1)  # type: float
        stubBackground = kwargs.pop('stubBackground', '')  # type: QColor
        recenter = kwargs.pop('recenter', True)  # type: bool
        disabled = kwargs.pop('disabled', False)  # type: bool
        ariaLabel = kwargs.pop('ariaLabel', 'Tear off the stub')  # type: str
        defaultTorn = kwargs.pop('defaultTorn', False)  # type: bool
        torn = kwargs.pop('torn', kwargs.pop('onTear', None))  # type: callable | None
        super(TearTicketWidget, self).__init__(*args, **kwargs)
        # Options.
        self.__m_renderContent = renderContent  # type: any
        self.__m_renderStub = renderStub  # type: any
        self.__m_image = image  # type: any
        self.__m_scrim = bool(scrim)  # type: bool
        self.__m_imageRadius = max(0, int(imageRadius))  # type: int
        self.__m_orientation = self._toOrientation(orientation)  # type: Orientation
        self.__m_width = max(60, int(width))  # type: int
        self.__m_height = max(60, int(height))  # type: int
        self.__m_stubSize = max(20, int(stubSize))  # type: int
        self.__m_radius = max(0, int(radius))  # type: int
        self.__m_holes = max(1, int(holes))  # type: int
        self.__m_holeSize = float(holeSize)  # type: float
        self.__m_notch = float(notch)  # type: float
        self.__m_roughness = float(roughness)  # type: float
        self.__m_tearAngle = float(tearAngle)  # type: float
        self.__m_stretch = max(1.0, float(stretch))  # type: float
        self.__m_resistance = float(resistance)  # type: float
        self.__m_rotate = float(rotate)  # type: float
        self.__m_tilt = bool(tilt)  # type: bool
        self.__m_tiltMax = float(tiltMax)  # type: float
        self.__m_tiltReach = float(tiltReach)  # type: float
        self.__m_parallax = float(parallax)  # type: float
        self.__m_perspective = max(50.0, float(perspective))  # type: float
        self.__m_background = background if isinstance(background, QColor) else QColor(background)  # type: QColor
        self.__m_color = color if isinstance(color, QColor) else QColor(color)  # type: QColor
        self.__m_border = bool(border)  # type: bool
        self.__m_borderColor = borderColor if isinstance(borderColor, QColor) else QColor(borderColor)  # type: QColor
        self.__m_borderWidth = float(borderWidth)  # type: float
        self.__m_stubBackground = stubBackground if isinstance(stubBackground, QColor) else QColor(stubBackground)  # type: QColor
        self.__m_recenter = bool(recenter)  # type: bool
        self.__m_ariaLabel = '' if ariaLabel is None else u'{}'.format(ariaLabel)  # type: str
        if callable(torn):
            self.torn.connect(torn)
        self.__m_reduce = prefersReducedMotionEnv()  # type: bool
        self.__m_used = bool(defaultTorn)  # type: bool
        self.__m_geo = None  # type: dict | None
        self.__m_img = None  # type: QImage | None
        self.__m_tiltX = MotionValue(0.0)  # type: MotionValue
        self.__m_tiltY = MotionValue(0.0)  # type: MotionValue
        self.__m_shift = MotionValue(1.0 if self.__m_used else 0.0)  # type: MotionValue
        self.__m_dim = MotionValue(1.0 if self.__m_used else 0.0)  # type: MotionValue
        self.__m_clock = QElapsedTimer()  # type: QElapsedTimer
        self.__m_clock.start()
        self.__m_last = 0.0  # type: float
        self.__m_timer = QTimer(self)  # type: QTimer
        self.__m_timer.timeout.connect(self._step)
        self.__m_shiftEase = QEasingCurve(QEasingCurve.BezierSpline)  # type: QEasingCurve
        self.__m_shiftEase.addCubicBezierSegment(QPointF(0.22, 1.0), QPointF(0.36, 1.0), QPointF(1.0, 1.0))
        self.__m_planeT = QTransform()  # type: QTransform
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMouseTracking(True)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAccessibleName(self.__m_ariaLabel)
        self._loadImage()
        self._rebuild()
        self.setDisabled(bool(disabled))

    @staticmethod
    def _toOrientation(value):
        """
        :param value: Orientation | int | str
        :return: TearTicketWidget.Orientation
        """
        if hasattr(value, 'encode'):
            return {'horizontal': TearTicketWidget.Orientation.Horizontal, 'vertical': TearTicketWidget.Orientation.Vertical}.get(value.strip().lower(), TearTicketWidget.Orientation.Horizontal)
        return TearTicketWidget.Orientation(int(value))

    # ---------- Helpers ----------
    def _now(self):
        """
        :return: float | int
        """
        return self.__m_clock.elapsed() / 1000.0

    def _loadImage(self):
        """
        :return:
        """
        s = self.__m_image
        if isinstance(s, QImage):
            self.__m_img = s
        elif isinstance(s, QPixmap):
            self.__m_img = s.toImage()
        elif s:
            img = QImage(u'{}'.format(s))  # type: QImage
            self.__m_img = None if img.isNull() else img
        else:
            self.__m_img = None
        self.update()

    def _rebuild(self):
        """
        :return:
        """
        if not hasattr(self, '_TearTicketWidget__m_shift'):
            return
        self.__m_geo = buildGeometry(float(self.__m_width), float(self.__m_height), float(self.__m_stubSize),
                                     float(self.__m_radius), self.__m_holes, self.__m_holeSize, self.__m_notch,
                                     self.__m_roughness, self.__m_orientation == TearTicketWidget.Vertical)
        self._resetSim()
        self.updateGeometry()

    def _resetSim(self):
        """
        :return:
        """
        self.__m_s = dict(phase='idle', held=False, sign=1, hinge=(0.0, 0.0), hingeV=0.0, grab=(0.0, 0.0), start=(0.0, 0.0),
                          point=(0.0, 0.0), a0=0.0, theta=0.0, thetaV=0.0, sx=0.0, sy=0.0, vx=0.0, vy=0.0, spin=0.0,
                          pvx=0.0, pvy=0.0, pt=0.0, fade=1.0, age=0.0, bx=0.0, bv=0.0, snapped={}, snapAt={}, span={})
        self.update()

    def _run(self):
        """
        :return:
        """
        if not self.__m_timer.isActive():
            self.__m_last = self._now()  # type: float
            self.__m_timer.start(16)

    def _finish(self):
        """
        :return:
        """
        self.__m_used = True  # type: bool
        now = self._now()  # type: float
        if self.__m_recenter:
            self.__m_shift.tweenTo(1.0, now, 0.65, self.__m_shiftEase)
        self.__m_dim.tweenTo(1.0, now, 0.6)
        self._run()
        self.torn.emit()

    def _tearNow(self):
        """
        :return:
        """
        self.__m_s['phase'] = 'idle'
        self.__m_used = True  # type: bool
        self.__m_shift.jump(1.0 if self.__m_recenter else 0.0)
        self.__m_dim.jump(1.0)
        self.torn.emit()
        self.update()

    def _step(self):
        """
        Tear physics (port of the source step()).
        :return:
        """
        now = self._now()  # type: float
        dt = clamp(now - self.__m_last, 0.001, 0.034)  # type: float
        self.__m_last = now  # type: float
        s = self.__m_s  # type: dict
        g = self.__m_geo  # type: dict
        limit = radians(self.__m_tearAngle)  # type: float
        up = g['vertical']  # type: bool
        hx, hy = s['hinge']
        if s['phase'] == 'held':
            count = len(g['bridges'])  # type: int
            intact = sum(1 for i in range(count) if not s['snapped'].get(i))  # type: int
            hold = intact / float(count) if count else 0.0  # type: float
            follow = 0.92 * (1 - clamp(self.__m_resistance, 0.0, 0.95) * hold)  # type: float
            px, py = s['point']
            a = atan2(py - hy, px - hx)  # type: float
            want = clamp(wrapAngle(a - s['a0']) * s['sign'] * follow, 0.0, limit + 0.1)  # type: float
            s['theta'] += (want - s['theta']) * (1 - exp(-dt / 0.035))
            sx0, sy0 = s['start']
            away = clamp(((py - sy0) if up else (px - sx0)) * 0.05, -2.0, 4.0)  # type: float
            side = clamp(((px - sx0) if up else (py - sy0)) * 0.05, -3.0, 3.0)  # type: float
            tx, ty = (side, away) if up else (away, side)
            s['sx'] += (tx - s['sx']) * (1 - exp(-dt / 0.05))
            s['sy'] += (ty - s['sy']) * (1 - exp(-dt / 0.05))
            slack = hypot(s['sx'], s['sy'])  # type: float
            left = 0  # type: int
            for i, b in enumerate(g['bridges']):
                if s['snapped'].get(i):
                    continue
                d = abs(b['mid'] - s['hingeV'])  # type: float
                if 2 * d * sin(s['theta'] / 2) + slack > self.__m_stretch or s['theta'] >= limit:
                    s['snapped'][i] = True
                    s['snapAt'][i] = now
                    s['bv'] -= 560.0 / count
                else:
                    left += 1
            if left == 0:
                s['phase'] = 'free'
                s['bv'] -= 150
        elif s['phase'] == 'free':
            c, sn = cos(s['theta'] * s['sign']), sin(s['theta'] * s['sign'])
            gx, gy = s['grab'][0] - hx, s['grab'][1] - hy
            px, py = s['point']
            wx = px - hx - (gx * c - gy * sn)  # type: float
            wy = py - hy - (gx * sn + gy * c)  # type: float
            s['sx'] += (wx - s['sx']) * (1 - exp(-dt / 0.045))
            s['sy'] += (wy - s['sy']) * (1 - exp(-dt / 0.045))
            hang = limit * 0.55 + clamp(s['pvx'] * 0.0009 * s['sign'], -0.3, 0.3)  # type: float
            s['theta'] += (hang - s['theta']) * (1 - exp(-dt / 0.12))
        elif s['phase'] == 'drop':
            s['age'] += dt
            s['vy'] += GRAVITY * dt
            s['sx'] += s['vx'] * dt
            s['sy'] += s['vy'] * dt
            s['theta'] += s['spin'] * dt
            if s['age'] > 0.16:
                s['fade'] = clamp(1 - (s['age'] - 0.16) / 0.42, 0.0, 1.0)
            if s['fade'] <= 0:
                s['phase'] = 'idle'
                self._finish()
        elif s['phase'] == 'return':
            s['thetaV'] += (-300 * s['theta'] - 24 * s['thetaV']) * dt
            s['theta'] += s['thetaV'] * dt
            s['sx'] += (0 - s['sx']) * (1 - exp(-dt / 0.07))
            s['sy'] += (0 - s['sy']) * (1 - exp(-dt / 0.07))
            if abs(s['theta']) < 0.0008 and abs(s['thetaV']) < 0.01 and hypot(s['sx'], s['sy']) < 0.05:
                s.update(theta=0.0, thetaV=0.0, sx=0.0, sy=0.0, phase='idle')
        s['bv'] += (-520 * s['bx'] - 30 * s['bv']) * dt
        s['bx'] += s['bv'] * dt
        busy = any(now - t < RETRACT for t in s['snapAt'].values()) and s['phase'] != 'idle'  # type: bool
        springs = False  # type: bool
        for mv in (self.__m_tiltX, self.__m_tiltY, self.__m_shift, self.__m_dim):
            springs = mv.step(now, dt) or springs
        moving = abs(s['bx']) > 0.02 or abs(s['bv']) > 0.5  # type: bool
        self.update()
        if not (s['phase'] != 'idle' or moving or busy or springs):
            s['bx'] = s['bv'] = 0.0
            self.__m_timer.stop()

    def _planeTransform(self):
        """
        Map plane coordinates (ticket px, with MARGIN padding in the image) to widget coordinates.
        :return: (tuple) QTransform | None, image rect QRectF
        """
        W, H = float(self.__m_width), float(self.__m_height)
        fit = min(1.0, self.width() / max(1.0, W))  # type: float
        ox = (self.width() - W * fit) / 2.0  # type: float
        oy = (self.height() - H * fit) / 2.0  # type: float
        shift = self.__m_stubSize * fit / 2.0 * clamp01(self.__m_shift.get())  # type: float
        if self.__m_orientation == TearTicketWidget.Vertical:
            oy += shift
        else:
            ox += shift
        cx, cy = W / 2.0, H / 2.0
        rot = radians(self.__m_rotate)  # type: float
        d = self.__m_perspective  # type: float
        src = QRectF(-MARGIN, -MARGIN, W + 2 * MARGIN, H + 2 * MARGIN)  # type: QRectF
        quad = QPolygonF()  # type: QPolygonF
        for x, y in ((src.left(), src.top()), (src.right(), src.top()), (src.right(), src.bottom()),
                     (src.left(), src.bottom())):
            lx, ly = x - cx, y - cy
            rx, ry = lx * cos(rot) - ly * sin(rot), lx * sin(rot) + ly * cos(rot)
            X, Y, Z = rotXY((rx, ry, 0.0), self.__m_tiltX.get(), self.__m_tiltY.get())
            k = d / max(1.0, d - Z)  # type: float
            quad.append(QPointF(ox + (cx + X * k) * fit, oy + (cy + Y * k) * fit))
        poly = QPolygonF([src.topLeft(), src.topRight(), src.bottomRight(), src.bottomLeft()])  # type: QPolygonF
        t = QTransform()  # type: QTransform
        return (t if QTransform.quadToQuad(poly, quad, t) else None), src

    def _toPlane(self, pos):
        """
        :param pos: QPointF
        :return: (tuple) plane coordinates.
        """
        t, src = self._planeTransform()
        if t is None:
            return pos.x(), pos.y()
        inv, ok = t.inverted()
        q = inv.map(pos)  # type: QPointF
        return q.x(), q.y()

    def _stubPath(self):
        """
        Current (rotated / moved) stub outline, plane coordinates.
        :return: QPainterPath
        """
        s = self.__m_s  # type: dict
        t = QTransform()  # type: QTransform
        hx, hy = s['hinge']
        t.translate(s['sx'], s['sy'])
        t.translate(hx, hy)
        t.rotate(s['theta'] * s['sign'] * 180.0 / pi)
        t.translate(-hx, -hy)
        return t.map(self.__m_geo['stub'])

    # ---------- Public API ----------
    def isTorn(self):
        """
        :return: bool
        """
        return self.__m_used

    @pyqtSlot()
    def reset(self):
        """
        Put the stub back.
        :return:
        """
        self.__m_used = False  # type: bool
        self.__m_shift.jump(0.0)
        self.__m_dim.jump(0.0)
        self._resetSim()

    @pyqtSlot()
    def tear(self):
        """
        Tear the stub off instantly.
        :return:
        """
        if not self.__m_used and self.isEnabled():
            self._tearNow()

    # ---------- Qt overrides ----------
    def sizeHint(self):
        """
        :return: QSize
        """
        return QSize(self.__m_width + 80, self.__m_height + 120)

    def minimumSizeHint(self):
        """
        :return: QSize
        """
        return QSize(160, self.__m_height // 2)

    def mouseMoveEvent(self, e):
        """
        :param e: QMouseEvent
        :return:
        """
        s = self.__m_s  # type: dict
        if s['held']:
            p = self._toPlane(e.localPos())
            now = self._now()  # type: float
            dt = max(0.004, now - s['pt'])  # type: float
            s['pvx'] += ((p[0] - s['point'][0]) / dt - s['pvx']) * 0.35
            s['pvy'] += ((p[1] - s['point'][1]) / dt - s['pvy']) * 0.35
            s['pt'] = now
            s['point'] = p
            if self.__m_reduce and hypot(p[0] - s['start'][0], p[1] - s['start'][1]) > 28:
                s['held'] = False
                self._tearNow()
            return
        if self.__m_tilt and not self.__m_reduce and self.isEnabled():
            W, H = float(self.width()), float(self.height())
            tw = min(float(self.__m_width), W) / 2.0  # type: float
            th = self.__m_height / 2.0  # type: float
            nx = clamp((e.localPos().x() - W / 2.0) / (tw + self.__m_tiltReach), -1.0, 1.0)  # type: float
            ny = clamp((e.localPos().y() - H / 2.0) / (th + self.__m_tiltReach), -1.0, 1.0)  # type: float
            now = self._now()  # type: float
            self.__m_tiltY.physicsTo(nx * self.__m_tiltMax, now, *TILT_SPRING)
            self.__m_tiltX.physicsTo(-ny * self.__m_tiltMax, now, *TILT_SPRING)
            self._run()
        over = (not self.__m_used and self.isEnabled() and
                self._stubPath().contains(QPointF(*self._toPlane(e.localPos()))))  # type: bool
        self.setCursor(Qt.OpenHandCursor if over else Qt.ArrowCursor)
        super(TearTicketWidget, self).mouseMoveEvent(e)

    def mousePressEvent(self, e):
        """
        :param e: QMouseEvent
        :return:
        """
        s = self.__m_s  # type: dict
        g = self.__m_geo  # type: dict
        if (e.button() != Qt.LeftButton or self.__m_used or not self.isEnabled() or s['held'] or s['phase'] == 'drop'):
            super(TearTicketWidget, self).mousePressEvent(e)
            return
        p = self._toPlane(e.localPos())
        if not self._stubPath().contains(QPointF(*p)):
            super(TearTicketWidget, self).mousePressEvent(e)
            return
        self.setFocus(Qt.MouseFocusReason)
        s.update(held=True, start=p, point=p, pt=self._now(), pvx=0.0, pvy=0.0)
        if s['theta'] < 0.01:
            far = (p[0] if g['vertical'] else p[1]) < g['cross'] / 2.0  # type: bool
            end = g['ends'][1 if far else 0]  # type: dict
            s['sign'] = (1 if far else -1) * (-1 if g['vertical'] else 1)
            s['hinge'] = (end['x'], end['y'])
            s['hingeV'] = end['v']
        hx, hy = s['hinge']
        c, sn = cos(-s['theta'] * s['sign']), sin(-s['theta'] * s['sign'])
        ux, uy = p[0] - s['sx'] - hx, p[1] - s['sy'] - hy
        s['grab'] = (hx + ux * c - uy * sn, hy + ux * sn + uy * c)
        s['a0'] = atan2(s['grab'][1] - hy, s['grab'][0] - hx) - s['theta'] * s['sign'] / 0.92
        s['phase'] = 'held'
        s['thetaV'] = 0.0
        now = self._now()  # type: float
        self.__m_tiltX.physicsTo(0.0, now, *TILT_SPRING)
        self.__m_tiltY.physicsTo(0.0, now, *TILT_SPRING)
        self.setCursor(Qt.ClosedHandCursor)
        self._run()
        e.accept()

    def mouseReleaseEvent(self, e):
        """
        :param e: QMouseEvent
        :return:
        """
        s = self.__m_s  # type: dict
        if e.button() != Qt.LeftButton or not s['held']:
            super(TearTicketWidget, self).mouseReleaseEvent(e)
            return
        s['held'] = False
        self.setCursor(Qt.ArrowCursor)
        if s['phase'] == 'free':
            still = self._now() - s['pt'] > 0.08  # type: bool
            s['vx'] = 0.0 if still else clamp(s['pvx'], -1600.0, 1600.0)
            s['vy'] = 0.0 if still else clamp(s['pvy'], -1600.0, 1200.0)
            s['spin'] = clamp(s['vx'] * 0.004, -6.0, 6.0) + 1.2 * s['sign']
            s['age'] = 0.0
            s['phase'] = 'drop'
        elif s['phase'] == 'held':
            s['phase'] = 'return'
        self._run()

    def leaveEvent(self, e):
        """
        :param e: QEvent
        :return:
        """
        if not self.__m_s['held']:
            now = self._now()  # type: float
            self.__m_tiltX.physicsTo(0.0, now, *TILT_SPRING)
            self.__m_tiltY.physicsTo(0.0, now, *TILT_SPRING)
            self._run()
        super(TearTicketWidget, self).leaveEvent(e)

    def keyPressEvent(self, e):
        """
        :param e: QKeyEvent
        :return:
        """
        if e.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space) and not self.__m_used and self.isEnabled():
            if not e.isAutoRepeat():
                self._tearNow()
            e.accept()
            return
        super(TearTicketWidget, self).keyPressEvent(e)

    # ---------- Painting ----------
    def _paintPlane(self, p):
        """
        Body, fibres and stub in plane coordinates.
        :param p: QPainter
        :return:
        """
        s = self.__m_s  # type: dict
        g = self.__m_geo  # type: dict
        W, H, S = float(self.__m_width), float(self.__m_height), float(self.__m_stubSize)
        up = g['vertical']  # type: bool
        ink = self.__m_color  # type: QColor
        bg = self.__m_background  # type: QColor
        edge = self.__m_borderColor if self.__m_borderColor.isValid() else withAlpha(ink, 0.16)  # type: QColor
        dim = clamp01(self.__m_dim.get())  # type: float
        # Body.
        p.save()
        p.translate(*((0.0, s['bx']) if up else (s['bx'], 0.0)))
        p.fillPath(g['body'], bg)
        p.save()
        p.setClipPath(g['body'])
        bodyRect = QRectF(0, 0, W, H - S) if up else QRectF(0, 0, W - S, H)  # type: QRectF
        if self.__m_img is not None:
            art = QRectF(ART_INSET, ART_INSET, bodyRect.width() - 2 * ART_INSET,
                         bodyRect.height() * ART_SPAN - 2 * ART_INSET)  # type: QRectF
            ap = QPainterPath()  # type: QPainterPath
            ap.addRoundedRect(art, self.__m_imageRadius, self.__m_imageRadius)
            p.save()
            p.setClipPath(ap, Qt.IntersectClip)
            depth = self.__m_parallax / self.__m_tiltMax if self.__m_tiltMax > 0 else 0.0  # type: float
            dx = 0.0 if self.__m_reduce else -self.__m_tiltY.get() * depth  # type: float
            dy = 0.0 if self.__m_reduce else self.__m_tiltX.get() * depth  # type: float
            par = self.__m_parallax  # type: float
            tgt = art.adjusted(-par + dx, -par + dy, par + dx, par + dy)  # type: QRectF
            img = self.__m_img  # type: QImage
            k = max(tgt.width() / img.width(), tgt.height() / img.height())  # type: float
            sw, sh = tgt.width() / k, tgt.height() / k
            srcR = QRectF((img.width() - sw) / 2.0, (img.height() - sh) / 2.0, sw, sh)  # type: QRectF
            p.drawImage(tgt, img, srcR)
            if dim > 0:
                p.setOpacity(dim)
                gray = img.convertToFormat(QImage.Format_Grayscale8)  # type: QImage
                p.drawImage(tgt, gray, srcR)
                p.setOpacity(1.0)
                p.fillRect(art, QColor(0, 0, 0, int(64 * dim)))
            if self.__m_scrim:
                gr = QLinearGradient(0, art.bottom(), 0, art.top())  # type: QLinearGradient
                gr.setColorAt(0.0, bg)
                gr.setColorAt(0.3, withAlpha(bg, 0.72))
                gr.setColorAt(0.58, withAlpha(bg, 0.18))
                gr.setColorAt(0.8, withAlpha(bg, 0.0))
                p.fillRect(art, gr)
            p.restore()
        if callable(self.__m_renderContent):
            p.save()
            depth = self.__m_parallax / self.__m_tiltMax if self.__m_tiltMax > 0 else 0.0  # type: float
            if not self.__m_reduce:
                p.translate(self.__m_tiltY.get() * depth * 0.22, -self.__m_tiltX.get() * depth * 0.22)
            p.setOpacity(1.0 - 0.45 * dim)
            self.__m_renderContent(p, bodyRect, self.__m_used)
            p.restore()
        p.restore()
        if self.__m_border:
            pen = QPen(edge, self.__m_borderWidth)  # type: QPen
            p.setPen(pen)
            p.setBrush(Qt.NoBrush)
            p.drawPath(g['bodyOutline'])
        p.restore()
        if self.__m_used and s['phase'] == 'idle':
            return
        # Fibres.
        live = s['phase'] != 'idle' and not self.__m_reduce  # type: bool
        th = s['theta'] * s['sign']  # type: float
        c, sn = cos(th), sin(th)
        hx, hy = s['hinge']
        lx, ly = (1.6, 0.0) if up else (0.0, 1.6)
        now = self._now()  # type: float
        if live:
            for i, b in enumerate(g['bridges']):
                dx, dy = b['x'] - hx, b['y'] - hy
                tx = hx + dx * c - dy * sn + s['sx']  # type: float
                ty = hy + dx * sn + dy * c + s['sy']  # type: float
                ox = b['x'] + (0.0 if up else s['bx'])  # type: float
                oy = b['y'] + (s['bx'] if up else 0.0)  # type: float
                gx, gy = tx - ox, ty - oy
                gap = hypot(gx, gy)  # type: float
                pen = QPen(bg)  # type: QPen
                pen.setCapStyle(Qt.RoundCap)
                if not s['snapped'].get(i):
                    if gap < 0.35:
                        continue
                    k = clamp(gap / self.__m_stretch, 0.0, 1.0)  # type: float
                    sag = gap * 0.18  # type: float
                    pen.setWidthF(1.7 - 1.15 * k)
                    p.setPen(pen)
                    p.setBrush(Qt.NoBrush)
                    sx2 = (sag if up else 0.0) + gx / 2.0  # type: float
                    sy2 = (0.0 if up else sag) + gy / 2.0  # type: float
                    a = QPainterPath(QPointF(ox - lx, oy - ly))  # type: QPainterPath
                    a.quadTo(QPointF(ox - lx + sx2, oy - ly + sy2), QPointF(tx - lx, ty - ly))
                    bpath = QPainterPath(QPointF(ox + lx, oy + ly))  # type: QPainterPath
                    bpath.quadTo(QPointF(ox + lx + gx - sx2, oy + ly + gy - sy2), QPointF(tx + lx, ty + ly))
                    p.drawPath(a)
                    p.drawPath(bpath)
                    s['span'][i] = gap
                else:
                    t = (now - s['snapAt'][i]) / RETRACT  # type: float
                    if t >= 1:
                        continue
                    left = (1 - t) * (1 - t)  # type: float
                    L = s['span'].get(i, self.__m_stretch) * 0.5 * left  # type: float
                    ux, uy = (gx / gap, gy / gap) if gap > 0.01 else (1.0, 0.0)
                    pen.setWidthF(0.9)
                    p.save()
                    p.setOpacity(p.opacity() * left)
                    p.setPen(pen)
                    p.drawLine(QPointF(ox, oy), QPointF(ox + ux * L, oy + uy * L))
                    p.drawLine(QPointF(tx, ty), QPointF(tx - ux * L, ty - uy * L))
                    p.restore()
        # Stub.
        p.save()
        p.setOpacity(p.opacity() * clamp01(s['fade']))
        p.translate(s['sx'], s['sy'])
        p.translate(hx, hy)
        p.rotate(th * 180.0 / pi)
        p.translate(-hx, -hy)
        sbg = self.__m_stubBackground if self.__m_stubBackground.isValid() else bg  # type: QColor
        p.fillPath(g['stub'], sbg)
        if callable(self.__m_renderStub):
            p.save()
            p.setClipPath(g['stub'])
            stubRect = QRectF(0, H - S, W, S) if up else QRectF(W - S, 0, S, H)  # type: QRectF
            self.__m_renderStub(p, stubRect, self.__m_used)
            p.restore()
        if self.__m_border:
            p.setPen(QPen(edge, self.__m_borderWidth))
            p.setBrush(Qt.NoBrush)
            p.drawPath(g['stubOutline'])
        p.restore()

    def paintEvent(self, event):
        """
        :param event: QPaintEvent
        :return:
        """
        if self.__m_geo is None:
            return
        t, src = self._planeTransform()
        if t is None:
            return
        W, H = self.__m_width, self.__m_height
        dpr = self.devicePixelRatioF()  # type: float
        img = QImage(int((W + 2 * MARGIN) * dpr), int((H + 2 * MARGIN) * dpr), QImage.Format_ARGB32_Premultiplied)
        img.setDevicePixelRatio(dpr)
        img.fill(Qt.transparent)
        ip = QPainter(img)  # type: QPainter
        ip.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing | QPainter.SmoothPixmapTransform, True)
        ip.translate(MARGIN, MARGIN)
        ip.setFont(self.font())
        self._paintPlane(ip)
        ip.end()
        p = QPainter(self)  # type: QPainter
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform, True)
        if not self.isEnabled():
            p.setOpacity(0.6)
        p.setTransform(t)
        p.drawImage(src, img)
        p.end()

    # ---------- Options ----------
    def getRenderContent(self):
        """
        :return: any
        """
        return self.__m_renderContent

    @pyqtSlot('QVariant')
    @pyqtSlot('QString')
    def setRenderContent(self, renderContent):
        """
        :param renderContent: any
        :return:
        """
        renderContent = renderContent  # type: any
        self.__m_renderContent = renderContent  # type: any
        self.update()

    def getRenderStub(self):
        """
        :return: any
        """
        return self.__m_renderStub

    @pyqtSlot('QVariant')
    @pyqtSlot('QString')
    def setRenderStub(self, renderStub):
        """
        :param renderStub: any
        :return:
        """
        renderStub = renderStub  # type: any
        self.__m_renderStub = renderStub  # type: any
        self.update()

    def getImage(self):
        """
        :return: any
        """
        return self.__m_image

    @pyqtSlot('QVariant')
    @pyqtSlot('QString')
    def setImage(self, image):
        """
        :param image: any
        :return:
        """
        image = image  # type: any
        self.__m_image = image  # type: any
        self._loadImage()

    def isScrim(self):
        """
        :return: bool
        """
        return self.__m_scrim

    @pyqtSlot(bool)
    @pyqtSlot(int)
    def setScrim(self, scrim):
        """
        :param scrim: bool
        :return:
        """
        scrim = bool(scrim)  # type: bool
        if scrim == self.__m_scrim:
            return
        self.__m_scrim = scrim  # type: bool
        self.update()

    def getImageRadius(self):
        """
        :return: int
        """
        return self.__m_imageRadius

    @pyqtSlot(int)
    def setImageRadius(self, imageRadius):
        """
        :param imageRadius: int
        :return:
        """
        imageRadius = max(0, int(imageRadius))  # type: int
        if imageRadius == self.__m_imageRadius:
            return
        self.__m_imageRadius = imageRadius  # type: int
        self.update()

    def getOrientation(self):
        """
        :return: TearTicketWidget.Orientation
        """
        return self.__m_orientation

    @pyqtSlot(Orientation)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setOrientation(self, orientation):
        """
        :param orientation: Orientation | int | str
        :return:
        """
        orientation = self._toOrientation(orientation)  # type: Orientation
        if orientation == self.__m_orientation:
            return
        self.__m_orientation = orientation  # type: Orientation
        self._rebuild()

    def getTicketWidth(self):
        """
        :return: int
        """
        return self.__m_width

    @pyqtSlot(int)
    def setTicketWidth(self, width):
        """
        :param width: int
        :return:
        """
        width = max(60, int(width))  # type: int
        if width == self.__m_width:
            return
        self.__m_width = width  # type: int
        self._rebuild()

    def getTicketHeight(self):
        """
        :return: int
        """
        return self.__m_height

    @pyqtSlot(int)
    def setTicketHeight(self, height):
        """
        :param height: int
        :return:
        """
        height = max(60, int(height))  # type: int
        if height == self.__m_height:
            return
        self.__m_height = height  # type: int
        self._rebuild()

    def getStubSize(self):
        """
        :return: int
        """
        return self.__m_stubSize

    @pyqtSlot(int)
    def setStubSize(self, stubSize):
        """
        :param stubSize: int
        :return:
        """
        stubSize = max(20, int(stubSize))  # type: int
        if stubSize == self.__m_stubSize:
            return
        self.__m_stubSize = stubSize  # type: int
        self._rebuild()

    def getRadius(self):
        """
        :return: int
        """
        return self.__m_radius

    @pyqtSlot(int)
    def setRadius(self, radius):
        """
        :param radius: int
        :return:
        """
        radius = max(0, int(radius))  # type: int
        if radius == self.__m_radius:
            return
        self.__m_radius = radius  # type: int
        self._rebuild()

    def getHoles(self):
        """
        :return: int
        """
        return self.__m_holes

    @pyqtSlot(int)
    def setHoles(self, holes):
        """
        :param holes: int
        :return:
        """
        holes = max(1, int(holes))  # type: int
        if holes == self.__m_holes:
            return
        self.__m_holes = holes  # type: int
        self._rebuild()

    def getHoleSize(self):
        """
        :return: float | int
        """
        return self.__m_holeSize

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setHoleSize(self, holeSize):
        """
        :param holeSize: float | int
        :return:
        """
        holeSize = float(holeSize)  # type: float
        if holeSize == self.__m_holeSize:
            return
        self.__m_holeSize = holeSize  # type: float
        self._rebuild()

    def getNotch(self):
        """
        :return: float | int
        """
        return self.__m_notch

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setNotch(self, notch):
        """
        :param notch: float | int
        :return:
        """
        notch = float(notch)  # type: float
        if notch == self.__m_notch:
            return
        self.__m_notch = notch  # type: float
        self._rebuild()

    def getRoughness(self):
        """
        :return: float | int
        """
        return self.__m_roughness

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setRoughness(self, roughness):
        """
        :param roughness: float | int
        :return:
        """
        roughness = float(roughness)  # type: float
        if roughness == self.__m_roughness:
            return
        self.__m_roughness = roughness  # type: float
        self._rebuild()

    def getTearAngle(self):
        """
        :return: float | int
        """
        return self.__m_tearAngle

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setTearAngle(self, tearAngle):
        """
        :param tearAngle: float | int
        :return:
        """
        tearAngle = float(tearAngle)  # type: float
        if tearAngle == self.__m_tearAngle:
            return
        self.__m_tearAngle = tearAngle  # type: float
        self.update()

    def getStretch(self):
        """
        :return: float | int
        """
        return self.__m_stretch

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setStretch(self, stretch):
        """
        :param stretch: float | int
        :return:
        """
        stretch = max(1.0, float(stretch))  # type: float
        if stretch == self.__m_stretch:
            return
        self.__m_stretch = stretch  # type: float
        self.update()

    def getResistance(self):
        """
        :return: float | int
        """
        return self.__m_resistance

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setResistance(self, resistance):
        """
        :param resistance: float | int
        :return:
        """
        resistance = float(resistance)  # type: float
        if resistance == self.__m_resistance:
            return
        self.__m_resistance = resistance  # type: float
        self.update()

    def getRotate(self):
        """
        :return: float | int
        """
        return self.__m_rotate

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setRotate(self, rotate):
        """
        :param rotate: float | int
        :return:
        """
        rotate = float(rotate)  # type: float
        if rotate == self.__m_rotate:
            return
        self.__m_rotate = rotate  # type: float
        self.update()

    def isTilt(self):
        """
        :return: bool
        """
        return self.__m_tilt

    @pyqtSlot(bool)
    @pyqtSlot(int)
    def setTilt(self, tilt):
        """
        :param tilt: bool
        :return:
        """
        tilt = bool(tilt)  # type: bool
        if tilt == self.__m_tilt:
            return
        self.__m_tilt = tilt  # type: bool
        self.update()

    def getTiltMax(self):
        """
        :return: float | int
        """
        return self.__m_tiltMax

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setTiltMax(self, tiltMax):
        """
        :param tiltMax: float | int
        :return:
        """
        tiltMax = float(tiltMax)  # type: float
        if tiltMax == self.__m_tiltMax:
            return
        self.__m_tiltMax = tiltMax  # type: float
        self.update()

    def getTiltReach(self):
        """
        :return: float | int
        """
        return self.__m_tiltReach

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setTiltReach(self, tiltReach):
        """
        :param tiltReach: float | int
        :return:
        """
        tiltReach = float(tiltReach)  # type: float
        if tiltReach == self.__m_tiltReach:
            return
        self.__m_tiltReach = tiltReach  # type: float
        self.update()

    def getParallax(self):
        """
        :return: float | int
        """
        return self.__m_parallax

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setParallax(self, parallax):
        """
        :param parallax: float | int
        :return:
        """
        parallax = float(parallax)  # type: float
        if parallax == self.__m_parallax:
            return
        self.__m_parallax = parallax  # type: float
        self.update()

    def getPerspective(self):
        """
        :return: float | int
        """
        return self.__m_perspective

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setPerspective(self, perspective):
        """
        :param perspective: float | int
        :return:
        """
        perspective = max(50.0, float(perspective))  # type: float
        if perspective == self.__m_perspective:
            return
        self.__m_perspective = perspective  # type: float
        self.update()

    def getBackground(self):
        """
        :return: QColor
        """
        return self.__m_background

    @pyqtSlot(QColor)
    @pyqtSlot(Qt.GlobalColor)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setBackground(self, background):
        """
        :param background: QColor | Qt.GlobalColor | int | str | QString
        :return:
        """
        background = background if isinstance(background, QColor) else QColor(background)  # type: QColor
        if background == self.__m_background:
            return
        self.__m_background = background  # type: QColor
        self.update()

    def getColor(self):
        """
        :return: QColor
        """
        return self.__m_color

    @pyqtSlot(QColor)
    @pyqtSlot(Qt.GlobalColor)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setColor(self, color):
        """
        :param color: QColor | Qt.GlobalColor | int | str | QString
        :return:
        """
        color = color if isinstance(color, QColor) else QColor(color)  # type: QColor
        if color == self.__m_color:
            return
        self.__m_color = color  # type: QColor
        self.update()

    def isBorder(self):
        """
        :return: bool
        """
        return self.__m_border

    @pyqtSlot(bool)
    @pyqtSlot(int)
    def setBorder(self, border):
        """
        :param border: bool
        :return:
        """
        border = bool(border)  # type: bool
        if border == self.__m_border:
            return
        self.__m_border = border  # type: bool
        self.update()

    def getBorderColor(self):
        """
        :return: QColor
        """
        return self.__m_borderColor

    @pyqtSlot(QColor)
    @pyqtSlot(Qt.GlobalColor)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setBorderColor(self, borderColor):
        """
        :param borderColor: QColor | Qt.GlobalColor | int | str | QString
        :return:
        """
        borderColor = borderColor if isinstance(borderColor, QColor) else QColor(borderColor)  # type: QColor
        if borderColor == self.__m_borderColor:
            return
        self.__m_borderColor = borderColor  # type: QColor
        self.update()

    def getBorderWidth(self):
        """
        :return: float | int
        """
        return self.__m_borderWidth

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setBorderWidth(self, borderWidth):
        """
        :param borderWidth: float | int
        :return:
        """
        borderWidth = float(borderWidth)  # type: float
        if borderWidth == self.__m_borderWidth:
            return
        self.__m_borderWidth = borderWidth  # type: float
        self.update()

    def getStubBackground(self):
        """
        :return: QColor
        """
        return self.__m_stubBackground

    @pyqtSlot(QColor)
    @pyqtSlot(Qt.GlobalColor)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setStubBackground(self, stubBackground):
        """
        :param stubBackground: QColor | Qt.GlobalColor | int | str | QString
        :return:
        """
        stubBackground = stubBackground if isinstance(stubBackground, QColor) else QColor(stubBackground)  # type: QColor
        if stubBackground == self.__m_stubBackground:
            return
        self.__m_stubBackground = stubBackground  # type: QColor
        self.update()

    def isRecenter(self):
        """
        :return: bool
        """
        return self.__m_recenter

    @pyqtSlot(bool)
    @pyqtSlot(int)
    def setRecenter(self, recenter):
        """
        :param recenter: bool
        :return:
        """
        recenter = bool(recenter)  # type: bool
        if recenter == self.__m_recenter:
            return
        self.__m_recenter = recenter  # type: bool
        self.update()

    def isDisabled(self):
        """
        :return: bool
        """
        return not self.isEnabled()

    def getAriaLabel(self):
        """
        :return: str | unicode | QString
        """
        return self.__m_ariaLabel

    @pyqtSlot('QString')
    @pyqtSlot(str)
    def setAriaLabel(self, ariaLabel):
        """
        :param ariaLabel: str | unicode | QString
        :return:
        """
        ariaLabel = '' if ariaLabel is None else u'{}'.format(ariaLabel)  # type: str
        if ariaLabel == self.__m_ariaLabel:
            return
        self.__m_ariaLabel = ariaLabel  # type: str
        self.setAccessibleName(self.__m_ariaLabel)

    # ---------- Properties ----------
    Q_ENUMS(Orientation)
    renderContent = pyqtProperty('QVariant', fget=getRenderContent, fset=setRenderContent)  # type: pyqtProperty
    renderStub = pyqtProperty('QVariant', fget=getRenderStub, fset=setRenderStub)  # type: pyqtProperty
    image = pyqtProperty('QVariant', fget=getImage, fset=setImage)  # type: pyqtProperty
    scrim = pyqtProperty(bool, fget=isScrim, fset=setScrim)  # type: pyqtProperty
    imageRadius = pyqtProperty(int, fget=getImageRadius, fset=setImageRadius)  # type: pyqtProperty
    orientation = pyqtProperty(Orientation, fget=getOrientation, fset=setOrientation)  # type: pyqtProperty
    ticketWidth = pyqtProperty(int, fget=getTicketWidth, fset=setTicketWidth)  # type: pyqtProperty
    ticketHeight = pyqtProperty(int, fget=getTicketHeight, fset=setTicketHeight)  # type: pyqtProperty
    stubSize = pyqtProperty(int, fget=getStubSize, fset=setStubSize)  # type: pyqtProperty
    radius = pyqtProperty(int, fget=getRadius, fset=setRadius)  # type: pyqtProperty
    holes = pyqtProperty(int, fget=getHoles, fset=setHoles)  # type: pyqtProperty
    holeSize = pyqtProperty(float, fget=getHoleSize, fset=setHoleSize)  # type: pyqtProperty
    notch = pyqtProperty(float, fget=getNotch, fset=setNotch)  # type: pyqtProperty
    roughness = pyqtProperty(float, fget=getRoughness, fset=setRoughness)  # type: pyqtProperty
    tearAngle = pyqtProperty(float, fget=getTearAngle, fset=setTearAngle)  # type: pyqtProperty
    stretch = pyqtProperty(float, fget=getStretch, fset=setStretch)  # type: pyqtProperty
    resistance = pyqtProperty(float, fget=getResistance, fset=setResistance)  # type: pyqtProperty
    rotate = pyqtProperty(float, fget=getRotate, fset=setRotate)  # type: pyqtProperty
    tilt = pyqtProperty(bool, fget=isTilt, fset=setTilt)  # type: pyqtProperty
    tiltMax = pyqtProperty(float, fget=getTiltMax, fset=setTiltMax)  # type: pyqtProperty
    tiltReach = pyqtProperty(float, fget=getTiltReach, fset=setTiltReach)  # type: pyqtProperty
    parallax = pyqtProperty(float, fget=getParallax, fset=setParallax)  # type: pyqtProperty
    perspective = pyqtProperty(float, fget=getPerspective, fset=setPerspective)  # type: pyqtProperty
    background = pyqtProperty(QColor, fget=getBackground, fset=setBackground)  # type: pyqtProperty
    color = pyqtProperty(QColor, fget=getColor, fset=setColor)  # type: pyqtProperty
    border = pyqtProperty(bool, fget=isBorder, fset=setBorder)  # type: pyqtProperty
    borderColor = pyqtProperty(QColor, fget=getBorderColor, fset=setBorderColor)  # type: pyqtProperty
    borderWidth = pyqtProperty(float, fget=getBorderWidth, fset=setBorderWidth)  # type: pyqtProperty
    stubBackground = pyqtProperty(QColor, fget=getStubBackground, fset=setStubBackground)  # type: pyqtProperty
    recenter = pyqtProperty(bool, fget=isRecenter, fset=setRecenter)  # type: pyqtProperty
    disabled = pyqtProperty(bool, fget=isDisabled, fset=QWidget.setDisabled)  # type: pyqtProperty
    ariaLabel = pyqtProperty('QString', fget=getAriaLabel, fset=setAriaLabel)  # type: pyqtProperty
