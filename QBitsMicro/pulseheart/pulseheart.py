# -*- coding: utf-8 -*-
"""
PulseHeartWidget: a like / favourite counter button, ported from React Bits "PulseHeart" (Micro).
- Click: the glyph eases down to dotSize (cubic out, first 40 % of duration), the pill beats in, the
  liked state swaps at the smallest point, and the glyph springs back with a back-out overshoot.
- The count rolls: only the changed digit when exactly one changes, otherwise the whole number;
  up when liking, down when unliking.
- Glyph strokes keep a constant width while scaling (vector-effect: non-scaling-stroke).
"""
from ManyQt.QtCore import Qt, QRectF, QPointF, QSize, pyqtSignal, pyqtSlot, pyqtProperty, Q_ENUMS, QEasingCurve, \
    QTimer, QElapsedTimer, QByteArray
from ManyQt.QtGui import QPainter, QColor, QPen, QPainterPath, QFont, QFontMetricsF
from ManyQt.QtWidgets import QWidget
from math import sqrt, exp, cos, sin, tan, ceil, atan2, pi, radians
from ManyQt.QtSvg import QSvgRenderer
from re import findall, match
from enum import IntEnum
from os import environ

OUT = 0.4  # type: float
GLYPHS = {0: 'FavouriteIcon', 1: 'StarIcon', 2: 'ThumbsUpIcon'}  # type: dict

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
    p = 0.0 if p < 0.0 else 1.0 if p > 1.0 else float(p)  # type: float
    q = 1.0 - p  # type: float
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
        k, c, m = findSpring(duration, bounce)  # type: float, float, float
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
            self.velocity += a * h  # type: float
            self.value += self.velocity * h  # type: float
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
                busy = True  # type: bool
        if callable(self.onFrame) and self.onFrame(now, dt):
            busy = True  # type: bool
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
    "FavouriteIcon": [["path", {"d": "M10.4107 19.9677C7.58942 17.858 2 13.0348 2 8.69444C2 5.82563 4.10526 3.5 7 3.5C8.5 3.5 10 4 12 6C14 4 15.5 3.5 17 3.5C19.8947 3.5 22 5.82563 22 8.69444C22 13.0348 16.4106 17.858 13.5893 19.9677C12.6399 20.6776 11.3601 20.6776 10.4107 19.9677Z", "stroke": "currentColor", "strokeLinecap": "round", "strokeLinejoin": "round", "strokeWidth": "1.5"}]], "StarIcon": [["path", {"d": "M13.7276 3.44418L15.4874 6.99288C15.7274 7.48687 16.3673 7.9607 16.9073 8.05143L20.0969 8.58575C22.1367 8.92853 22.6167 10.4206 21.1468 11.8925L18.6671 14.3927C18.2471 14.8161 18.0172 15.6327 18.1471 16.2175L18.8571 19.3125C19.417 21.7623 18.1271 22.71 15.9774 21.4296L12.9877 19.6452C12.4478 19.3226 11.5579 19.3226 11.0079 19.6452L8.01827 21.4296C5.8785 22.71 4.57865 21.7522 5.13859 19.3125L5.84851 16.2175C5.97849 15.6327 5.74852 14.8161 5.32856 14.3927L2.84884 11.8925C1.389 10.4206 1.85895 8.92853 3.89872 8.58575L7.08837 8.05143C7.61831 7.9607 8.25824 7.48687 8.49821 6.99288L10.258 3.44418C11.2179 1.51861 12.7777 1.51861 13.7276 3.44418Z", "stroke": "currentColor", "strokeLinecap": "round", "strokeLinejoin": "round", "strokeWidth": "1.5"}]], "ThumbsUpIcon": [["path", {"d": "M2 12.5C2 11.3954 2.89543 10.5 4 10.5C5.65685 10.5 7 11.8431 7 13.5V17.5C7 19.1569 5.65685 20.5 4 20.5C2.89543 20.5 2 19.6046 2 18.5V12.5Z", "stroke": "currentColor", "strokeLinecap": "round", "strokeLinejoin": "round", "strokeWidth": "1.5"}],
    ["path", {"d": "M15.4787 7.80626L15.2124 8.66634C14.9942 9.37111 14.8851 9.72349 14.969 10.0018C15.0369 10.2269 15.1859 10.421 15.389 10.5487C15.64 10.7065 16.0197 10.7065 16.7791 10.7065H17.1831C19.7532 10.7065 21.0382 10.7065 21.6452 11.4673C21.7145 11.5542 21.7762 11.6467 21.8296 11.7437C22.2965 12.5921 21.7657 13.7351 20.704 16.0211C19.7297 18.1189 19.2425 19.1678 18.338 19.7852C18.2505 19.8449 18.1605 19.9013 18.0683 19.9541C17.116 20.5 15.9362 20.5 13.5764 20.5H13.0646C10.2057 20.5 8.77628 20.5 7.88814 19.6395C7 18.7789 7 17.3939 7 14.6239V13.6503C7 12.1946 7 11.4668 7.25834 10.8006C7.51668 10.1344 8.01135 9.58664 9.00069 8.49112L13.0921 3.96056C13.1947 3.84694 13.246 3.79012 13.2913 3.75075C13.7135 3.38328 14.3652 3.42464 14.7344 3.84235C14.774 3.8871 14.8172 3.94991 14.9036 4.07554C15.0388 4.27205 15.1064 4.37031 15.1654 4.46765C15.6928 5.33913 15.8524 6.37436 15.6108 7.35715C15.5838 7.46692 15.5488 7.5801 15.4787 7.80626Z", "stroke": "currentColor", "strokeLinecap": "round", "strokeLinejoin": "round", "strokeWidth": "1.5"}]]}  # type: dict
