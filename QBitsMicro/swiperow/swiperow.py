# -*- coding: utf-8 -*-
"""
SwipeRowWidget: a swipeable list row, ported from React Bits "SwipeRow" (Micro).
- Drag the row sideways to reveal its action drawer (rubber-banded past the ends); release snaps open or
  closed using the projected momentum, or flicks.
- Past commitAt of the width (fullSwipe) the primary action's block spreads across the drawer; releasing
  there commits it: the row slides out, folds its height to 0 (collapseMs) and emits committed(action).
- Click an action to run it ("dismiss" actions and the primary one fold the row). Keyboard: arrow
  toward the drawer opens it, the other arrow / Escape closes, Delete commits the primary action.
actions: list of {id, label, icon (bundled name or QIcon), color, dismiss}; the first is the primary.
"""
from ManyQt.QtCore import Qt, QRectF, QPointF, QSize, pyqtSignal, pyqtSlot, pyqtProperty, Q_ENUMS, QEasingCurve, \
    QTimer, QElapsedTimer, QByteArray
from ManyQt.QtGui import QPainter, QColor, QPainterPath, QFont, QIcon, QFontMetricsF
from ManyQt.QtWidgets import QSizePolicy, QWidget
from ManyQt.QtSvg import QSvgRenderer
from math import sqrt, exp
from enum import IntEnum
from os import environ

HYST = 10.0  # type: float
FLICK = 110.0  # type: float
DECEL = 0.998  # type: float
VMAX = 1500.0  # type: float
DEFAULT_ACTIONS = [{'id': 'delete', 'label': 'Delete', 'icon': 'Delete02Icon'}]  # type: list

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
    "Delete02Icon": [["path", {"d": "M19.5 5.5L18.8803 15.5251C18.7219 18.0864 18.6428 19.3671 18.0008 20.2879C17.6833 20.7431 17.2747 21.1273 16.8007 21.416C15.8421 22 14.559 22 11.9927 22C9.42312 22 8.1383 22 7.17905 21.4149C6.7048 21.1257 6.296 20.7408 5.97868 20.2848C5.33688 19.3626 5.25945 18.0801 5.10461 15.5152L4.5 5.5", "stroke": "currentColor", "strokeLinecap": "round", "strokeWidth": "1.5"}],
    ["path", {"d": "M3 5.5H21M16.0557 5.5L15.3731 4.09173C14.9196 3.15626 14.6928 2.68852 14.3017 2.39681C14.215 2.3321 14.1231 2.27454 14.027 2.2247C13.5939 2 13.0741 2 12.0345 2C10.9688 2 10.436 2 9.99568 2.23412C9.8981 2.28601 9.80498 2.3459 9.71729 2.41317C9.32164 2.7167 9.10063 3.20155 8.65861 4.17126L8.05292 5.5", "stroke": "currentColor", "strokeLinecap": "round", "strokeWidth": "1.5"}],
    ["path", {"d": "M9.5 16.5L9.5 10.5", "stroke": "currentColor", "strokeLinecap": "round", "strokeWidth": "1.5"}],
    ["path", {"d": "M14.5 16.5L14.5 10.5", "stroke": "currentColor", "strokeLinecap": "round", "strokeWidth": "1.5"}]], "Archive02Icon": [["path", {"d": "M7 21H16.9999C19.3569 21 20.5354 21 21.2677 20.2678C21.9999 19.5355 21.9999 18.357 21.9999 16C21.9999 13.643 21.9999 12.4645 21.2677 11.7322C20.5354 11 19.3569 11 16.9999 11H7C4.64302 11 3.46453 11 2.7323 11.7322C2.00007 12.4644 2.00005 13.6429 2 15.9999C1.99995 18.357 1.99993 19.5355 2.73217 20.2677C3.4644 21 4.64294 21 7 21Z", "stroke": "currentColor", "strokeLinecap": "round", "strokeLinejoin": "round", "strokeWidth": "1.5"}],
    ["path", {"d": "M4 11C4.00005 9.59977 4.00008 8.89966 4.27263 8.36485C4.5123 7.89455 4.89469 7.51218 5.365 7.27253C5.89981 7 6.59993 7 8.00015 7H16C17.4001 7 18.1002 7 18.635 7.27248C19.1054 7.51217 19.4878 7.89462 19.7275 8.36502C20 8.8998 20 9.59987 20 11", "stroke": "currentColor", "strokeLinecap": "round", "strokeLinejoin": "round", "strokeWidth": "1.5"}],
    ["path", {"d": "M6 7C6.00004 5.5998 6.00006 4.89969 6.27259 4.3649C6.51227 3.89457 6.89467 3.51218 7.36501 3.27252C7.89981 3 8.59991 3 10.0001 3H14C15.4001 3 16.1002 3 16.635 3.27248C17.1054 3.51217 17.4878 3.89462 17.7275 4.36502C18 4.8998 18 5.59987 18 7", "stroke": "currentColor", "strokeLinecap": "round", "strokeLinejoin": "round", "strokeWidth": "1.5"}],
    ["path", {"d": "M16 15L15.7 15.4C15.1111 16.1851 14.8167 16.5777 14.3944 16.7889C13.9721 17 13.4814 17 12.5 17H11.5C10.5186 17 10.0279 17 9.60557 16.7889C9.18328 16.5777 8.88885 16.1851 8.3 15.4L8 15", "stroke": "currentColor", "strokeLinecap": "round", "strokeLinejoin": "round", "strokeWidth": "1.5"}]], "Flag02Icon": [["path", {"d": "M4 7L4 21", "stroke": "currentColor", "strokeLinecap": "round", "strokeLinejoin": "round", "strokeWidth": "1.5"}],
    ["path", {"d": "M11.7576 3.90865C8.45236 2.22497 5.85125 3.21144 4.55426 4.2192C4.32048 4.40085 4.20358 4.49167 4.10179 4.69967C4 4.90767 4 5.10138 4 5.4888V14.7319C4.9697 13.6342 7.87879 11.9328 11.7576 13.9086C15.224 15.6744 18.1741 14.9424 19.5697 14.1795C19.7633 14.0737 19.8601 14.0207 19.9301 13.9028C20 13.7849 20 13.6569 20 13.4009V5.87389C20 5.04538 20 4.63113 19.8027 4.48106C19.6053 4.33099 19.1436 4.459 18.2202 4.71504C16.64 5.15319 14.3423 5.22532 11.7576 3.90865Z", "stroke": "currentColor", "strokeLinecap": "round", "strokeLinejoin": "round", "strokeWidth": "1.5"}]]}  # type: dict
