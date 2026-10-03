# -*- coding: utf-8 -*-
"""
CallChipWidget: a tool-call status chip, ported from React Bits "CallChip" (Micro).
- running: a faint fill creeps to 90 % over expectedMs (linear) while a timer counts up.
- done: the fill completes, turns green and wipes away bottom-up; the glyph rolls to a tick.
- error: the fill freezes and turns red, the chip shakes and the glyph rolls to a retry arrow;
  clicking the chip emits retryRequested.
"""
from ManyQt.QtCore import Qt, QRectF, QPointF, QSize, QEvent, pyqtSignal, pyqtSlot, pyqtProperty, Q_ENUMS, QTimer, \
    QEasingCurve, QElapsedTimer, QByteArray
from ManyQt.QtGui import QPainter, QColor, QPainterPath, QFont, QFontMetricsF
from ManyQt.QtWidgets import QWidget
from ManyQt.QtSvg import QSvgRenderer
from math import sqrt, exp
from enum import IntEnum
from os import environ

HOLD_AT = 0.9  # type: float
SHAKE = [0, -1, 1, -0.66, 0.66, -0.33, 0]  # type: list
TOOL_ICONS = ['CommandLineIcon', 'File02Icon', 'Search01Icon', 'PencilEdit01Icon']  # type: list
WORDS = {0: 'queued', 1: 'running', 2: 'done', 3: 'failed'}  # type: dict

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
    "CommandLineIcon": [["path", {"d": "M14 4H10C6.22876 4 4.34315 4 3.17157 5.17157C2 6.34315 2 8.22876 2 12C2 15.7712 2 17.6569 3.17157 18.8284C4.34315 20 6.22876 20 10 20H14C17.7712 20 19.6569 20 20.8284 18.8284C22 17.6569 22 15.7712 22 12C22 8.22876 22 6.34315 20.8284 5.17157C19.6569 4 17.7712 4 14 4Z", "stroke": "currentColor", "strokeLinecap": "round", "strokeLinejoin": "round", "strokeWidth": "1.5"}],
    ["path", {"d": "M7 9L8.83981 10.5858C9.61327 11.2525 10 11.5858 10 12C10 12.4142 9.61327 12.7475 8.83981 13.4142L7 15", "stroke": "currentColor", "strokeLinecap": "round", "strokeLinejoin": "round", "strokeWidth": "1.5"}],
    ["path", {"d": "M13 16H17", "stroke": "currentColor", "strokeLinecap": "round", "strokeLinejoin": "round", "strokeWidth": "1.5"}]], "File02Icon": [["path", {"d": "M8 17H16", "stroke": "currentColor", "strokeLinecap": "round", "strokeLinejoin": "round", "strokeWidth": "1.5"}],
    ["path", {"d": "M8 13H12", "stroke": "currentColor", "strokeLinecap": "round", "strokeLinejoin": "round", "strokeWidth": "1.5"}],
    ["path", {"d": "M13 2.5V3C13 5.82843 13 7.24264 13.8787 8.12132C14.7574 9 16.1716 9 19 9H19.5M20 10.6569V14C20 17.7712 20 19.6569 18.8284 20.8284C17.6569 22 15.7712 22 12 22C8.22876 22 6.34315 22 5.17157 20.8284C4 19.6569 4 17.7712 4 14V9.45584C4 6.21082 4 4.58831 4.88607 3.48933C5.06508 3.26731 5.26731 3.06508 5.48933 2.88607C6.58831 2 8.21082 2 11.4558 2C12.1614 2 12.5141 2 12.8372 2.11401C12.9044 2.13772 12.9702 2.165 13.0345 2.19575C13.3436 2.34355 13.593 2.593 14.0919 3.09188L18.8284 7.82843C19.4065 8.40649 19.6955 8.69552 19.8478 9.06306C20 9.4306 20 9.83935 20 10.6569Z", "stroke": "currentColor", "strokeLinecap": "round", "strokeLinejoin": "round", "strokeWidth": "1.5"}]], "Search01Icon": [["path", {"d": "M17 17L21 21", "stroke": "currentColor", "strokeLinecap": "round", "strokeLinejoin": "round", "strokeWidth": "1.5"}],
    ["path", {"d": "M19 11C19 6.58172 15.4183 3 11 3C6.58172 3 3 6.58172 3 11C3 15.4183 6.58172 19 11 19C15.4183 19 19 15.4183 19 11Z", "stroke": "currentColor", "strokeLinecap": "round", "strokeLinejoin": "round", "strokeWidth": "1.5"}]], "PencilEdit01Icon": [["path", {"d": "M15.2141 5.98239L16.6158 4.58063C17.39 3.80646 18.6452 3.80646 19.4194 4.58063C20.1935 5.3548 20.1935 6.60998 19.4194 7.38415L18.0176 8.78591M15.2141 5.98239L6.98023 14.2163C5.93493 15.2616 5.41226 15.7842 5.05637 16.4211C4.70047 17.058 4.3424 18.5619 4 20C5.43809 19.6576 6.94199 19.2995 7.57889 18.9436C8.21579 18.5877 8.73844 18.0651 9.78375 17.0198L18.0176 8.78591M15.2141 5.98239L18.0176 8.78591", "stroke": "currentColor", "strokeLinecap": "round", "strokeLinejoin": "round", "strokeWidth": "1.5"}],
    ["path", {"d": "M11 20H17", "stroke": "currentColor", "strokeLinecap": "round", "strokeWidth": "1.5"}]], "Tick02Icon": [["path", {"d": "M5 14L8.5 17.5L19 6.5", "stroke": "currentColor", "strokeLinecap": "round", "strokeLinejoin": "round", "strokeWidth": "1.5"}]], "RefreshIcon": [["path", {"d": "M20.0092 2V5.13219C20.0092 5.42605 19.6418 5.55908 19.4537 5.33333C17.6226 3.2875 14.9617 2 12 2C6.47715 2 2 6.47715 2 12C2 17.5228 6.47715 22 12 22C17.5228 22 22 17.5228 22 12", "stroke": "currentColor", "strokeLinecap": "round", "strokeLinejoin": "round", "strokeWidth": "1.5"}]]}  # type: dict