_ICON_CACHE = {}  # type: dict


def backOut(k, c):
    """
    :param k: float | int
    :param c: (float | int) overshoot.
    :return: float | int
    """
    u = k - 1.0  # type: float
    return 1.0 + (c + 1.0) * u ** 3 + c * u ** 2


def swellOf(t, c):
    """
    :param t: (float | int) 0..1 progress.
    :param c: (float | int) overshoot.
    :return: float | int
    """
    if t <= 0:
        return 0.0
    if t < OUT:
        return 1.0 - (1.0 - t / OUT) ** 3
    return 1.0 - backOut((t - OUT) / (1.0 - OUT), c)


def fmtCount(n):
    """
    :param n: int
    :return: str | unicode | QString
    """
    return '{:,}'.format(int(n))


class PulseHeartWidget(QWidget):
    """
    PulseHeartWidget class.
    """

    class Glyph(IntEnum):
        """
        Glyph enumeration class.
        """
        Heart = 0  # type: int
        Star = 1  # type: int
        Thumb = 2  # type: int

    Heart = Glyph.Heart  # type: int
    Star = Glyph.Star  # type: int
    Thumb = Glyph.Thumb  # type: int

    toggled = pyqtSignal(bool, int)  # type: pyqtSignal

    def __init__(self, *args, **kwargs):
        """
        :param liked: (bool) (defaultLiked alias).
        :param count: int
        :param showCount: bool
        :param icon: Glyph | int | str
        :param idleOutline: bool
        :param size: int
        :param corner: int
        :param likedColor: QColor | Qt.GlobalColor | int | str | QString
        :param idleColor: QColor | Qt.GlobalColor | int | str | QString
        :param pillColor: QColor | Qt.GlobalColor | int | str | QString
        :param textColor: QColor | Qt.GlobalColor | int | str | QString
        :param duration: (int) ms.
        :param dotSize: float | int
        :param overshoot: float | int
        :param beat: (float | int) % the pill shrinks.
        :param rollDuration: (int) ms.
        :param disabled: bool
        :param label: str | unicode | QString
        :param toggled: callable | None (alias: onChange)
        :param args: any
        :param kwargs: any
        """
        liked = kwargs.pop('liked', kwargs.pop('defaultLiked', False))  # type: bool
        count = kwargs.pop('count', 0)  # type: int
        showCount = kwargs.pop('showCount', True)  # type: bool
        icon = kwargs.pop('icon', 'heart')  # type: Glyph
        idleOutline = kwargs.pop('idleOutline', True)  # type: bool
        size = kwargs.pop('size', 40)  # type: int
        corner = kwargs.pop('corner', 32)  # type: int
        likedColor = kwargs.pop('likedColor', '#ff4d6d')  # type: QColor
        idleColor = kwargs.pop('idleColor', '#8b8b93')  # type: QColor
        pillColor = kwargs.pop('pillColor', '#232326')  # type: QColor
        textColor = kwargs.pop('textColor', '#f5f5f5')  # type: QColor
        duration = kwargs.pop('duration', 560)  # type: int
        dotSize = kwargs.pop('dotSize', 0.3)  # type: float
        overshoot = kwargs.pop('overshoot', 1.7)  # type: float
        beat = kwargs.pop('beat', 3)  # type: float
        rollDuration = kwargs.pop('rollDuration', 350)  # type: int
        disabled = kwargs.pop('disabled', False)  # type: bool
        label = kwargs.pop('label', 'Like')  # type: str
        toggled = kwargs.pop('toggled', kwargs.pop('onChange', None))  # type: callable | None
        super(PulseHeartWidget, self).__init__(*args, **kwargs)
        # Options.
        self.__m_liked = bool(liked)  # type: bool
        self.__m_count = int(count)  # type: int
        self.__m_showCount = bool(showCount)  # type: bool
        self.__m_icon = self._toGlyph(icon)  # type: Glyph
        self.__m_idleOutline = bool(idleOutline)  # type: bool
        self.__m_size = max(8, int(size))  # type: int
        self.__m_corner = max(0, int(corner))  # type: int
        self.__m_likedColor = likedColor if isinstance(likedColor, QColor) else QColor(likedColor)  # type: QColor
        self.__m_idleColor = idleColor if isinstance(idleColor, QColor) else QColor(idleColor)  # type: QColor
        self.__m_pillColor = pillColor if isinstance(pillColor, QColor) else QColor(pillColor)  # type: QColor
        self.__m_textColor = textColor if isinstance(textColor, QColor) else QColor(textColor)  # type: QColor
        self.__m_duration = max(1, int(duration))  # type: int
        self.__m_dotSize = float(dotSize)  # type: float
        self.__m_overshoot = float(overshoot)  # type: float
        self.__m_beat = float(beat)  # type: float
        self.__m_rollDuration = max(0, int(rollDuration))  # type: int
        self.__m_label = '' if label is None else u'{}'.format(label)  # type: str
        if callable(toggled):
            self.toggled.connect(toggled)
        self.__m_reduce = prefersReducedMotionEnv()  # type: bool
        self.__m_easeOut = bezierEasing(0.23, 1.0, 0.32, 1.0)  # type: QEasingCurve
        self.__m_ease = bezierEasing(0.25, 0.1, 0.25, 1.0)  # type: QEasingCurve
        self.__m_motion = MotionClock(self, self._frame)  # type: MotionClock
        self.__m_shownLiked = self.__m_liked  # type: bool
        self.__m_shownCount = self.__m_count  # type: int
        self.__m_run = None  # type: float | None
        self.__m_swapped = False  # type: bool
        self.__m_target = (self.__m_liked, self.__m_count)  # type: tuple
        self.__m_swell = 0.0  # type: float
        self.__m_colorMv = self.__m_motion.add(MotionValue(1.0 if self.__m_liked else 0.0))  # type: MotionValue
        self.__m_hoverMv = self.__m_motion.add(MotionValue(0.0))  # type: MotionValue
        self.__m_press = self.__m_motion.add(MotionValue(1.0))  # type: MotionValue
        self.__m_rollMv = self.__m_motion.add(MotionValue(1.0))  # type: MotionValue
        self.__m_roll = None  # type: dict | None
        self.__m_down = False  # type: bool
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMouseTracking(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAccessibleName(self.__m_label)
        self.setDisabled(bool(disabled))

    @staticmethod
    def _toGlyph(value):
        """
        :param value: Glyph | int | str
        :return: PulseHeartWidget.Glyph
        """
        if hasattr(value, 'encode'):
            return {'heart': PulseHeartWidget.Glyph.Heart, 'star': PulseHeartWidget.Glyph.Star, 'thumb': PulseHeartWidget.Glyph.Thumb}.get(value.strip().lower(), PulseHeartWidget.Glyph.Heart)
        return PulseHeartWidget.Glyph(int(value))

    # ---------- Helpers ----------
    def _font(self):
        """
        :return: QFont
        """
        return pxFont(self, self.__m_size * 0.5, QFont.DemiBold)

    def _pillRect(self):
        """
        :return: QRectF
        """
        s = float(self.__m_size)  # type: float
        pad = s * 0.3  # type: float
        w = pad + s + ((s * 0.25 + textWidth(self._font(), fmtCount(max(self.__m_shownCount, self.__m_count))) + s * 0.4)
                       if self.__m_showCount else pad)  # type: float
        h = s + 2 * pad  # type: float
        return QRectF((self.width() - w) / 2.0, (self.height() - h) / 2.0, w, h)

    def _external(self):
        """
        setLiked / setCount from outside: no animation (React data-instant).
        :return:
        """
        if self.__m_run is not None:
            return
        self.__m_shownLiked = self.__m_liked  # type: bool
        self.__m_shownCount = self.__m_count  # type: int
        self.__m_colorMv.jump(1.0 if self.__m_liked else 0.0)
        self.updateGeometry()
        self.update()

    def _startRoll(self, a, b):
        """
        :param a: int
        :param b: int
        :return:
        """
        if a == b:
            return
        sa, sb = fmtCount(a), fmtCount(b)
        changed = [i for i, ch in enumerate(sb) if ch != sa[i]] if len(sa) == len(sb) else []  # type: list
        self.__m_roll = dict(a=sa, b=sb, at=changed[0] if len(changed) == 1 else -1, up=b > a)  # type: dict | None
        self.__m_rollMv.jump(0.0)
        self.__m_rollMv.tweenTo(1.0, self.__m_motion.now(), 0.0 if self.__m_reduce else self.__m_rollDuration / 1000.0,
                                self.__m_easeOut, onDone=self._endRoll)

    def _endRoll(self):
        """
        :return:
        """
        self.__m_roll = None  # type: dict | None

    def _frame(self, now, dt):
        """
        The pulse (React rAF loop).
        :param now: float | int
        :param dt: float | int
        :return: bool
        """
        if self.__m_run is None:
            return False
        D = self.__m_duration / 1000.0  # type: float
        t = min(1.0, (now - self.__m_run) / D)  # type: float
        self.__m_swell = swellOf(t, self.__m_overshoot)  # type: float
        if not self.__m_swapped and t + 0.008 / D >= OUT:
            self.__m_swapped = True  # type: bool
            liked, count = self.__m_target
            self._startRoll(self.__m_shownCount, count)
            self.__m_shownLiked = liked  # type: bool
            self.__m_shownCount = count  # type: int
            self.__m_colorMv.jump(1.0 if liked else 0.0)
        if t >= 1.0:
            self.__m_run = None  # type: float | None
            self.__m_swell = 0.0  # type: float
            if (self.__m_liked, self.__m_count) != (self.__m_shownLiked, self.__m_shownCount):
                self._external()
            return False
        return True

    def _click(self, pointer):
        """
        :param pointer: bool
        :return: None
        """
        if not self.isEnabled() or self.__m_run is not None:
            return
        nxt = not self.__m_liked  # type: bool
        cnt = self.__m_count + (1 if nxt else -1)  # type: int
        self.__m_liked = nxt  # type: bool
        self.__m_count = cnt  # type: int
        self.toggled.emit(nxt, cnt)
        if pointer and not self.__m_reduce:
            self.__m_target = (nxt, cnt)  # type: tuple
            self.__m_swapped = False  # type: bool
            self.__m_run = self.__m_motion.now()  # type: float | None
            self.__m_motion.kick()
        else:
            self._external()

    # ---------- Qt overrides ----------
    def sizeHint(self):
        """
        :return: QSize
        """
        r = self._pillRect()  # type: QRectF
        return QSize(int(r.width() + 0.999) + 16, int(r.height()) + 8)

    def minimumSizeHint(self):
        """
        :return: QSize
        """
        return self.sizeHint()

    def mouseMoveEvent(self, e):
        """
        :param e: QMouseEvent
        :return:
        """
        on = self._pillRect().contains(e.localPos())  # type: bool
        if (self.__m_hoverMv.target == 1.0) != on:
            self.__m_hoverMv.tweenTo(1.0 if on else 0.0, self.__m_motion.now(), 0.16, self.__m_ease)
            self.__m_motion.kick()
        super(PulseHeartWidget, self).mouseMoveEvent(e)

    def leaveEvent(self, e):
        """
        :param e: QEvent
        :return:
        """
        self.__m_hoverMv.tweenTo(0.0, self.__m_motion.now(), 0.16, self.__m_ease)
        if self.__m_down:
            self.__m_down = False  # type: bool
            self.__m_press.tweenTo(1.0, self.__m_motion.now(), 0.16, self.__m_easeOut)
        self.__m_motion.kick()
        super(PulseHeartWidget, self).leaveEvent(e)

    def mousePressEvent(self, e):
        """
        :param e: QMouseEvent
        :return: None
        """
        if e.button() == Qt.LeftButton and self._pillRect().contains(e.localPos()):
            self.__m_down = True  # type: bool
            self.setFocus(Qt.MouseFocusReason)
            if not self.__m_reduce:
                self.__m_press.tweenTo(0.97, self.__m_motion.now(), 0.16, self.__m_easeOut)
                self.__m_motion.kick()
            e.accept()
            return
        super(PulseHeartWidget, self).mousePressEvent(e)

    def mouseReleaseEvent(self, e):
        """
        :param e: QMouseEvent
        :return: None
        """
        if e.button() == Qt.LeftButton and self.__m_down:
            self.__m_down = False  # type: bool
            self.__m_press.tweenTo(1.0, self.__m_motion.now(), 0.16, self.__m_easeOut)
            self.__m_motion.kick()
            if self._pillRect().contains(e.localPos()):
                self._click(True)
            e.accept()
            return
        super(PulseHeartWidget, self).mouseReleaseEvent(e)

    def keyPressEvent(self, e):
        """
        :param e: QKeyEvent
        :return:
        """
        if e.key() in (Qt.Key_Space, Qt.Key_Return, Qt.Key_Enter) and not e.isAutoRepeat():
            self._click(False)
            e.accept()
            return
        super(PulseHeartWidget, self).keyPressEvent(e)

    # ---------- Painting ----------
    def paintEvent(self, event):
        """
        :param event: QPaintEvent
        :return:
        """
        p = QPainter(self)  # type: QPainter
        p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing, True)
        if not self.isEnabled():
            p.setOpacity(0.55)
        r = self._pillRect()  # type: QRectF
        s = float(self.__m_size)  # type: float
        sc = self.__m_press.get() * (1.0 - self.__m_beat / 100.0 * self.__m_swell)  # type: float
        p.translate(r.center())
        p.scale(sc, sc)
        p.translate(-r.center())
        pill = QPainterPath()  # type: QPainterPath
        cr = min(float(self.__m_corner), r.height() / 2.0)  # type: float
        pill.addRoundedRect(r, cr, cr)
        p.fillPath(pill, self.__m_pillColor)
        box = QRectF(r.left() + s * 0.3, r.top() + s * 0.3, s, s)  # type: QRectF
        idle = mixColor(mixColor(self.__m_idleColor, self.__m_likedColor, 0.45), self.__m_idleColor,
                        clamp01(self.__m_hoverMv.get()) if (self.isEnabled() and not self.__m_shownLiked) else 0.0)
        color = mixColor(self.__m_likedColor, idle, clamp01(self.__m_colorMv.get()))  # type: QColor
        k = 1.0 - (1.0 - self.__m_dotSize) * self.__m_swell  # type: float
        path = QPainterPath()  # type: QPainterPath
        for tag, attrs in ICONS[GLYPHS[int(self.__m_icon)]]:
            if tag == 'path':
                path.addPath(svgPath(attrs['d']))
        unit = s / 24.0 * k  # type: float
        p.save()
        p.translate(box.center())
        p.scale(unit, unit)
        p.translate(-12, -12)
        pen = QPen(color, 1.5 * s / 24.0)  # type: QPen
        pen.setCosmetic(True)  # constant on-screen width, like non-scaling-stroke
        pen.setCapStyle(Qt.RoundCap)
        pen.setJoinStyle(Qt.RoundJoin)
        p.setPen(pen)
        p.setBrush(color if (self.__m_shownLiked or not self.__m_idleOutline) else Qt.NoBrush)
        p.drawPath(path)
        p.restore()
        if self.__m_showCount:
            f = self._font()  # type: QFont
            p.setFont(f)
            p.setPen(self.__m_textColor)
            em = s * 0.5  # type: float
            x = box.right() + s * 0.25  # type: float
            y = r.center().y() - em / 2.0  # type: float
            roll = self.__m_roll  # type: dict | None
            rv = clamp01(self.__m_rollMv.get())  # type: float
            if roll is None:
                p.drawText(
                    QRectF(x, y, r.right() - x, em), Qt.AlignLeft | Qt.AlignVCenter, fmtCount(self.__m_shownCount))
            else:
                cells = [(roll['a'] if roll['up'] else roll['b'], roll['b'] if roll['up'] else roll['a'])] \
                    if roll['at'] == -1 else [((roll['a'][i] if roll['up'] else ch), (ch if roll['up'] else roll['a'][i]))
                                              if i == roll['at'] else ch for i, ch in enumerate(roll['b'])]
                off = rv if roll['up'] else 1.0 - rv  # type: float
                for cell in cells:
                    if isinstance(cell, tuple):
                        w = max(textWidth(f, cell[0]), textWidth(f, cell[1]))  # type: float
                        p.save()
                        p.setClipRect(QRectF(x, y, w + 1, em))
                        p.drawText(QRectF(x, y - off * em, w + 2, em), Qt.AlignLeft | Qt.AlignVCenter, cell[0])
                        p.drawText(QRectF(x, y + em - off * em, w + 2, em), Qt.AlignLeft | Qt.AlignVCenter, cell[1])
                        p.restore()
                    else:
                        w = textWidth(f, cell)  # type: float
                        p.drawText(QRectF(x, y, w + 2, em), Qt.AlignLeft | Qt.AlignVCenter, cell)
                    x += w
                self.__m_motion.kick()
        p.end()

    # ---------- Options ----------
    def isLiked(self):
        """
        :return: bool
        """
        return self.__m_liked

    @pyqtSlot(bool)
    @pyqtSlot(int)
    def setLiked(self, liked):
        """
        :param liked: bool
        :return:
        """
        liked = bool(liked)  # type: bool
        if liked == self.__m_liked:
            return
        self.__m_liked = liked  # type: bool
        self._external()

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
        count = int(count)  # type: int
        if count == self.__m_count:
            return
        self.__m_count = count  # type: int
        self._external()

    def isShowCount(self):
        """
        :return: bool
        """
        return self.__m_showCount

    @pyqtSlot(bool)
    @pyqtSlot(int)
    def setShowCount(self, showCount):
        """
        :param showCount: bool
        :return:
        """
        showCount = bool(showCount)  # type: bool
        if showCount == self.__m_showCount:
            return
        self.__m_showCount = showCount  # type: bool
        self.updateGeometry()
        self.update()

    def getIcon(self):
        """
        :return: PulseHeartWidget.Glyph
        """
        return self.__m_icon

    @pyqtSlot(Glyph)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setIcon(self, icon):
        """
        :param icon: Glyph | int | str
        :return:
        """
        icon = self._toGlyph(icon)  # type: PulseHeartWidget.Glyph
        if icon == self.__m_icon:
            return
        self.__m_icon = icon  # type: PulseHeartWidget.Glyph
        self.update()

    def isIdleOutline(self):
        """
        :return: bool
        """
        return self.__m_idleOutline

    @pyqtSlot(bool)
    @pyqtSlot(int)
    def setIdleOutline(self, idleOutline):
        """
        :param idleOutline: bool
        :return:
        """
        idleOutline = bool(idleOutline)  # type: bool
        if idleOutline == self.__m_idleOutline:
            return
        self.__m_idleOutline = idleOutline  # type: bool
        self.update()

    def getGlyphSize(self):
        """
        :return: int
        """
        return self.__m_size

    @pyqtSlot(int)
    def setGlyphSize(self, size):
        """
        :param size: int
        :return: None
        """
        size = max(8, int(size))  # type: int
        if size == self.__m_size:
            return
        self.__m_size = size  # type: int
        self.updateGeometry()
        self.update()

    def getCorner(self):
        """
        :return: int
        """
        return self.__m_corner

    @pyqtSlot(int)
    def setCorner(self, corner):
        """
        :param corner: int
        :return:
        """
        corner = max(0, int(corner))  # type: int
        if corner == self.__m_corner:
            return
        self.__m_corner = corner  # type: int
        self.update()

    def getLikedColor(self):
        """
        :return: QColor
        """
        return self.__m_likedColor

    @pyqtSlot(QColor)
    @pyqtSlot(Qt.GlobalColor)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setLikedColor(self, likedColor):
        """
        :param likedColor: QColor | Qt.GlobalColor | int | str | QString
        :return: None
        """
        likedColor = likedColor if isinstance(likedColor, QColor) else QColor(likedColor)  # type: QColor
        if likedColor == self.__m_likedColor:
            return
        self.__m_likedColor = likedColor  # type: QColor
        self.update()

    def getIdleColor(self):
        """
        :return: QColor
        """
        return self.__m_idleColor

    @pyqtSlot(QColor)
    @pyqtSlot(Qt.GlobalColor)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setIdleColor(self, idleColor):
        """
        :param idleColor: QColor | Qt.GlobalColor | int | str | QString
        :return:
        """
        idleColor = idleColor if isinstance(idleColor, QColor) else QColor(idleColor)  # type: QColor
        if idleColor == self.__m_idleColor:
            return
        self.__m_idleColor = idleColor  # type: QColor
        self.update()

    def getPillColor(self):
        """
        :return: QColor
        """
        return self.__m_pillColor

    @pyqtSlot(QColor)
    @pyqtSlot(Qt.GlobalColor)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setPillColor(self, pillColor):
        """
        :param pillColor: QColor | Qt.GlobalColor | int | str | QString
        :return:
        """
        pillColor = pillColor if isinstance(pillColor, QColor) else QColor(pillColor)  # type: QColor
        if pillColor == self.__m_pillColor:
            return
        self.__m_pillColor = pillColor  # type: QColor
        self.update()

    def getTextColor(self):
        """
        :return: QColor
        """
        return self.__m_textColor

    @pyqtSlot(QColor)
    @pyqtSlot(Qt.GlobalColor)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setTextColor(self, textColor):
        """
        :param textColor: QColor | Qt.GlobalColor | int | str | QString
        :return:
        """
        textColor = textColor if isinstance(textColor, QColor) else QColor(textColor)  # type: QColor
        if textColor == self.__m_textColor:
            return
        self.__m_textColor = textColor  # type: QColor
        self.update()

    def getDuration(self):
        """
        :return: int
        """
        return self.__m_duration

    @pyqtSlot(int)
    def setDuration(self, duration):
        """
        :param duration: int
        :return:
        """
        duration = max(1, int(duration))  # type: int
        if duration == self.__m_duration:
            return
        self.__m_duration = duration  # type: int
        self.update()

    def getDotSize(self):
        """
        :return: float | int
        """
        return self.__m_dotSize

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setDotSize(self, dotSize):
        """
        :param dotSize: float | int
        :return:
        """
        dotSize = float(dotSize)  # type: float
        if dotSize == self.__m_dotSize:
            return
        self.__m_dotSize = dotSize  # type: float
        self.update()

    def getOvershoot(self):
        """
        :return: float | int
        """
        return self.__m_overshoot

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setOvershoot(self, overshoot):
        """
        :param overshoot: float | int
        :return:
        """
        overshoot = float(overshoot)  # type: float
        if overshoot == self.__m_overshoot:
            return
        self.__m_overshoot = overshoot  # type: float
        self.update()

    def getBeat(self):
        """
        :return: float | int
        """
        return self.__m_beat

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setBeat(self, beat):
        """
        :param beat: float | int
        :return:
        """
        beat = float(beat)  # type: float
        if beat == self.__m_beat:
            return
        self.__m_beat = beat  # type: float
        self.update()

    def getRollDuration(self):
        """
        :return: int
        """
        return self.__m_rollDuration

    @pyqtSlot(int)
    def setRollDuration(self, rollDuration):
        """
        :param rollDuration: int
        :return:
        """
        rollDuration = max(0, int(rollDuration))  # type: int
        if rollDuration == self.__m_rollDuration:
            return
        self.__m_rollDuration = rollDuration  # type: int
        self.update()

    def isDisabled(self):
        """
        :return: bool
        """
        return not self.isEnabled()

    def getLabel(self):
        """
        :return: str | unicode | QString
        """
        return self.__m_label

    @pyqtSlot('QString')
    @pyqtSlot(str)
    def setLabel(self, label):
        """
        :param label: str | unicode | QString
        :return:
        """
        label = '' if label is None else u'{}'.format(label)  # type: str
        if label == self.__m_label:
            return
        self.__m_label = label  # type: str
        self.setAccessibleName(self.__m_label)

    # ---------- Properties ----------
    Q_ENUMS(Glyph)
    liked = pyqtProperty(bool, fget=isLiked, fset=setLiked)  # type: pyqtProperty
    count = pyqtProperty(int, fget=getCount, fset=setCount)  # type: pyqtProperty
    showCount = pyqtProperty(bool, fget=isShowCount, fset=setShowCount)  # type: pyqtProperty
    icon = pyqtProperty(Glyph, fget=getIcon, fset=setIcon)  # type: pyqtProperty
    idleOutline = pyqtProperty(bool, fget=isIdleOutline, fset=setIdleOutline)  # type: pyqtProperty
    glyphSize = pyqtProperty(int, fget=getGlyphSize, fset=setGlyphSize)  # type: pyqtProperty
    corner = pyqtProperty(int, fget=getCorner, fset=setCorner)  # type: pyqtProperty
    likedColor = pyqtProperty(QColor, fget=getLikedColor, fset=setLikedColor)  # type: pyqtProperty
    idleColor = pyqtProperty(QColor, fget=getIdleColor, fset=setIdleColor)  # type: pyqtProperty
    pillColor = pyqtProperty(QColor, fget=getPillColor, fset=setPillColor)  # type: pyqtProperty
    textColor = pyqtProperty(QColor, fget=getTextColor, fset=setTextColor)  # type: pyqtProperty
    duration = pyqtProperty(int, fget=getDuration, fset=setDuration)  # type: pyqtProperty
    dotSize = pyqtProperty(float, fget=getDotSize, fset=setDotSize)  # type: pyqtProperty
    overshoot = pyqtProperty(float, fget=getOvershoot, fset=setOvershoot)  # type: pyqtProperty
    beat = pyqtProperty(float, fget=getBeat, fset=setBeat)  # type: pyqtProperty
    rollDuration = pyqtProperty(int, fget=getRollDuration, fset=setRollDuration)  # type: pyqtProperty
    disabled = pyqtProperty(bool, fget=isDisabled, fset=QWidget.setDisabled)  # type: pyqtProperty
    label = pyqtProperty('QString', fget=getLabel, fset=setLabel)  # type: pyqtProperty
