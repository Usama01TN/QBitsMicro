# -*- coding: utf-8 -*-
"""
HoldButtonWidget: a press-and-hold confirmation button, ported from React Bits "HoldButton" (Micro).
- Hold (pointer, Space or Enter) for holdTime ms: a fill sweeps across (or up) with a scrolling wave
  crest, the label is re-drawn in fillTextColor inside the fill and a colored glow builds up.
- Release early, and it drains back (releaseTime, ease-out); a release under 250 ms emits tapped().
- On completion the label crossfades to doneLabel, a ring pulses out, held() is emitted, and after
  resetAfter ms it drains back to idle.
"""
from ManyQt.QtCore import Qt, QRectF, QPointF, QSize, QEvent, QTimer, pyqtSignal, pyqtSlot, pyqtProperty, Q_ENUMS, \
    QEasingCurve, QElapsedTimer, QByteArray
from ManyQt.QtGui import QPainter, QColor, QPen, QPainterPath, QFont, QIcon, QFontMetricsF
from ManyQt.QtWidgets import QWidget
from ManyQt.QtSvg import QSvgRenderer
from math import sin, pi, sqrt, exp
from enum import IntEnum
from os import environ

TAP_MS = 250  # type: int
HIT_PAD = 10.0  # type: float
SIZES = {0: (36, 16, 13), 1: (44, 22, 15), 2: (52, 28, 17)}  # type: dict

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
    ["path", {"d": "M14.5 16.5L14.5 10.5", "stroke": "currentColor", "strokeLinecap": "round", "strokeWidth": "1.5"}]], "SentIcon": [["path", {"d": "M21.0477 3.05293C18.8697 0.707363 2.48648 6.4532 2.50001 8.551C2.51535 10.9299 8.89809 11.6617 10.6672 12.1581C11.7311 12.4565 12.016 12.7625 12.2613 13.8781C13.3723 18.9305 13.9301 21.4435 15.2014 21.4996C17.2278 21.5892 23.1733 5.342 21.0477 3.05293Z", "stroke": "currentColor", "strokeWidth": "1.5"}],
    ["path", {"d": "M11.4999 12.5L14.9999 9", "stroke": "currentColor", "strokeLinecap": "round", "strokeLinejoin": "round", "strokeWidth": "1.5"}]], "CreditCardIcon": [["path", {"d": "M2 12C2 8.46252 2 6.69377 3.0528 5.5129C3.22119 5.32403 3.40678 5.14935 3.60746 4.99087C4.86213 4 6.74142 4 10.5 4H13.5C17.2586 4 19.1379 4 20.3925 4.99087C20.5932 5.14935 20.7788 5.32403 20.9472 5.5129C22 6.69377 22 8.46252 22 12C22 15.5375 22 17.3062 20.9472 18.4871C20.7788 18.676 20.5932 18.8506 20.3925 19.0091C19.1379 20 17.2586 20 13.5 20H10.5C6.74142 20 4.86213 20 3.60746 19.0091C3.40678 18.8506 3.22119 18.676 3.0528 18.4871C2 17.3062 2 15.5375 2 12Z", "stroke": "currentColor", "strokeLinecap": "round", "strokeLinejoin": "round", "strokeWidth": "1.5"}],
    ["path", {"d": "M10 16H11.5", "stroke": "currentColor", "strokeLinecap": "round", "strokeLinejoin": "round", "strokeWidth": "1.5"}],
    ["path", {"d": "M14.5 16L18 16", "stroke": "currentColor", "strokeLinecap": "round", "strokeLinejoin": "round", "strokeWidth": "1.5"}],
    ["path", {"d": "M2 9H22", "stroke": "currentColor", "strokeLinejoin": "round", "strokeWidth": "1.5"}]], "Logout01Icon": [["path", {"d": "M15.5 8.04045C15.4588 6.87972 15.3216 6.15451 14.8645 5.58671C14.2114 4.77536 13.0944 4.52064 10.8605 4.01121L9.85915 3.78286C6.4649 3.00882 4.76777 2.6218 3.63388 3.51317C2.5 4.40454 2.5 6.1257 2.5 9.56803V14.432C2.5 17.8743 2.5 19.5955 3.63388 20.4868C4.76777 21.3782 6.4649 20.9912 9.85915 20.2171L10.8605 19.9888C13.0944 19.4794 14.2114 19.2246 14.8645 18.4133C15.3216 17.8455 15.4588 17.1203 15.5 15.9595", "stroke": "currentColor", "strokeLinecap": "round", "strokeLinejoin": "round", "strokeWidth": "1.5"}],
    ["path", {"d": "M18.5 9.01172C18.5 9.01172 21.5 11.2212 21.5 12.0117C21.5 12.8023 18.5 15.0117 18.5 15.0117M21 12.0117H8.49998", "stroke": "currentColor", "strokeLinecap": "round", "strokeLinejoin": "round", "strokeWidth": "1.5"}]], "Tick02Icon": [["path", {"d": "M5 14L8.5 17.5L19 6.5", "stroke": "currentColor", "strokeLinecap": "round", "strokeLinejoin": "round", "strokeWidth": "1.5"}]]}  # type: dict
