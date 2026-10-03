# -*- coding: utf-8 -*-
"""
BellToggleWidget: a "notify me" pill toggle, ported from React Bits "BellToggle" (Micro).
- Press: the bell swings with decaying keyframed passes (cubic-bezier(0.77, 0, 0.175, 1) per pass),
  sound waves pulse left / right, the colors crossfade and the pill width springs between the two
  labels (the widget reserves the longer one, so neighbours never shift).
- A red badge shows the unread count while on; a count increase gives the bell a small wobble.
- Optional drawn clapper bell, press scale, hover tint, keyboard toggle (Space / Enter, no motion).
"""
from ManyQt.QtCore import Qt, QRectF, QPointF, QSize, QEvent, pyqtSignal, pyqtSlot, pyqtProperty, Q_ENUMS, QTimer, \
    QEasingCurve, QElapsedTimer, QByteArray
from ManyQt.QtGui import QPainter, QColor, QPen, QPainterPath, QFont, QIcon, QFontMetricsF
from ManyQt.QtSvg import QSvgRenderer
from ManyQt.QtWidgets import QWidget
from math import sqrt, exp, cos, sin, tan, ceil, pi, atan2, radians
from re import match, findall
from enum import IntEnum
from os import environ

SPRING_UI = (0.3, 0.0)  # type: tuple
SEG_EASE = (0.77, 0.0, 0.175, 1.0)  # type: tuple
WARP = 0.6  # type: float
SIZES = {0: (36, 12.5, 14, 15, 8), 1: (44, 13.5, 16, 19, 9), 2: (52, 15.0, 18, 23, 10)}  # type: dict
WOBBLE = (0.4, 3, 420)  # type: tuple
BELL_BODY = 'M6 16.5V10a6 6 0 0 1 12 0v6.5l1.6 2.3H4.4L6 16.5z'  # type: str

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


def bezierEasing(x1, y1, x2, y2):
    """
    CSS cubic-bezier(x1, y1, x2, y2) as a QEasingCurve.
    :param x1: float | int
    :param y1: float | int
    :param x2: float | int
    :param y2: float | int
    :return: QEasingCurve
    """
    curve = QEasingCurve(QEasingCurve.BezierSpline)  # type: QEasingCurve
    curve.addCubicBezierSegment(QPointF(x1, y1), QPointF(x2, y2), QPointF(1.0, 1.0))
    return curve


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


class MotionClock(object):
    """
    Frame loop shared by a widget's motion values: a parented 16 ms QTimer that steps every
    registered MotionValue, calls an optional onFrame(now, dt) -> bool (True keeps it running),
    repaints the widget and stops itself when everything is idle.
    """

    def __init__(self, widget, onFrame=None):
        """
        :param widget: QWidget
        :param onFrame: callable | None
        """
        self.widget = widget  # type: QWidget
        self.values = []  # type: list
        self.onFrame = onFrame  # type: callable | None
        self.clock = QElapsedTimer()  # type: QElapsedTimer
        self.clock.start()
        self.last = 0.0  # type: float
        self.timer = QTimer(widget)  # type: QTimer
        self.timer.timeout.connect(self.tick)

    def now(self):
        """
        :return: (float | int) seconds since creation.
        """
        return self.clock.elapsed() / 1000.0

    def add(self, *values):
        """
        :param values: MotionValue
        :return: (MotionValue) the first value, for chaining.
        """
        self.values.extend(values)
        return values[0] if values else None

    def remove(self, *values):
        """
        :param values: MotionValue
        :return:
        """
        for v in values:
            if v in self.values:
                self.values.remove(v)

    def kick(self):
        """
        Make sure the loop runs (call after starting any animation).
        :return:
        """
        if not self.timer.isActive():
            self.last = self.now()  # type: float
            self.timer.start(16)
        self.widget.update()

    def stop(self):
        """
        :return:
        """
        self.timer.stop()

    def tick(self):
        """
        :return:
        """
        now = self.now()  # type: float
        dt = now - self.last  # type: float
        self.last = now  # type: float
        busy = False  # type: bool
        for v in list(self.values):
            if v.step(now, dt):
                busy = True
        if callable(self.onFrame) and self.onFrame(now, dt):
            busy = True
        if not busy:
            self.timer.stop()
        self.widget.update()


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
    :return:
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
    _, cmd = 0, 'M'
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


def drawIcon(painter, rect, name, color, strokeWidth=None, fill=False):
    """
    Draw a Hugeicons icon (24x24 viewBox) into rect, recoloured (currentColor -> color).
    :param painter: QPainter
    :param rect: QRectF
    :param name: (str | unicode | QString) key of ICONS.
    :param color: QColor
    :param strokeWidth: (float | None) overrides the icon stroke width (viewBox units).
    :param fill: (bool) fill paths with the color too (HugeiconsIcon fill="currentColor").
    :return:
    """
    els = ICONS.get(name)  # type: list | None
    if not els:
        return
    key = (name, color.rgba(), strokeWidth, fill)  # type: tuple
    renderer = _ICON_CACHE.get(key)  # type: QSvgRenderer | None
    if renderer is None:
        hexc = color.name()  # type: str
        parts = []  # type: list[str]
        for tag, attrs in els:
            a = []  # type: list[str]
            for k, v in attrs.items():
                k2 = {'strokeLinecap': 'stroke-linecap', 'strokeLinejoin': 'stroke-linejoin',
                      'strokeWidth': 'stroke-width', 'fillRule': 'fill-rule', 'clipRule': 'clip-rule'}.get(k, k)
                if k == 'strokeWidth' and strokeWidth is not None:
                    v = '{}'.format(strokeWidth)
                if v == 'currentColor':
                    v = hexc
                a.append('{}="{}"'.format(k2, v))
            if tag == 'path' and 'fill' not in attrs:
                a.append('fill="{}"'.format(hexc if fill else 'none'))
            parts.append('<{} {}/>'.format(tag, ' '.join(a)))
        svg = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
               'stroke-opacity="{0}" fill-opacity="{0}">{1}</svg>').format(color.alphaF(), ''.join(parts))
        renderer = QSvgRenderer(QByteArray(svg.encode('utf-8')))  # type: QSvgRenderer
        if len(_ICON_CACHE) > 256:
            _ICON_CACHE.clear()
        _ICON_CACHE[key] = renderer
    renderer.render(painter, QRectF(rect))


