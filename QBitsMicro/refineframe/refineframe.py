# -*- coding: utf-8 -*-
"""
RefineFrameWidget: an AI image-generation placeholder, ported from React Bits "RefineFrame" (Micro).
- status queued -> generating -> refining -> complete walks the image through nine mosaic levels
  (48 px blocks down to the real pixels) at a constant rate; each refinement sweeps down the frame as a
  soft band with a thin glint.
- Media opacity / saturation follow the stage (queued also breathes); without an image a diagonal sheen
  sweeps across instead.
- A status chip (spinner / tick / alert + label) sits bottom-left and fades after completion; on error a
  Retry pill appears when retryRequested is connected.
"""
from ManyQt.QtCore import Qt, QRectF, QPointF, QSize, QTimer, pyqtSignal, pyqtSlot, pyqtProperty, Q_ENUMS, \
    QEasingCurve, QElapsedTimer, QByteArray
from ManyQt.QtGui import QPainter, QColor, QPainterPath, QFont, QImage, QPixmap, QLinearGradient, QFontMetricsF
from ManyQt.QtSvg import QSvgRenderer
from ManyQt.QtWidgets import QWidget
from math import cos, sin, radians, sqrt, exp
from enum import IntEnum
from os import environ

STAGES = {0: (0.6, 0.55), 1: (0.8, 0.85), 2: (0.95, 1.0), 3: (1.0, 1.0), 4: (0.5, 0.28)}  # type: dict
TARGET = {0: 0.0, 1: 0.5, 2: 0.875, 3: 1.0}  # type: dict
LEVELS = [48, 32, 20, 12, 8, 5, 3, 2, 1]  # type: list
EDGE = 28.0  # type: float
STRIPS = 14  # type: int
DEFAULT_LABELS = {'queued': 'Queued', 'generating': 'Generating', 'refining': 'Refining', 'complete': 'Ready',
                  'error': 'Failed'}  # type: dict
NAMES = ['queued', 'generating', 'refining', 'complete', 'error']  # type: list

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
    "Alert02Icon": [["path", {"d": "M13.9248 21H10.0752C5.44476 21 3.12955 21 2.27636 19.4939C1.42317 17.9879 2.60736 15.9914 4.97574 11.9985L6.90057 8.75333C9.17559 4.91778 10.3131 3 12 3C13.6869 3 14.8244 4.91777 17.0994 8.75332L19.0243 11.9985C21.3926 15.9914 22.5768 17.9879 21.7236 19.4939C20.8704 21 18.5552 21 13.9248 21Z", "stroke": "currentColor", "strokeLinecap": "round", "strokeLinejoin": "round", "strokeWidth": "1.5"}],
    ["path", {"d": "M12 9V13", "stroke": "currentColor", "strokeLinecap": "round", "strokeLinejoin": "round", "strokeWidth": "1.5"}],
    ["path", {"d": "M12.125 16.75H12M12.25 16.75C12.25 16.8881 12.1381 17 12 17C11.8619 17 11.75 16.8881 11.75 16.75C11.75 16.6119 11.8619 16.5 12 16.5C12.1381 16.5 12.25 16.6119 12.25 16.75Z", "stroke": "currentColor", "strokeLinecap": "round", "strokeLinejoin": "round", "strokeWidth": "1.5"}]], "Loading03Icon": [["path", {"d": "M12 3V6", "stroke": "currentColor", "strokeLinecap": "round", "strokeWidth": "1.5"}],
    ["path", {"d": "M12 18V21", "stroke": "currentColor", "strokeLinecap": "round", "strokeWidth": "1.5"}],
    ["path", {"d": "M21 12L18 12", "stroke": "currentColor", "strokeLinecap": "round", "strokeWidth": "1.5"}],
    ["path", {"d": "M6 12L3 12", "stroke": "currentColor", "strokeLinecap": "round", "strokeWidth": "1.5"}],
    ["path", {"d": "M18.3635 5.63672L16.2422 7.75804", "stroke": "currentColor", "strokeLinecap": "round", "strokeWidth": "1.5"}],
    ["path", {"d": "M7.75804 16.2422L5.63672 18.3635", "stroke": "currentColor", "strokeLinecap": "round", "strokeWidth": "1.5"}],
    ["path", {"d": "M18.3635 18.3635L16.2422 16.2422", "stroke": "currentColor", "strokeLinecap": "round", "strokeWidth": "1.5"}],
    ["path", {"d": "M7.75804 7.75804L5.63672 5.63672", "stroke": "currentColor", "strokeLinecap": "round", "strokeWidth": "1.5"}]], "RefreshIcon": [["path", {"d": "M20.0092 2V5.13219C20.0092 5.42605 19.6418 5.55908 19.4537 5.33333C17.6226 3.2875 14.9617 2 12 2C6.47715 2 2 6.47715 2 12C2 17.5228 6.47715 22 12 22C17.5228 22 22 17.5228 22 12", "stroke": "currentColor", "strokeLinecap": "round", "strokeLinejoin": "round", "strokeWidth": "1.5"}]], "Tick02Icon": [["path", {"d": "M5 14L8.5 17.5L19 6.5", "stroke": "currentColor", "strokeLinecap": "round", "strokeLinejoin": "round", "strokeWidth": "1.5"}]]}  # type: dict