_ICON_CACHE = {}  # type: dict


class HoldButtonWidget(QWidget):
    """
    HoldButtonWidget class.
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

    class Direction(IntEnum):
        """
        Direction enumeration class.
        """
        Right = 0  # type: int
        Up = 1  # type: int

    Right = Direction.Right  # type: int
    Up = Direction.Up  # type: int

    held = pyqtSignal()  # type: pyqtSignal
    tapped = pyqtSignal()  # type: pyqtSignal

    def __init__(self, *args, **kwargs):
        """
        :param text: (str | unicode | QString) idle label (React children).
        :param doneLabel: str | unicode | QString
        :param icon: (any) bundled icon name, QIcon or None.
        :param doneIcon: (any) bundled icon name, QIcon or None.
        :param backgroundColor: QColor | Qt.GlobalColor | int | str | QString
        :param fillColor: QColor | Qt.GlobalColor | int | str | QString
        :param textColor: QColor | Qt.GlobalColor | int | str | QString
        :param fillTextColor: QColor | Qt.GlobalColor | int | str | QString
        :param size: Size | int | str
        :param radius: int
        :param fillDirection: Direction | int | str
        :param holdTime: (int) ms.
        :param releaseTime: (int) ms.
        :param pressScale: float | int
        :param wave: bool
        :param waveAmplitude: (float | int) px.
        :param glow: bool
        :param resetAfter: (int) ms, 0 = stay done.
        :param disabled: bool
        :param held: callable | None (alias: onHold)
        :param tapped: callable | None (alias: onTap)
        :param args: any
        :param kwargs: any
        """
        text = kwargs.pop('text', 'Hold to delete')  # type: str
        doneLabel = kwargs.pop('doneLabel', 'Deleted')  # type: str
        icon = kwargs.pop('icon', None)  # type: any
        doneIcon = kwargs.pop('doneIcon', None)  # type: any
        backgroundColor = kwargs.pop('backgroundColor', '#27272a')  # type: QColor
        fillColor = kwargs.pop('fillColor', '#5227FF')  # type: QColor
        textColor = kwargs.pop('textColor', '#f5f5f5')  # type: QColor
        fillTextColor = kwargs.pop('fillTextColor', '#ffffff')  # type: QColor
        size = kwargs.pop('size', 'md')  # type: Size
        radius = kwargs.pop('radius', 14)  # type: int
        fillDirection = kwargs.pop('fillDirection', 'right')  # type: Direction
        holdTime = kwargs.pop('holdTime', 2000)  # type: int
        releaseTime = kwargs.pop('releaseTime', 200)  # type: int
        pressScale = kwargs.pop('pressScale', 0.97)  # type: float
        wave = kwargs.pop('wave', True)  # type: bool
        waveAmplitude = kwargs.pop('waveAmplitude', 6)  # type: float
        glow = kwargs.pop('glow', True)  # type: bool
        resetAfter = kwargs.pop('resetAfter', 1200)  # type: int
        disabled = kwargs.pop('disabled', False)  # type: bool
        held = kwargs.pop('held', kwargs.pop('onHold', None))  # type: callable | None
        tapped = kwargs.pop('tapped', kwargs.pop('onTap', None))  # type: callable | None
        super(HoldButtonWidget, self).__init__(*args, **kwargs)
        # Options.
        self.__m_text = '' if text is None else u'{}'.format(text)  # type: str
        self.__m_doneLabel = '' if doneLabel is None else u'{}'.format(doneLabel)  # type: str
        self.__m_icon = icon  # type: any
        self.__m_doneIcon = doneIcon  # type: any
        self.__m_backgroundColor = backgroundColor if isinstance(backgroundColor, QColor) else QColor(backgroundColor)  # type: QColor
        self.__m_fillColor = fillColor if isinstance(fillColor, QColor) else QColor(fillColor)  # type: QColor
        self.__m_textColor = textColor if isinstance(textColor, QColor) else QColor(textColor)  # type: QColor
        self.__m_fillTextColor = fillTextColor if isinstance(fillTextColor, QColor) else QColor(fillTextColor)  # type: QColor
        self.__m_size = self._toSize(size)  # type: Size
        self.__m_radius = max(0, int(radius))  # type: int
        self.__m_fillDirection = self._toDirection(fillDirection)  # type: Direction
        self.__m_holdTime = max(1, int(holdTime))  # type: int
        self.__m_releaseTime = max(0, int(releaseTime))  # type: int
        self.__m_pressScale = float(pressScale)  # type: float
        self.__m_wave = bool(wave)  # type: bool
        self.__m_waveAmplitude = float(waveAmplitude)  # type: float
        self.__m_glow = bool(glow)  # type: bool
        self.__m_resetAfter = max(0, int(resetAfter))  # type: int
        if callable(held):
            self.held.connect(held)
        if callable(tapped):
            self.tapped.connect(tapped)
        self.__m_reduce = prefersReducedMotionEnv()  # type: bool
        self.__m_easeOut = bezierEasing(0.23, 1.0, 0.32, 1.0)  # type: QEasingCurve
        self.__m_ease = bezierEasing(0.25, 0.1, 0.25, 1.0)  # type: QEasingCurve
        self.__m_cubic = QEasingCurve(QEasingCurve.OutCubic)  # type: QEasingCurve
        self.__m_motion = MotionClock(self)  # type: MotionClock
        self.__m_p = self.__m_motion.add(MotionValue(0.0))  # type: MotionValue
        self.__m_glowMv = self.__m_motion.add(MotionValue(0.0))  # type: MotionValue
        self.__m_press = self.__m_motion.add(MotionValue(1.0))  # type: MotionValue
        self.__m_hoverMv = self.__m_motion.add(MotionValue(0.0))  # type: MotionValue
        self.__m_doneMv = self.__m_motion.add(MotionValue(0.0))  # type: MotionValue
        self.__m_pulse = self.__m_motion.add(MotionValue(1.0))  # type: MotionValue
        self.__m_phase = 'idle'  # type: str
        self.__m_input = None  # type: str | None
        self.__m_start = 0.0  # type: float
        self.__m_resetTimer = QTimer(self)  # type: QTimer
        self.__m_resetTimer.setSingleShot(True)
        self.__m_resetTimer.timeout.connect(self._reset)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMouseTracking(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setDisabled(bool(disabled))

    @staticmethod
    def _toSize(value):
        """
        :param value: Size | int | str
        :return: HoldButtonWidget.Size
        """
        if hasattr(value, 'encode'):
            return {'sm': HoldButtonWidget.Size.Sm, 'md': HoldButtonWidget.Size.Md, 'lg': HoldButtonWidget.Size.Lg}.get(value.strip().lower(), HoldButtonWidget.Size.Sm)
        return HoldButtonWidget.Size(int(value))

    @staticmethod
    def _toDirection(value):
        """
        :param value: Direction | int | str
        :return: HoldButtonWidget.Direction
        """
        if hasattr(value, 'encode'):
            return {'right': HoldButtonWidget.Direction.Right, 'up': HoldButtonWidget.Direction.Up}.get(value.strip().lower(), HoldButtonWidget.Direction.Right)
        return HoldButtonWidget.Direction(int(value))

    # ---------- Helpers ----------
    def _font(self):
        """
        :return: QFont
        """
        return pxFont(self, SIZES[int(self.__m_size)][2], QFont.Weight(500), 0.01)

    def _iconSize(self):
        """
        :return: int
        """
        return int(round(SIZES[int(self.__m_size)][2] * 1.07))

    def _contentWidth(self, text, icon):
        """
        :param text: str | unicode | QString
        :param icon: any
        :return: float | int
        """
        return textWidth(self._font(), text) + ((self._iconSize() + 8) if icon else 0)

    def _rect(self):
        """
        :return: QRectF
        """
        h, px, fs = SIZES[int(self.__m_size)]
        w = px * 2 + max(self._contentWidth(self.__m_text, self.__m_icon),
                         self._contentWidth(self.__m_doneLabel, self.__m_doneIcon))  # type: float
        return QRectF((self.width() - w) / 2.0, (self.height() - h) / 2.0, w, h)

    def _drive(self, to, duration, easing):
        """
        :param to: float | int
        :param duration: (int) ms.
        :param easing: QEasingCurve | None
        :return:
        """
        self.__m_p.tweenTo(to, self.__m_motion.now(), duration / 1000.0, easing,
                           onDone=self._complete if to == 1.0 else None)
        self.__m_motion.kick()

    def _go(self, phase, kind=None):
        """
        :param phase: str | unicode | QString
        :param kind: (str | None) 'pointer' | 'key'.
        :return:
        """
        self.__m_phase = phase  # type: str
        self.__m_input = kind  # type: str | None
        now = self.__m_motion.now()  # type: float
        pressed = phase == 'holding' and kind == 'pointer' and not self.__m_reduce  # type: bool
        self.__m_press.tweenTo(self.__m_pressScale if pressed else 1.0, now, 0.16, self.__m_easeOut)
        self.__m_doneMv.tweenTo(1.0 if phase == 'done' else 0.0, now, 0.2, self.__m_ease)
        if phase == 'holding':
            self.__m_glowMv.tweenTo(1.0, now, self.__m_holdTime / 1000.0)
        elif phase == 'idle':
            self.__m_glowMv.tweenTo(0.0, now, self.__m_releaseTime / 1000.0, self.__m_easeOut)
        self.__m_motion.kick()

    def _complete(self):
        """
        :return:
        """
        if self.__m_phase != 'holding':
            return
        if (self.__m_motion.now() - self.__m_start) * 1000.0 < self.__m_holdTime - 50:
            return
        self._go('done', self.__m_input)
        self.__m_glowMv.jump(1.0)
        if self.__m_glow and not self.__m_reduce:
            self.__m_pulse.jump(0.0)
            self.__m_pulse.tweenTo(1.0, self.__m_motion.now(), 0.6, self.__m_easeOut)
        self.held.emit()
        if self.__m_resetAfter > 0:
            self.__m_resetTimer.start(self.__m_resetAfter)

    def _reset(self):
        """
        :return:
        """
        self._go('idle')
        self._drive(0.0, self.__m_releaseTime, self.__m_cubic)

    def _begin(self, kind):
        """
        :param kind: str | unicode | QString
        :return: bool
        """
        if not self.isEnabled() or self.__m_phase != 'idle':
            return False
        self.__m_start = self.__m_motion.now()  # type: float
        self._go('holding', kind)
        self._drive(1.0, self.__m_holdTime, None)
        return True

    def _release(self, drifted=False):
        """
        :param drifted: (bool) pointer left / cancelled: never counts as a tap.
        :return:
        """
        if self.__m_phase != 'holding':
            return
        held = (self.__m_motion.now() - self.__m_start) * 1000.0  # type: float
        self._go('idle')
        self._drive(0.0, self.__m_releaseTime, self.__m_cubic)
        if not drifted and held < TAP_MS:
            self.tapped.emit()

    def _drawContent(self, p, rect, color):
        """
        Idle / done labels (crossfaded).
        :param p: QPainter
        :param rect: QRectF
        :param color: QColor
        :return:
        """
        font = self._font()  # type: QFont
        p.setFont(font)
        d = clamp01(self.__m_doneMv.get())  # type: float
        base = p.opacity()  # type: float
        ic = self._iconSize()  # type: int
        for text, icon, o in ((self.__m_text, self.__m_icon, 1.0 - d), (self.__m_doneLabel, self.__m_doneIcon, d)):
            if o <= 0.0:
                continue
            p.setOpacity(base * o)
            w = self._contentWidth(text, icon)  # type: float
            x = rect.center().x() - w / 2.0  # type: float
            if icon:
                box = QRectF(x, rect.center().y() - ic / 2.0, ic, ic)  # type: QRectF
                if isinstance(icon, QIcon):
                    p.drawPixmap(box.toRect(), icon.pixmap(ic, ic))
                else:
                    drawIcon(p, box, icon, color, 1.8)
                x += ic + 8
            p.setPen(color)
            p.drawText(QRectF(x, rect.top(), w + 2, rect.height()), Qt.AlignLeft | Qt.AlignVCenter, text)
        p.setOpacity(base)

    def _fillPath(self, rect):
        """
        Fill region with its wavy crest.
        :param rect: QRectF
        :return: QPainterPath
        """
        pv = self.__m_p.get()  # type: float
        w, h = rect.width(), rect.height()
        wave = self.__m_waveAmplitude if self.__m_wave else 0.0  # type: float
        cycles = self.__m_holdTime / 1100.0  # type: float
        path = QPainterPath()  # type: QPainterPath
        if self.__m_fillDirection == HoldButtonWidget.Right:
            cx = -wave + pv * (w + wave)  # type: float
            span = h * 2.0 / 3.0  # type: float
            off = pv * cycles * h  # type: float
            path.moveTo(rect.left(), rect.top())
            n = 24  # type: int
            for i in range(n + 1):
                y = h * i / float(n)  # type: float
                x = cx + wave * (0.5 + 0.4 * sin(2 * pi * (y + off) / span)) if wave > 0 else cx + 0.25 * wave
                path.lineTo(rect.left() + max(0.0, x), rect.top() + y)
            path.lineTo(rect.left(), rect.bottom())
        else:
            cy = h - pv * (h + wave)  # type: float
            span = w * 2.0 / 4.0  # type: float
            off = pv * cycles * w  # type: float
            path.moveTo(rect.left(), rect.bottom())
            n = 32  # type: int
            for i in range(n + 1):
                x = w * i / float(n)  # type: float
                y = cy + wave * (0.5 + 0.4 * sin(2 * pi * (x + off) / span)) if wave > 0 else cy
                path.lineTo(rect.left() + x, rect.top() + min(h, y))
            path.lineTo(rect.right(), rect.bottom())
        path.closeSubpath()
        return path

    # ---------- Public API ----------
    def getPhase(self):
        """
        :return: (str | unicode | QString) 'idle' | 'holding' | 'done'.
        """
        return self.__m_phase

    # ---------- Qt overrides ----------
    def sizeHint(self):
        """
        :return: QSize (room for the glow and the pulse ring).
        """
        r = self._rect()  # type: QRectF
        return QSize(int(r.width() + 0.999) + 40, int(r.height()) + 48)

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
        super(HoldButtonWidget, self).changeEvent(event)
        if event.type() == QEvent.ActivationChange and not self.window().isActiveWindow():
            self._release(True)
        elif event.type() in (QEvent.FontChange, QEvent.EnabledChange):
            self.updateGeometry()
            self.update()

    def mouseMoveEvent(self, e):
        """
        :param e: QMouseEvent
        :return:
        """
        r = self._rect()  # type: QRectF
        on = r.contains(e.localPos())  # type: bool
        self.__m_hoverMv.tweenTo(1.0 if on else 0.0, self.__m_motion.now(), 0.16, self.__m_ease)
        self.__m_motion.kick()
        if self.__m_input == 'pointer' and not r.adjusted(-HIT_PAD, -HIT_PAD, HIT_PAD, HIT_PAD).contains(e.localPos()):
            self._release(True)
        super(HoldButtonWidget, self).mouseMoveEvent(e)

    def leaveEvent(self, e):
        """
        :param e: QEvent
        :return:
        """
        self.__m_hoverMv.tweenTo(0.0, self.__m_motion.now(), 0.16, self.__m_ease)
        if self.__m_input == 'pointer':
            self._release(True)
        super(HoldButtonWidget, self).leaveEvent(e)

    def mousePressEvent(self, e):
        """
        :param e: QMouseEvent
        :return:
        """
        if e.button() == Qt.LeftButton and self._rect().contains(e.localPos()):
            self.setFocus(Qt.MouseFocusReason)
            self._begin('pointer')
            e.accept()
            return
        super(HoldButtonWidget, self).mousePressEvent(e)

    def mouseReleaseEvent(self, e):
        """
        :param e: QMouseEvent
        :return:
        """
        if e.button() == Qt.LeftButton and self.__m_input == 'pointer':
            self._release()
            e.accept()
            return
        super(HoldButtonWidget, self).mouseReleaseEvent(e)

    def keyPressEvent(self, e):
        """
        :param e: QKeyEvent
        :return:
        """
        if e.key() == Qt.Key_Escape:
            if self.__m_input == 'key':
                self._release(True)
        elif e.key() in (Qt.Key_Space, Qt.Key_Return, Qt.Key_Enter):
            if not e.isAutoRepeat():
                self._begin('key')
        else:
            super(HoldButtonWidget, self).keyPressEvent(e)
            return
        e.accept()

    def keyReleaseEvent(self, e):
        """
        :param e: QKeyEvent
        :return:
        """
        if e.key() in (Qt.Key_Space, Qt.Key_Return, Qt.Key_Enter) and not e.isAutoRepeat():
            if self.__m_input == 'key':
                self._release()
            e.accept()
            return
        super(HoldButtonWidget, self).keyReleaseEvent(e)

    # ---------- Painting ----------
    def paintEvent(self, event):
        """
        :param event: QPaintEvent
        :return:
        """
        p = QPainter(self)  # type: QPainter
        p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing, True)
        if not self.isEnabled():
            p.setOpacity(0.5)
        rect = self._rect()  # type: QRectF
        sc = self.__m_press.get()  # type: float
        p.translate(rect.center())
        p.scale(sc, sc)
        p.translate(-rect.center())
        r = min(float(self.__m_radius), rect.height() / 2.0)  # type: float
        shape = QPainterPath()  # type: QPainterPath
        shape.addRoundedRect(rect, r, r)
        g = clamp01(self.__m_glowMv.get()) if self.__m_glow else 0.0  # type: float
        if g > 0:
            for k in range(8):
                blur = 4.0 + k * 3.5  # type: float
                sh = QPainterPath()  # type: QPainterPath
                sh.addRoundedRect(rect.adjusted(6 - blur * 0.5, 10 + 6 - blur * 0.5, -6 + blur * 0.5, 10 - 6 + blur * 0.5),
                                  r + blur * 0.5, r + blur * 0.5)
                p.fillPath(sh, withAlpha(self.__m_fillColor, 0.7 * g * 0.09))
        pu = self.__m_pulse.get()  # type: float
        if pu < 1.0 and self.__m_glow:
            ring = QPainterPath()  # type: QPainterPath
            s = 14.0 * pu  # type: float
            ring.addRoundedRect(rect.adjusted(-s, -s, s, s), r + s, r + s)
            p.fillPath(ring.subtracted(shape), withAlpha(self.__m_fillColor, 0.55 * (1.0 - pu)))
        bg = mixColor(self.__m_backgroundColor, QColor('#ffffff'), 1.0 - 0.08 * clamp01(self.__m_hoverMv.get()))
        p.fillPath(shape, bg)
        p.setPen(QPen(QColor(255, 255, 255, 15), 1))
        p.drawLine(QPointF(rect.left() + r, rect.top() + 0.5), QPointF(rect.right() - r, rect.top() + 0.5))
        self._drawContent(p, rect, self.__m_textColor)
        pv = self.__m_p.get()  # type: float
        if self.__m_reduce:
            if pv > 0:
                p.save()
                p.setClipPath(shape)
                p.setOpacity(p.opacity() * pv)
                p.fillPath(shape, self.__m_fillColor)
                self._drawContent(p, rect, self.__m_fillTextColor)
                p.restore()
        elif pv > 0.0005:
            fill = self._fillPath(rect).intersected(shape)  # type: QPainterPath
            p.save()
            p.setClipPath(fill)
            p.fillPath(fill, self.__m_fillColor)
            self._drawContent(p, rect, self.__m_fillTextColor)
            p.restore()
        p.end()

    # ---------- Options ----------
    def getLabel(self):
        """
        :return: str | unicode | QString
        """
        return self.__m_text

    @pyqtSlot('QString')
    @pyqtSlot(str)
    def setLabel(self, text):
        """
        :param text: str | unicode | QString
        :return:
        """
        text = '' if text is None else u'{}'.format(text)  # type: str
        if text == self.__m_text:
            return
        self.__m_text = text  # type: str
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
        self.updateGeometry()
        self.update()

    def getDoneIcon(self):
        """
        :return: any
        """
        return self.__m_doneIcon

    @pyqtSlot('QVariant')
    @pyqtSlot('QString')
    def setDoneIcon(self, doneIcon):
        """
        :param doneIcon: any
        :return:
        """
        doneIcon = doneIcon  # type: any
        self.__m_doneIcon = doneIcon  # type: any
        self.updateGeometry()
        self.update()

    def getBackgroundColor(self):
        """
        :return: QColor
        """
        return self.__m_backgroundColor

    @pyqtSlot(QColor)
    @pyqtSlot(Qt.GlobalColor)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setBackgroundColor(self, backgroundColor):
        """
        :param backgroundColor: QColor | Qt.GlobalColor | int | str | QString
        :return:
        """
        backgroundColor = backgroundColor if isinstance(backgroundColor, QColor) else QColor(backgroundColor)  # type: QColor
        if backgroundColor == self.__m_backgroundColor:
            return
        self.__m_backgroundColor = backgroundColor  # type: QColor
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

    def getFillTextColor(self):
        """
        :return: QColor
        """
        return self.__m_fillTextColor

    @pyqtSlot(QColor)
    @pyqtSlot(Qt.GlobalColor)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setFillTextColor(self, fillTextColor):
        """
        :param fillTextColor: QColor | Qt.GlobalColor | int | str | QString
        :return:
        """
        fillTextColor = fillTextColor if isinstance(fillTextColor, QColor) else QColor(fillTextColor)  # type: QColor
        if fillTextColor == self.__m_fillTextColor:
            return
        self.__m_fillTextColor = fillTextColor  # type: QColor
        self.update()

    def getButtonSize(self):
        """
        :return: HoldButtonWidget.Size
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

    def getFillDirection(self):
        """
        :return: HoldButtonWidget.Direction
        """
        return self.__m_fillDirection

    @pyqtSlot(Direction)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setFillDirection(self, fillDirection):
        """
        :param fillDirection: Direction | int | str
        :return:
        """
        fillDirection = self._toDirection(fillDirection)  # type: Direction
        if fillDirection == self.__m_fillDirection:
            return
        self.__m_fillDirection = fillDirection  # type: Direction
        self.update()

    def getHoldTime(self):
        """
        :return: int
        """
        return self.__m_holdTime

    @pyqtSlot(int)
    def setHoldTime(self, holdTime):
        """
        :param holdTime: int
        :return:
        """
        holdTime = max(1, int(holdTime))  # type: int
        if holdTime == self.__m_holdTime:
            return
        self.__m_holdTime = holdTime  # type: int
        self.update()

    def getReleaseTime(self):
        """
        :return: int
        """
        return self.__m_releaseTime

    @pyqtSlot(int)
    def setReleaseTime(self, releaseTime):
        """
        :param releaseTime: int
        :return:
        """
        releaseTime = max(0, int(releaseTime))  # type: int
        if releaseTime == self.__m_releaseTime:
            return
        self.__m_releaseTime = releaseTime  # type: int
        self.update()

    def getPressScale(self):
        """
        :return: float | int
        """
        return self.__m_pressScale

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setPressScale(self, pressScale):
        """
        :param pressScale: float | int
        :return:
        """
        pressScale = float(pressScale)  # type: float
        if pressScale == self.__m_pressScale:
            return
        self.__m_pressScale = pressScale  # type: float
        self.update()

    def isWave(self):
        """
        :return: bool
        """
        return self.__m_wave

    @pyqtSlot(bool)
    @pyqtSlot(int)
    def setWave(self, wave):
        """
        :param wave: bool
        :return:
        """
        wave = bool(wave)  # type: bool
        if wave == self.__m_wave:
            return
        self.__m_wave = wave  # type: bool
        self.update()

    def getWaveAmplitude(self):
        """
        :return: float | int
        """
        return self.__m_waveAmplitude

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setWaveAmplitude(self, waveAmplitude):
        """
        :param waveAmplitude: float | int
        :return:
        """
        waveAmplitude = float(waveAmplitude)  # type: float
        if waveAmplitude == self.__m_waveAmplitude:
            return
        self.__m_waveAmplitude = waveAmplitude  # type: float
        self.update()

    def isGlow(self):
        """
        :return: bool
        """
        return self.__m_glow

    @pyqtSlot(bool)
    @pyqtSlot(int)
    def setGlow(self, glow):
        """
        :param glow: bool
        :return:
        """
        glow = bool(glow)  # type: bool
        if glow == self.__m_glow:
            return
        self.__m_glow = glow  # type: bool
        self.update()

    def getResetAfter(self):
        """
        :return: int
        """
        return self.__m_resetAfter

    @pyqtSlot(int)
    def setResetAfter(self, resetAfter):
        """
        :param resetAfter: int
        :return:
        """
        resetAfter = max(0, int(resetAfter))  # type: int
        if resetAfter == self.__m_resetAfter:
            return
        self.__m_resetAfter = resetAfter  # type: int
        self.update()

    def isDisabled(self):
        """
        :return: bool
        """
        return not self.isEnabled()

    # ---------- Properties ----------
    Q_ENUMS(Size)
    Q_ENUMS(Direction)
    label = pyqtProperty('QString', fget=getLabel, fset=setLabel)  # type: pyqtProperty
    doneLabel = pyqtProperty('QString', fget=getDoneLabel, fset=setDoneLabel)  # type: pyqtProperty
    icon = pyqtProperty('QVariant', fget=getIcon, fset=setIcon)  # type: pyqtProperty
    doneIcon = pyqtProperty('QVariant', fget=getDoneIcon, fset=setDoneIcon)  # type: pyqtProperty
    backgroundColor = pyqtProperty(QColor, fget=getBackgroundColor, fset=setBackgroundColor)  # type: pyqtProperty
    fillColor = pyqtProperty(QColor, fget=getFillColor, fset=setFillColor)  # type: pyqtProperty
    textColor = pyqtProperty(QColor, fget=getTextColor, fset=setTextColor)  # type: pyqtProperty
    fillTextColor = pyqtProperty(QColor, fget=getFillTextColor, fset=setFillTextColor)  # type: pyqtProperty
    buttonSize = pyqtProperty(Size, fget=getButtonSize, fset=setButtonSize)  # type: pyqtProperty
    radius = pyqtProperty(int, fget=getRadius, fset=setRadius)  # type: pyqtProperty
    fillDirection = pyqtProperty(Direction, fget=getFillDirection, fset=setFillDirection)  # type: pyqtProperty
    holdTime = pyqtProperty(int, fget=getHoldTime, fset=setHoldTime)  # type: pyqtProperty
    releaseTime = pyqtProperty(int, fget=getReleaseTime, fset=setReleaseTime)  # type: pyqtProperty
    pressScale = pyqtProperty(float, fget=getPressScale, fset=setPressScale)  # type: pyqtProperty
    wave = pyqtProperty(bool, fget=isWave, fset=setWave)  # type: pyqtProperty
    waveAmplitude = pyqtProperty(float, fget=getWaveAmplitude, fset=setWaveAmplitude)  # type: pyqtProperty
    glow = pyqtProperty(bool, fget=isGlow, fset=setGlow)  # type: pyqtProperty
    resetAfter = pyqtProperty(int, fget=getResetAfter, fset=setResetAfter)  # type: pyqtProperty
    disabled = pyqtProperty(bool, fget=isDisabled, fset=QWidget.setDisabled)  # type: pyqtProperty