ICONS = {
    "Notification03Icon": [["path", {"d": "M20 18.5011L18.349 7.93407C17.8603 4.80601 15.166 2.5 12 2.5C8.83398 2.5 6.13971 4.80601 5.65098 7.93407L4 18.5011", "stroke": "currentColor", "strokeLinecap": "round", "strokeLinejoin": "round", "strokeWidth": "1.5"}],
    ["path", {"d": "M20 18.5C20 16.8431 16.4183 15.5 12 15.5C7.58172 15.5 4 16.8431 4 18.5C4 20.1569 7.58172 21.5 12 21.5C16.4183 21.5 20 20.1569 20 18.5Z", "stroke": "currentColor", "strokeLinecap": "round", "strokeLinejoin": "round", "strokeWidth": "1.5"}],
    ["path", {"d": "M13 18.5H11", "stroke": "currentColor", "strokeLinecap": "round", "strokeLinejoin": "round", "strokeWidth": "1.5"}]]}  # type: dict
_ICON_CACHE = {}  # type: dict


def passOffset(k, passes):
    """
    :param k: int
    :param passes: int
    :return: float | int
    """
    return 1.0 - pow(1.0 - (k + 2.0 / 3.0) / (passes + 1.0), WARP)


def ringKeyframes(start, amplitude, passes, decay):
    """
    :param start: (float | int) live angle, degrees.
    :param amplitude: float | int
    :param passes: int
    :param decay: float | int
    :return: (tuple) (angles, offsets)
    """
    keys = [start]  # type: list
    times = [0.0]  # type: list
    for k in range(passes):
        keys.append(amplitude * pow(1.0 - k / float(passes), decay) * (1 if k % 2 else -1))
        times.append(passOffset(k, passes))
    keys.append(0.0)
    times.append(1.0)
    return keys, times


def lerpColor(a, b, t):
    """
    :param a: QColor
    :param b: QColor
    :param t: float | int
    :return: QColor
    """
    return mixColor(b, a, t)