_ICON_CACHE = {}  # type: dict


def parseAspect(value):
    """
    :param value: (str | float) '4 / 3' or a ratio.
    :return: float | int
    """
    if isinstance(value, (int, float)):
        return max(0.05, float(value))
    try:
        a, b = u'{}'.format(value).split('/')
        return max(0.05, float(a) / float(b))
    except Exception:
        return 4.0 / 3.0


class RefineFrameWidget(QWidget):
    """
    RefineFrameWidget class.
    """

    class Status(IntEnum):
        """
        Status enumeration class.
        """
        Queued = 0  # type: int
        Generating = 1  # type: int
        Refining = 2  # type: int
        Complete = 3  # type: int
        Error = 4  # type: int

    Queued = Status.Queued  # type: int
    Generating = Status.Generating  # type: int
    Refining = Status.Refining  # type: int
    Complete = Status.Complete  # type: int
    Error = Status.Error  # type: int

    retryRequested = pyqtSignal()  # type: pyqtSignal

    def __init__(self, *args, **kwargs):
        """
        :param status: Status | int | str
        :param src: (any) media: image path, QImage or QPixmap (React children).
        :param aspectRatio: str | unicode | QString
        :param width: int
        :param radius: int
        :param background: QColor | Qt.GlobalColor | int | str | QString
        :param color: QColor | Qt.GlobalColor | int | str | QString
        :param stageDuration: (int) ms.
        :param sweep: bool
        :param showStatus: bool
        :param hideAfter: (int) ms, 0 keeps the chip.
        :param labels: (any) dict overriding DEFAULT_LABELS.
        :param retryLabel: str | unicode | QString
        :param retryRequested: callable | None (alias: onRetry)
        :param args: any
        :param kwargs: any
        """
        status = kwargs.pop('status', 'generating')  # type: Status
        src = kwargs.pop('src', None)  # type: any
        aspectRatio = kwargs.pop('aspectRatio', '4 / 3')  # type: str
        width = kwargs.pop('width', 320)  # type: int
        radius = kwargs.pop('radius', 16)  # type: int
        background = kwargs.pop('background', '#27272a')  # type: QColor
        color = kwargs.pop('color', '#f5f5f5')  # type: QColor
        stageDuration = kwargs.pop('stageDuration', 400)  # type: int
        sweep = kwargs.pop('sweep', True)  # type: bool
        showStatus = kwargs.pop('showStatus', True)  # type: bool
        hideAfter = kwargs.pop('hideAfter', 1200)  # type: int
        labels = kwargs.pop('labels', {})  # type: any
        retryLabel = kwargs.pop('retryLabel', 'Retry')  # type: str
        retryRequested = kwargs.pop('retryRequested', kwargs.pop('onRetry', None))  # type: callable | None
        super(RefineFrameWidget, self).__init__(*args, **kwargs)
        # Options.
        self.__m_status = self._toStatus(status)  # type: Status
        self.__m_src = src  # type: any
        self.__m_aspectRatio = '' if aspectRatio is None else u'{}'.format(aspectRatio)  # type: str
        self.__m_width = max(40, int(width))  # type: int
        self.__m_radius = max(0, int(radius))  # type: int
        self.__m_background = background if isinstance(background, QColor) else QColor(background)  # type: QColor
        self.__m_color = color if isinstance(color, QColor) else QColor(color)  # type: QColor
        self.__m_stageDuration = max(1, int(stageDuration))  # type: int
        self.__m_sweep = bool(sweep)  # type: bool
        self.__m_showStatus = bool(showStatus)  # type: bool
        self.__m_hideAfter = max(0, int(hideAfter))  # type: int
        self.__m_labels = labels  # type: any
        self.__m_retryLabel = '' if retryLabel is None else u'{}'.format(retryLabel)  # type: str
        if callable(retryRequested):
            self.retryRequested.connect(retryRequested)
        self.__m_reduce = prefersReducedMotionEnv()  # type: bool
        self.__m_easeOut = bezierEasing(0.23, 1.0, 0.32, 1.0)  # type: QEasingCurve
        self.__m_ease = bezierEasing(0.25, 0.1, 0.25, 1.0)  # type: QEasingCurve
        self.__m_motion = MotionClock(self, self._frame)  # type: MotionClock
        sat, op = STAGES[int(self.__m_status)]
        self.__m_sat = self.__m_motion.add(MotionValue(sat))  # type: MotionValue
        self.__m_op = self.__m_motion.add(MotionValue(op))  # type: MotionValue
        self.__m_chipO = self.__m_motion.add(MotionValue(1.0 if self.__m_showStatus else 0.0))  # type: MotionValue
        self.__m_labelO = self.__m_motion.add(MotionValue(1.0))  # type: MotionValue
        self.__m_retryO = self.__m_motion.add(MotionValue(0.0))  # type: MotionValue
        self.__m_press = self.__m_motion.add(MotionValue(1.0))  # type: MotionValue
        self.__m_hoverRetry = self.__m_motion.add(MotionValue(0.0))  # type: MotionValue
        self.__m_image = None  # type: QImage | None
        self.__m_gray = None  # type: list | None
        self._levels = None  # type: list | None
        self.__m_p = 0.0  # type: float
        self.__m_down = False  # type: bool
        self.__m_chipTimer = QTimer(self)  # type: QTimer
        self.__m_chipTimer.setSingleShot(True)
        self.__m_chipTimer.timeout.connect(self._hideChip)
        self.setMouseTracking(True)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self._loadSrc()
        self._statusChanged(first=True)

    @staticmethod
    def _toStatus(value):
        """
        :param value: Status | int | str
        :return: RefineFrameWidget.Status
        """
        if hasattr(value, 'encode'):
            return {'queued': RefineFrameWidget.Status.Queued, 'generating': RefineFrameWidget.Status.Generating, 'refining': RefineFrameWidget.Status.Refining, 'complete': RefineFrameWidget.Status.Complete, 'error': RefineFrameWidget.Status.Error}.get(value.strip().lower(), RefineFrameWidget.Status.Queued)
        return RefineFrameWidget.Status(int(value))

    # ---------- Helpers ----------
    def _active(self):
        """
        :return: bool
        """
        return int(self.__m_status) in (0, 1, 2)

    def _rect(self):
        """
        :return: QRectF
        """
        w = float(min(self.__m_width, max(40, self.width())))  # type: float
        h = w / parseAspect(self.__m_aspectRatio)  # type: float
        return QRectF((self.width() - w) / 2.0, (self.height() - h) / 2.0, w, h)

    def _loadSrc(self):
        """
        :return:
        """
        s = self.__m_src
        img = None  # type: QImage | None
        if isinstance(s, QImage):
            img = s
        elif isinstance(s, QPixmap):
            img = s.toImage()
        elif s:
            img = QImage(u'{}'.format(s))
            if img.isNull():
                img = None
        self.__m_image = img  # type: QImage | None
        self._levels = None  # type: list | None
        self.update()

    def _buildLevels(self, rect):
        """
        Pixelated copies of the cover-fitted image, one per LEVELS block size (and a gray copy of each).
        :param rect: QRectF
        :return: list | None
        """
        if self.__m_image is None:
            return None
        dpr = self.devicePixelRatioF()  # type: float
        W, H = max(1, int(round(rect.width() * dpr))), max(1, int(round(rect.height() * dpr)))
        if self._levels is not None and self._levels[0][0].size() == QSize(W, H):
            return self._levels
        img = self.__m_image  # type: QImage
        cover = max(W / float(img.width()), H / float(img.height()))  # type: float
        sw, sh = W / cover, H / cover
        src = QRectF((img.width() - sw) / 2.0, (img.height() - sh) / 2.0, sw, sh)  # type: QRectF
        full = QImage(W, H, QImage.Format_ARGB32_Premultiplied)  # type: QImage
        full.fill(Qt.transparent)
        p = QPainter(full)  # type: QPainter
        p.setRenderHint(QPainter.SmoothPixmapTransform, True)
        p.drawImage(QRectF(0, 0, W, H), img, src)
        p.end()
        out = []  # type: list
        for block in LEVELS:
            b = 1 if block == 1 else max(2, int(round(block * dpr)))  # type: int
            if b == 1:
                lvl = full
            else:
                small = full.scaled(max(1, int(round(W / float(b)))), max(1, int(round(H / float(b)))), Qt.IgnoreAspectRatio,
                                    Qt.SmoothTransformation)
                lvl = small.scaled(W, H, Qt.IgnoreAspectRatio, Qt.FastTransformation)
            gray = lvl.convertToFormat(QImage.Format_Grayscale8).convertToFormat(QImage.Format_ARGB32_Premultiplied)
            out.append((lvl, gray))
        self._levels = out  # type: list | None
        return out

    def _label(self):
        """
        :return: str | unicode | QString
        """
        name = NAMES[int(self.__m_status)]  # type: str
        lbl = dict(DEFAULT_LABELS)  # type: dict
        lbl.update(self.__m_labels or {})
        return u'{}'.format(lbl.get(name, name))

    def _statusChanged(self, first=False):
        """
        :param first: bool
        :return:
        """
        now = self.__m_motion.now()  # type: float
        sat, op = STAGES[int(self.__m_status)]
        d = 0.0 if first else self.__m_stageDuration / 1000.0  # type: float
        self.__m_sat.tweenTo(sat, now, d, self.__m_easeOut)
        self.__m_op.tweenTo(op, now, d, self.__m_easeOut)
        if not first:
            self.__m_labelO.jump(0.0)
            self.__m_labelO.tweenTo(1.0, now, 0.2, self.__m_ease)
        err = self.__m_status == RefineFrameWidget.Error and self.receivers(self.retryRequested) > 0  # type: bool
        self.__m_retryO.tweenTo(1.0 if err else 0.0, now, 0.2, self.__m_ease)
        self.setAccessibleName(self._label())
        self._syncChip()
        self.__m_motion.kick()

    def _syncChip(self):
        """
        :return:
        """
        self.__m_chipTimer.stop()
        now = self.__m_motion.now()  # type: float
        if not self.__m_showStatus:
            self.__m_chipO.tweenTo(0.0, now, 0.2, self.__m_ease)
        else:
            if self.__m_chipO.target < 1.0:
                self.__m_chipO.tweenTo(1.0, now, 0.2, self.__m_easeOut)
            if self.__m_status == RefineFrameWidget.Complete and self.__m_hideAfter > 0:
                self.__m_chipTimer.start(self.__m_hideAfter)
        self.__m_motion.kick()

    def _hideChip(self):
        """
        :return:
        """
        self.__m_chipO.tweenTo(0.0, self.__m_motion.now(), 0.2, self.__m_ease)
        self.__m_motion.kick()

    def _frame(self, now, dt):
        """
        Advance the refinement progress at a constant rate toward the stage target.
        :param now: float | int
        :param dt: float | int
        :return: bool
        """
        dt = min(0.05, dt)  # type: float
        n = len(LEVELS) - 1  # type: int
        target = TARGET.get(int(self.__m_status), self.__m_p)  # type: float
        rate = 1e9 if self.__m_reduce else 1.0 / (n * self.__m_stageDuration / 1000.0)  # type: float
        step = rate * dt  # type: float
        if target < self.__m_p or target - self.__m_p <= step:
            self.__m_p = target  # type: float
        else:
            self.__m_p += step
        return (not self.__m_reduce and self._active()) or abs(target - self.__m_p) > 0.0005

    def _retryRect(self):
        """
        :return: QRectF
        """
        r = self._rect()  # type: QRectF
        f = pxFont(self, 13, QFont.Weight(500))  # type: QFont
        w = 12 + 14 + 6 + textWidth(f, self.__m_retryLabel) + 14  # type: float
        return QRectF(r.center().x() - w / 2.0, r.center().y() - 16, w, 32)

    def _retryShown(self):
        """
        :return: bool
        """
        return self.__m_status == RefineFrameWidget.Error and self.receivers(self.retryRequested) > 0

    # ---------- Qt overrides ----------
    def sizeHint(self):
        """
        :return: QSize
        """
        return QSize(self.__m_width, int(self.__m_width / parseAspect(self.__m_aspectRatio)))

    def minimumSizeHint(self):
        """
        :return: QSize
        """
        return QSize(80, 60)

    def showEvent(self, event):
        """
        :param event: QShowEvent
        :return:
        """
        super(RefineFrameWidget, self).showEvent(event)
        self.__m_motion.kick()

    def mouseMoveEvent(self, e):
        """
        :param e: QMouseEvent
        :return:
        """
        on = self._retryShown() and self._retryRect().contains(e.localPos())  # type: bool
        self.setCursor(Qt.PointingHandCursor if on else Qt.ArrowCursor)
        self.__m_hoverRetry.tweenTo(1.0 if on else 0.0, self.__m_motion.now(), 0.15, self.__m_ease)
        self.__m_motion.kick()
        super(RefineFrameWidget, self).mouseMoveEvent(e)

    def mousePressEvent(self, e):
        """
        :param e: QMouseEvent
        :return:
        """
        if e.button() == Qt.LeftButton and self._retryShown() and self._retryRect().contains(e.localPos()):
            self.__m_down = True  # type: bool
            if not self.__m_reduce:
                self.__m_press.tweenTo(0.96, self.__m_motion.now(), 0.16, self.__m_easeOut)
            self.__m_motion.kick()
            e.accept()
            return
        super(RefineFrameWidget, self).mousePressEvent(e)

    def mouseReleaseEvent(self, e):
        """
        :param e: QMouseEvent
        :return:
        """
        if self.__m_down:
            self.__m_down = False  # type: bool
            self.__m_press.tweenTo(1.0, self.__m_motion.now(), 0.16, self.__m_easeOut)
            self.__m_motion.kick()
            if self._retryRect().contains(e.localPos()):
                self.retryRequested.emit()
            e.accept()
            return
        super(RefineFrameWidget, self).mouseReleaseEvent(e)

    # ---------- Painting ----------
    def paintEvent(self, event):
        """
        :param event: QPaintEvent
        :return:
        """
        p = QPainter(self)  # type: QPainter
        p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing | QPainter.SmoothPixmapTransform, True)
        r = self._rect()  # type: QRectF
        now = self.__m_motion.now()  # type: float
        clip = QPainterPath()  # type: QPainterPath
        clip.addRoundedRect(r, self.__m_radius, self.__m_radius)
        p.fillPath(clip, self.__m_background)
        p.setClipPath(clip)
        ink = self.__m_color  # type: QColor
        levels = self._buildLevels(r)  # type: list | None
        op = self.__m_op.get()  # type: float
        if self.__m_status == RefineFrameWidget.Queued and not self.__m_reduce:
            op = 0.55 + 0.1 * -cos(now / 2.4 * 2 * 3.141592653589793)
        sat = clamp01(self.__m_sat.get())  # type: float
        if levels:
            n = len(levels) - 1  # type: int
            L = self.__m_p * n  # type: float
            i = min(n, int(L + 1e-6))  # type: int
            frac = L - i  # type: float
            dpr = self.devicePixelRatioF()  # type: float

            def draw(lvl, y0=None, h0=None, alpha=1.0):
                """
                :param lvl: int
                :param y0: (float | None) top, in image pixels.
                :param h0: (float | None) height, in image pixels.
                :param alpha: float | int
                :return:
                """
                col, gray = levels[lvl]
                if y0 is None:
                    y0, h0 = 0.0, float(col.height())
                src = QRectF(0, y0, col.width(), h0)  # type: QRectF
                dst = QRectF(r.left(), r.top() + y0 / dpr, r.width(), h0 / dpr)  # type: QRectF
                p.setOpacity(op * alpha)
                p.drawImage(dst, col, src)
                if sat < 0.999:
                    p.setOpacity(op * alpha * (1.0 - sat))
                    p.drawImage(dst, gray, src)

            draw(i)
            if i < n and frac > 0:
                H = float(levels[0][0].height())  # type: float
                edge = EDGE * dpr  # type: float
                front = frac * (H + edge) - edge / 2.0  # type: float
                top = max(0, int(front - edge / 2.0))  # type: int
                if top > 0:
                    draw(i + 1, 0, min(H, top))
                sh = edge / STRIPS  # type: float
                for k in range(STRIPS):
                    y = front - edge / 2.0 + k * sh  # type: float
                    if y + sh <= 0 or y >= H:
                        continue
                    t = 1.0 - (k + 0.5) / STRIPS  # type: float
                    y0 = max(0.0, y)  # type: float
                    h0 = min(H, y + sh) - y0  # type: float
                    if h0 > 0:
                        draw(i + 1, y0, h0, t * t * (3 - 2 * t))
                if self.__m_sweep and not self.__m_reduce and 0 < front < H:
                    fy = r.top() + front / dpr  # type: float
                    g = QLinearGradient(r.left(), 0, r.right(), 0)  # type: QLinearGradient
                    for at, a in ((0, 0), (0.08, 0.1), (0.2, 0.7), (0.32, 1), (0.68, 1), (0.8, 0.7), (0.92, 0.1), (1, 0)):
                        g.setColorAt(at, QColor(255, 255, 255, int(255 * a)))
                    p.setOpacity(op * 0.12)
                    p.fillRect(QRectF(r.left(), fy - 2, r.width(), 4), g)
                    p.setOpacity(op * 0.3)
                    p.fillRect(QRectF(r.left(), fy - 1, r.width(), 2), g)
            p.setOpacity(1.0)
        elif self.__m_sweep and self._active() and not self.__m_reduce:
            # Diagonal sheen (background-size 260 %, 2.2 s).
            ph = (now % 2.2) / 2.2  # type: float
            span = r.width() * 2.6  # type: float
            x0 = r.left() + (1.3 - 2.6 * ph) * r.width() * 0.6 - span / 2.0 + r.width() / 2.0  # type: float
            a = radians(115 - 90)  # type: float
            g = QLinearGradient(QPointF(x0, r.center().y() - span * sin(a) / 2), QPointF(x0 + span * cos(a),
                                                                                        r.center().y() + span * sin(a) / 2))
            g.setColorAt(0.38, withAlpha(ink, 0.0))
            g.setColorAt(0.5, withAlpha(ink, 0.14))
            g.setColorAt(0.62, withAlpha(ink, 0.0))
            p.fillRect(r, g)
            self.__m_motion.kick()
        # Chip.
        co = clamp01(self.__m_chipO.get())  # type: float
        if co > 0:
            f = pxFont(self, 12, QFont.Weight(500))  # type: QFont
            label = self._label()  # type: str
            cw = 8 + 13 + 6 + textWidth(f, label) + 10  # type: float
            chip = QRectF(r.left() + 10, r.bottom() - 10 - 26 + (1.0 - co) * 4, cw, 26)  # type: QRectF
            p.setOpacity(co)
            cp = QPainterPath()  # type: QPainterPath
            cp.addRoundedRect(chip, 13, 13)
            p.fillPath(cp, withAlpha(self.__m_background, 0.72))
            box = QRectF(chip.left() + 8, chip.center().y() - 6.5, 13, 13)  # type: QRectF
            st = int(self.__m_status)  # type: int
            if st == 3:
                drawIcon(p, box, 'Tick02Icon', withAlpha(ink, 0.8), 2.5)
            elif st == 4:
                drawIcon(p, box, 'Alert02Icon', QColor('#ef4444'), 2.2)
            else:
                p.save()
                p.translate(box.center())
                if not self.__m_reduce:
                    p.rotate((now % 1.1) / 1.1 * 360.0)
                p.translate(-box.center())
                drawIcon(p, box, 'Loading03Icon', withAlpha(ink, 0.8), 2.2)
                p.restore()
                self.__m_motion.kick()
            p.setOpacity(co * clamp01(self.__m_labelO.get()))
            p.setFont(f)
            p.setPen(ink)
            p.drawText(QRectF(box.right() + 6, chip.top(), cw, 26), Qt.AlignLeft | Qt.AlignVCenter, label)
        ro = clamp01(self.__m_retryO.get())  # type: float
        if ro > 0:
            rr = self._retryRect()  # type: QRectF
            sc = self.__m_press.get() * (0.96 + 0.04 * ro)  # type: float
            p.setOpacity(ro)
            p.translate(rr.center())
            p.scale(sc, sc)
            p.translate(-rr.center())
            rp = QPainterPath()  # type: QPainterPath
            rp.addRoundedRect(rr, 16, 16)
            p.fillPath(rp, mixColor(ink, self.__m_background, 0.14 + 0.06 * clamp01(self.__m_hoverRetry.get())))
            drawIcon(p, QRectF(rr.left() + 12, rr.center().y() - 7, 14, 14), 'RefreshIcon', ink, 2.2)
            p.setFont(pxFont(self, 13, QFont.Weight(500)))
            p.setPen(ink)
            p.drawText(QRectF(rr.left() + 32, rr.top(), rr.width() - 32, 32), Qt.AlignLeft | Qt.AlignVCenter,
                       self.__m_retryLabel)
        p.end()

    # ---------- Options ----------
    def getStatus(self):
        """
        :return: RefineFrameWidget.Status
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
        self._statusChanged()

    def getSrc(self):
        """
        :return: any
        """
        return self.__m_src

    @pyqtSlot('QVariant')
    @pyqtSlot('QString')
    def setSrc(self, src):
        """
        :param src: any
        :return:
        """
        src = src  # type: any
        self.__m_src = src  # type: any
        self._loadSrc()

    def getAspectRatio(self):
        """
        :return: str | unicode | QString
        """
        return self.__m_aspectRatio

    @pyqtSlot('QString')
    @pyqtSlot(str)
    def setAspectRatio(self, aspectRatio):
        """
        :param aspectRatio: str | unicode | QString
        :return:
        """
        aspectRatio = '' if aspectRatio is None else u'{}'.format(aspectRatio)  # type: str
        if aspectRatio == self.__m_aspectRatio:
            return
        self.__m_aspectRatio = aspectRatio  # type: str
        self._levels = None
        self.updateGeometry()
        self.update()

    def getFrameWidth(self):
        """
        :return: int
        """
        return self.__m_width

    @pyqtSlot(int)
    def setFrameWidth(self, width):
        """
        :param width: int
        :return:
        """
        width = max(40, int(width))  # type: int
        if width == self.__m_width:
            return
        self.__m_width = width  # type: int
        self._levels = None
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

    def getStageDuration(self):
        """
        :return: int
        """
        return self.__m_stageDuration

    @pyqtSlot(int)
    def setStageDuration(self, stageDuration):
        """
        :param stageDuration: int
        :return:
        """
        stageDuration = max(1, int(stageDuration))  # type: int
        if stageDuration == self.__m_stageDuration:
            return
        self.__m_stageDuration = stageDuration  # type: int
        self.update()

    def isSweep(self):
        """
        :return: bool
        """
        return self.__m_sweep

    @pyqtSlot(bool)
    @pyqtSlot(int)
    def setSweep(self, sweep):
        """
        :param sweep: bool
        :return:
        """
        sweep = bool(sweep)  # type: bool
        if sweep == self.__m_sweep:
            return
        self.__m_sweep = sweep  # type: bool
        self.update()

    def isShowStatus(self):
        """
        :return: bool
        """
        return self.__m_showStatus

    @pyqtSlot(bool)
    @pyqtSlot(int)
    def setShowStatus(self, showStatus):
        """
        :param showStatus: bool
        :return:
        """
        showStatus = bool(showStatus)  # type: bool
        if showStatus == self.__m_showStatus:
            return
        self.__m_showStatus = showStatus  # type: bool
        self._syncChip()

    def getHideAfter(self):
        """
        :return: int
        """
        return self.__m_hideAfter

    @pyqtSlot(int)
    def setHideAfter(self, hideAfter):
        """
        :param hideAfter: int
        :return:
        """
        hideAfter = max(0, int(hideAfter))  # type: int
        if hideAfter == self.__m_hideAfter:
            return
        self.__m_hideAfter = hideAfter  # type: int
        self.update()

    def getLabels(self):
        """
        :return: any
        """
        return self.__m_labels

    @pyqtSlot('QVariant')
    @pyqtSlot('QString')
    def setLabels(self, labels):
        """
        :param labels: any
        :return:
        """
        labels = labels  # type: any
        self.__m_labels = labels  # type: any
        self.update()

    def getRetryLabel(self):
        """
        :return: str | unicode | QString
        """
        return self.__m_retryLabel

    @pyqtSlot('QString')
    @pyqtSlot(str)
    def setRetryLabel(self, retryLabel):
        """
        :param retryLabel: str | unicode | QString
        :return:
        """
        retryLabel = '' if retryLabel is None else u'{}'.format(retryLabel)  # type: str
        if retryLabel == self.__m_retryLabel:
            return
        self.__m_retryLabel = retryLabel  # type: str
        self.update()

    # ---------- Properties ----------
    Q_ENUMS(Status)
    status = pyqtProperty(Status, fget=getStatus, fset=setStatus)  # type: pyqtProperty
    src = pyqtProperty('QVariant', fget=getSrc, fset=setSrc)  # type: pyqtProperty
    aspectRatio = pyqtProperty('QString', fget=getAspectRatio, fset=setAspectRatio)  # type: pyqtProperty
    frameWidth = pyqtProperty(int, fget=getFrameWidth, fset=setFrameWidth)  # type: pyqtProperty
    radius = pyqtProperty(int, fget=getRadius, fset=setRadius)  # type: pyqtProperty
    background = pyqtProperty(QColor, fget=getBackground, fset=setBackground)  # type: pyqtProperty
    color = pyqtProperty(QColor, fget=getColor, fset=setColor)  # type: pyqtProperty
    stageDuration = pyqtProperty(int, fget=getStageDuration, fset=setStageDuration)  # type: pyqtProperty
    sweep = pyqtProperty(bool, fget=isSweep, fset=setSweep)  # type: pyqtProperty
    showStatus = pyqtProperty(bool, fget=isShowStatus, fset=setShowStatus)  # type: pyqtProperty
    hideAfter = pyqtProperty(int, fget=getHideAfter, fset=setHideAfter)  # type: pyqtProperty
    labels = pyqtProperty('QVariant', fget=getLabels, fset=setLabels)  # type: pyqtProperty
    retryLabel = pyqtProperty('QString', fget=getRetryLabel, fset=setRetryLabel)  # type: pyqtProperty