_ICON_CACHE = {}  # type: dict


def fmtMs(ms):
    """
    :param ms: float | int
    :return: str | unicode | QString
    """
    return '{} ms'.format(int(round(ms))) if ms < 10000 else '{:.1f} s'.format(ms / 1000.0)


def glyphOf(status):
    """
    :param status: int
    :return: (int) 0 tool, 1 check, 2 retry.
    """
    return 1 if status == 2 else 2 if status == 3 else 0


class CallChipWidget(QWidget):
    """
    CallChipWidget class.
    """

    class Status(IntEnum):
        """
        Status enumeration class.
        """
        Idle = 0  # type: int
        Running = 1  # type: int
        Done = 2  # type: int
        Error = 3  # type: int

    Idle = Status.Idle  # type: int
    Running = Status.Running  # type: int
    Done = Status.Done  # type: int
    Error = Status.Error  # type: int

    class ToolIcon(IntEnum):
        """
        ToolIcon enumeration class.
        """
        Terminal = 0  # type: int
        File = 1  # type: int
        Search = 2  # type: int
        Edit = 3  # type: int

    Terminal = ToolIcon.Terminal  # type: int
    File = ToolIcon.File  # type: int
    Search = ToolIcon.Search  # type: int
    Edit = ToolIcon.Edit  # type: int

    retryRequested = pyqtSignal()  # type: pyqtSignal

    def __init__(self, *args, **kwargs):
        """
        :param icon: ToolIcon | int | str
        :param name: str | unicode | QString
        :param argument: str | unicode | QString
        :param status: Status | int | str
        :param expectedMs: int
        :param size: int
        :param radius: int
        :param color: (QColor | Qt.GlobalColor | int | str | QString) '' = the palette text color (currentColor).
        :param surfaceColor: QColor | Qt.GlobalColor | int | str | QString
        :param progressColor: (QColor | Qt.GlobalColor | int | str | QString) '' = color.
        :param progressOpacity: float | int
        :param doneColor: QColor | Qt.GlobalColor | int | str | QString
        :param errorColor: QColor | Qt.GlobalColor | int | str | QString
        :param washOpacity: float | int
        :param shake: (float | int) px.
        :param showTimer: bool
        :param retryRequested: callable | None (alias: onRetry)
        :param args: any
        :param kwargs: any
        """
        icon = kwargs.pop('icon', 'terminal')  # type: ToolIcon
        name = kwargs.pop('name', 'bash')  # type: str
        argument = kwargs.pop('argument', 'npm test')  # type: str
        status = kwargs.pop('status', 'running')  # type: Status
        expectedMs = kwargs.pop('expectedMs', 2500)  # type: int
        size = kwargs.pop('size', 34)  # type: int
        radius = kwargs.pop('radius', 10)  # type: int
        color = kwargs.pop('color', '')  # type: QColor
        surfaceColor = kwargs.pop('surfaceColor', '#27272a')  # type: QColor
        progressColor = kwargs.pop('progressColor', '')  # type: QColor
        progressOpacity = kwargs.pop('progressOpacity', 0.08)  # type: float
        doneColor = kwargs.pop('doneColor', '#22c55e')  # type: QColor
        errorColor = kwargs.pop('errorColor', '#ef4444')  # type: QColor
        washOpacity = kwargs.pop('washOpacity', 0.14)  # type: float
        shake = kwargs.pop('shake', 6)  # type: float
        showTimer = kwargs.pop('showTimer', True)  # type: bool
        retryRequested = kwargs.pop('retryRequested', kwargs.pop('onRetry', None))  # type: callable | None
        super(CallChipWidget, self).__init__(*args, **kwargs)
        # Options.
        self.__m_icon = self._toToolIcon(icon)  # type: ToolIcon
        self.__m_name = '' if name is None else u'{}'.format(name)  # type: str
        self.__m_argument = '' if argument is None else u'{}'.format(argument)  # type: str
        self.__m_status = self._toStatus(status)  # type: Status
        self.__m_expectedMs = max(1, int(expectedMs))  # type: int
        self.__m_size = max(16, int(size))  # type: int
        self.__m_radius = max(0, int(radius))  # type: int
        self.__m_color = color if isinstance(color, QColor) else QColor(color)  # type: QColor
        self.__m_surfaceColor = surfaceColor if isinstance(surfaceColor, QColor) else QColor(surfaceColor)  # type: QColor
        self.__m_progressColor = progressColor if isinstance(progressColor, QColor) else QColor(progressColor)  # type: QColor
        self.__m_progressOpacity = float(progressOpacity)  # type: float
        self.__m_doneColor = doneColor if isinstance(doneColor, QColor) else QColor(doneColor)  # type: QColor
        self.__m_errorColor = errorColor if isinstance(errorColor, QColor) else QColor(errorColor)  # type: QColor
        self.__m_washOpacity = float(washOpacity)  # type: float
        self.__m_shake = float(shake)  # type: float
        self.__m_showTimer = bool(showTimer)  # type: bool
        if callable(retryRequested):
            self.retryRequested.connect(retryRequested)
        self.__m_reduce = prefersReducedMotionEnv()  # type: bool
        self.__m_easeOut = bezierEasing(0.23, 1.0, 0.32, 1.0)  # type: QEasingCurve
        self.__m_ease = bezierEasing(0.25, 0.1, 0.25, 1.0)  # type: QEasingCurve
        self.__m_shakeEase = bezierEasing(0.77, 0.0, 0.175, 1.0)  # type: QEasingCurve
        self.__m_motion = MotionClock(self, self._frame)  # type: MotionClock
        self.__m_fill = self.__m_motion.add(MotionValue(0.0))  # type: MotionValue
        self.__m_wipe = self.__m_motion.add(MotionValue(0.0))  # type: MotionValue
        self.__m_tint = self.__m_motion.add(MotionValue(0.0))  # type: MotionValue
        self.__m_shakeMv = self.__m_motion.add(MotionValue(0.0))  # type: MotionValue
        self.__m_press = self.__m_motion.add(MotionValue(1.0))  # type: MotionValue
        self.__m_glyphY = [self.__m_motion.add(MotionValue(0.7)) for _ in range(3)]  # type: list
        self.__m_glyphO = [self.__m_motion.add(MotionValue(0.0)) for _ in range(3)]  # type: list
        g = glyphOf(int(self.__m_status))  # type: int
        self.__m_glyph = g  # type: int
        self.__m_glyphY[g].jump(0.0)
        self.__m_glyphO[g].jump(1.0)
        self.__m_tintFrom = 0  # type: int
        self.__m_tintTo = 0  # type: int
        self.__m_ms = 0.0  # type: float
        self.__m_startedAt = None  # type: float | None
        self.__m_down = False  # type: bool
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self._apply(self.__m_status == CallChipWidget.Running, first=True)

    @staticmethod
    def _toStatus(value):
        """
        :param value: Status | int | str
        :return: CallChipWidget.Status
        """
        if hasattr(value, 'encode'):
            return {'idle': CallChipWidget.Status.Idle, 'running': CallChipWidget.Status.Running, 'done': CallChipWidget.Status.Done, 'error': CallChipWidget.Status.Error}.get(value.strip().lower(), CallChipWidget.Status.Idle)
        return CallChipWidget.Status(int(value))

    @staticmethod
    def _toToolIcon(value):
        """
        :param value: ToolIcon | int | str
        :return: CallChipWidget.ToolIcon
        """
        if hasattr(value, 'encode'):
            return {'terminal': CallChipWidget.ToolIcon.Terminal, 'file': CallChipWidget.ToolIcon.File, 'search': CallChipWidget.ToolIcon.Search, 'edit': CallChipWidget.ToolIcon.Edit}.get(value.strip().lower(), CallChipWidget.ToolIcon.Terminal)
        return CallChipWidget.ToolIcon(int(value))

    # ---------- Helpers ----------
    def _ink(self):
        """
        :return: QColor
        """
        return self.__m_color if self.__m_color.isValid() else self.palette().windowText().color()

    def _metrics(self):
        """
        :return: dict
        """
        size = self.__m_size  # type: int
        fs = max(11, int(round(size * 0.38)))  # type: int
        nameFont = pxFont(self, fs, QFont.Weight(500))  # type: QFont
        font = pxFont(self, fs)  # type: QFont
        gap = round(fs * 0.55)  # type: float
        timerW = max(textWidth(font, '000000'), textWidth(font, self._timerText()))  # type: float
        w = (round(size * 0.35) * 2 + fs + 2 + gap + textWidth(nameFont, self.__m_name) + gap +
             textWidth(font, self.__m_argument) + ((gap + timerW) if self.__m_showTimer else 0))  # type: float
        return dict(size=size, fs=fs, pad=round(size * 0.35), gap=gap, icon=fs + 2, nameFont=nameFont, font=font,
                    timerW=timerW, w=w)

    def _timerText(self):
        """
        :return: str | unicode | QString
        """
        if self.__m_status != CallChipWidget.Running and (self.__m_status == CallChipWidget.Idle or not self.__m_ms):
            return u'\u2014'
        return fmtMs(self.__m_ms)

    def _chipRect(self):
        """
        :return: QRectF
        """
        m = self._metrics()  # type: dict
        return QRectF((self.width() - m['w']) / 2.0, (self.height() - m['size']) / 2.0, m['w'], m['size'])

    def _tintColor(self, which):
        """
        :param which: (int) 0 progress, 1 done, 2 error.
        :return: QColor
        """
        if which == 1:
            return withAlpha(self.__m_doneColor, self.__m_washOpacity)
        if which == 2:
            return withAlpha(self.__m_errorColor, self.__m_washOpacity)
        base = self.__m_progressColor if self.__m_progressColor.isValid() else self._ink()  # type: QColor
        return withAlpha(base, self.__m_progressOpacity)

    def _setTint(self, which, duration):
        """
        :param which: int
        :param duration: (float | int) s.
        :return:
        """
        now = self.__m_motion.now()  # type: float
        cur = mixColor(self._tintColor(self.__m_tintTo), self._tintColor(self.__m_tintFrom),
                       clamp01(self.__m_tint.get()))
        if which == self.__m_tintTo:
            return
        self.__m_tintFrom = self.__m_tintTo  # type: int
        self.__m_tintTo = which  # type: int
        self.__m_tint.jump(0.0)
        if duration <= 0:
            self.__m_tint.jump(1.0)
        else:
            self.__m_tint.tweenTo(1.0, now, duration, self.__m_ease)

    def _roll(self, animate):
        """
        Glyph slot: the new glyph rises in (240 ms), the old one leaves upwards (160 ms).
        :param animate: bool
        :return:
        """
        g = glyphOf(int(self.__m_status))  # type: int
        if g == self.__m_glyph:
            return
        now = self.__m_motion.now()  # type: float
        prev = self.__m_glyph  # type: int
        self.__m_glyph = g  # type: int
        for i in range(3):
            y, o = self.__m_glyphY[i], self.__m_glyphO[i]
            if i == g:
                if animate:
                    y.tweenTo(0.0, now, 0.24, self.__m_easeOut)
                    o.tweenTo(1.0, now, 0.24, self.__m_easeOut)
                else:
                    y.jump(0.0)
                    o.jump(1.0)
            elif i == prev and animate:
                y.tweenTo(-0.7, now, 0.16, self.__m_easeOut)
                o.tweenTo(0.0, now, 0.16, self.__m_easeOut)
            else:
                y.jump(0.7)
                o.jump(0.0)

    def _apply(self, animate, first=False):
        """
        :param animate: bool
        :param first: (bool) mount: no transitions.
        :return:
        """
        now = self.__m_motion.now()  # type: float
        s = self.__m_status  # type: CallChipWidget.Status
        if s == CallChipWidget.Running:
            self.__m_shakeMv.jump(0.0)
            self.__m_fill.jump(0.0)
            self.__m_wipe.jump(0.0)
            self._setTint(0, 0)
            if animate:
                self.__m_fill.tweenTo(HOLD_AT, now, self.__m_expectedMs / 1000.0)
            self.__m_startedAt = now  # type: float
            self.__m_ms = 0.0  # type: float
        else:
            if self.__m_startedAt is not None:
                self.__m_ms = (now - self.__m_startedAt) * 1000.0  # type: float
                self.__m_startedAt = None  # type: float | None
            if s == CallChipWidget.Done:
                if animate and not first:
                    self.__m_fill.tweenTo(1.0, now, 0.2, self.__m_easeOut)
                    self._setTint(1, 0.12)
                    if self.__m_reduce:
                        self.__m_wipe.jump(0.0)
                    else:
                        self.__m_wipe.tweenTo(1.0, now, 0.4, self.__m_easeOut, 0.2)
                else:
                    self.__m_fill.jump(1.0)
                    self._setTint(1, 0)
                    self.__m_wipe.jump(0.0 if self.__m_reduce else 1.0)
            elif s == CallChipWidget.Error:
                self.__m_fill.jump(clamp01(self.__m_fill.get()))
                self.__m_wipe.jump(0.0)
                self._setTint(2, 0.2 if animate else 0)
                if animate and self.__m_shake > 0 and not self.__m_reduce:
                    self.__m_shakeMv.keyframesTo(SHAKE, now, 0.45, self.__m_shakeEase)
            else:
                self.__m_fill.jump(0.0)
                self.__m_wipe.jump(0.0)
                self._setTint(0, 0)
        self._roll(animate and not first)
        self.setCursor(Qt.PointingHandCursor if s == CallChipWidget.Error else Qt.ArrowCursor)
        self.setAccessibleName(u'{} {}, {}'.format(self.__m_name, self.__m_argument, WORDS[int(s)]))
        self.updateGeometry()
        self.__m_motion.kick()

    def _frame(self, now, dt):
        """
        :param now: float | int
        :param dt: float | int
        :return: (bool) keep ticking while the timer runs.
        """
        if self.__m_startedAt is not None:
            self.__m_ms = (now - self.__m_startedAt) * 1000.0  # type: float
            return True
        return False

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
    def getElapsedMs(self):
        """
        :return: (float | int) ms of the current / last run.
        """
        return self.__m_ms

    # ---------- Qt overrides ----------
    def sizeHint(self):
        """
        :return: QSize
        """
        m = self._metrics()  # type: dict
        return QSize(int(m['w'] + 0.999) + 12, m['size'] + 2)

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
        super(CallChipWidget, self).changeEvent(event)
        if event.type() in (QEvent.FontChange, QEvent.PaletteChange):
            self.updateGeometry()
            self.update()

    def mousePressEvent(self, e):
        """
        :param e: QMouseEvent
        :return:
        """
        if (e.button() == Qt.LeftButton and self.__m_status == CallChipWidget.Error and
                self._chipRect().adjusted(-5, -5, 5, 5).contains(e.localPos())):
            self._setDown(True)
            e.accept()
            return
        super(CallChipWidget, self).mousePressEvent(e)

    def mouseReleaseEvent(self, e):
        """
        :param e: QMouseEvent
        :return:
        """
        if self.__m_down:
            self._setDown(False)
            if self._chipRect().adjusted(-5, -5, 5, 5).contains(e.localPos()):
                self.retryRequested.emit()
            e.accept()
            return
        super(CallChipWidget, self).mouseReleaseEvent(e)

    # ---------- Painting ----------
    def paintEvent(self, event):
        """
        :param event: QPaintEvent
        :return:
        """
        m = self._metrics()  # type: dict
        p = QPainter(self)  # type: QPainter
        p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing, True)
        rect = self._chipRect()  # type: QRectF
        rect.translate(self.__m_shakeMv.get() * self.__m_shake, 0.0)
        sc = self.__m_press.get()  # type: float
        p.translate(rect.center())
        p.scale(sc, sc)
        p.translate(-rect.center())
        path = QPainterPath()  # type: QPainterPath
        r = min(float(self.__m_radius), rect.height() / 2.0)  # type: float
        path.addRoundedRect(rect, r, r)
        p.setClipPath(path)
        p.fillPath(path, self.__m_surfaceColor)
        # Progress fill (scaleX from the left), wiped from the top when done.
        f = max(0.0, self.__m_fill.get())  # type: float
        if f > 0.0:
            top = rect.height() * clamp01(self.__m_wipe.get())  # type: float
            tint = mixColor(self._tintColor(self.__m_tintTo), self._tintColor(self.__m_tintFrom),
                            clamp01(self.__m_tint.get()))  # type: QColor
            p.fillRect(QRectF(rect.left(), rect.top() + top, rect.width() * f, rect.height() - top), tint)
        ink = self._ink()  # type: QColor
        x = rect.left() + m['pad']  # type: float
        slot = QRectF(x, rect.center().y() - m['icon'] / 2.0, m['icon'], m['icon'])  # type: QRectF
        p.save()
        p.setClipRect(slot, Qt.IntersectClip)
        names = [TOOL_ICONS[int(self.__m_icon)], 'Tick02Icon', 'RefreshIcon']  # type: list
        widths = [1.8, 2.2, 2.0]  # type: list
        for i in range(3):
            o = clamp01(self.__m_glyphO[i].get())  # type: float
            if o <= 0.0:
                continue
            c = ink  # type: QColor
            if i == self.__m_glyph and self.__m_status == CallChipWidget.Done:
                c = self.__m_doneColor
            elif i == self.__m_glyph and self.__m_status == CallChipWidget.Error:
                c = self.__m_errorColor
            dy = 0.0 if self.__m_reduce else self.__m_glyphY[i].get() * slot.height()  # type: float
            p.setOpacity(o)
            drawIcon(p, slot.translated(0, dy), names[i], c, widths[i])
        p.restore()
        x = slot.right() + m['gap']  # type: float
        p.setPen(ink)
        p.setFont(m['nameFont'])
        nw = textWidth(m['nameFont'], self.__m_name)  # type: float
        p.drawText(QRectF(x, rect.top(), nw + 2, rect.height()), Qt.AlignLeft | Qt.AlignVCenter, self.__m_name)
        x += nw + m['gap']
        p.setFont(m['font'])
        aw = textWidth(m['font'], self.__m_argument)  # type: float
        p.setOpacity(0.72)
        p.drawText(QRectF(x, rect.top(), aw + 2, rect.height()), Qt.AlignLeft | Qt.AlignVCenter, self.__m_argument)
        x += aw + m['gap']
        if self.__m_showTimer:
            p.setOpacity(0.5)
            p.drawText(QRectF(x, rect.top(), m['timerW'], rect.height()), Qt.AlignRight | Qt.AlignVCenter,
                       self._timerText())
        p.end()

    # ---------- Options ----------
    def getToolIcon(self):
        """
        :return: CallChipWidget.ToolIcon
        """
        return self.__m_icon

    @pyqtSlot(ToolIcon)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setToolIcon(self, icon):
        """
        :param icon: ToolIcon | int | str
        :return:
        """
        icon = self._toToolIcon(icon)  # type: ToolIcon
        if icon == self.__m_icon:
            return
        self.__m_icon = icon  # type: ToolIcon
        self.update()

    def getToolName(self):
        """
        :return: str | unicode | QString
        """
        return self.__m_name

    @pyqtSlot('QString')
    @pyqtSlot(str)
    def setToolName(self, name):
        """
        :param name: str | unicode | QString
        :return:
        """
        name = '' if name is None else u'{}'.format(name)  # type: str
        if name == self.__m_name:
            return
        self.__m_name = name  # type: str
        self.updateGeometry()
        self.update()

    def getArgument(self):
        """
        :return: str | unicode | QString
        """
        return self.__m_argument

    @pyqtSlot('QString')
    @pyqtSlot(str)
    def setArgument(self, argument):
        """
        :param argument: str | unicode | QString
        :return:
        """
        argument = '' if argument is None else u'{}'.format(argument)  # type: str
        if argument == self.__m_argument:
            return
        self.__m_argument = argument  # type: str
        self.updateGeometry()
        self.update()

    def getStatus(self):
        """
        :return: CallChipWidget.Status
        """
        return self.__m_status

    @pyqtSlot(Status)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setStatus(self, status):
        """
        :param status: Status | int | str
        :return:
        """
        status = self._toStatus(status)  # type: Status
        if status == self.__m_status:
            return
        self.__m_status = status  # type: Status
        self._apply(True)

    def getExpectedMs(self):
        """
        :return: int
        """
        return self.__m_expectedMs

    @pyqtSlot(int)
    def setExpectedMs(self, expectedMs):
        """
        :param expectedMs: int
        :return:
        """
        expectedMs = max(1, int(expectedMs))  # type: int
        if expectedMs == self.__m_expectedMs:
            return
        self.__m_expectedMs = expectedMs  # type: int
        self.update()

    def getChipSize(self):
        """
        :return: int
        """
        return self.__m_size

    @pyqtSlot(int)
    def setChipSize(self, size):
        """
        :param size: int
        :return:
        """
        size = max(16, int(size))  # type: int
        if size == self.__m_size:
            return
        self.__m_size = size  # type: int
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

    def getSurfaceColor(self):
        """
        :return: QColor
        """
        return self.__m_surfaceColor

    @pyqtSlot(QColor)
    @pyqtSlot(Qt.GlobalColor)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setSurfaceColor(self, surfaceColor):
        """
        :param surfaceColor: QColor | Qt.GlobalColor | int | str | QString
        :return:
        """
        surfaceColor = surfaceColor if isinstance(surfaceColor, QColor) else QColor(surfaceColor)  # type: QColor
        if surfaceColor == self.__m_surfaceColor:
            return
        self.__m_surfaceColor = surfaceColor  # type: QColor
        self.update()

    def getProgressColor(self):
        """
        :return: QColor
        """
        return self.__m_progressColor

    @pyqtSlot(QColor)
    @pyqtSlot(Qt.GlobalColor)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setProgressColor(self, progressColor):
        """
        :param progressColor: QColor | Qt.GlobalColor | int | str | QString
        :return:
        """
        progressColor = progressColor if isinstance(progressColor, QColor) else QColor(progressColor)  # type: QColor
        if progressColor == self.__m_progressColor:
            return
        self.__m_progressColor = progressColor  # type: QColor
        self.update()

    def getProgressOpacity(self):
        """
        :return: float | int
        """
        return self.__m_progressOpacity

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setProgressOpacity(self, progressOpacity):
        """
        :param progressOpacity: float | int
        :return:
        """
        progressOpacity = float(progressOpacity)  # type: float
        if progressOpacity == self.__m_progressOpacity:
            return
        self.__m_progressOpacity = progressOpacity  # type: float
        self.update()

    def getDoneColor(self):
        """
        :return: QColor
        """
        return self.__m_doneColor

    @pyqtSlot(QColor)
    @pyqtSlot(Qt.GlobalColor)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setDoneColor(self, doneColor):
        """
        :param doneColor: QColor | Qt.GlobalColor | int | str | QString
        :return:
        """
        doneColor = doneColor if isinstance(doneColor, QColor) else QColor(doneColor)  # type: QColor
        if doneColor == self.__m_doneColor:
            return
        self.__m_doneColor = doneColor  # type: QColor
        self.update()

    def getErrorColor(self):
        """
        :return: QColor
        """
        return self.__m_errorColor

    @pyqtSlot(QColor)
    @pyqtSlot(Qt.GlobalColor)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setErrorColor(self, errorColor):
        """
        :param errorColor: QColor | Qt.GlobalColor | int | str | QString
        :return:
        """
        errorColor = errorColor if isinstance(errorColor, QColor) else QColor(errorColor)  # type: QColor
        if errorColor == self.__m_errorColor:
            return
        self.__m_errorColor = errorColor  # type: QColor
        self.update()

    def getWashOpacity(self):
        """
        :return: float | int
        """
        return self.__m_washOpacity

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setWashOpacity(self, washOpacity):
        """
        :param washOpacity: float | int
        :return:
        """
        washOpacity = float(washOpacity)  # type: float
        if washOpacity == self.__m_washOpacity:
            return
        self.__m_washOpacity = washOpacity  # type: float
        self.update()

    def getShake(self):
        """
        :return: float | int
        """
        return self.__m_shake

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setShake(self, shake):
        """
        :param shake: float | int
        :return:
        """
        shake = float(shake)  # type: float
        if shake == self.__m_shake:
            return
        self.__m_shake = shake  # type: float
        self.update()

    def isShowTimer(self):
        """
        :return: bool
        """
        return self.__m_showTimer

    @pyqtSlot(bool)
    @pyqtSlot(int)
    def setShowTimer(self, showTimer):
        """
        :param showTimer: bool
        :return:
        """
        showTimer = bool(showTimer)  # type: bool
        if showTimer == self.__m_showTimer:
            return
        self.__m_showTimer = showTimer  # type: bool
        self.updateGeometry()
        self.update()

    # ---------- Properties ----------
    Q_ENUMS(Status)
    Q_ENUMS(ToolIcon)
    toolIcon = pyqtProperty(ToolIcon, fget=getToolIcon, fset=setToolIcon)  # type: pyqtProperty
    toolName = pyqtProperty('QString', fget=getToolName, fset=setToolName)  # type: pyqtProperty
    argument = pyqtProperty('QString', fget=getArgument, fset=setArgument)  # type: pyqtProperty
    status = pyqtProperty(Status, fget=getStatus, fset=setStatus)  # type: pyqtProperty
    expectedMs = pyqtProperty(int, fget=getExpectedMs, fset=setExpectedMs)  # type: pyqtProperty
    chipSize = pyqtProperty(int, fget=getChipSize, fset=setChipSize)  # type: pyqtProperty
    radius = pyqtProperty(int, fget=getRadius, fset=setRadius)  # type: pyqtProperty
    color = pyqtProperty(QColor, fget=getColor, fset=setColor)  # type: pyqtProperty
    surfaceColor = pyqtProperty(QColor, fget=getSurfaceColor, fset=setSurfaceColor)  # type: pyqtProperty
    progressColor = pyqtProperty(QColor, fget=getProgressColor, fset=setProgressColor)  # type: pyqtProperty
    progressOpacity = pyqtProperty(float, fget=getProgressOpacity, fset=setProgressOpacity)  # type: pyqtProperty
    doneColor = pyqtProperty(QColor, fget=getDoneColor, fset=setDoneColor)  # type: pyqtProperty
    errorColor = pyqtProperty(QColor, fget=getErrorColor, fset=setErrorColor)  # type: pyqtProperty
    washOpacity = pyqtProperty(float, fget=getWashOpacity, fset=setWashOpacity)  # type: pyqtProperty
    shake = pyqtProperty(float, fget=getShake, fset=setShake)  # type: pyqtProperty
    showTimer = pyqtProperty(bool, fget=isShowTimer, fset=setShowTimer)  # type: pyqtProperty
