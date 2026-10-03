# -*- coding: utf-8 -*-
"""
SpringCheckWidget: a to-do style checkbox, ported from React Bits "SpringCheck" (Micro).
- One spring (visualDuration 0.2 s, bounce mapped to a damping ratio) drives everything: the fill scales up
  from the center, overshoot swells the box, the tick strokes on, the label fades to doneOpacity and a rule
  strikes through it after strikeLag (from the left, center or right).
- Keyboard toggles are instant, like the source.
"""
from ManyQt.QtCore import Qt, QRectF, QPointF, QSize, pyqtSignal, pyqtSlot, pyqtProperty, Q_ENUMS, QEasingCurve, \
    QTimer, QElapsedTimer, QByteArray
from ManyQt.QtGui import QPainter, QColor, QPen, QPainterPath, QFont, QFontMetricsF
from ManyQt.QtSvg import QSvgRenderer
from ManyQt.QtWidgets import QWidget
from math import log, sqrt, pi, exp, sin, cos, ceil, tan, radians, atan2
from re import match, findall
from enum import IntEnum
from os import environ

VISUAL_DURATION = 0.2  # type: float
RULE_END = 0.84  # type: float
SWELL = 0.35  # type: float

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
    "Tick02Icon": [["path", {"d": "M5 14L8.5 17.5L19 6.5", "stroke": "currentColor", "strokeLinecap": "round", "strokeLinejoin": "round", "strokeWidth": "1.5"}]]}  # type: dict
_ICON_CACHE = {}  # type: dict


def zetaOf(bounce):
    """
    Damping ratio for a bounce (fraction of overshoot).
    :param bounce: float | int
    :return: float | int
    """
    if bounce <= 0:
        return 1.0
    lb = log(bounce)  # type: float
    return -lb / sqrt(pi ** 2 + lb ** 2)


def visualSpring(visualDuration, zeta):
    """
    Motion's visualDuration spring: stiffness = (2 pi / (1.2 d))^2.
    :param visualDuration: float | int
    :param zeta: float | int
    :return: (tuple) stiffness, damping, mass
    """
    root = 2 * pi / (visualDuration * 1.2)  # type: float
    k = root * root  # type: float
    return k, 2 * min(1.0, max(0.05, zeta)) * sqrt(k), 1.0


def partialPath(path, frac, samples=40):
    """
    :param path: QPainterPath
    :param frac: float | int
    :param samples: int
    :return: QPainterPath
    """
    out = QPainterPath()  # type: QPainterPath
    if frac <= 0.001:
        return out
    out.moveTo(path.pointAtPercent(0.0))
    n = max(2, int(samples * frac))  # type: int
    for i in range(1, n + 1):
        out.lineTo(path.pointAtPercent(min(1.0, frac) * i / float(n)))
    return out


