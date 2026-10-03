# -*- coding: utf-8 -*-
"""
FuseButtonWidget: an action button with a timed undo, ported from React Bits "FuseButton" (Micro).
- Press: the face crossfades to "Undo" and a fuse burns away along the outline (or a bar at the
  bottom / top) for undoWindow ms. Hovering pauses it (after the pointer has left once).
- Undo (click or Escape) cancels; when the fuse ends the button resets, or settles on doneLabel.
- commitOn: 'press' emits committed('press') immediately, 'fuseEnd' only when the fuse runs out.
"""
from ManyQt.QtCore import Qt, QRectF, QPointF, QSize, QEvent, pyqtSignal, pyqtSlot, pyqtProperty, Q_ENUMS, QTimer, \
    QEasingCurve, QElapsedTimer, QByteArray
from ManyQt.QtGui import QPainter, QColor, QPen, QPainterPath, QFont, QIcon, QFontMetricsF
from ManyQt.QtWidgets import QWidget
from ManyQt.QtSvg import QSvgRenderer
from math import sqrt, exp
from enum import IntEnum
from os import environ

SIZES = {0: (36, 13, 14, 16), 1: (44, 14, 15, 20), 2: (52, 15, 17, 24)}  # type: dict
PHASES = ['idle', 'armed', 'settled']  # type: list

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
    "Archive02Icon": [["path", {"d": "M7 21H16.9999C19.3569 21 20.5354 21 21.2677 20.2678C21.9999 19.5355 21.9999 18.357 21.9999 16C21.9999 13.643 21.9999 12.4645 21.2677 11.7322C20.5354 11 19.3569 11 16.9999 11H7C4.64302 11 3.46453 11 2.7323 11.7322C2.00007 12.4644 2.00005 13.6429 2 15.9999C1.99995 18.357 1.99993 19.5355 2.73217 20.2677C3.4644 21 4.64294 21 7 21Z", "stroke": "currentColor", "strokeLinecap": "round", "strokeLinejoin": "round", "strokeWidth": "1.5"}],
    ["path", {"d": "M4 11C4.00005 9.59977 4.00008 8.89966 4.27263 8.36485C4.5123 7.89455 4.89469 7.51218 5.365 7.27253C5.89981 7 6.59993 7 8.00015 7H16C17.4001 7 18.1002 7 18.635 7.27248C19.1054 7.51217 19.4878 7.89462 19.7275 8.36502C20 8.8998 20 9.59987 20 11", "stroke": "currentColor", "strokeLinecap": "round", "strokeLinejoin": "round", "strokeWidth": "1.5"}],
    ["path", {"d": "M6 7C6.00004 5.5998 6.00006 4.89969 6.27259 4.3649C6.51227 3.89457 6.89467 3.51218 7.36501 3.27252C7.89981 3 8.59991 3 10.0001 3H14C15.4001 3 16.1002 3 16.635 3.27248C17.1054 3.51217 17.4878 3.89462 17.7275 4.36502C18 4.8998 18 5.59987 18 7", "stroke": "currentColor", "strokeLinecap": "round", "strokeLinejoin": "round", "strokeWidth": "1.5"}],
    ["path", {"d": "M16 15L15.7 15.4C15.1111 16.1851 14.8167 16.5777 14.3944 16.7889C13.9721 17 13.4814 17 12.5 17H11.5C10.5186 17 10.0279 17 9.60557 16.7889C9.18328 16.5777 8.88885 16.1851 8.3 15.4L8 15", "stroke": "currentColor", "strokeLinecap": "round", "strokeLinejoin": "round", "strokeWidth": "1.5"}]], "SentIcon": [["path", {"d": "M21.0477 3.05293C18.8697 0.707363 2.48648 6.4532 2.50001 8.551C2.51535 10.9299 8.89809 11.6617 10.6672 12.1581C11.7311 12.4565 12.016 12.7625 12.2613 13.8781C13.3723 18.9305 13.9301 21.4435 15.2014 21.4996C17.2278 21.5892 23.1733 5.342 21.0477 3.05293Z", "stroke": "currentColor", "strokeWidth": "1.5"}],
    ["path", {"d": "M11.4999 12.5L14.9999 9", "stroke": "currentColor", "strokeLinecap": "round", "strokeLinejoin": "round", "strokeWidth": "1.5"}]], "Delete02Icon": [["path", {"d": "M19.5 5.5L18.8803 15.5251C18.7219 18.0864 18.6428 19.3671 18.0008 20.2879C17.6833 20.7431 17.2747 21.1273 16.8007 21.416C15.8421 22 14.559 22 11.9927 22C9.42312 22 8.1383 22 7.17905 21.4149C6.7048 21.1257 6.296 20.7408 5.97868 20.2848C5.33688 19.3626 5.25945 18.0801 5.10461 15.5152L4.5 5.5", "stroke": "currentColor", "strokeLinecap": "round", "strokeWidth": "1.5"}],
    ["path", {"d": "M3 5.5H21M16.0557 5.5L15.3731 4.09173C14.9196 3.15626 14.6928 2.68852 14.3017 2.39681C14.215 2.3321 14.1231 2.27454 14.027 2.2247C13.5939 2 13.0741 2 12.0345 2C10.9688 2 10.436 2 9.99568 2.23412C9.8981 2.28601 9.80498 2.3459 9.71729 2.41317C9.32164 2.7167 9.10063 3.20155 8.65861 4.17126L8.05292 5.5", "stroke": "currentColor", "strokeLinecap": "round", "strokeWidth": "1.5"}],
    ["path", {"d": "M9.5 16.5L9.5 10.5", "stroke": "currentColor", "strokeLinecap": "round", "strokeWidth": "1.5"}],
    ["path", {"d": "M14.5 16.5L14.5 10.5", "stroke": "currentColor", "strokeLinecap": "round", "strokeWidth": "1.5"}]], "Tick02Icon": [["path", {"d": "M5 14L8.5 17.5L19 6.5", "stroke": "currentColor", "strokeLinecap": "round", "strokeLinejoin": "round", "strokeWidth": "1.5"}]], "Undo02Icon": [["path", {"d": "M12 21C16.9706 21 21 16.9706 21 12C21 7.02944 16.9706 3 12 3C8.66873 3 5.76018 4.80989 4.20404 7.5", "stroke": "currentColor", "strokeLinecap": "round", "strokeLinejoin": "round", "strokeWidth": "1.5"}],
    ["path", {"d": "M3 3V4.27816C3 6.47004 3 7.56599 3.70725 8.16512C4.4145 8.76425 5.49553 8.58408 7.6576 8.22373L9 8", "stroke": "currentColor", "strokeLinecap": "round", "strokeLinejoin": "round", "strokeWidth": "1.5"}]]}  # type: dict