_ICON_CACHE = {}  # type: dict


def rubber(o, dim, c):
    """
    :param o: float | int
    :param dim: float | int
    :param c: float | int
    :return: float | int
    """
    return o * dim * c / (dim + c * abs(o))


def unrubber(y, dim, c):
    """
    :param y: float | int
    :param dim: float | int
    :param c: float | int
    :return: float | int
    """
    return y * dim / (c * max(1.0, dim - abs(y)))


def project(v):
    """
    :param v: (float | int) px / s.
    :return: float | int
    """
    return (v / 1000.0) * DECEL / (1.0 - DECEL)


def velocityOf(hist):
    """
    :param hist: list
    :return: float | int
    """
    if len(hist) < 2:
        return 0.0
    (t0, x0), (t1, x1) = hist[0], hist[-1]
    return (x1 - x0) / max(1.0, t1 - t0) * 1000.0


def onColor(c):
    """
    :param c: QColor
    :return: QColor
    """
    return QColor('#111111') if (c.red() * 299 + c.green() * 587 + c.blue() * 114) / 1000.0 >= 150 else QColor('#ffffff')


class SwipeRowWidget(QWidget):
    """
    SwipeRowWidget class.
    """

    class Direction(IntEnum):
        """
        Direction enumeration class.
        """
        Left = 0  # type: int
        Right = 1  # type: int

    Left = Direction.Left  # type: int
    Right = Direction.Right  # type: int

    openChanged = pyqtSignal(bool)  # type: pyqtSignal
    actionTriggered = pyqtSignal(object)  # type: pyqtSignal
    committed = pyqtSignal(object)  # type: pyqtSignal

    def __init__(self, *args, **kwargs):
        """
        :param title: (str | unicode | QString) row text (React children: see renderContent).
        :param subtitle: str | unicode | QString
        :param renderContent: (any) callable(painter, rect) painting the row content.
        :param actions: list
        :param actionColor: QColor | Qt.GlobalColor | int | str | QString
        :param drawerColor: QColor | Qt.GlobalColor | int | str | QString
        :param rowColor: QColor | Qt.GlobalColor | int | str | QString
        :param textColor: QColor | Qt.GlobalColor | int | str | QString
        :param height: int
        :param radius: int
        :param actionWidth: int
        :param direction: Direction | int | str
        :param snapBounce: float | int
        :param resistance: float | int
        :param collapseMs: int
        :param commitAt: float | int
        :param fullSwipe: bool
        :param disabled: bool
        :param open: bool
        :param closeOnAction: bool
        :param label: str | unicode | QString
        :param openChanged: callable | None (alias: onOpenChange)
        :param actionTriggered: callable | None (alias: onAction)
        :param committed: callable | None (alias: onCommit)
        :param args: any
        :param kwargs: any
        """
        title = kwargs.pop('title', 'List item')  # type: str
        subtitle = kwargs.pop('subtitle', '')  # type: str
        renderContent = kwargs.pop('renderContent', None)  # type: any
        actions = kwargs.pop('actions', DEFAULT_ACTIONS)  # type: list
        actionColor = kwargs.pop('actionColor', '#e5484d')  # type: QColor
        drawerColor = kwargs.pop('drawerColor', '#3f3f46')  # type: QColor
        rowColor = kwargs.pop('rowColor', '#27272a')  # type: QColor
        textColor = kwargs.pop('textColor', '#f5f5f5')  # type: QColor
        height = kwargs.pop('height', 64)  # type: int
        radius = kwargs.pop('radius', 16)  # type: int
        actionWidth = kwargs.pop('actionWidth', 80)  # type: int
        direction = kwargs.pop('direction', 'left')  # type: Direction
        snapBounce = kwargs.pop('snapBounce', 0.2)  # type: float
        resistance = kwargs.pop('resistance', 0.55)  # type: float
        collapseMs = kwargs.pop('collapseMs', 200)  # type: int
        commitAt = kwargs.pop('commitAt', 0.6)  # type: float
        fullSwipe = kwargs.pop('fullSwipe', True)  # type: bool
        disabled = kwargs.pop('disabled', False)  # type: bool
        open_ = kwargs.pop('open', False)  # type: bool
        closeOnAction = kwargs.pop('closeOnAction', True)  # type: bool
        label = kwargs.pop('label', 'List item')  # type: str
        openChanged = kwargs.pop('openChanged', kwargs.pop('onOpenChange', None))  # type: callable | None
        actionTriggered = kwargs.pop('actionTriggered', kwargs.pop('onAction', None))  # type: callable | None
        committed = kwargs.pop('committed', kwargs.pop('onCommit', None))  # type: callable | None
        super(SwipeRowWidget, self).__init__(*args, **kwargs)
        # Options.
        self.__m_title = '' if title is None else u'{}'.format(title)  # type: str
        self.__m_subtitle = '' if subtitle is None else u'{}'.format(subtitle)  # type: str
        self.__m_renderContent = renderContent  # type: any
        self.__m_actions = list(actions) if actions is not None else []  # type: list
        self.__m_actionColor = actionColor if isinstance(actionColor, QColor) else QColor(actionColor)  # type: QColor
        self.__m_drawerColor = drawerColor if isinstance(drawerColor, QColor) else QColor(drawerColor)  # type: QColor
        self.__m_rowColor = rowColor if isinstance(rowColor, QColor) else QColor(rowColor)  # type: QColor
        self.__m_textColor = textColor if isinstance(textColor, QColor) else QColor(textColor)  # type: QColor
        self.__m_height = max(24, int(height))  # type: int
        self.__m_radius = max(0, int(radius))  # type: int
        self.__m_actionWidth = max(20, int(actionWidth))  # type: int
        self.__m_direction = self._toDirection(direction)  # type: Direction
        self.__m_snapBounce = float(snapBounce)  # type: float
        self.__m_resistance = min(1.0, max(0.05, float(resistance)))  # type: float
        self.__m_collapseMs = max(0, int(collapseMs))  # type: int
        self.__m_commitAt = float(commitAt)  # type: float
        self.__m_fullSwipe = bool(fullSwipe)  # type: bool
        self.__m_open = bool(open_)  # type: bool
        self.__m_closeOnAction = bool(closeOnAction)  # type: bool
        self.__m_label = '' if label is None else u'{}'.format(label)  # type: str
        if callable(openChanged):
            self.openChanged.connect(openChanged)
        if callable(actionTriggered):
            self.actionTriggered.connect(actionTriggered)
        if callable(committed):
            self.committed.connect(committed)
        self.__m_reduce = prefersReducedMotionEnv()  # type: bool
        self.__m_easeOut = bezierEasing(0.23, 1.0, 0.32, 1.0)  # type: QEasingCurve
        self.__m_ease = bezierEasing(0.25, 0.1, 0.25, 1.0)  # type: QEasingCurve
        self.__m_motion = MotionClock(self, self._frame)  # type: MotionClock
        self.__m_x = self.__m_motion.add(MotionValue(0.0))  # type: MotionValue
        self.__m_spread = self.__m_motion.add(MotionValue(0.0))  # type: MotionValue
        self.__m_landed = self.__m_motion.add(MotionValue(0.0))  # type: MotionValue
        self._fold = self.__m_motion.add(MotionValue(float(self.__m_height)))  # type: MotionValue
        self.__m_phase = 'idle'  # type: str
        self.__m_grip = None  # type: dict | None
        self.__m_heading = None  # type: float | None
        self.__m_hoverAct = -1  # type: int
        if self.__m_open:
            self.__m_x.jump(self._s() * self._D())
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMouseTracking(True)
        self.setCursor(Qt.OpenHandCursor)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setAccessibleName(self.__m_label)
        self._applyHeight()
        self.setDisabled(bool(disabled))

    @staticmethod
    def _toDirection(value):
        """
        :param value: Direction | int | str
        :return: SwipeRowWidget.Direction
        """
        if hasattr(value, 'encode'):
            return {'left': SwipeRowWidget.Direction.Left, 'right': SwipeRowWidget.Direction.Right}.get(value.strip().lower(), SwipeRowWidget.Direction.Left)
        return SwipeRowWidget.Direction(int(value))

    # ---------- Helpers ----------
    def _s(self):
        """
        :return: (int) -1 for a drawer on the right (swipe left), +1 otherwise.
        """
        return -1 if self.__m_direction == SwipeRowWidget.Left else 1

    def _D(self):
        """
        :return: float | int
        """
        return float(len(self.__m_actions) * self.__m_actionWidth)

    def _W(self):
        """
        :return: float | int
        """
        return float(max(1, self.width()))

    def _c(self):
        """
        :return: float | int
        """
        return clamp(self.__m_resistance, 0.05, 1.0)

    def _commitPoint(self):
        """
        :return: float | int
        """
        return max(self.__m_commitAt * self._W(), self._D() + self.__m_actionWidth / 2.0)

    def _canCommit(self):
        """
        :return: bool
        """
        return self.__m_fullSwipe and bool(self.__m_actions) and self._commitPoint() <= self._W()

    def _map(self, raw):
        """
        Pointer travel -> exposed width (rubber-banded).
        :param raw: float | int
        :return: float | int
        """
        W, D, c = self._W(), self._D(), self._c()
        if raw < 0:
            return rubber(raw, W, c)
        if raw <= D:
            return raw
        if not self._canCommit():
            return D + rubber(raw - D, W, c)
        C = self._commitPoint()  # type: float
        knee = D + (C - D) / c  # type: float
        return D + c * (raw - D) if raw <= knee else C + rubber(raw - knee, W, c)

    def _inv(self, ex):
        """
        :param ex: float | int
        :return: float | int
        """
        W, D, c = self._W(), self._D(), self._c()
        if ex < 0:
            return unrubber(ex, W, c)
        if ex <= D:
            return ex
        if not self._canCommit():
            return D + unrubber(ex - D, W, c)
        C = self._commitPoint()  # type: float
        knee = D + (C - D) / c  # type: float
        return D + (ex - D) / c if ex <= C else knee + unrubber(ex - C, W, c)

    def _exposed(self):
        """
        :return: float | int
        """
        return self._s() * self.__m_x.get()

    def _applyHeight(self):
        """
        :return:
        """
        self.setFixedHeight(max(0, int(round(self._fold.get()))))

    def _setOpen(self, nxt):
        """
        :param nxt: bool
        :return:
        """
        if nxt == self.__m_open:
            return
        self.__m_open = nxt  # type: bool
        self.openChanged.emit(nxt)

    def _settle(self, target, v=0.0):
        """
        :param target: (float | int) exposed width.
        :param v: (float | int) release velocity (exposed px / s).
        :return:
        """
        self.__m_heading = target  # type: float | None
        now = self.__m_motion.now()  # type: float
        s = self._s()  # type: int
        if self.__m_reduce:
            self.__m_x.tweenTo(s * target, now, 0.2, self.__m_easeOut)
        elif abs(v) >= FLICK:
            self.__m_x.springTo(s * target, now, 0.4, self.__m_snapBounce, velocity=s * clamp(v, -VMAX, VMAX))
        else:
            self.__m_x.springTo(s * target, now, 0.3, 0.0, velocity=s * v)
        self.__m_motion.kick()

    def _setSpread(self, on):
        """
        :param on: bool
        :return:
        """
        if (self.__m_spread.target == 1.0) == on:
            return
        if self.__m_reduce:
            self.__m_spread.jump(1.0 if on else 0.0)
        else:
            self.__m_spread.springTo(1.0 if on else 0.0, self.__m_motion.now(), 0.3, 0.0)
        self.__m_motion.kick()

    def _commit(self, a, viaKey, v=0.0):
        """
        :param a: dict
        :param viaKey: bool
        :param v: float | int
        :return:
        """
        leap = a is self.__m_actions[0]  # type: bool
        self.__m_phase = 'committing'  # type: str
        self._setOpen(False)
        now = self.__m_motion.now()  # type: float
        s = self._s()  # type: int

        def fold():
            """
            :return:
            """
            self.__m_phase = 'collapsing'  # type: str
            self._fold.tweenTo(0.0, self.__m_motion.now(), self.__m_collapseMs / 1000.0, self.__m_easeOut,
                               onDone=lambda: self.committed.emit(a))
            self.__m_motion.kick()

        if viaKey or self.__m_reduce:
            if leap:
                self.__m_spread.jump(1.0)
                self.__m_landed.jump(1.0)
            if viaKey:
                self.__m_x.jump(s * self._W())
                fold()
            else:
                self.__m_x.tweenTo(s * self._W(), now, 0.2, self.__m_easeOut, onDone=fold)
            self.__m_motion.kick()
            return
        if leap:
            if self.__m_spread.get() < 1:
                self.__m_spread.springTo(1.0, now, 0.3, 0.0)
            self.__m_landed.springTo(1.0, now, 0.3, 0.0)
        self.__m_x.springTo(s * self._W(), now, 0.3, 0.0, velocity=s * v, onDone=fold)
        self.__m_motion.kick()

    def _external(self):
        """
        setOpened() from outside.
        :return:
        """
        if not hasattr(self, '_SwipeRowWidget__m_x') or self.__m_grip is not None or self.__m_phase != 'idle':
            return
        target = self._D() if self.__m_open else 0.0  # type: float
        if self.__m_heading == target:
            return
        if abs(self._exposed() - target) > 0.5:
            self._settle(target)

    def _frame(self, now, dt):
        """
        :param now: float | int
        :param dt: float | int
        :return: bool
        """
        if self.__m_phase == 'collapsing':
            self._applyHeight()
        return False

    def _layout(self):
        """
        Current rects of the drawer actions (widget coordinates).
        :return: list[tuple] (index, rect, fill color)
        """
        W, A, D = self._W(), float(self.__m_actionWidth), self._D()
        h = float(self.__m_height)  # type: float
        s = self._s()  # type: int
        e = self._exposed()  # type: float
        rail = -s * max(0.0, D - e)  # type: float
        out = []  # type: list
        for i, a in enumerate(self.__m_actions[1:]):
            x = (W - (i + 2) * A) if s < 0 else (i + 1) * A  # type: float
            col = QColor(a['color']) if a.get('color') else self.__m_drawerColor  # type: QColor
            out.append((i + 1, QRectF(x + rail, 0, A, h), col))
        shift = clamp01(self.__m_spread.get()) * max(0.0, e - A)  # type: float
        bx = (W - A if s < 0 else -(W - A)) + rail + s * shift  # type: float
        out.append((0, QRectF(bx, 0, W, h), self.__m_actionColor))
        return out

    def _actionAt(self, pos):
        """
        :param pos: QPointF
        :return: int
        """
        if self._exposed() < 4:
            return -1
        W, A = self._W(), float(self.__m_actionWidth)
        e = self._exposed()  # type: float
        if (self._s() < 0 and pos.x() < W - e) or (self._s() > 0 and pos.x() > e):
            return -1
        for i, r, col in reversed(self._layout()):
            hit = r if i else QRectF(r.left() if self._s() < 0 else r.right() - A, 0, A, r.height())
            if hit.contains(pos):
                return i
        return -1

    def _act(self, i, viaKey):
        """
        :param i: int
        :param viaKey: bool
        :return:
        """
        if self.__m_phase != 'idle':
            return
        a = self.__m_actions[i]  # type: dict
        self.actionTriggered.emit(a)
        if i == 0 or a.get('dismiss'):
            self._commit(a, viaKey)
            return
        cb = a.get('onSelect')
        if callable(cb):
            cb()
        if not self.__m_closeOnAction:
            return
        self._setOpen(False)
        self._settle(0.0)

    # ---------- Public API ----------
    @pyqtSlot()
    def restore(self):
        """
        Bring a committed (folded) row back.
        :return:
        """
        self.__m_phase = 'idle'  # type: str
        self.__m_x.jump(0.0)
        self.__m_spread.jump(0.0)
        self.__m_landed.jump(0.0)
        self.__m_heading = 0.0  # type: float | None
        self._fold.tweenTo(float(self.__m_height), self.__m_motion.now(), self.__m_collapseMs / 1000.0, self.__m_easeOut)
        self.__m_phase = 'collapsing'  # type: str
        self.__m_motion.kick()
        self._fold.onDone = lambda: setattr(self, '_SwipeRowWidget__m_phase', 'idle')

    # ---------- Qt overrides ----------
    def sizeHint(self):
        """
        :return: QSize
        """
        return QSize(360, self.__m_height)

    def minimumSizeHint(self):
        """
        :return: QSize
        """
        return QSize(self.__m_actionWidth * 2, 0)

    def mousePressEvent(self, e):
        """
        :param e: QMouseEvent
        :return:
        """
        if e.button() != Qt.LeftButton or self.__m_phase != 'idle' or self.__m_grip is not None or not self.__m_actions:
            super(SwipeRowWidget, self).mousePressEvent(e)
            return
        self.setFocus(Qt.MouseFocusReason)
        i = self._actionAt(e.localPos())  # type: int
        if i >= 0:
            self.__m_grip = dict(action=i)
            e.accept()
            return
        self.__m_x.stop()
        self.__m_heading = None  # type: float | None
        self.__m_grip = dict(x0=e.localPos().x(), y0=e.localPos().y(), grab=None, moved=False, hist=[])
        e.accept()

    def mouseMoveEvent(self, e):
        """
        :param e: QMouseEvent
        :return:
        """
        g = self.__m_grip  # type: dict | None
        if g is None or 'action' in g:
            i = self._actionAt(e.localPos())  # type: int
            if i != self.__m_hoverAct:
                self.__m_hoverAct = i  # type: int
                self.setCursor(Qt.PointingHandCursor if i >= 0 else Qt.OpenHandCursor)
                self.update()
            super(SwipeRowWidget, self).mouseMoveEvent(e)
            return
        s = self._s()  # type: int
        x = e.localPos().x()  # type: float
        if g['grab'] is None:
            dx, dy = x - g['x0'], e.localPos().y() - g['y0']
            if abs(dx) < HYST or abs(dx) < abs(dy):
                return
            g['grab'] = s * (g['x0'] + (1 if dx > 0 else -1) * HYST) - self._inv(self._exposed())
            g['moved'] = True
            self.setCursor(Qt.ClosedHandCursor)
        ex = self._map(s * x - g['grab'])  # type: float
        self.__m_x.jump(s * ex)
        g['hist'].append((self.__m_motion.now() * 1000.0, ex))
        if len(g['hist']) > 4:
            g['hist'].pop(0)
        self._setSpread(self._canCommit() and ex >= self._commitPoint())
        self.__m_motion.kick()

    def mouseReleaseEvent(self, e):
        """
        :param e: QMouseEvent
        :return:
        """
        g = self.__m_grip  # type: dict | None
        if g is None or e.button() != Qt.LeftButton:
            super(SwipeRowWidget, self).mouseReleaseEvent(e)
            return
        self.__m_grip = None  # type: dict | None
        self.setCursor(Qt.OpenHandCursor)
        if 'action' in g:
            if self._actionAt(e.localPos()) == g['action']:
                self._act(g['action'], False)
            return
        ex = self._exposed()  # type: float
        v = velocityOf(g['hist'])  # type: float
        if not g['moved']:
            if self.__m_open:
                self._setOpen(False)
                self._settle(0.0)
            return
        if self.__m_actions and self._canCommit() and ex >= self._commitPoint():
            self._commit(self.__m_actions[0], False, v)
            return
        D = self._D()  # type: float
        target = (D if v > 0 else 0.0) if abs(v) >= FLICK else (D if ex + project(v) > D / 2.0 else 0.0)  # type: float
        self._setSpread(False)
        self._setOpen(target == D)
        self._settle(target, v)

    def keyPressEvent(self, e):
        """
        :param e: QKeyEvent
        :return:
        """
        if self.__m_phase != 'idle' or not self.__m_actions:
            super(SwipeRowWidget, self).keyPressEvent(e)
            return
        s = self._s()  # type: int
        openKey = Qt.Key_Left if s < 0 else Qt.Key_Right  # type: int
        closeKey = Qt.Key_Right if s < 0 else Qt.Key_Left  # type: int
        k = e.key()  # type: int
        toggle = k in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space)  # type: bool
        if k == openKey or (toggle and not self.__m_open):
            self.__m_heading = self._D()  # type: float | None
            self.__m_x.jump(s * self._D())
            self._setOpen(True)
        elif k in (closeKey, Qt.Key_Escape) or (toggle and self.__m_open):
            self.__m_heading = 0.0  # type: float | None
            self.__m_x.jump(0.0)
            self._setOpen(False)
        elif k in (Qt.Key_Delete, Qt.Key_Backspace) and self.__m_open and self._canCommit():
            self._commit(self.__m_actions[0], True)
        else:
            super(SwipeRowWidget, self).keyPressEvent(e)
            return
        self.update()
        e.accept()

    # ---------- Painting ----------
    def paintEvent(self, event):
        """
        :param event: QPaintEvent
        :return:
        """
        p = QPainter(self)  # type: QPainter
        p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing, True)
        h = float(self.__m_height)  # type: float
        W = self._W()  # type: float
        fold = self._fold.get()  # type: float
        op = clamp01(fold / h) if self.__m_phase == 'collapsing' else 1.0  # type: float
        if not self.isEnabled():
            op *= 0.55
        p.setOpacity(op)
        clip = QPainterPath()  # type: QPainterPath
        clip.addRoundedRect(QRectF(0, 0, W, h), self.__m_radius, self.__m_radius)
        p.setClipPath(clip)
        p.setClipRect(QRectF(0, 0, W, max(0.0, fold)), Qt.IntersectClip)
        p.fillPath(clip, self.__m_rowColor)
        e = self._exposed()  # type: float
        if e > 0.5:
            s = self._s()  # type: int
            D, A = self._D(), float(self.__m_actionWidth)
            rail = -s * max(0.0, D - e)  # type: float
            p.fillRect(QRectF(rail, 0, W, h), self.__m_drawerColor)
            font = pxFont(self, 11, QFont.Weight(500), 0.01)  # type: QFont
            p.setFont(font)
            shift = clamp01(self.__m_spread.get()) * max(0.0, e - A)  # type: float
            for i, r, col in self._layout():
                p.fillRect(r, col)
                a = self.__m_actions[i]  # type: dict
                if i == 0:
                    gx = r.left() if s < 0 else r.right() - A  # type: float
                    gx += -s * clamp01(self.__m_landed.get()) * (shift - (W - A) / 2.0)
                    cell = QRectF(gx, 0, A, h)  # type: QRectF
                else:
                    cell = r  # type: QRectF
                if i == self.__m_hoverAct:
                    p.fillRect(cell, QColor(255, 255, 255, 20))
                ink = onColor(col)  # type: QColor
                icon = a.get('icon') or ('Delete02Icon' if i == 0 else None)
                th = (20 + 4 + 11) if icon else 11  # type: float
                y = cell.center().y() - th / 2.0  # type: float
                if icon:
                    box = QRectF(cell.center().x() - 10, y, 20, 20)  # type: QRectF
                    if isinstance(icon, QIcon):
                        p.drawPixmap(box.toRect(), icon.pixmap(20, 20))
                    else:
                        drawIcon(p, box, icon, ink, 2)
                    y += 24
                p.setPen(ink)
                p.drawText(QRectF(cell.left(), y, A, 12), Qt.AlignHCenter | Qt.AlignVCenter, u'{}'.format(a.get('label', '')))
        # Surface.
        xs = self.__m_x.get()  # type: float
        surf = QRectF(xs, 0, W, h)  # type: QRectF
        p.fillRect(surf, self.__m_rowColor)
        if callable(self.__m_renderContent):
            p.save()
            p.translate(xs, 0)
            self.__m_renderContent(p, QRectF(0, 0, W, h))
            p.restore()
        else:
            tf = pxFont(self, 15, QFont.Weight(500))  # type: QFont
            sf = pxFont(self, 13)  # type: QFont
            p.setPen(self.__m_textColor)
            p.setFont(tf)
            if self.__m_subtitle:
                p.drawText(QRectF(xs + 16, 0, W - 32, h / 2.0 + 1), Qt.AlignLeft | Qt.AlignBottom, self.__m_title)
                p.setFont(sf)
                p.setPen(withAlpha(self.__m_textColor, 0.55))
                p.drawText(QRectF(xs + 16, h / 2.0 + 3, W - 32, h / 2.0), Qt.AlignLeft | Qt.AlignTop, self.__m_subtitle)
            else:
                p.drawText(QRectF(xs + 16, 0, W - 32, h), Qt.AlignLeft | Qt.AlignVCenter, self.__m_title)
        if self.hasFocus() and self.__m_phase == 'idle':
            pen = p.pen()
            pen.setColor(withAlpha(self.__m_textColor, 0.4))
            pen.setWidthF(2)
            p.setPen(pen)
            p.setBrush(Qt.NoBrush)
            p.setClipping(False)
            p.drawRoundedRect(QRectF(1, 1, W - 2, h - 2), self.__m_radius, self.__m_radius)
        p.end()

    # ---------- Options ----------
    def getTitle(self):
        """
        :return: str | unicode | QString
        """
        return self.__m_title

    @pyqtSlot('QString')
    @pyqtSlot(str)
    def setTitle(self, title):
        """
        :param title: str | unicode | QString
        :return:
        """
        title = '' if title is None else u'{}'.format(title)  # type: str
        if title == self.__m_title:
            return
        self.__m_title = title  # type: str
        self.update()

    def getSubtitle(self):
        """
        :return: str | unicode | QString
        """
        return self.__m_subtitle

    @pyqtSlot('QString')
    @pyqtSlot(str)
    def setSubtitle(self, subtitle):
        """
        :param subtitle: str | unicode | QString
        :return:
        """
        subtitle = '' if subtitle is None else u'{}'.format(subtitle)  # type: str
        if subtitle == self.__m_subtitle:
            return
        self.__m_subtitle = subtitle  # type: str
        self.update()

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

    def getSwipeActions(self):
        """
        :return: list
        """
        return self.__m_actions

    @pyqtSlot('QVariant')
    def setSwipeActions(self, actions):
        """
        :param actions: list
        :return:
        """
        actions = list(actions) if actions is not None else []  # type: list
        self.__m_actions = actions  # type: list
        self.update()

    def getActionColor(self):
        """
        :return: QColor
        """
        return self.__m_actionColor

    @pyqtSlot(QColor)
    @pyqtSlot(Qt.GlobalColor)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setActionColor(self, actionColor):
        """
        :param actionColor: QColor | Qt.GlobalColor | int | str | QString
        :return:
        """
        actionColor = actionColor if isinstance(actionColor, QColor) else QColor(actionColor)  # type: QColor
        if actionColor == self.__m_actionColor:
            return
        self.__m_actionColor = actionColor  # type: QColor
        self.update()

    def getDrawerColor(self):
        """
        :return: QColor
        """
        return self.__m_drawerColor

    @pyqtSlot(QColor)
    @pyqtSlot(Qt.GlobalColor)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setDrawerColor(self, drawerColor):
        """
        :param drawerColor: QColor | Qt.GlobalColor | int | str | QString
        :return:
        """
        drawerColor = drawerColor if isinstance(drawerColor, QColor) else QColor(drawerColor)  # type: QColor
        if drawerColor == self.__m_drawerColor:
            return
        self.__m_drawerColor = drawerColor  # type: QColor
        self.update()

    def getRowColor(self):
        """
        :return: QColor
        """
        return self.__m_rowColor

    @pyqtSlot(QColor)
    @pyqtSlot(Qt.GlobalColor)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setRowColor(self, rowColor):
        """
        :param rowColor: QColor | Qt.GlobalColor | int | str | QString
        :return:
        """
        rowColor = rowColor if isinstance(rowColor, QColor) else QColor(rowColor)  # type: QColor
        if rowColor == self.__m_rowColor:
            return
        self.__m_rowColor = rowColor  # type: QColor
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

    def getRowHeight(self):
        """
        :return: int
        """
        return self.__m_height

    @pyqtSlot(int)
    def setRowHeight(self, height):
        """
        :param height: int
        :return:
        """
        height = max(24, int(height))  # type: int
        if height == self.__m_height:
            return
        self.__m_height = height  # type: int
        self._fold.jump(float(self.__m_height))
        self._applyHeight()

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

    def getActionWidth(self):
        """
        :return: int
        """
        return self.__m_actionWidth

    @pyqtSlot(int)
    def setActionWidth(self, actionWidth):
        """
        :param actionWidth: int
        :return:
        """
        actionWidth = max(20, int(actionWidth))  # type: int
        if actionWidth == self.__m_actionWidth:
            return
        self.__m_actionWidth = actionWidth  # type: int
        self.update()

    def getDirection(self):
        """
        :return: SwipeRowWidget.Direction
        """
        return self.__m_direction

    @pyqtSlot(Direction)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setDirection(self, direction):
        """
        :param direction: Direction | int | str
        :return:
        """
        direction = self._toDirection(direction)  # type: Direction
        if direction == self.__m_direction:
            return
        self.__m_direction = direction  # type: Direction
        self.update()

    def getSnapBounce(self):
        """
        :return: float | int
        """
        return self.__m_snapBounce

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setSnapBounce(self, snapBounce):
        """
        :param snapBounce: float | int
        :return:
        """
        snapBounce = float(snapBounce)  # type: float
        if snapBounce == self.__m_snapBounce:
            return
        self.__m_snapBounce = snapBounce  # type: float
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
        resistance = min(1.0, max(0.05, float(resistance)))  # type: float
        if resistance == self.__m_resistance:
            return
        self.__m_resistance = resistance  # type: float
        self.update()

    def getCollapseMs(self):
        """
        :return: int
        """
        return self.__m_collapseMs

    @pyqtSlot(int)
    def setCollapseMs(self, collapseMs):
        """
        :param collapseMs: int
        :return:
        """
        collapseMs = max(0, int(collapseMs))  # type: int
        if collapseMs == self.__m_collapseMs:
            return
        self.__m_collapseMs = collapseMs  # type: int
        self.update()

    def getCommitAt(self):
        """
        :return: float | int
        """
        return self.__m_commitAt

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setCommitAt(self, commitAt):
        """
        :param commitAt: float | int
        :return:
        """
        commitAt = float(commitAt)  # type: float
        if commitAt == self.__m_commitAt:
            return
        self.__m_commitAt = commitAt  # type: float
        self.update()

    def isFullSwipe(self):
        """
        :return: bool
        """
        return self.__m_fullSwipe

    @pyqtSlot(bool)
    @pyqtSlot(int)
    def setFullSwipe(self, fullSwipe):
        """
        :param fullSwipe: bool
        :return:
        """
        fullSwipe = bool(fullSwipe)  # type: bool
        if fullSwipe == self.__m_fullSwipe:
            return
        self.__m_fullSwipe = fullSwipe  # type: bool
        self.update()

    def isDisabled(self):
        """
        :return: bool
        """
        return not self.isEnabled()

    def isOpened(self):
        """
        :return: bool
        """
        return self.__m_open

    @pyqtSlot(bool)
    @pyqtSlot(int)
    def setOpened(self, open_):
        """
        :param open_: bool
        :return:
        """
        open_ = bool(open_)  # type: bool
        if open_ == self.__m_open:
            return
        self.__m_open = open_  # type: bool
        self._external()

    def isCloseOnAction(self):
        """
        :return: bool
        """
        return self.__m_closeOnAction

    @pyqtSlot(bool)
    @pyqtSlot(int)
    def setCloseOnAction(self, closeOnAction):
        """
        :param closeOnAction: bool
        :return:
        """
        closeOnAction = bool(closeOnAction)  # type: bool
        if closeOnAction == self.__m_closeOnAction:
            return
        self.__m_closeOnAction = closeOnAction  # type: bool
        self.update()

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
    Q_ENUMS(Direction)
    title = pyqtProperty('QString', fget=getTitle, fset=setTitle)  # type: pyqtProperty
    subtitle = pyqtProperty('QString', fget=getSubtitle, fset=setSubtitle)  # type: pyqtProperty
    renderContent = pyqtProperty('QVariant', fget=getRenderContent, fset=setRenderContent)  # type: pyqtProperty
    swipeActions = pyqtProperty('QVariant', fget=getSwipeActions, fset=setSwipeActions)  # type: pyqtProperty
    actionColor = pyqtProperty(QColor, fget=getActionColor, fset=setActionColor)  # type: pyqtProperty
    drawerColor = pyqtProperty(QColor, fget=getDrawerColor, fset=setDrawerColor)  # type: pyqtProperty
    rowColor = pyqtProperty(QColor, fget=getRowColor, fset=setRowColor)  # type: pyqtProperty
    textColor = pyqtProperty(QColor, fget=getTextColor, fset=setTextColor)  # type: pyqtProperty
    rowHeight = pyqtProperty(int, fget=getRowHeight, fset=setRowHeight)  # type: pyqtProperty
    radius = pyqtProperty(int, fget=getRadius, fset=setRadius)  # type: pyqtProperty
    actionWidth = pyqtProperty(int, fget=getActionWidth, fset=setActionWidth)  # type: pyqtProperty
    direction = pyqtProperty(Direction, fget=getDirection, fset=setDirection)  # type: pyqtProperty
    snapBounce = pyqtProperty(float, fget=getSnapBounce, fset=setSnapBounce)  # type: pyqtProperty
    resistance = pyqtProperty(float, fget=getResistance, fset=setResistance)  # type: pyqtProperty
    collapseMs = pyqtProperty(int, fget=getCollapseMs, fset=setCollapseMs)  # type: pyqtProperty
    commitAt = pyqtProperty(float, fget=getCommitAt, fset=setCommitAt)  # type: pyqtProperty
    fullSwipe = pyqtProperty(bool, fget=isFullSwipe, fset=setFullSwipe)  # type: pyqtProperty
    disabled = pyqtProperty(bool, fget=isDisabled, fset=QWidget.setDisabled)  # type: pyqtProperty
    opened = pyqtProperty(bool, fget=isOpened, fset=setOpened)  # type: pyqtProperty
    closeOnAction = pyqtProperty(bool, fget=isCloseOnAction, fset=setCloseOnAction)  # type: pyqtProperty
    label = pyqtProperty('QString', fget=getLabel, fset=setLabel)  # type: pyqtProperty