class SpringCheckWidget(QWidget):
    """
    SpringCheckWidget class.
    """

    class Strike(IntEnum):
        """
        Strike enumeration class.
        """
        Left = 0  # type: int
        Center = 1  # type: int
        Right = 2  # type: int
        NoStrike = 3  # type: int

    Left = Strike.Left  # type: int
    Center = Strike.Center  # type: int
    Right = Strike.Right  # type: int
    NoStrike = Strike.NoStrike  # type: int

    toggled = pyqtSignal(bool)  # type: pyqtSignal

    def __init__(self, *args, **kwargs):
        """
        :param label: str | unicode | QString
        :param checked: (bool) (defaultChecked alias).
        :param disabled: bool
        :param color: QColor | Qt.GlobalColor | int | str | QString
        :param fillColor: QColor | Qt.GlobalColor | int | str | QString
        :param checkColor: QColor | Qt.GlobalColor | int | str | QString
        :param boxSize: int
        :param boxRadius: int
        :param fontSize: float | int
        :param bounce: float | int
        :param strikeLag: float | int
        :param doneOpacity: float | int
        :param strike: Strike | int | str
        :param ariaLabel: str | unicode | QString
        :param toggled: callable | None (alias: onChange)
        :param args: any
        :param kwargs: any
        """
        label = kwargs.pop('label', 'Ship the build')  # type: str
        checked = kwargs.pop('checked', kwargs.pop('defaultChecked', False))  # type: bool
        disabled = kwargs.pop('disabled', False)  # type: bool
        color = kwargs.pop('color', '#ffffff')  # type: QColor
        fillColor = kwargs.pop('fillColor', '#ffffff')  # type: QColor
        checkColor = kwargs.pop('checkColor', '#0b0b0f')  # type: QColor
        boxSize = kwargs.pop('boxSize', 28)  # type: int
        boxRadius = kwargs.pop('boxRadius', 9)  # type: int
        fontSize = kwargs.pop('fontSize', 18)  # type: float
        bounce = kwargs.pop('bounce', 0.2)  # type: float
        strikeLag = kwargs.pop('strikeLag', 0.12)  # type: float
        doneOpacity = kwargs.pop('doneOpacity', 0.42)  # type: float
        strike = kwargs.pop('strike', 'left')  # type: Strike
        ariaLabel = kwargs.pop('ariaLabel', '')  # type: str
        toggled = kwargs.pop('toggled', kwargs.pop('onChange', None))  # type: callable | None
        super(SpringCheckWidget, self).__init__(*args, **kwargs)
        # Options.
        self.__m_label = '' if label is None else u'{}'.format(label)  # type: str
        self.__m_checked = bool(checked)  # type: bool
        self.__m_color = color if isinstance(color, QColor) else QColor(color)  # type: QColor
        self.__m_fillColor = fillColor if isinstance(fillColor, QColor) else QColor(fillColor)  # type: QColor
        self.__m_checkColor = checkColor if isinstance(checkColor, QColor) else QColor(checkColor)  # type: QColor
        self.__m_boxSize = max(8, int(boxSize))  # type: int
        self.__m_boxRadius = max(0, int(boxRadius))  # type: int
        self.__m_fontSize = float(fontSize)  # type: float
        self.__m_bounce = float(bounce)  # type: float
        self.__m_strikeLag = float(strikeLag)  # type: float
        self.__m_doneOpacity = float(doneOpacity)  # type: float
        self.__m_strike = self._toStrike(strike)  # type: Strike
        self.__m_ariaLabel = '' if ariaLabel is None else u'{}'.format(ariaLabel)  # type: str
        if callable(toggled):
            self.toggled.connect(toggled)
        self.__m_reduce = prefersReducedMotionEnv()  # type: bool
        self.__m_easeOut = bezierEasing(0.23, 1.0, 0.32, 1.0)  # type: QEasingCurve
        self.__m_ease = bezierEasing(0.25, 0.1, 0.25, 1.0)  # type: QEasingCurve
        self.__m_motion = MotionClock(self)  # type: MotionClock
        self.__m_t = self.__m_motion.add(MotionValue(1.0 if self.__m_checked else 0.0))  # type: MotionValue
        self.__m_press = self.__m_motion.add(MotionValue(1.0))  # type: MotionValue
        self.__m_ring = self.__m_motion.add(MotionValue(0.28))  # type: MotionValue
        self.__m_down = False  # type: bool
        self.__m_tick = None  # type: QPainterPath | None
        for tag, attrs in ICONS['Tick02Icon']:
            self.__m_tick = svgPath(attrs['d'])
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMouseTracking(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAccessibleName(self.__m_ariaLabel or self.__m_label)
        self.setDisabled(bool(disabled))

    @staticmethod
    def _toStrike(value):
        """
        :param value: Strike | int | str
        :return: SpringCheckWidget.Strike
        """
        if hasattr(value, 'encode'):
            return {'left': SpringCheckWidget.Strike.Left, 'center': SpringCheckWidget.Strike.Center, 'right': SpringCheckWidget.Strike.Right, 'none': SpringCheckWidget.Strike.NoStrike}.get(value.strip().lower(), SpringCheckWidget.Strike.Left)
        return SpringCheckWidget.Strike(int(value))

    # ---------- Helpers ----------
    def _animate(self, instant):
        """
        :param instant: bool
        :return:
        """
        target = 1.0 if self.__m_checked else 0.0  # type: float
        if instant or self.__m_reduce:
            self.__m_t.jump(target)
        else:
            k, c, m = visualSpring(VISUAL_DURATION, zetaOf(self.__m_bounce))
            self.__m_t.physicsTo(target, self.__m_motion.now(), k, c, m)
        self.__m_motion.kick()

    def _toggle(self, pointer):
        """
        :param pointer: bool
        :return:
        """
        if not self.isEnabled():
            return
        self.__m_checked = not self.__m_checked  # type: bool
        self._animate(not pointer)
        self.toggled.emit(self.__m_checked)

    def _metrics(self):
        """
        :return: dict
        """
        bs = float(self.__m_boxSize)  # type: float
        gap = min(16, max(8, round(bs * 0.43)))  # type: float
        f = pxFont(self, self.__m_fontSize, QFont.Weight(500), -0.01)  # type: QFont
        tw = textWidth(f, self.__m_label)  # type: float
        w = bs + gap + tw  # type: float
        h = max(44.0, bs + 16)  # type: float
        x = (self.width() - w) / 2.0  # type: float
        y = (self.height() - h) / 2.0  # type: float
        return dict(bs=bs, gap=gap, font=f, tw=tw, row=QRectF(x, y, w, h),
                    box=QRectF(x, y + (h - bs) / 2.0, bs, bs))

    def _setRing(self, hover):
        """
        :param hover: bool
        :return:
        """
        self.__m_ring.tweenTo(0.5 if hover else 0.28, self.__m_motion.now(), 0.12, self.__m_ease)
        self.__m_motion.kick()

    # ---------- Qt overrides ----------
    def sizeHint(self):
        """
        :return: QSize
        """
        m = self._metrics()  # type: dict
        return QSize(int(m['row'].width() + 0.999) + 16, int(m['row'].height()))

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
        self._setRing(self.isEnabled() and self._metrics()['row'].contains(e.localPos()))
        super(SpringCheckWidget, self).mouseMoveEvent(e)

    def leaveEvent(self, e):
        """
        :param e: QEvent
        :return:
        """
        self._setRing(False)
        if self.__m_down:
            self.__m_down = False  # type: bool
            self.__m_press.tweenTo(1.0, self.__m_motion.now(), 0.16, self.__m_easeOut)
        super(SpringCheckWidget, self).leaveEvent(e)

    def mousePressEvent(self, e):
        """
        :param e: QMouseEvent
        :return:
        """
        if e.button() == Qt.LeftButton and self._metrics()['row'].contains(e.localPos()):
            self.__m_down = True  # type: bool
            self.setFocus(Qt.MouseFocusReason)
            if not self.__m_reduce:
                self.__m_press.tweenTo(0.95, self.__m_motion.now(), 0.16, self.__m_easeOut)
                self.__m_motion.kick()
            e.accept()
            return
        super(SpringCheckWidget, self).mousePressEvent(e)

    def mouseReleaseEvent(self, e):
        """
        :param e: QMouseEvent
        :return:
        """
        if e.button() == Qt.LeftButton and self.__m_down:
            self.__m_down = False  # type: bool
            self.__m_press.tweenTo(1.0, self.__m_motion.now(), 0.16, self.__m_easeOut)
            if self._metrics()['row'].contains(e.localPos()):
                self._toggle(True)
            e.accept()
            return
        super(SpringCheckWidget, self).mouseReleaseEvent(e)

    def keyPressEvent(self, e):
        """
        :param e: QKeyEvent
        :return:
        """
        if e.key() in (Qt.Key_Space, Qt.Key_Return, Qt.Key_Enter) and not e.isAutoRepeat():
            self._toggle(False)
            e.accept()
            return
        super(SpringCheckWidget, self).keyPressEvent(e)

    # ---------- Painting ----------
    def paintEvent(self, event):
        """
        :param event: QPaintEvent
        :return:
        """
        m = self._metrics()  # type: dict
        p = QPainter(self)  # type: QPainter
        p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing, True)
        if not self.isEnabled():
            p.setOpacity(0.5)
        t = self.__m_t.get()  # type: float
        held = clamp01(t)  # type: float
        box = m['box']  # type: QRectF
        rad = min(float(self.__m_boxRadius), box.width() / 2.0)  # type: float
        p.save()
        p.translate(box.center())
        s = self.__m_press.get() * (1.0 + SWELL * max(0.0, t - 1.0))  # type: float
        p.scale(s, s)
        p.translate(-box.center())
        shape = QPainterPath()  # type: QPainterPath
        shape.addRoundedRect(box, rad, rad)
        p.setClipPath(shape)
        ring = 2.0 if m['bs'] >= 24 else 1.5  # type: float
        inner = QPainterPath()  # type: QPainterPath
        inner.addRoundedRect(box.adjusted(ring, ring, -ring, -ring), max(0.0, rad - ring), max(0.0, rad - ring))
        p.fillPath(shape.subtracted(inner), withAlpha(self.__m_color, clamp01(self.__m_ring.get())))
        fs = max(t, 0.0)  # type: float
        if fs > 0:
            p.save()
            p.translate(box.center())
            p.scale(fs, fs)
            p.translate(-box.center())
            p.fillPath(shape, self.__m_fillColor)
            p.restore()
        if held > 0.001 and self.__m_tick is not None:
            k = box.width() * 0.68 / 24.0  # type: float
            p.save()
            p.translate(box.center())
            p.scale(k, k)
            p.translate(-12, -12)
            pen = QPen(self.__m_checkColor, 2.6)  # type: QPen
            pen.setCapStyle(Qt.RoundCap)
            pen.setJoinStyle(Qt.RoundJoin)
            p.setPen(pen)
            p.setBrush(Qt.NoBrush)
            p.drawPath(partialPath(self.__m_tick, held))
            p.restore()
        p.restore()
        x = box.right() + m['gap']  # type: float
        row = m['row']  # type: QRectF
        p.setFont(m['font'])
        base = p.opacity()  # type: float
        p.setOpacity(base * (1.0 - (1.0 - self.__m_doneOpacity) * held))
        p.setPen(self.__m_color)
        lh = self.__m_fontSize * 1.2  # type: float
        lr = QRectF(x, row.center().y() - lh / 2.0, m['tw'] + 2, lh)  # type: QRectF
        p.drawText(lr, Qt.AlignLeft | Qt.AlignVCenter, self.__m_label)
        p.setOpacity(base)
        if self.__m_strike != SpringCheckWidget.NoStrike:
            lag = self.__m_strikeLag  # type: float
            sx = clamp01((held - lag) / (RULE_END - lag)) if RULE_END > lag else (1.0 if held >= 1 else 0.0)
            if sx > 0:
                rh = max(1.5, round(self.__m_fontSize / 6.0) / 2.0)  # type: float
                w = m['tw'] * sx  # type: float
                st = int(self.__m_strike)  # type: int
                left = x if st == 0 else (x + (m['tw'] - w) / 2.0 if st == 2 else x + m['tw'] - w)  # type: float
                rp = QPainterPath()  # type: QPainterPath
                rp.addRoundedRect(QRectF(left, lr.top() + lh * 0.46, w, rh), 2, 2)
                p.fillPath(rp, self.__m_color)
        p.end()

    # ---------- Options ----------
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
        self.updateGeometry()
        self.update()

    def isChecked(self):
        """
        :return: bool
        """
        return self.__m_checked

    @pyqtSlot(bool)
    @pyqtSlot(int)
    def setChecked(self, checked):
        """
        :param checked: bool
        :return:
        """
        checked = bool(checked)  # type: bool
        if checked == self.__m_checked:
            return
        self.__m_checked = checked  # type: bool
        self._animate(True)

    def isDisabled(self):
        """
        :return: bool
        """
        return not self.isEnabled()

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

    def getFillColor(self):
        """
        :return: QColor
        """
        return self.__m_fillColor

    @pyqtSlot(QColor)
    @pyqtSlot(Qt.GlobalColor)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setFillColor(self, fillColor):
        """
        :param fillColor: QColor | Qt.GlobalColor | int | str | QString
        :return:
        """
        fillColor = fillColor if isinstance(fillColor, QColor) else QColor(fillColor)  # type: QColor
        if fillColor == self.__m_fillColor:
            return
        self.__m_fillColor = fillColor  # type: QColor
        self.update()

    def getCheckColor(self):
        """
        :return: QColor
        """
        return self.__m_checkColor

    @pyqtSlot(QColor)
    @pyqtSlot(Qt.GlobalColor)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setCheckColor(self, checkColor):
        """
        :param checkColor: QColor | Qt.GlobalColor | int | str | QString
        :return:
        """
        checkColor = checkColor if isinstance(checkColor, QColor) else QColor(checkColor)  # type: QColor
        if checkColor == self.__m_checkColor:
            return
        self.__m_checkColor = checkColor  # type: QColor
        self.update()

    def getBoxSize(self):
        """
        :return: int
        """
        return self.__m_boxSize

    @pyqtSlot(int)
    def setBoxSize(self, boxSize):
        """
        :param boxSize: int
        :return:
        """
        boxSize = max(8, int(boxSize))  # type: int
        if boxSize == self.__m_boxSize:
            return
        self.__m_boxSize = boxSize  # type: int
        self.updateGeometry()
        self.update()

    def getBoxRadius(self):
        """
        :return: int
        """
        return self.__m_boxRadius

    @pyqtSlot(int)
    def setBoxRadius(self, boxRadius):
        """
        :param boxRadius: int
        :return:
        """
        boxRadius = max(0, int(boxRadius))  # type: int
        if boxRadius == self.__m_boxRadius:
            return
        self.__m_boxRadius = boxRadius  # type: int
        self.update()

    def getFontSize(self):
        """
        :return: float | int
        """
        return self.__m_fontSize

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setFontSize(self, fontSize):
        """
        :param fontSize: float | int
        :return:
        """
        fontSize = float(fontSize)  # type: float
        if fontSize == self.__m_fontSize:
            return
        self.__m_fontSize = fontSize  # type: float
        self.updateGeometry()
        self.update()

    def getBounce(self):
        """
        :return: float | int
        """
        return self.__m_bounce

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setBounce(self, bounce):
        """
        :param bounce: float | int
        :return:
        """
        bounce = float(bounce)  # type: float
        if bounce == self.__m_bounce:
            return
        self.__m_bounce = bounce  # type: float
        self.update()

    def getStrikeLag(self):
        """
        :return: float | int
        """
        return self.__m_strikeLag

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setStrikeLag(self, strikeLag):
        """
        :param strikeLag: float | int
        :return:
        """
        strikeLag = float(strikeLag)  # type: float
        if strikeLag == self.__m_strikeLag:
            return
        self.__m_strikeLag = strikeLag  # type: float
        self.update()

    def getDoneOpacity(self):
        """
        :return: float | int
        """
        return self.__m_doneOpacity

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setDoneOpacity(self, doneOpacity):
        """
        :param doneOpacity: float | int
        :return:
        """
        doneOpacity = float(doneOpacity)  # type: float
        if doneOpacity == self.__m_doneOpacity:
            return
        self.__m_doneOpacity = doneOpacity  # type: float
        self.update()

    def getStrike(self):
        """
        :return: SpringCheckWidget.Strike
        """
        return self.__m_strike

    @pyqtSlot(Strike)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setStrike(self, strike):
        """
        :param strike: Strike | int | str
        :return:
        """
        strike = self._toStrike(strike)  # type: Strike
        if strike == self.__m_strike:
            return
        self.__m_strike = strike  # type: Strike
        self.update()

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
        self.setAccessibleName(self.__m_ariaLabel or self.__m_label)

    # ---------- Properties ----------
    Q_ENUMS(Strike)
    label = pyqtProperty('QString', fget=getLabel, fset=setLabel)  # type: pyqtProperty
    checked = pyqtProperty(bool, fget=isChecked, fset=setChecked)  # type: pyqtProperty
    disabled = pyqtProperty(bool, fget=isDisabled, fset=QWidget.setDisabled)  # type: pyqtProperty
    color = pyqtProperty(QColor, fget=getColor, fset=setColor)  # type: pyqtProperty
    fillColor = pyqtProperty(QColor, fget=getFillColor, fset=setFillColor)  # type: pyqtProperty
    checkColor = pyqtProperty(QColor, fget=getCheckColor, fset=setCheckColor)  # type: pyqtProperty
    boxSize = pyqtProperty(int, fget=getBoxSize, fset=setBoxSize)  # type: pyqtProperty
    boxRadius = pyqtProperty(int, fget=getBoxRadius, fset=setBoxRadius)  # type: pyqtProperty
    fontSize = pyqtProperty(float, fget=getFontSize, fset=setFontSize)  # type: pyqtProperty
    bounce = pyqtProperty(float, fget=getBounce, fset=setBounce)  # type: pyqtProperty
    strikeLag = pyqtProperty(float, fget=getStrikeLag, fset=setStrikeLag)  # type: pyqtProperty
    doneOpacity = pyqtProperty(float, fget=getDoneOpacity, fset=setDoneOpacity)  # type: pyqtProperty
    strike = pyqtProperty(Strike, fget=getStrike, fset=setStrike)  # type: pyqtProperty
    ariaLabel = pyqtProperty('QString', fget=getAriaLabel, fset=setAriaLabel)  # type: pyqtProperty