_ICON_CACHE = {}  # type: dict


def rimPath(rect, r):
    """
    Rounded rect traced clockwise from the end of the top-left corner, like an SVG <rect>.
    :param rect: QRectF
    :param r: float | int
    :return: QPainterPath
    """
    r = max(0.0, min(r, rect.width() / 2.0, rect.height() / 2.0))  # type: float
    x, y, w, h = rect.x(), rect.y(), rect.width(), rect.height()
    p = QPainterPath(QPointF(x + r, y))  # type: QPainterPath
    p.lineTo(x + w - r, y)
    p.arcTo(QRectF(x + w - 2 * r, y, 2 * r, 2 * r), 90, -90)
    p.lineTo(x + w, y + h - r)
    p.arcTo(QRectF(x + w - 2 * r, y + h - 2 * r, 2 * r, 2 * r), 0, -90)
    p.lineTo(x + r, y + h)
    p.arcTo(QRectF(x, y + h - 2 * r, 2 * r, 2 * r), 270, -90)
    p.lineTo(x, y + r)
    p.arcTo(QRectF(x, y, 2 * r, 2 * r), 180, -90)
    return p


def subPath(path, a, b, samples=96):
    """
    Section [a, b] (fractions of length) of path as a polyline.
    :param path: QPainterPath
    :param a: float | int
    :param b: float | int
    :param samples: int
    :return: QPainterPath
    """
    out = QPainterPath()  # type: QPainterPath
    if b - a <= 0.0005:
        return out
    n = max(2, int(samples * (b - a)))  # type: int
    out.moveTo(path.pointAtPercent(a))
    for i in range(1, n + 1):
        out.lineTo(path.pointAtPercent(min(1.0, a + (b - a) * i / float(n))))
    return out