class BellToggleWidget(QWidget):
    """
    BellToggleWidget class.
    """

    class Size(IntEnum):
        """
        Size enumeration class.
        """
        Sm = 0  # type: int
        Md = 1  # type: int
        Lg = 2  # type: int

    Sm = Size.Sm  # type: int
    Md = Size.Md  # type: int
    Lg = Size.Lg  # type: int

    toggled = pyqtSignal(bool)  # type: pyqtSignal

    def __init__(self, *args, **kwargs):
        """
        :param offLabel: (str | unicode | QString) face at rest.
        :param onLabel: (str | unicode | QString) face after the press.
        :param icon: (any) QIcon | QPixmap | str | None, replaces the bell glyph.
        :param label: (any) str | None, accessible name (defaults to offLabel).
        :param color: QColor | Qt.GlobalColor | int | str | QString
        :param background: QColor | Qt.GlobalColor | int | str | QString
        :param onColor: QColor | Qt.GlobalColor | int | str | QString
        :param onBackground: QColor | Qt.GlobalColor | int | str | QString
        :param size: Size | int | str
        :param radius: int
        :param ringAmplitude: (float | int) degrees.
        :param ringPasses: int
        :param ringDecay: float | int
        :param ringDuration: (int) ms.
        :param ringPivot: (float | int) % from the top of the glyph.
        :param crossfadeMs: int
        :param revealBounce: float | int
        :param count: int
        :param badge: bool
        :param badgeColor: QColor | Qt.GlobalColor | int | str | QString
        :param badgeTextColor: QColor | Qt.GlobalColor | int | str | QString
        :param waves: bool
        :param clapper: bool
        :param pressed: (bool) on / off state.
        :param disabled: bool
        :param toggled: callable | None (alias: onChange)
        :param defaultPressed: bool
        :param args: any
        :param kwargs: any
        """
        offLabel = kwargs.pop('offLabel', 'Notify me')  # type: str
        onLabel = kwargs.pop('onLabel', "You'll be notified")  # type: str
        icon = kwargs.pop('icon', None)  # type: any
        label = kwargs.pop('label', None)  # type: any
        color = kwargs.pop('color', '#f5f5f5')  # type: QColor
        background = kwargs.pop('background', '#27272a')  # type: QColor
        onColor = kwargs.pop('onColor', '#18181b')  # type: QColor
        onBackground = kwargs.pop('onBackground', '#f5f5f5')  # type: QColor
        size = kwargs.pop('size', 'md')  # type: Size
        radius = kwargs.pop('radius', 22)  # type: int
        ringAmplitude = kwargs.pop('ringAmplitude', 17)  # type: float
        ringPasses = kwargs.pop('ringPasses', 5)  # type: int
        ringDecay = kwargs.pop('ringDecay', 1)  # type: float
        ringDuration = kwargs.pop('ringDuration', 820)  # type: int
        ringPivot = kwargs.pop('ringPivot', 16)  # type: float
        crossfadeMs = kwargs.pop('crossfadeMs', 200)  # type: int
        revealBounce = kwargs.pop('revealBounce', 0)  # type: float
        count = kwargs.pop('count', 0)  # type: int
        badge = kwargs.pop('badge', True)  # type: bool
        badgeColor = kwargs.pop('badgeColor', '#ef4444')  # type: QColor
        badgeTextColor = kwargs.pop('badgeTextColor', '#ffffff')  # type: QColor
        waves = kwargs.pop('waves', True)  # type: bool
        clapper = kwargs.pop('clapper', False)  # type: bool
        pressed = kwargs.pop('pressed', False)  # type: bool
        disabled = kwargs.pop('disabled', False)  # type: bool
        defaultPressed = kwargs.pop('defaultPressed', False)  # type: bool
        toggled = kwargs.pop('toggled', kwargs.pop('onChange', None))  # type: callable | None
        super(BellToggleWidget, self).__init__(*args, **kwargs)
        # Options.
        self.__m_offLabel = '' if offLabel is None else u'{}'.format(offLabel)  # type: str
        self.__m_onLabel = '' if onLabel is None else u'{}'.format(onLabel)  # type: str
        self.__m_icon = icon if (icon is None or isinstance(icon, QIcon)) else QIcon(icon)  # type: any
        self.__m_label = label  # type: any
        self.__m_color = color if isinstance(color, QColor) else QColor(color)  # type: QColor
        self.__m_background = background if isinstance(background, QColor) else QColor(background)  # type: QColor
        self.__m_onColor = onColor if isinstance(onColor, QColor) else QColor(onColor)  # type: QColor
        self.__m_onBackground = onBackground if isinstance(onBackground, QColor) else QColor(onBackground)  # type: QColor
        self.__m_size = self._toSize(size)  # type: Size
        self.__m_radius = max(0, int(radius))  # type: int
        self.__m_ringAmplitude = float(ringAmplitude)  # type: float
        self.__m_ringPasses = max(1, int(ringPasses))  # type: int
        self.__m_ringDecay = float(ringDecay)  # type: float
        self.__m_ringDuration = max(1, int(ringDuration))  # type: int
        self.__m_ringPivot = float(ringPivot)  # type: float
        self.__m_crossfadeMs = max(0, int(crossfadeMs))  # type: int
        self.__m_revealBounce = float(revealBounce)  # type: float
        self.__m_count = max(0, int(count))  # type: int
        self.__m_badge = bool(badge)  # type: bool
        self.__m_badgeColor = badgeColor if isinstance(badgeColor, QColor) else QColor(badgeColor)  # type: QColor
        self.__m_badgeTextColor = badgeTextColor if isinstance(badgeTextColor, QColor) else QColor(badgeTextColor)  # type: QColor
        self.__m_waves = bool(waves)  # type: bool
        self.__m_clapper = bool(clapper)  # type: bool
        self.__m_pressed = bool(pressed)  # type: bool
        if callable(toggled):
            self.toggled.connect(toggled)
        if defaultPressed:
            self.__m_pressed = True  # type: bool
        self.__m_reduce = prefersReducedMotionEnv()  # type: bool
        self.__m_dirty = True  # type: bool
        self.__m_geom = {}  # type: dict
        self.__m_hovered = False  # type: bool
        self.__m_down = False  # type: bool
        self.__m_prevCount = self.__m_count  # type: int
        self.__m_segEase = bezierEasing(*SEG_EASE)  # type: QEasingCurve
        self.__m_easeOut = bezierEasing(0.23, 1.0, 0.32, 1.0)  # type: QEasingCurve
        self.__m_ease = bezierEasing(0.25, 0.1, 0.25, 1.0)  # type: QEasingCurve
        self.__m_back = bezierEasing(0.34, 1.56, 0.64, 1.0)  # type: QEasingCurve
        self.__m_waveEase = bezierEasing(0.0, 0.0, 0.58, 1.0)  # type: QEasingCurve
        self.__m_motion = MotionClock(self, self._frame)  # type: MotionClock
        on = 1.0 if self.__m_pressed else 0.0  # type: float
        self.__m_t = self.__m_motion.add(MotionValue(on))  # type: MotionValue
        self.__m_fade = self.__m_motion.add(MotionValue(on))  # type: MotionValue
        self.__m_hover = self.__m_motion.add(MotionValue(0.0))  # type: MotionValue
        self.__m_press = self.__m_motion.add(MotionValue(1.0))  # type: MotionValue
        self.__m_angle = self.__m_motion.add(MotionValue(0.0))  # type: MotionValue
        self.__m_clapAngle = self.__m_motion.add(MotionValue(0.0))  # type: MotionValue
        show = 1.0 if self._badgeVisible() else 0.0  # type: float
        self.__m_badgeT = self.__m_motion.add(MotionValue(show))  # type: MotionValue
        self.__m_badgeO = self.__m_motion.add(MotionValue(show))  # type: MotionValue
        self.__m_digit = self.__m_motion.add(MotionValue(1.0))  # type: MotionValue
        self.__m_waveAnims = []  # type: list
        self.setFocusPolicy(Qt.StrongFocus)
        self.setCursor(Qt.PointingHandCursor)
        self.setMouseTracking(True)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAccessibleName(self.__m_label or self.__m_offLabel)
        self.setDisabled(bool(disabled))

    @staticmethod
    def _toSize(value):
        """
        :param value: Size | int | str
        :return: BellToggleWidget.Size
        """
        if hasattr(value, 'encode'):
            return {'sm': BellToggleWidget.Size.Sm, 'md': BellToggleWidget.Size.Md, 'lg': BellToggleWidget.Size.Lg}.get(value.strip().lower(), BellToggleWidget.Size.Sm)
        return BellToggleWidget.Size(int(value))

    # ---------- Helpers ----------
    def _relayout(self):
        """
        :return:
        """
        self.__m_dirty = True  # type: bool
        self.updateGeometry()
        self.update()

    def _ensureGeom(self):
        """
        Measure both labels (the pill reserves the longer one).
        :return: dict
        """
        if self.__m_dirty:
            h, fs, iconSize, px, gap = SIZES[int(self.__m_size)]
            font = pxFont(self, fs, QFont.Weight(500), 0.01)  # type: QFont
            wOff = textWidth(font, self.__m_offLabel)  # type: float
            wOn = textWidth(font, self.__m_onLabel)  # type: float
            self.__m_geom = dict(h=h, fs=fs, icon=iconSize, px=px, gap=gap, font=font, wOff=wOff, wOn=wOn,
                                 full=px * 2 + iconSize + gap + max(wOff, wOn))  # type: dict
            self.__m_dirty = False  # type: bool
        return self.__m_geom

    def _origin(self):
        """
        :return: (QPointF) top-left of the pill, centred in the widget.
        """
        g = self._ensureGeom()  # type: dict
        return QPointF((self.width() - g['full']) / 2.0, (self.height() - g['h']) / 2.0)

    def _visibleWidth(self):
        """
        :return: float | int
        """
        g = self._ensureGeom()  # type: dict
        a, b, v = g['wOff'], g['wOn'], self.__m_t.get()
        clip = max(a, b) - (a + (b - a) * v)  # type: float
        return max(0.0, g['full'] - clip)

    def _hit(self, pos):
        """
        :param pos: QPointF
        :return: bool
        """
        o = self._origin()  # type: QPointF
        g = self._ensureGeom()  # type: dict
        return QRectF(o.x(), o.y(), self._visibleWidth(), g['h']).contains(pos)

    def _badgeVisible(self):
        """
        :return: bool
        """
        return self.__m_badge and self.__m_pressed and self.__m_count > 0

    def _crossfade(self):
        """
        :return: float | int
        """
        return self.__m_crossfadeMs / 1000.0

    def _applyOn(self, pointer):
        """
        React useLayoutEffect on [on]: spring the width on pointer input, jump otherwise.
        :param pointer: bool
        :return:
        """
        now = self.__m_motion.now()  # type: float
        on = 1.0 if self.__m_pressed else 0.0  # type: float
        animate = pointer and not self.__m_reduce  # type: bool
        if animate:
            self.__m_t.springTo(on, now, SPRING_UI[0], self.__m_revealBounce)
        else:
            self.__m_t.jump(on)
        self.__m_fade.tweenTo(on, now, self._crossfade(), self.__m_ease)
        if self.__m_pressed and animate:
            self._swing(self.__m_ringAmplitude, self.__m_ringPasses, self.__m_ringDuration)
        self._updateBadge()
        self.__m_motion.kick()

    def _updateBadge(self):
        """
        :return:
        """
        now = self.__m_motion.now()  # type: float
        if self._badgeVisible():
            if self.__m_badgeT.target != 1.0:
                self.__m_badgeT.tweenTo(1.0, now, 0.28, self.__m_back)
                self.__m_badgeO.tweenTo(1.0, now, 0.12, self.__m_ease)
        elif self.__m_badgeT.target != 0.0:
            self.__m_badgeT.tweenTo(0.0, now, 0.18, self.__m_easeOut)
            self.__m_badgeO.tweenTo(0.0, now, 0.14, self.__m_ease)
        self.__m_motion.kick()

    def _countChanged(self):
        """
        :return:
        """
        was = self.__m_prevCount  # type: int
        self.__m_prevCount = self.__m_count  # type: int
        self.__m_digit.jump(0.0)
        self.__m_digit.tweenTo(1.0, self.__m_motion.now(), 0.2, self.__m_easeOut)
        if self.__m_count > was and self.__m_pressed and not self.__m_reduce:
            self._swing(self.__m_ringAmplitude * WOBBLE[0], WOBBLE[1], WOBBLE[2])
        self._updateBadge()

    def _swing(self, amplitude, passes, duration):
        """
        :param amplitude: (float | int) degrees.
        :param passes: int
        :param duration: (int) ms.
        :return:
        """
        now = self.__m_motion.now()  # type: float
        d = duration / 1000.0  # type: float
        keys, times = ringKeyframes(self.__m_angle.get(), amplitude, passes, self.__m_ringDecay)
        self.__m_angle.keyframesTo(keys, now, d, self.__m_segEase, times=times)
        if self.__m_clapper:
            keys, times = ringKeyframes(self.__m_clapAngle.get(), amplitude * 1.6, passes, self.__m_ringDecay)
            self.__m_clapAngle.keyframesTo(keys, now, d, self.__m_segEase, 0.07, times=times)
        if self.__m_waves:
            for k in range(passes):
                self.__m_waveAnims.append(dict(right=bool(k % 2), start=now + passOffset(k, passes) * d,
                                               strength=pow(1.0 - k / float(passes), self.__m_ringDecay)))
        self.__m_motion.kick()

    def _frame(self, now, dt):
        """
        :param now: float | int
        :param dt: float | int
        :return: (bool) True while sound waves are playing.
        """
        self.__m_waveAnims = [w for w in self.__m_waveAnims if now < w['start'] + 0.38]
        return bool(self.__m_waveAnims)

    def _toggle(self, pointer):
        """
        :param pointer: bool
        :return:
        """
        self.__m_pressed = not self.__m_pressed  # type: bool
        self._applyOn(pointer)
        self.toggled.emit(self.__m_pressed)

    def _setDown(self, down):
        """
        :param down: bool
        :return:
        """
        if down == self.__m_down:
            return
        self.__m_down = down  # type: bool
        self.__m_press.tweenTo(0.97 if down and not self.__m_reduce else 1.0, self.__m_motion.now(), 0.16,
                               self.__m_easeOut)
        self.__m_motion.kick()

    def _setHovered(self, hovered):
        """
        :param hovered: bool
        :return:
        """
        if hovered == self.__m_hovered:
            return
        self.__m_hovered = hovered  # type: bool
        self.__m_hover.tweenTo(1.0 if hovered else 0.0, self.__m_motion.now(), self._crossfade(), self.__m_ease)
        self.__m_motion.kick()

    # ---------- Public API ----------
    @pyqtSlot()
    def toggle(self):
        """
        Toggle with the pointer animation.
        :return:
        """
        self._toggle(True)

    @pyqtSlot()
    def ring(self):
        """
        Swing the bell once.
        :return:
        """
        self._swing(self.__m_ringAmplitude, self.__m_ringPasses, self.__m_ringDuration)

    # ---------- Qt overrides ----------
    def sizeHint(self):
        """
        :return: QSize
        """
        g = self._ensureGeom()  # type: dict
        return QSize(int(g['full'] + 0.999) + 2, g['h'] + 2)

    def minimumSizeHint(self):
        """
        :return: QSize
        """
        return self.sizeHint()

    def changeEvent(self, event):
        """
        :param event: QEvent
        :return:
        """
        super(BellToggleWidget, self).changeEvent(event)
        if event.type() in (QEvent.FontChange, QEvent.EnabledChange):
            if not self.isEnabled():
                self._setHovered(False)
                self._setDown(False)
            self._relayout()

    def mouseMoveEvent(self, e):
        """
        :param e: QMouseEvent
        :return:
        """
        self._setHovered(self._hit(e.localPos()))
        super(BellToggleWidget, self).mouseMoveEvent(e)

    def leaveEvent(self, e):
        """
        :param e: QEvent
        :return:
        """
        self._setHovered(False)
        self._setDown(False)
        super(BellToggleWidget, self).leaveEvent(e)

    def mousePressEvent(self, e):
        """
        :param e: QMouseEvent
        :return:
        """
        if e.button() == Qt.LeftButton and self._hit(e.localPos()):
            self._setDown(True)
            e.accept()
            return
        super(BellToggleWidget, self).mousePressEvent(e)

    def mouseReleaseEvent(self, e):
        """
        :param e: QMouseEvent
        :return:
        """
        if e.button() == Qt.LeftButton and self.__m_down:
            self._setDown(False)
            if self._hit(e.localPos()):
                self._toggle(True)
            e.accept()
            return
        super(BellToggleWidget, self).mouseReleaseEvent(e)

    def keyPressEvent(self, e):
        """
        :param e: QKeyEvent
        :return:
        """
        if e.key() in (Qt.Key_Space, Qt.Key_Return, Qt.Key_Enter) and not e.isAutoRepeat():
            self._toggle(False)
            e.accept()
            return
        super(BellToggleWidget, self).keyPressEvent(e)

    # ---------- Painting ----------
    def _paintGlyph(self, p, box, fg):
        """
        :param p: QPainter
        :param box: (QRectF) icon box.
        :param fg: QColor
        :return:
        """
        pivot = QPointF(box.center().x(), box.top() + box.height() * self.__m_ringPivot / 100.0)  # type: QPointF
        s = box.width() / 24.0  # type: float
        p.save()
        p.translate(pivot)
        p.rotate(self.__m_angle.get())
        p.translate(-pivot)
        if self.__m_clapper:
            pen = QPen(fg, 2.0 * s)  # type: QPen
            pen.setCapStyle(Qt.RoundCap)
            pen.setJoinStyle(Qt.RoundJoin)
            p.setPen(pen)
            p.setBrush(Qt.NoBrush)
            p.translate(box.topLeft())
            p.scale(s, s)
            pen.setWidthF(2.0)
            p.setPen(pen)
            p.drawPath(svgPath(BELL_BODY))
            p.drawLine(QPointF(12, 2.5), QPointF(12, 4))
        elif self.__m_icon is not None:
            p.drawPixmap(box.toRect(), self.__m_icon.pixmap(int(box.width()), int(box.height())))
        else:
            drawIcon(p, box, 'Notification03Icon', fg, 2)
        p.restore()
        if self.__m_clapper:
            p.save()
            p.translate(pivot)
            p.rotate(self.__m_clapAngle.get())
            p.translate(-pivot)
            p.setPen(Qt.NoPen)
            p.setBrush(fg)
            p.drawEllipse(QPointF(box.left() + 12 * s, box.top() + 20.4 * s), 1.7 * s, 1.7 * s)
            p.restore()

    def _paintWaves(self, p, box, fg):
        """
        :param p: QPainter
        :param box: (QRectF) icon box.
        :param fg: QColor
        :return:
        """
        now = self.__m_motion.now()  # type: float
        latest = {}  # type: dict
        for w in self.__m_waveAnims:
            if w['start'] <= now < w['start'] + 0.38:
                latest[w['right']] = w
        for right, w in latest.items():
            e = self.__m_waveEase.valueForProgress((now - w['start']) / 0.38)  # type: float
            opacity = (0.9 * w['strength'] * e / 0.3) if e < 0.3 else 0.9 * w['strength'] * (1.0 - (e - 0.3) / 0.7)
            scale = 0.55 + 0.7 * e  # type: float
            x = box.right() - 2.0 if right else box.left() + 2.0 - 14.0  # type: float
            y = box.top() - 3.0  # type: float
            origin = QPointF(x if right else x + 14.0, y + 14.0)  # type: QPointF
            p.save()
            p.setOpacity(p.opacity() * max(0.0, opacity))
            p.translate(origin)
            p.scale(scale, scale)
            p.translate(-origin)
            p.translate(x, y)
            pen = QPen(fg, 1.6)  # type: QPen
            pen.setCapStyle(Qt.RoundCap)
            p.setPen(pen)
            p.setBrush(Qt.NoBrush)
            if right:
                p.drawPath(svgPath('M0 8a6 6 0 0 1 6 6 M0 4a10 10 0 0 1 10 10'))
            else:
                p.drawPath(svgPath('M14 8a6 6 0 0 0-6 6 M14 4A10 10 0 0 0 4 14'))
            p.restore()

    def _paintBadge(self, p, box):
        """
        :param p: QPainter
        :param box: (QRectF) icon box.
        :return:
        """
        o = self.__m_badgeO.get()  # type: float
        if not self.__m_badge or o <= 0.0:
            return
        t = self.__m_badgeT.get()  # type: float
        font = pxFont(self, 9.5, QFont.DemiBold)  # type: QFont
        text = '9+' if self.__m_count > 9 else '{}'.format(self.__m_count)  # type: str
        w = max(14.0, textWidth(font, text) + 6.0)  # type: float
        rect = QRectF(box.right() + 7.0 - w, box.top() - 6.0, w, 14.0)  # type: QRectF
        c = rect.center()  # type: QPointF
        p.save()
        p.setOpacity(p.opacity() * clamp01(o))
        p.translate(c)
        if not self.__m_reduce:
            p.translate(0.0, (1.0 - t) * 5.0)
            sc = 0.6 + 0.4 * t  # type: float
            p.scale(sc, sc)
        p.translate(-c)
        path = QPainterPath()  # type: QPainterPath
        path.addRoundedRect(rect, 7.0, 7.0)
        p.fillPath(path, self.__m_badgeColor)
        d = self.__m_digit.get()  # type: float
        p.setOpacity(p.opacity() * clamp01(d))
        p.setFont(font)
        p.setPen(self.__m_badgeTextColor)
        dy = 0.0 if self.__m_reduce else (1.0 - d) * 5.0  # type: float
        p.drawText(rect.translated(0.0, dy), Qt.AlignCenter, text)
        p.restore()

    def paintEvent(self, event):
        """
        :param event: QPaintEvent
        :return:
        """
        g = self._ensureGeom()  # type: dict
        p = QPainter(self)  # type: QPainter
        p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing | QPainter.SmoothPixmapTransform, True)
        if not self.isEnabled():
            p.setOpacity(0.55)
        o = self._origin()  # type: QPointF
        h = float(g['h'])  # type: float
        full = QRectF(o.x(), o.y(), g['full'], h)  # type: QRectF
        sc = self.__m_press.get() if self.isEnabled() else 1.0  # type: float
        p.translate(full.center())
        p.scale(sc, sc)
        p.translate(-full.center())
        fade = clamp01(self.__m_fade.get())  # type: float
        hv = clamp01(self.__m_hover.get()) * 0.06 if self.isEnabled() else 0.0  # type: float
        offBg = mixColor(self.__m_color, self.__m_background, hv)  # type: QColor
        onBg = mixColor(self.__m_onColor, self.__m_onBackground, hv)  # type: QColor
        bg = lerpColor(offBg, onBg, fade)  # type: QColor
        fg = lerpColor(self.__m_color, self.__m_onColor, fade)  # type: QColor
        clip = QPainterPath()  # type: QPainterPath
        r = min(float(self.__m_radius), h / 2.0)  # type: float
        clip.addRoundedRect(QRectF(o.x(), o.y(), self._visibleWidth(), h), r, r)
        p.setClipPath(clip)
        p.fillPath(clip, bg)
        box = QRectF(o.x() + g['px'], o.y() + (h - g['icon']) / 2.0, g['icon'], g['icon'])  # type: QRectF
        self._paintGlyph(p, box, fg)
        self._paintWaves(p, box, fg)
        self._paintBadge(p, box)
        p.setFont(g['font'])
        tx = box.right() + g['gap']  # type: float
        base = p.opacity()  # type: float
        for text, alpha in ((self.__m_offLabel, 1.0 - fade), (self.__m_onLabel, fade)):
            if alpha <= 0.0:
                continue
            p.setOpacity(base * alpha)
            p.setPen(fg)
            p.drawText(QRectF(tx, o.y() + (h - 18.0) / 2.0, max(g['wOff'], g['wOn']) + 4, 18.0),
                       Qt.AlignLeft | Qt.AlignVCenter, text)
        p.end()

    # ---------- Options ----------
    def getOffLabel(self):
        """
        :return: str | unicode | QString
        """
        return self.__m_offLabel

    @pyqtSlot('QString')
    @pyqtSlot(str)
    def setOffLabel(self, offLabel):
        """
        :param offLabel: str | unicode | QString
        :return:
        """
        offLabel = '' if offLabel is None else u'{}'.format(offLabel)  # type: str
        if offLabel == self.__m_offLabel:
            return
        self.__m_offLabel = offLabel  # type: str
        self._relayout()

    def getOnLabel(self):
        """
        :return: str | unicode | QString
        """
        return self.__m_onLabel

    @pyqtSlot('QString')
    @pyqtSlot(str)
    def setOnLabel(self, onLabel):
        """
        :param onLabel: str | unicode | QString
        :return:
        """
        onLabel = '' if onLabel is None else u'{}'.format(onLabel)  # type: str
        if onLabel == self.__m_onLabel:
            return
        self.__m_onLabel = onLabel  # type: str
        self._relayout()

    def getIcon(self):
        """
        :return: any
        """
        return self.__m_icon

    @pyqtSlot('QVariant')
    @pyqtSlot('QString')
    def setIcon(self, icon):
        """
        :param icon: any
        :return:
        """
        icon = icon if (icon is None or isinstance(icon, QIcon)) else QIcon(icon)  # type: any
        self.__m_icon = icon  # type: any
        self.update()

    def getLabel(self):
        """
        :return: any
        """
        return self.__m_label

    @pyqtSlot('QVariant')
    @pyqtSlot('QString')
    def setLabel(self, label):
        """
        :param label: any
        :return:
        """
        label = label  # type: any
        self.__m_label = label  # type: any
        self.setAccessibleName(self.__m_label or self.__m_offLabel)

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

    def getOnColor(self):
        """
        :return: QColor
        """
        return self.__m_onColor

    @pyqtSlot(QColor)
    @pyqtSlot(Qt.GlobalColor)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setOnColor(self, onColor):
        """
        :param onColor: QColor | Qt.GlobalColor | int | str | QString
        :return:
        """
        onColor = onColor if isinstance(onColor, QColor) else QColor(onColor)  # type: QColor
        if onColor == self.__m_onColor:
            return
        self.__m_onColor = onColor  # type: QColor
        self.update()

    def getOnBackground(self):
        """
        :return: QColor
        """
        return self.__m_onBackground

    @pyqtSlot(QColor)
    @pyqtSlot(Qt.GlobalColor)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setOnBackground(self, onBackground):
        """
        :param onBackground: QColor | Qt.GlobalColor | int | str | QString
        :return:
        """
        onBackground = onBackground if isinstance(onBackground, QColor) else QColor(onBackground)  # type: QColor
        if onBackground == self.__m_onBackground:
            return
        self.__m_onBackground = onBackground  # type: QColor
        self.update()

    def getPillSize(self):
        """
        :return: BellToggleWidget.Size
        """
        return self.__m_size

    @pyqtSlot(Size)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setPillSize(self, size):
        """
        :param size: Size | int | str
        :return:
        """
        size = self._toSize(size)  # type: Size
        if size == self.__m_size:
            return
        self.__m_size = size  # type: Size
        self._relayout()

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
        self.update()

    def getRingAmplitude(self):
        """
        :return: float | int
        """
        return self.__m_ringAmplitude

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setRingAmplitude(self, ringAmplitude):
        """
        :param ringAmplitude: float | int
        :return:
        """
        ringAmplitude = float(ringAmplitude)  # type: float
        if ringAmplitude == self.__m_ringAmplitude:
            return
        self.__m_ringAmplitude = ringAmplitude  # type: float
        self.update()

    def getRingPasses(self):
        """
        :return: int
        """
        return self.__m_ringPasses

    @pyqtSlot(int)
    def setRingPasses(self, ringPasses):
        """
        :param ringPasses: int
        :return:
        """
        ringPasses = max(1, int(ringPasses))  # type: int
        if ringPasses == self.__m_ringPasses:
            return
        self.__m_ringPasses = ringPasses  # type: int
        self.update()

    def getRingDecay(self):
        """
        :return: float | int
        """
        return self.__m_ringDecay

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setRingDecay(self, ringDecay):
        """
        :param ringDecay: float | int
        :return:
        """
        ringDecay = float(ringDecay)  # type: float
        if ringDecay == self.__m_ringDecay:
            return
        self.__m_ringDecay = ringDecay  # type: float
        self.update()

    def getRingDuration(self):
        """
        :return: int
        """
        return self.__m_ringDuration

    @pyqtSlot(int)
    def setRingDuration(self, ringDuration):
        """
        :param ringDuration: int
        :return:
        """
        ringDuration = max(1, int(ringDuration))  # type: int
        if ringDuration == self.__m_ringDuration:
            return
        self.__m_ringDuration = ringDuration  # type: int
        self.update()

    def getRingPivot(self):
        """
        :return: float | int
        """
        return self.__m_ringPivot

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setRingPivot(self, ringPivot):
        """
        :param ringPivot: float | int
        :return:
        """
        ringPivot = float(ringPivot)  # type: float
        if ringPivot == self.__m_ringPivot:
            return
        self.__m_ringPivot = ringPivot  # type: float
        self.update()

    def getCrossfadeMs(self):
        """
        :return: int
        """
        return self.__m_crossfadeMs

    @pyqtSlot(int)
    def setCrossfadeMs(self, crossfadeMs):
        """
        :param crossfadeMs: int
        :return:
        """
        crossfadeMs = max(0, int(crossfadeMs))  # type: int
        if crossfadeMs == self.__m_crossfadeMs:
            return
        self.__m_crossfadeMs = crossfadeMs  # type: int
        self.update()

    def getRevealBounce(self):
        """
        :return: float | int
        """
        return self.__m_revealBounce

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setRevealBounce(self, revealBounce):
        """
        :param revealBounce: float | int
        :return:
        """
        revealBounce = float(revealBounce)  # type: float
        if revealBounce == self.__m_revealBounce:
            return
        self.__m_revealBounce = revealBounce  # type: float
        self.update()

    def getCount(self):
        """
        :return: int
        """
        return self.__m_count

    @pyqtSlot(int)
    def setCount(self, count):
        """
        :param count: int
        :return:
        """
        count = max(0, int(count))  # type: int
        if count == self.__m_count:
            return
        self.__m_count = count  # type: int
        self._countChanged()

    def isBadge(self):
        """
        :return: bool
        """
        return self.__m_badge

    @pyqtSlot(bool)
    @pyqtSlot(int)
    def setBadge(self, badge):
        """
        :param badge: bool
        :return:
        """
        badge = bool(badge)  # type: bool
        if badge == self.__m_badge:
            return
        self.__m_badge = badge  # type: bool
        self.update()

    def getBadgeColor(self):
        """
        :return: QColor
        """
        return self.__m_badgeColor

    @pyqtSlot(QColor)
    @pyqtSlot(Qt.GlobalColor)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setBadgeColor(self, badgeColor):
        """
        :param badgeColor: QColor | Qt.GlobalColor | int | str | QString
        :return:
        """
        badgeColor = badgeColor if isinstance(badgeColor, QColor) else QColor(badgeColor)  # type: QColor
        if badgeColor == self.__m_badgeColor:
            return
        self.__m_badgeColor = badgeColor  # type: QColor
        self.update()

    def getBadgeTextColor(self):
        """
        :return: QColor
        """
        return self.__m_badgeTextColor

    @pyqtSlot(QColor)
    @pyqtSlot(Qt.GlobalColor)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setBadgeTextColor(self, badgeTextColor):
        """
        :param badgeTextColor: QColor | Qt.GlobalColor | int | str | QString
        :return:
        """
        badgeTextColor = badgeTextColor if isinstance(badgeTextColor, QColor) else QColor(badgeTextColor)  # type: QColor
        if badgeTextColor == self.__m_badgeTextColor:
            return
        self.__m_badgeTextColor = badgeTextColor  # type: QColor
        self.update()

    def isWaves(self):
        """
        :return: bool
        """
        return self.__m_waves

    @pyqtSlot(bool)
    @pyqtSlot(int)
    def setWaves(self, waves):
        """
        :param waves: bool
        :return:
        """
        waves = bool(waves)  # type: bool
        if waves == self.__m_waves:
            return
        self.__m_waves = waves  # type: bool
        self.update()

    def isClapper(self):
        """
        :return: bool
        """
        return self.__m_clapper

    @pyqtSlot(bool)
    @pyqtSlot(int)
    def setClapper(self, clapper):
        """
        :param clapper: bool
        :return:
        """
        clapper = bool(clapper)  # type: bool
        if clapper == self.__m_clapper:
            return
        self.__m_clapper = clapper  # type: bool
        self.update()

    def isPressed(self):
        """
        :return: bool
        """
        return self.__m_pressed

    @pyqtSlot(bool)
    @pyqtSlot(int)
    def setPressed(self, pressed):
        """
        :param pressed: bool
        :return:
        """
        pressed = bool(pressed)  # type: bool
        if pressed == self.__m_pressed:
            return
        self.__m_pressed = pressed  # type: bool
        self._applyOn(False)

    def isDisabled(self):
        """
        :return: bool
        """
        return not self.isEnabled()

    # ---------- Properties ----------
    Q_ENUMS(Size)
    offLabel = pyqtProperty('QString', fget=getOffLabel, fset=setOffLabel)  # type: pyqtProperty
    onLabel = pyqtProperty('QString', fget=getOnLabel, fset=setOnLabel)  # type: pyqtProperty
    icon = pyqtProperty('QVariant', fget=getIcon, fset=setIcon)  # type: pyqtProperty
    label = pyqtProperty('QVariant', fget=getLabel, fset=setLabel)  # type: pyqtProperty
    color = pyqtProperty(QColor, fget=getColor, fset=setColor)  # type: pyqtProperty
    background = pyqtProperty(QColor, fget=getBackground, fset=setBackground)  # type: pyqtProperty
    onColor = pyqtProperty(QColor, fget=getOnColor, fset=setOnColor)  # type: pyqtProperty
    onBackground = pyqtProperty(QColor, fget=getOnBackground, fset=setOnBackground)  # type: pyqtProperty
    pillSize = pyqtProperty(Size, fget=getPillSize, fset=setPillSize)  # type: pyqtProperty
    radius = pyqtProperty(int, fget=getRadius, fset=setRadius)  # type: pyqtProperty
    ringAmplitude = pyqtProperty(float, fget=getRingAmplitude, fset=setRingAmplitude)  # type: pyqtProperty
    ringPasses = pyqtProperty(int, fget=getRingPasses, fset=setRingPasses)  # type: pyqtProperty
    ringDecay = pyqtProperty(float, fget=getRingDecay, fset=setRingDecay)  # type: pyqtProperty
    ringDuration = pyqtProperty(int, fget=getRingDuration, fset=setRingDuration)  # type: pyqtProperty
    ringPivot = pyqtProperty(float, fget=getRingPivot, fset=setRingPivot)  # type: pyqtProperty
    crossfadeMs = pyqtProperty(int, fget=getCrossfadeMs, fset=setCrossfadeMs)  # type: pyqtProperty
    revealBounce = pyqtProperty(float, fget=getRevealBounce, fset=setRevealBounce)  # type: pyqtProperty
    count = pyqtProperty(int, fget=getCount, fset=setCount)  # type: pyqtProperty
    badge = pyqtProperty(bool, fget=isBadge, fset=setBadge)  # type: pyqtProperty
    badgeColor = pyqtProperty(QColor, fget=getBadgeColor, fset=setBadgeColor)  # type: pyqtProperty
    badgeTextColor = pyqtProperty(QColor, fget=getBadgeTextColor, fset=setBadgeTextColor)  # type: pyqtProperty
    waves = pyqtProperty(bool, fget=isWaves, fset=setWaves)  # type: pyqtProperty
    clapper = pyqtProperty(bool, fget=isClapper, fset=setClapper)  # type: pyqtProperty
    pressed = pyqtProperty(bool, fget=isPressed, fset=setPressed)  # type: pyqtProperty
    disabled = pyqtProperty(bool, fget=isDisabled, fset=QWidget.setDisabled)  # type: pyqtProperty