class FuseButtonWidget(QWidget):
    """
    FuseButtonWidget class.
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

    class Fuse(IntEnum):
        """
        Fuse enumeration class.
        """
        Outline = 0  # type: int
        Bottom = 1  # type: int
        Top = 2  # type: int

    Outline = Fuse.Outline  # type: int
    Bottom = Fuse.Bottom  # type: int
    Top = Fuse.Top  # type: int

    class CommitOn(IntEnum):
        """
        CommitOn enumeration class.
        """
        Press = 0  # type: int
        FuseEnd = 1  # type: int

    Press = CommitOn.Press  # type: int
    FuseEnd = CommitOn.FuseEnd  # type: int

    class Settle(IntEnum):
        """
        Settle enumeration class.
        """
        Reset = 0  # type: int
        Stay = 1  # type: int

    Reset = Settle.Reset  # type: int
    Stay = Settle.Stay  # type: int

    committed = pyqtSignal('QString')  # type: pyqtSignal
    undone = pyqtSignal()  # type: pyqtSignal
    fuseEnded = pyqtSignal()  # type: pyqtSignal
    phaseChanged = pyqtSignal('QString')  # type: pyqtSignal

    def __init__(self, *args, **kwargs):
        """
        :param label: str | unicode | QString
        :param undoLabel: str | unicode | QString
        :param doneLabel: str | unicode | QString
        :param icon: (any) bundled icon name, QIcon or None.
        :param color: QColor | Qt.GlobalColor | int | str | QString
        :param background: QColor | Qt.GlobalColor | int | str | QString
        :param fuseColor: QColor | Qt.GlobalColor | int | str | QString
        :param size: Size | int | str
        :param radius: int
        :param undoWindow: (int) ms.
        :param fuse: Fuse | int | str
        :param fuseThickness: float | int
        :param crossfadeMs: int
        :param commitOn: CommitOn | int | str
        :param pauseOnHover: bool
        :param settle: Settle | int | str
        :param disabled: bool
        :param committed: callable | None (alias: onCommit)
        :param undone: callable | None (alias: onUndo)
        :param fuseEnded: callable | None (alias: onFuseEnd)
        :param phaseChanged: callable | None (alias: onPhaseChange)
        :param args: any
        :param kwargs: any
        """
        label = kwargs.pop('label', 'Archive')  # type: str
        undoLabel = kwargs.pop('undoLabel', 'Undo')  # type: str
        doneLabel = kwargs.pop('doneLabel', 'Archived')  # type: str
        icon = kwargs.pop('icon', 'Archive02Icon')  # type: any
        color = kwargs.pop('color', '#f5f5f5')  # type: QColor
        background = kwargs.pop('background', '#27272a')  # type: QColor
        fuseColor = kwargs.pop('fuseColor', '#f5a524')  # type: QColor
        size = kwargs.pop('size', 'md')  # type: Size
        radius = kwargs.pop('radius', 22)  # type: int
        undoWindow = kwargs.pop('undoWindow', 4000)  # type: int
        fuse = kwargs.pop('fuse', 'outline')  # type: Fuse
        fuseThickness = kwargs.pop('fuseThickness', 1.5)  # type: float
        crossfadeMs = kwargs.pop('crossfadeMs', 200)  # type: int
        commitOn = kwargs.pop('commitOn', 'press')  # type: CommitOn
        pauseOnHover = kwargs.pop('pauseOnHover', True)  # type: bool
        settle = kwargs.pop('settle', 'reset')  # type: Settle
        disabled = kwargs.pop('disabled', False)  # type: bool
        committed = kwargs.pop('committed', kwargs.pop('onCommit', None))  # type: callable | None
        undone = kwargs.pop('undone', kwargs.pop('onUndo', None))  # type: callable | None
        fuseEnded = kwargs.pop('fuseEnded', kwargs.pop('onFuseEnd', None))  # type: callable | None
        phaseChanged = kwargs.pop('phaseChanged', kwargs.pop('onPhaseChange', None))  # type: callable | None
        super(FuseButtonWidget, self).__init__(*args, **kwargs)
        # Options.
        self.__m_label = '' if label is None else u'{}'.format(label)  # type: str
        self.__m_undoLabel = '' if undoLabel is None else u'{}'.format(undoLabel)  # type: str
        self.__m_doneLabel = '' if doneLabel is None else u'{}'.format(doneLabel)  # type: str
        self.__m_icon = icon  # type: any
        self.__m_color = color if isinstance(color, QColor) else QColor(color)  # type: QColor
        self.__m_background = background if isinstance(background, QColor) else QColor(background)  # type: QColor
        self.__m_fuseColor = fuseColor if isinstance(fuseColor, QColor) else QColor(fuseColor)  # type: QColor
        self.__m_size = self._toSize(size)  # type: Size
        self.__m_radius = max(0, int(radius))  # type: int
        self.__m_undoWindow = max(1, int(undoWindow))  # type: int
        self.__m_fuse = self._toFuse(fuse)  # type: Fuse
        self.__m_fuseThickness = float(fuseThickness)  # type: float
        self.__m_crossfadeMs = max(0, int(crossfadeMs))  # type: int
        self.__m_commitOn = self._toCommitOn(commitOn)  # type: CommitOn
        self.__m_pauseOnHover = bool(pauseOnHover)  # type: bool
        self.__m_settle = self._toSettle(settle)  # type: Settle
        if callable(committed):
            self.committed.connect(committed)
        if callable(undone):
            self.undone.connect(undone)
        if callable(fuseEnded):
            self.fuseEnded.connect(fuseEnded)
        if callable(phaseChanged):
            self.phaseChanged.connect(phaseChanged)
        self.__m_reduce = prefersReducedMotionEnv()  # type: bool
        self.__m_easeOut = bezierEasing(0.23, 1.0, 0.32, 1.0)  # type: QEasingCurve
        self.__m_ease = bezierEasing(0.25, 0.1, 0.25, 1.0)  # type: QEasingCurve
        self.__m_motion = MotionClock(self, self._frame)  # type: MotionClock
        self.__m_phase = 0  # type: int
        self.__m_faces = [self.__m_motion.add(MotionValue(1.0 if i == 0 else 0.0)) for i in range(3)]  # type: list
        self.__m_rimO = self.__m_motion.add(MotionValue(0.0))  # type: MotionValue
        self.__m_undoRot = self.__m_motion.add(MotionValue(-70.0))  # type: MotionValue
        self.__m_press = self.__m_motion.add(MotionValue(1.0))  # type: MotionValue
        self.__m_hoverMv = self.__m_motion.add(MotionValue(0.0))  # type: MotionValue
        self.__m_burn = 0.0  # type: float
        self.__m_burning = False  # type: bool
        self.__m_hovered = False  # type: bool
        self.__m_canHoverPause = False  # type: bool
        self.__m_window = self.__m_undoWindow  # type: int
        self.__m_down = False  # type: bool
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMouseTracking(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setDisabled(bool(disabled))

    @staticmethod
    def _toSize(value):
        """
        :param value: Size | int | str
        :return: FuseButtonWidget.Size
        """
        if hasattr(value, 'encode'):
            return {'sm': FuseButtonWidget.Size.Sm, 'md': FuseButtonWidget.Size.Md, 'lg': FuseButtonWidget.Size.Lg}.get(value.strip().lower(), FuseButtonWidget.Size.Sm)
        return FuseButtonWidget.Size(int(value))

    @staticmethod
    def _toFuse(value):
        """
        :param value: Fuse | int | str
        :return: FuseButtonWidget.Fuse
        """
        if hasattr(value, 'encode'):
            return {'outline': FuseButtonWidget.Fuse.Outline, 'bottom': FuseButtonWidget.Fuse.Bottom, 'top': FuseButtonWidget.Fuse.Top}.get(value.strip().lower(), FuseButtonWidget.Fuse.Outline)
        return FuseButtonWidget.Fuse(int(value))

    @staticmethod
    def _toCommitOn(value):
        """
        :param value: CommitOn | int | str
        :return: FuseButtonWidget.CommitOn
        """
        if hasattr(value, 'encode'):
            return {'press': FuseButtonWidget.CommitOn.Press, 'fuseend': FuseButtonWidget.CommitOn.FuseEnd}.get(value.strip().lower(), FuseButtonWidget.CommitOn.Press)
        return FuseButtonWidget.CommitOn(int(value))

    @staticmethod
    def _toSettle(value):
        """
        :param value: Settle | int | str
        :return: FuseButtonWidget.Settle
        """
        if hasattr(value, 'encode'):
            return {'reset': FuseButtonWidget.Settle.Reset, 'stay': FuseButtonWidget.Settle.Stay}.get(value.strip().lower(), FuseButtonWidget.Settle.Reset)
        return FuseButtonWidget.Settle(int(value))

    # ---------- Helpers ----------
    def _preset(self):
        """
        :return: (tuple) height, font, icon, padding.
        """
        return SIZES[int(self.__m_size)]

    def _font(self):
        """
        :return: QFont
        """
        return pxFont(self, self._preset()[1], QFont.Weight(500), 0.01)

    def _faceWidth(self, text):
        """
        :param text: str | unicode | QString
        :return: float | int
        """
        h, fs, ic, px = self._preset()
        return px * 2 + ic + 8 + textWidth(self._font(), text)

    def _rect(self):
        """
        :return: QRectF
        """
        h = float(self._preset()[0])  # type: float
        w = max(self._faceWidth(self.__m_label), self._faceWidth(self.__m_undoLabel), self._faceWidth(self.__m_doneLabel))
        return QRectF((self.width() - w) / 2.0, (self.height() - h) / 2.0, w, h)

    def _go(self, nxt, instant):
        """
        :param nxt: (int) 0 idle, 1 armed, 2 settled.
        :param instant: (bool) keyboard: no crossfade.
        :return:
        """
        self.__m_phase = nxt  # type: int
        now = self.__m_motion.now()  # type: float
        d = 0.0 if instant else self.__m_crossfadeMs / 1000.0  # type: float
        for i, mv in enumerate(self.__m_faces):
            mv.tweenTo(1.0 if i == nxt else 0.0, now, d, self.__m_ease)
        self.__m_rimO.tweenTo(1.0 if nxt == 1 else 0.0, now, d, self.__m_ease)
        if self.__m_reduce:
            self.__m_undoRot.jump(0.0)
        else:
            self.__m_undoRot.tweenTo(0.0 if nxt == 1 else -70.0, now, self.__m_crossfadeMs / 1000.0, self.__m_easeOut)
        self.setCursor(Qt.ArrowCursor if nxt == 2 else Qt.PointingHandCursor)
        self.__m_motion.kick()
        self.phaseChanged.emit(PHASES[nxt])

    def _paused(self):
        """
        :return: bool
        """
        return (self.__m_pauseOnHover and self.__m_hovered and self.__m_canHoverPause) or not self.isVisible()

    def _frame(self, now, dt):
        """
        Burn the fuse (paused on hover).
        :param now: float | int
        :param dt: float | int
        :return: bool
        """
        if not self.__m_burning:
            return False
        if not self._paused():
            self.__m_burn = min(1.0, self.__m_burn + dt * 1000.0 / max(1, self.__m_window))  # type: float
            if self.__m_burn >= 1.0:
                self.__m_burning = False  # type: bool
                self.fuseEnded.emit()
                if self.__m_commitOn == FuseButtonWidget.FuseEnd:
                    self.committed.emit('fuseEnd')
                self._go(2 if self.__m_settle == FuseButtonWidget.Stay else 0, False)
                return False
        return True

    def _arm(self, instant):
        """
        :param instant: bool
        :return:
        """
        if not self.isEnabled() or self.__m_phase != 0:
            return
        self.__m_window = self.__m_undoWindow  # type: int
        self.__m_burn = 0.0  # type: float
        self.__m_burning = True  # type: bool
        self.__m_canHoverPause = False  # type: bool
        if self.__m_commitOn == FuseButtonWidget.Press:
            self.committed.emit('press')
        self._go(1, instant)

    def _undo(self, instant):
        """
        :param instant: bool
        :return:
        """
        if self.__m_phase != 1:
            return
        self.__m_burning = False  # type: bool
        self.undone.emit()
        self._go(0, instant)

    def _setHover(self, on):
        """
        :param on: bool
        :return:
        """
        if on == self.__m_hovered:
            return
        self.__m_hovered = on  # type: bool
        self.__m_hoverMv.tweenTo(1.0 if on else 0.0, self.__m_motion.now(), 0.16, self.__m_ease)
        self.__m_motion.kick()

    def _setDown(self, down):
        """
        :param down: bool
        :return:
        """
        self.__m_down = down  # type: bool
        self.__m_press.tweenTo(0.97 if down and not self.__m_reduce else 1.0, self.__m_motion.now(), 0.16,
                               self.__m_easeOut)
        self.__m_motion.kick()

    # ---------- Public API ----------
    def getPhase(self):
        """
        :return: (str | unicode | QString) 'idle' | 'armed' | 'settled'.
        """
        return PHASES[self.__m_phase]

    @pyqtSlot()
    def reset(self):
        """
        Back to idle (e.g. after settling).
        :return:
        """
        self.__m_burning = False  # type: bool
        if self.__m_phase != 0:
            self._go(0, False)

    # ---------- Qt overrides ----------
    def sizeHint(self):
        """
        :return: QSize
        """
        r = self._rect()  # type: QRectF
        return QSize(int(r.width() + 0.999) + 8, int(r.height()) + 8)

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
        super(FuseButtonWidget, self).changeEvent(event)
        if event.type() in (QEvent.FontChange, QEvent.EnabledChange):
            self.updateGeometry()
            self.update()

    def mouseMoveEvent(self, e):
        """
        :param e: QMouseEvent
        :return:
        """
        self._setHover(self._rect().contains(e.localPos()))
        super(FuseButtonWidget, self).mouseMoveEvent(e)

    def leaveEvent(self, e):
        """
        :param e: QEvent
        :return:
        """
        self._setHover(False)
        if self.__m_down:
            self._setDown(False)
        self.__m_canHoverPause = True  # type: bool
        super(FuseButtonWidget, self).leaveEvent(e)

    def mousePressEvent(self, e):
        """
        :param e: QMouseEvent
        :return:
        """
        pressable = self.__m_phase == 1 or (self.__m_phase == 0 and self.isEnabled())  # type: bool
        if e.button() == Qt.LeftButton and pressable and self._rect().contains(e.localPos()):
            self._setDown(True)
            e.accept()
            return
        super(FuseButtonWidget, self).mousePressEvent(e)

    def mouseReleaseEvent(self, e):
        """
        :param e: QMouseEvent
        :return:
        """
        if e.button() == Qt.LeftButton and self.__m_down:
            self._setDown(False)
            if self._rect().contains(e.localPos()):
                if self.__m_phase == 0:
                    self._arm(False)
                elif self.__m_phase == 1:
                    self._undo(False)
            e.accept()
            return
        super(FuseButtonWidget, self).mouseReleaseEvent(e)

    def keyPressEvent(self, e):
        """
        :param e: QKeyEvent
        :return:
        """
        if e.key() == Qt.Key_Escape and self.__m_phase == 1:
            self._undo(True)
        elif e.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space) and not e.isAutoRepeat():
            if self.__m_phase == 0:
                self._arm(True)
            elif self.__m_phase == 1:
                self._undo(True)
        else:
            super(FuseButtonWidget, self).keyPressEvent(e)
            return
        e.accept()

    # ---------- Painting ----------
    def paintEvent(self, event):
        """
        :param event: QPaintEvent
        :return:
        """
        h, fs, ic, px = self._preset()
        p = QPainter(self)  # type: QPainter
        p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing, True)
        if self.__m_phase == 0 and not self.isEnabled():
            p.setOpacity(0.55)
        rect = self._rect()  # type: QRectF
        sc = self.__m_press.get()  # type: float
        p.translate(rect.center())
        p.scale(sc, sc)
        p.translate(-rect.center())
        r = min(float(self.__m_radius), rect.height() / 2.0)  # type: float
        clip = QPainterPath()  # type: QPainterPath
        clip.addRoundedRect(rect, r, r)
        p.fillPath(clip, self.__m_background)
        p.save()
        p.setClipPath(clip)
        ink = self.__m_color  # type: QColor
        if self.__m_phase != 2 and (self.__m_phase == 1 or self.isEnabled()):
            p.fillRect(rect, withAlpha(ink, 0.07 * clamp01(self.__m_hoverMv.get())))
        font = self._font()  # type: QFont
        p.setFont(font)
        base = p.opacity()  # type: float
        faces = [(self.__m_label, self.__m_icon), (self.__m_undoLabel, 'Undo02Icon'), (self.__m_doneLabel, 'Tick02Icon')]
        widths = [1.8, 2.0, 2.2]  # type: list
        for i, (text, icon) in enumerate(faces):
            o = clamp01(self.__m_faces[i].get())  # type: float
            if o <= 0.0:
                continue
            p.setOpacity(base * o)
            tw = textWidth(font, text)  # type: float
            x = rect.center().x() - (ic + 8 + tw) / 2.0  # type: float
            box = QRectF(x, rect.center().y() - ic / 2.0, ic, ic)  # type: QRectF
            if icon:
                p.save()
                if i == 1:
                    p.translate(box.center())
                    p.rotate(self.__m_undoRot.get())
                    p.translate(-box.center())
                if isinstance(icon, QIcon):
                    p.drawPixmap(box.toRect(), icon.pixmap(ic, ic))
                else:
                    drawIcon(p, box, icon, ink, widths[i])
                p.restore()
            p.setPen(ink)
            p.drawText(QRectF(box.right() + 8, rect.top(), tw + 4, rect.height()), Qt.AlignLeft | Qt.AlignVCenter, text)
        p.setOpacity(base)
        th = self.__m_fuseThickness  # type: float
        left = 1.0 - self.__m_burn if (self.__m_phase == 1 or self.__m_burning) else 0.0  # type: float
        if self.__m_fuse != FuseButtonWidget.Outline and left > 0 and self.__m_phase == 1:
            y = rect.bottom() - th if self.__m_fuse == FuseButtonWidget.Bottom else rect.top()  # type: float
            bar = QRectF(rect.left(), y, rect.width() * left, th)  # type: QRectF
            for k in (6.0, 3.0):
                p.fillRect(bar.adjusted(0, -k / 2, 0, k / 2), withAlpha(self.__m_fuseColor, 0.12))
            p.fillRect(bar, self.__m_fuseColor)
        p.restore()
        ro = clamp01(self.__m_rimO.get())  # type: float
        if self.__m_fuse == FuseButtonWidget.Outline and ro > 0 and left > 0:
            inner = rect.adjusted(th / 2, th / 2, -th / 2, -th / 2)  # type: QRectF
            seg = subPath(rimPath(inner, max(0.0, self.__m_radius - th / 2)), self.__m_burn, 1.0)  # type: QPainterPath
            p.setOpacity(base * ro)
            for wk, a in ((th + 5, 0.15), (th + 2.5, 0.25)):
                glow = QPen(withAlpha(self.__m_fuseColor, a), wk)  # type: QPen
                glow.setCapStyle(Qt.RoundCap)
                p.setPen(glow)
                p.drawPath(seg)
            pen = QPen(self.__m_fuseColor, th)  # type: QPen
            pen.setCapStyle(Qt.RoundCap)
            p.setPen(pen)
            p.drawPath(seg)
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

    def getUndoLabel(self):
        """
        :return: str | unicode | QString
        """
        return self.__m_undoLabel

    @pyqtSlot('QString')
    @pyqtSlot(str)
    def setUndoLabel(self, undoLabel):
        """
        :param undoLabel: str | unicode | QString
        :return:
        """
        undoLabel = '' if undoLabel is None else u'{}'.format(undoLabel)  # type: str
        if undoLabel == self.__m_undoLabel:
            return
        self.__m_undoLabel = undoLabel  # type: str
        self.updateGeometry()
        self.update()

    def getDoneLabel(self):
        """
        :return: str | unicode | QString
        """
        return self.__m_doneLabel

    @pyqtSlot('QString')
    @pyqtSlot(str)
    def setDoneLabel(self, doneLabel):
        """
        :param doneLabel: str | unicode | QString
        :return:
        """
        doneLabel = '' if doneLabel is None else u'{}'.format(doneLabel)  # type: str
        if doneLabel == self.__m_doneLabel:
            return
        self.__m_doneLabel = doneLabel  # type: str
        self.updateGeometry()
        self.update()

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
        icon = icon  # type: any
        self.__m_icon = icon  # type: any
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

    def getFuseColor(self):
        """
        :return: QColor
        """
        return self.__m_fuseColor

    @pyqtSlot(QColor)
    @pyqtSlot(Qt.GlobalColor)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setFuseColor(self, fuseColor):
        """
        :param fuseColor: QColor | Qt.GlobalColor | int | str | QString
        :return:
        """
        fuseColor = fuseColor if isinstance(fuseColor, QColor) else QColor(fuseColor)  # type: QColor
        if fuseColor == self.__m_fuseColor:
            return
        self.__m_fuseColor = fuseColor  # type: QColor
        self.update()

    def getButtonSize(self):
        """
        :return: FuseButtonWidget.Size
        """
        return self.__m_size

    @pyqtSlot(Size)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setButtonSize(self, size):
        """
        :param size: Size | int | str
        :return:
        """
        size = self._toSize(size)  # type: Size
        if size == self.__m_size:
            return
        self.__m_size = size  # type: Size
        self.updateGeometry()
        self.update()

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

    def getUndoWindow(self):
        """
        :return: int
        """
        return self.__m_undoWindow

    @pyqtSlot(int)
    def setUndoWindow(self, undoWindow):
        """
        :param undoWindow: int
        :return:
        """
        undoWindow = max(1, int(undoWindow))  # type: int
        if undoWindow == self.__m_undoWindow:
            return
        self.__m_undoWindow = undoWindow  # type: int
        self.update()

    def getFuse(self):
        """
        :return: FuseButtonWidget.Fuse
        """
        return self.__m_fuse

    @pyqtSlot(Fuse)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setFuse(self, fuse):
        """
        :param fuse: Fuse | int | str
        :return:
        """
        fuse = self._toFuse(fuse)  # type: Fuse
        if fuse == self.__m_fuse:
            return
        self.__m_fuse = fuse  # type: Fuse
        self.update()

    def getFuseThickness(self):
        """
        :return: float | int
        """
        return self.__m_fuseThickness

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setFuseThickness(self, fuseThickness):
        """
        :param fuseThickness: float | int
        :return:
        """
        fuseThickness = float(fuseThickness)  # type: float
        if fuseThickness == self.__m_fuseThickness:
            return
        self.__m_fuseThickness = fuseThickness  # type: float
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

    def getCommitOn(self):
        """
        :return: FuseButtonWidget.CommitOn
        """
        return self.__m_commitOn

    @pyqtSlot(CommitOn)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setCommitOn(self, commitOn):
        """
        :param commitOn: CommitOn | int | str
        :return:
        """
        commitOn = self._toCommitOn(commitOn)  # type: CommitOn
        if commitOn == self.__m_commitOn:
            return
        self.__m_commitOn = commitOn  # type: CommitOn
        self.update()

    def isPauseOnHover(self):
        """
        :return: bool
        """
        return self.__m_pauseOnHover

    @pyqtSlot(bool)
    @pyqtSlot(int)
    def setPauseOnHover(self, pauseOnHover):
        """
        :param pauseOnHover: bool
        :return:
        """
        pauseOnHover = bool(pauseOnHover)  # type: bool
        if pauseOnHover == self.__m_pauseOnHover:
            return
        self.__m_pauseOnHover = pauseOnHover  # type: bool
        self.update()

    def getSettle(self):
        """
        :return: FuseButtonWidget.Settle
        """
        return self.__m_settle

    @pyqtSlot(Settle)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setSettle(self, settle):
        """
        :param settle: Settle | int | str
        :return:
        """
        settle = self._toSettle(settle)  # type: Settle
        if settle == self.__m_settle:
            return
        self.__m_settle = settle  # type: Settle
        self.update()

    def isDisabled(self):
        """
        :return: bool
        """
        return not self.isEnabled()

    # ---------- Properties ----------
    Q_ENUMS(Size)
    Q_ENUMS(Fuse)
    Q_ENUMS(CommitOn)
    Q_ENUMS(Settle)
    label = pyqtProperty('QString', fget=getLabel, fset=setLabel)  # type: pyqtProperty
    undoLabel = pyqtProperty('QString', fget=getUndoLabel, fset=setUndoLabel)  # type: pyqtProperty
    doneLabel = pyqtProperty('QString', fget=getDoneLabel, fset=setDoneLabel)  # type: pyqtProperty
    icon = pyqtProperty('QVariant', fget=getIcon, fset=setIcon)  # type: pyqtProperty
    color = pyqtProperty(QColor, fget=getColor, fset=setColor)  # type: pyqtProperty
    background = pyqtProperty(QColor, fget=getBackground, fset=setBackground)  # type: pyqtProperty
    fuseColor = pyqtProperty(QColor, fget=getFuseColor, fset=setFuseColor)  # type: pyqtProperty
    buttonSize = pyqtProperty(Size, fget=getButtonSize, fset=setButtonSize)  # type: pyqtProperty
    radius = pyqtProperty(int, fget=getRadius, fset=setRadius)  # type: pyqtProperty
    undoWindow = pyqtProperty(int, fget=getUndoWindow, fset=setUndoWindow)  # type: pyqtProperty
    fuse = pyqtProperty(Fuse, fget=getFuse, fset=setFuse)  # type: pyqtProperty
    fuseThickness = pyqtProperty(float, fget=getFuseThickness, fset=setFuseThickness)  # type: pyqtProperty
    crossfadeMs = pyqtProperty(int, fget=getCrossfadeMs, fset=setCrossfadeMs)  # type: pyqtProperty
    commitOn = pyqtProperty(CommitOn, fget=getCommitOn, fset=setCommitOn)  # type: pyqtProperty
    pauseOnHover = pyqtProperty(bool, fget=isPauseOnHover, fset=setPauseOnHover)  # type: pyqtProperty
    settle = pyqtProperty(Settle, fget=getSettle, fset=setSettle)  # type: pyqtProperty
    disabled = pyqtProperty(bool, fget=isDisabled, fset=QWidget.setDisabled)  # type: pyqtProperty
