# -*- coding: utf-8 -*-
"""
PeekRatingWidget: a star / heart / bolt rating, ported from React Bits "PeekRating" (Micro).
- Hovering (or press-and-drag) previews: every glyph up to the pointer rises by lift px, the one under it
  is magnified, and a pill tip with the label glides above it (riseDuration, ease-out).
- Clicking commits with a small pop; clicking the current value again clears it (allowClear).
- Keyboard: arrows, Home / End, Backspace / Delete to clear (instant, no motion).
"""
from ManyQt.QtCore import Qt, QRectF, QPointF, QSize, QEvent, pyqtSignal, pyqtSlot, pyqtProperty, Q_ENUMS, QTimer, \
    QEasingCurve, QElapsedTimer, QByteArray
from ManyQt.QtGui import QPainter, QColor, QPainterPath, QFont, QIcon, QFontMetricsF
from ManyQt.QtWidgets import QWidget
from ManyQt.QtSvg import QSvgRenderer
from math import floor, sqrt, exp
from enum import IntEnum
from os import environ

SHAPES = {0: 'StarIcon', 1: 'FavouriteIcon', 2: 'FlashIcon'}  # type: dict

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
    "StarIcon": [["path", {"d": "M13.7276 3.44418L15.4874 6.99288C15.7274 7.48687 16.3673 7.9607 16.9073 8.05143L20.0969 8.58575C22.1367 8.92853 22.6167 10.4206 21.1468 11.8925L18.6671 14.3927C18.2471 14.8161 18.0172 15.6327 18.1471 16.2175L18.8571 19.3125C19.417 21.7623 18.1271 22.71 15.9774 21.4296L12.9877 19.6452C12.4478 19.3226 11.5579 19.3226 11.0079 19.6452L8.01827 21.4296C5.8785 22.71 4.57865 21.7522 5.13859 19.3125L5.84851 16.2175C5.97849 15.6327 5.74852 14.8161 5.32856 14.3927L2.84884 11.8925C1.389 10.4206 1.85895 8.92853 3.89872 8.58575L7.08837 8.05143C7.61831 7.9607 8.25824 7.48687 8.49821 6.99288L10.258 3.44418C11.2179 1.51861 12.7777 1.51861 13.7276 3.44418Z", "stroke": "currentColor", "strokeLinecap": "round", "strokeLinejoin": "round", "strokeWidth": "1.5"}]], "FavouriteIcon": [["path", {"d": "M10.4107 19.9677C7.58942 17.858 2 13.0348 2 8.69444C2 5.82563 4.10526 3.5 7 3.5C8.5 3.5 10 4 12 6C14 4 15.5 3.5 17 3.5C19.8947 3.5 22 5.82563 22 8.69444C22 13.0348 16.4106 17.858 13.5893 19.9677C12.6399 20.6776 11.3601 20.6776 10.4107 19.9677Z", "stroke": "currentColor", "strokeLinecap": "round", "strokeLinejoin": "round", "strokeWidth": "1.5"}]], "FlashIcon": [["path", {"d": "M5.22576 11.3294L12.224 2.34651C12.7713 1.64397 13.7972 2.08124 13.7972 3.01707V9.96994C13.7972 10.5305 14.1995 10.985 14.6958 10.985H18.0996C18.8729 10.985 19.2851 12.0149 18.7742 12.6706L11.776 21.6535C11.2287 22.356 10.2028 21.9188 10.2028 20.9829V14.0301C10.2028 13.4695 9.80048 13.015 9.3042 13.015H5.90035C5.12711 13.015 4.71494 11.9851 5.22576 11.3294Z", "stroke": "currentColor", "strokeLinecap": "round", "strokeLinejoin": "round", "strokeWidth": "1.5"}]], "ThumbsUpIcon": [["path", {"d": "M2 12.5C2 11.3954 2.89543 10.5 4 10.5C5.65685 10.5 7 11.8431 7 13.5V17.5C7 19.1569 5.65685 20.5 4 20.5C2.89543 20.5 2 19.6046 2 18.5V12.5Z", "stroke": "currentColor", "strokeLinecap": "round", "strokeLinejoin": "round", "strokeWidth": "1.5"}],
    ["path", {"d": "M15.4787 7.80626L15.2124 8.66634C14.9942 9.37111 14.8851 9.72349 14.969 10.0018C15.0369 10.2269 15.1859 10.421 15.389 10.5487C15.64 10.7065 16.0197 10.7065 16.7791 10.7065H17.1831C19.7532 10.7065 21.0382 10.7065 21.6452 11.4673C21.7145 11.5542 21.7762 11.6467 21.8296 11.7437C22.2965 12.5921 21.7657 13.7351 20.704 16.0211C19.7297 18.1189 19.2425 19.1678 18.338 19.7852C18.2505 19.8449 18.1605 19.9013 18.0683 19.9541C17.116 20.5 15.9362 20.5 13.5764 20.5H13.0646C10.2057 20.5 8.77628 20.5 7.88814 19.6395C7 18.7789 7 17.3939 7 14.6239V13.6503C7 12.1946 7 11.4668 7.25834 10.8006C7.51668 10.1344 8.01135 9.58664 9.00069 8.49112L13.0921 3.96056C13.1947 3.84694 13.246 3.79012 13.2913 3.75075C13.7135 3.38328 14.3652 3.42464 14.7344 3.84235C14.774 3.8871 14.8172 3.94991 14.9036 4.07554C15.0388 4.27205 15.1064 4.37031 15.1654 4.46765C15.6928 5.33913 15.8524 6.37436 15.6108 7.35715C15.5838 7.46692 15.5488 7.5801 15.4787 7.80626Z", "stroke": "currentColor", "strokeLinecap": "round", "strokeLinejoin": "round", "strokeWidth": "1.5"}]]}  # type: dict
_ICON_CACHE = {}  # type: dict


class PeekRatingWidget(QWidget):
    """
    PeekRatingWidget class.
    """

    class Shape(IntEnum):
        """
        Shape enumeration class.
        """
        Star = 0  # type: int
        Heart = 1  # type: int
        Bolt = 2  # type: int

    Star = Shape.Star  # type: int
    Heart = Shape.Heart  # type: int
    Bolt = Shape.Bolt  # type: int

    valueChanged = pyqtSignal(int)  # type: pyqtSignal
    previewChanged = pyqtSignal(int)  # type: pyqtSignal

    def __init__(self, *args, **kwargs):
        """
        :param value: (int) rating 0..count (defaultValue alias).
        :param count: int
        :param shape: Shape | int | str
        :param icon: (any) bundled icon name or QIcon overriding shape.
        :param labels: (list) one label per glyph for the tip.
        :param activeColor: QColor | Qt.GlobalColor | int | str | QString
        :param idleColor: QColor | Qt.GlobalColor | int | str | QString
        :param tipColor: QColor | Qt.GlobalColor | int | str | QString
        :param tipTextColor: QColor | Qt.GlobalColor | int | str | QString
        :param size: int
        :param lift: (float | int) px.
        :param magnify: float | int
        :param riseDuration: (int) ms.
        :param popScale: float | int
        :param showTip: bool
        :param allowClear: bool
        :param readOnly: bool
        :param disabled: bool
        :param ariaLabel: str | unicode | QString
        :param valueChanged: callable | None (alias: onChange)
        :param previewChanged: callable | None (alias: onPreview)
        :param args: any
        :param kwargs: any
        """
        value = kwargs.pop('value', kwargs.pop('defaultValue', 0))  # type: int
        count = kwargs.pop('count', 5)  # type: int
        shape = kwargs.pop('shape', 'star')  # type: Shape
        icon = kwargs.pop('icon', None)  # type: any
        labels = kwargs.pop('labels', [])  # type: list
        activeColor = kwargs.pop('activeColor', '#f5b400')  # type: QColor
        idleColor = kwargs.pop('idleColor', '#52525b')  # type: QColor
        tipColor = kwargs.pop('tipColor', '#27272a')  # type: QColor
        tipTextColor = kwargs.pop('tipTextColor', '#f5f5f5')  # type: QColor
        size = kwargs.pop('size', 28)  # type: int
        lift = kwargs.pop('lift', 6)  # type: float
        magnify = kwargs.pop('magnify', 1.15)  # type: float
        riseDuration = kwargs.pop('riseDuration', 320)  # type: int
        popScale = kwargs.pop('popScale', 1.3)  # type: float
        showTip = kwargs.pop('showTip', True)  # type: bool
        allowClear = kwargs.pop('allowClear', True)  # type: bool
        readOnly = kwargs.pop('readOnly', False)  # type: bool
        disabled = kwargs.pop('disabled', False)  # type: bool
        ariaLabel = kwargs.pop('ariaLabel', 'Rating')  # type: str
        valueChanged = kwargs.pop('valueChanged', kwargs.pop('onChange', None))  # type: callable | None
        previewChanged = kwargs.pop('previewChanged', kwargs.pop('onPreview', None))  # type: callable | None
        super(PeekRatingWidget, self).__init__(*args, **kwargs)
        # Options.
        self.__m_value = max(0, int(value))  # type: int
        self.__m_count = max(1, int(count))  # type: int
        self.__m_shape = self._toShape(shape)  # type: Shape
        self.__m_icon = icon  # type: any
        self.__m_labels = list(labels) if labels is not None else []  # type: list
        self.__m_activeColor = activeColor if isinstance(activeColor, QColor) else QColor(activeColor)  # type: QColor
        self.__m_idleColor = idleColor if isinstance(idleColor, QColor) else QColor(idleColor)  # type: QColor
        self.__m_tipColor = tipColor if isinstance(tipColor, QColor) else QColor(tipColor)  # type: QColor
        self.__m_tipTextColor = tipTextColor if isinstance(tipTextColor, QColor) else QColor(tipTextColor)  # type: QColor
        self.__m_size = max(8, int(size))  # type: int
        self.__m_lift = float(lift)  # type: float
        self.__m_magnify = float(magnify)  # type: float
        self.__m_riseDuration = max(0, int(riseDuration))  # type: int
        self.__m_popScale = float(popScale)  # type: float
        self.__m_showTip = bool(showTip)  # type: bool
        self.__m_allowClear = bool(allowClear)  # type: bool
        self.__m_readOnly = bool(readOnly)  # type: bool
        self.__m_ariaLabel = '' if ariaLabel is None else u'{}'.format(ariaLabel)  # type: str
        if callable(valueChanged):
            self.valueChanged.connect(valueChanged)
        if callable(previewChanged):
            self.previewChanged.connect(previewChanged)
        self.__m_reduce = prefersReducedMotionEnv()  # type: bool
        self.__m_easeOut = bezierEasing(0.23, 1.0, 0.32, 1.0)  # type: QEasingCurve
        self.__m_ease = bezierEasing(0.25, 0.1, 0.25, 1.0)  # type: QEasingCurve
        self.__m_motion = MotionClock(self)  # type: MotionClock
        self.__m_hover = None  # type: int | None
        self.__m_settled = False  # type: bool
        self.__m_pressing = False  # type: bool
        self.__m_instant = False  # type: bool
        self.__m_glyphs = []  # type: list
        self.__m_tipX = self.__m_motion.add(MotionValue(0.0))  # type: MotionValue
        self.__m_tipO = self.__m_motion.add(MotionValue(0.0))  # type: MotionValue
        self.__m_tipText = u''  # type: str
        self.__m_value = min(self.__m_value, self.__m_count)  # type: int
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMouseTracking(True)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAccessibleName(self.__m_ariaLabel)
        self._rebuild()
        self.setDisabled(bool(disabled))

    @staticmethod
    def _toShape(value):
        """
        :param value: Shape | int | str
        :return: PeekRatingWidget.Shape
        """
        if hasattr(value, 'encode'):
            return {'star': PeekRatingWidget.Shape.Star, 'heart': PeekRatingWidget.Shape.Heart, 'bolt': PeekRatingWidget.Shape.Bolt}.get(value.strip().lower(), PeekRatingWidget.Shape.Star)
        return PeekRatingWidget.Shape(int(value))

    # ---------- Helpers ----------
    def _interactive(self):
        """
        :return: bool
        """
        return not self.__m_readOnly and self.isEnabled()

    def _rebuild(self):
        """
        :return:
        """
        for g in self.__m_glyphs:
            self.__m_motion.remove(g['y'], g['s'], g['lit'], g['pop'])
        self.__m_value = min(self.__m_value, self.__m_count)  # type: int
        self.__m_glyphs = [dict(y=self.__m_motion.add(MotionValue(0.0)), s=self.__m_motion.add(MotionValue(1.0)),
                                lit=self.__m_motion.add(MotionValue(1.0 if i < self.__m_value else 0.0)),
                                pop=self.__m_motion.add(MotionValue(1.0))) for i in range(self.__m_count)]
        self.updateGeometry()
        self.update()

    def _gap(self):
        """
        :return: int
        """
        return int(round(self.__m_size * 0.22))

    def _room(self):
        """
        :return: float | int
        """
        tip = int(round(self.__m_size * 0.9)) if (self._interactive() and self.__m_showTip) else 0  # type: int
        return self.__m_lift + tip

    def _rowRect(self):
        """
        :return: QRectF
        """
        slot = self.__m_size + self._gap()  # type: int
        w = float(slot * self.__m_count)  # type: float
        h = self._room() + self.__m_size + 8  # type: float
        return QRectF((self.width() - w) / 2.0, (self.height() - h) / 2.0, w, h)

    def _paintState(self, instant=False):
        """
        React paint(): lift / light glyphs and move the tip.
        :param instant: (bool) keyboard / external: no transitions.
        :return:
        """
        instant = instant or self.__m_instant
        now = self.__m_motion.now()  # type: float
        previewing = self.__m_hover is not None and not self.__m_settled  # type: bool
        shown = self.__m_hover + 1 if previewing else self.__m_value  # type: int
        rise = 0.0 if instant else self.__m_riseDuration / 1000.0  # type: float
        for i, g in enumerate(self.__m_glyphs):
            lifted = previewing and not self.__m_reduce and i <= self.__m_hover  # type: bool
            ty = -self.__m_lift if lifted else 0.0  # type: float
            sc = self.__m_magnify if (lifted and i == self.__m_hover) else 1.0  # type: float
            if self.__m_reduce:
                g['y'].jump(ty)
                g['s'].jump(sc)
            else:
                g['y'].tweenTo(ty, now, rise, self.__m_easeOut)
                g['s'].tweenTo(sc, now, rise, self.__m_easeOut)
            g['lit'].tweenTo(1.0 if i < shown else 0.0, now, 0.0 if instant else 0.16, self.__m_ease)
        if previewing and self.__m_showTip and self._interactive():
            slot = self.__m_size + self._gap()  # type: int
            visual = self.__m_hover if self.layoutDirection() != Qt.RightToLeft else self.__m_count - 1 - self.__m_hover
            x = slot * (visual + 0.5)  # type: float
            lbl = self.__m_labels  # type: list
            self.__m_tipText = u'{}'.format(lbl[self.__m_hover]) if self.__m_hover < len(lbl) else \
                u'{}'.format(self.__m_hover + 1)
            if self.__m_tipO.target < 1.0 or self.__m_reduce or instant:
                self.__m_tipX.jump(x)
            else:
                self.__m_tipX.tweenTo(x, now, rise, self.__m_easeOut)
            self.__m_tipO.tweenTo(1.0, now, 0.0 if instant else 0.18, self.__m_ease)
        else:
            self.__m_tipO.tweenTo(0.0, now, 0.0 if instant else 0.18, self.__m_ease)
        self.__m_motion.kick()

    def _setHover(self, index):
        """
        :param index: int | None
        :return:
        """
        if index == self.__m_hover:
            return
        self.__m_hover = index  # type: int | None
        if index is not None:
            self.__m_settled = False  # type: bool
        self._paintState()
        self.previewChanged.emit(0 if index is None else index + 1)

    def _indexAt(self, pos):
        """
        :param pos: QPointF
        :return: int | None
        """
        r = self._rowRect()  # type: QRectF
        if self.__m_pressing and (pos.y() < r.top() - self.__m_size or pos.y() > r.bottom() + self.__m_size):
            return None
        i = int(clamp(floor((pos.x() - r.left()) / r.width() * self.__m_count), 0, self.__m_count - 1))  # type: int
        return self.__m_count - 1 - i if self.layoutDirection() == Qt.RightToLeft else i

    def _commit(self, nxt, pop=True):
        """
        :param nxt: int
        :param pop: bool
        :return:
        """
        self.__m_value = int(nxt)  # type: int
        self.valueChanged.emit(self.__m_value)
        self.__m_settled = True  # type: bool
        self._paintState()
        if pop and nxt > 0 and self.__m_popScale > 1 and not self.__m_reduce:
            self.__m_glyphs[nxt - 1]['pop'].keyframesTo([1.0, self.__m_popScale, 1.0], self.__m_motion.now(), 0.3,
                                                        self.__m_easeOut, times=[0.0, 0.35, 1.0])
            self.__m_motion.kick()

    # ---------- Qt overrides ----------
    def sizeHint(self):
        """
        :return: QSize
        """
        r = self._rowRect()  # type: QRectF
        return QSize(int(r.width() + 0.999) + 8, int(r.height() + 0.999) + 8)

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
        super(PeekRatingWidget, self).changeEvent(event)
        if event.type() == QEvent.ActivationChange and not self.window().isActiveWindow():
            self.__m_pressing = False  # type: bool
            self._setHover(None)
        elif event.type() == QEvent.EnabledChange:
            self.updateGeometry()
            self.update()

    def mouseMoveEvent(self, e):
        """
        :param e: QMouseEvent
        :return:
        """
        if self._interactive():
            self.__m_instant = False  # type: bool
            inside = self._rowRect().contains(e.localPos())  # type: bool
            if inside or self.__m_pressing:
                self.setCursor(Qt.PointingHandCursor)
                self._setHover(self._indexAt(e.localPos()))
            else:
                self.setCursor(Qt.ArrowCursor)
                self._setHover(None)
        super(PeekRatingWidget, self).mouseMoveEvent(e)

    def leaveEvent(self, e):
        """
        :param e: QEvent
        :return:
        """
        if not self.__m_pressing:
            self._setHover(None)
        super(PeekRatingWidget, self).leaveEvent(e)

    def mousePressEvent(self, e):
        """
        :param e: QMouseEvent
        :return:
        """
        if self._interactive() and e.button() == Qt.LeftButton and self._rowRect().contains(e.localPos()):
            self.setFocus(Qt.MouseFocusReason)
            self.__m_instant = False  # type: bool
            self.__m_pressing = True  # type: bool
            self._setHover(self._indexAt(e.localPos()))
            e.accept()
            return
        super(PeekRatingWidget, self).mousePressEvent(e)

    def mouseReleaseEvent(self, e):
        """
        :param e: QMouseEvent
        :return:
        """
        if self.__m_pressing and e.button() == Qt.LeftButton:
            self.__m_pressing = False  # type: bool
            if self.__m_hover is not None:
                nxt = self.__m_hover + 1  # type: int
                self._commit(0 if (self.__m_allowClear and nxt == self.__m_value) else nxt)
            if not self._rowRect().contains(e.localPos()):
                self._setHover(None)
            e.accept()
            return
        super(PeekRatingWidget, self).mouseReleaseEvent(e)

    def keyPressEvent(self, e):
        """
        :param e: QKeyEvent
        :return:
        """
        if not self._interactive():
            super(PeekRatingWidget, self).keyPressEvent(e)
            return
        lo = 0 if self.__m_allowClear else 1  # type: int
        k = e.key()  # type: int
        v = self.__m_value  # type: int
        if k in (Qt.Key_Right, Qt.Key_Up):
            nxt = clamp(v + 1, lo, self.__m_count)  # type: int
        elif k in (Qt.Key_Left, Qt.Key_Down):
            nxt = clamp(v - 1, lo, self.__m_count)  # type: int
        elif k == Qt.Key_Home:
            nxt = 1  # type: int
        elif k == Qt.Key_End:
            nxt = self.__m_count  # type: int
        elif k in (Qt.Key_Backspace, Qt.Key_Delete) and self.__m_allowClear:
            nxt = 0  # type: int
        else:
            super(PeekRatingWidget, self).keyPressEvent(e)
            return
        self.__m_instant = True  # type: bool
        self.__m_hover = None  # type: int | None
        self._commit(nxt, False)
        e.accept()

    # ---------- Painting ----------
    def paintEvent(self, event):
        """
        :param event: QPaintEvent
        :return:
        """
        p = QPainter(self)  # type: QPainter
        p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing | QPainter.SmoothPixmapTransform, True)
        if not self.isEnabled():
            p.setOpacity(0.5)
        r = self._rowRect()  # type: QRectF
        size = float(self.__m_size)  # type: float
        slot = size + self._gap()  # type: float
        name = self.__m_icon if isinstance(self.__m_icon, str) else SHAPES[int(self.__m_shape)]  # type: str
        for i, g in enumerate(self.__m_glyphs):
            cx = r.left() + slot * (i + 0.5)  # type: float
            cell = QRectF(cx - slot / 2.0, r.top() + self._room(), slot, size + 8)  # type: QRectF
            box = QRectF(cx - size / 2.0, cell.center().y() - size / 2.0, size, size)  # type: QRectF
            p.save()
            origin = QPointF(cx, box.bottom())  # type: QPointF
            p.translate(0, g['y'].get())
            p.translate(origin)
            sc = g['s'].get()  # type: float
            p.scale(sc, sc)
            p.translate(-origin)
            c = box.center()  # type: QPointF
            pop = g['pop'].get()  # type: float
            p.translate(c)
            p.scale(pop, pop)
            p.translate(-c)
            color = mixColor(self.__m_activeColor, self.__m_idleColor, clamp01(g['lit'].get()))  # type: QColor
            if isinstance(self.__m_icon, QIcon):
                p.drawPixmap(box.toRect(), self.__m_icon.pixmap(int(size), int(size)))
            else:
                drawIcon(p, box, name, color, 1.5, True)
            p.restore()
        o = clamp01(self.__m_tipO.get())  # type: float
        if o > 0 and self.__m_showTip and self._interactive():
            f = pxFont(self, size * 0.38, QFont.DemiBold, 0.01)  # type: QFont
            h = size * 0.6  # type: float
            w = textWidth(f, self.__m_tipText) + size * 0.6  # type: float
            tr = QRectF(r.left() + self.__m_tipX.get() - w / 2.0, r.top(), w, h)  # type: QRectF
            p.setOpacity(p.opacity() * o)
            for k in range(4):
                sh = QPainterPath()  # type: QPainterPath
                e = 1.0 + k * 2.0  # type: float
                sh.addRoundedRect(tr.adjusted(-e, -e + 2, e, e + 2), h / 2 + e, h / 2 + e)
                p.fillPath(sh, QColor(0, 0, 0, 10))
            path = QPainterPath()  # type: QPainterPath
            path.addRoundedRect(tr, h / 2.0, h / 2.0)
            p.fillPath(path, self.__m_tipColor)
            p.setFont(f)
            p.setPen(self.__m_tipTextColor)
            p.drawText(tr, Qt.AlignCenter, self.__m_tipText)
        p.end()

    # ---------- Options ----------
    def getValue(self):
        """
        :return: int
        """
        return self.__m_value

    @pyqtSlot(int)
    def setValue(self, value):
        """
        :param value: int
        :return:
        """
        value = max(0, int(value))  # type: int
        if value == self.__m_value:
            return
        self.__m_value = value  # type: int
        self._paintState(True)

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
        count = max(1, int(count))  # type: int
        if count == self.__m_count:
            return
        self.__m_count = count  # type: int
        self._rebuild()

    def getShape(self):
        """
        :return: PeekRatingWidget.Shape
        """
        return self.__m_shape

    @pyqtSlot(Shape)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setShape(self, shape):
        """
        :param shape: Shape | int | str
        :return:
        """
        shape = self._toShape(shape)  # type: Shape
        if shape == self.__m_shape:
            return
        self.__m_shape = shape  # type: Shape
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

    def getLabels(self):
        """
        :return: list
        """
        return self.__m_labels

    @pyqtSlot('QVariant')
    def setLabels(self, labels):
        """
        :param labels: list
        :return:
        """
        labels = list(labels) if labels is not None else []  # type: list
        self.__m_labels = labels  # type: list
        self.update()

    def getActiveColor(self):
        """
        :return: QColor
        """
        return self.__m_activeColor

    @pyqtSlot(QColor)
    @pyqtSlot(Qt.GlobalColor)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setActiveColor(self, activeColor):
        """
        :param activeColor: QColor | Qt.GlobalColor | int | str | QString
        :return:
        """
        activeColor = activeColor if isinstance(activeColor, QColor) else QColor(activeColor)  # type: QColor
        if activeColor == self.__m_activeColor:
            return
        self.__m_activeColor = activeColor  # type: QColor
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

    def getTipColor(self):
        """
        :return: QColor
        """
        return self.__m_tipColor

    @pyqtSlot(QColor)
    @pyqtSlot(Qt.GlobalColor)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setTipColor(self, tipColor):
        """
        :param tipColor: QColor | Qt.GlobalColor | int | str | QString
        :return:
        """
        tipColor = tipColor if isinstance(tipColor, QColor) else QColor(tipColor)  # type: QColor
        if tipColor == self.__m_tipColor:
            return
        self.__m_tipColor = tipColor  # type: QColor
        self.update()

    def getTipTextColor(self):
        """
        :return: QColor
        """
        return self.__m_tipTextColor

    @pyqtSlot(QColor)
    @pyqtSlot(Qt.GlobalColor)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setTipTextColor(self, tipTextColor):
        """
        :param tipTextColor: QColor | Qt.GlobalColor | int | str | QString
        :return:
        """
        tipTextColor = tipTextColor if isinstance(tipTextColor, QColor) else QColor(tipTextColor)  # type: QColor
        if tipTextColor == self.__m_tipTextColor:
            return
        self.__m_tipTextColor = tipTextColor  # type: QColor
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
        :return:
        """
        size = max(8, int(size))  # type: int
        if size == self.__m_size:
            return
        self.__m_size = size  # type: int
        self.updateGeometry()
        self.update()

    def getLift(self):
        """
        :return: float | int
        """
        return self.__m_lift

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setLift(self, lift):
        """
        :param lift: float | int
        :return:
        """
        lift = float(lift)  # type: float
        if lift == self.__m_lift:
            return
        self.__m_lift = lift  # type: float
        self.updateGeometry()
        self.update()

    def getMagnify(self):
        """
        :return: float | int
        """
        return self.__m_magnify

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setMagnify(self, magnify):
        """
        :param magnify: float | int
        :return:
        """
        magnify = float(magnify)  # type: float
        if magnify == self.__m_magnify:
            return
        self.__m_magnify = magnify  # type: float
        self.update()

    def getRiseDuration(self):
        """
        :return: int
        """
        return self.__m_riseDuration

    @pyqtSlot(int)
    def setRiseDuration(self, riseDuration):
        """
        :param riseDuration: int
        :return:
        """
        riseDuration = max(0, int(riseDuration))  # type: int
        if riseDuration == self.__m_riseDuration:
            return
        self.__m_riseDuration = riseDuration  # type: int
        self.update()

    def getPopScale(self):
        """
        :return: float | int
        """
        return self.__m_popScale

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setPopScale(self, popScale):
        """
        :param popScale: float | int
        :return:
        """
        popScale = float(popScale)  # type: float
        if popScale == self.__m_popScale:
            return
        self.__m_popScale = popScale  # type: float
        self.update()

    def isShowTip(self):
        """
        :return: bool
        """
        return self.__m_showTip

    @pyqtSlot(bool)
    @pyqtSlot(int)
    def setShowTip(self, showTip):
        """
        :param showTip: bool
        :return:
        """
        showTip = bool(showTip)  # type: bool
        if showTip == self.__m_showTip:
            return
        self.__m_showTip = showTip  # type: bool
        self.updateGeometry()
        self.update()

    def isAllowClear(self):
        """
        :return: bool
        """
        return self.__m_allowClear

    @pyqtSlot(bool)
    @pyqtSlot(int)
    def setAllowClear(self, allowClear):
        """
        :param allowClear: bool
        :return:
        """
        allowClear = bool(allowClear)  # type: bool
        if allowClear == self.__m_allowClear:
            return
        self.__m_allowClear = allowClear  # type: bool
        self.update()

    def isReadOnly(self):
        """
        :return: bool
        """
        return self.__m_readOnly

    @pyqtSlot(bool)
    @pyqtSlot(int)
    def setReadOnly(self, readOnly):
        """
        :param readOnly: bool
        :return:
        """
        readOnly = bool(readOnly)  # type: bool
        if readOnly == self.__m_readOnly:
            return
        self.__m_readOnly = readOnly  # type: bool
        self.updateGeometry()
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
    Q_ENUMS(Shape)
    value = pyqtProperty(int, fget=getValue, fset=setValue)  # type: pyqtProperty
    count = pyqtProperty(int, fget=getCount, fset=setCount)  # type: pyqtProperty
    shape = pyqtProperty(Shape, fget=getShape, fset=setShape)  # type: pyqtProperty
    icon = pyqtProperty('QVariant', fget=getIcon, fset=setIcon)  # type: pyqtProperty
    labels = pyqtProperty('QVariant', fget=getLabels, fset=setLabels)  # type: pyqtProperty
    activeColor = pyqtProperty(QColor, fget=getActiveColor, fset=setActiveColor)  # type: pyqtProperty
    idleColor = pyqtProperty(QColor, fget=getIdleColor, fset=setIdleColor)  # type: pyqtProperty
    tipColor = pyqtProperty(QColor, fget=getTipColor, fset=setTipColor)  # type: pyqtProperty
    tipTextColor = pyqtProperty(QColor, fget=getTipTextColor, fset=setTipTextColor)  # type: pyqtProperty
    glyphSize = pyqtProperty(int, fget=getGlyphSize, fset=setGlyphSize)  # type: pyqtProperty
    lift = pyqtProperty(float, fget=getLift, fset=setLift)  # type: pyqtProperty
    magnify = pyqtProperty(float, fget=getMagnify, fset=setMagnify)  # type: pyqtProperty
    riseDuration = pyqtProperty(int, fget=getRiseDuration, fset=setRiseDuration)  # type: pyqtProperty
    popScale = pyqtProperty(float, fget=getPopScale, fset=setPopScale)  # type: pyqtProperty
    showTip = pyqtProperty(bool, fget=isShowTip, fset=setShowTip)  # type: pyqtProperty
    allowClear = pyqtProperty(bool, fget=isAllowClear, fset=setAllowClear)  # type: pyqtProperty
    readOnly = pyqtProperty(bool, fget=isReadOnly, fset=setReadOnly)  # type: pyqtProperty
    disabled = pyqtProperty(bool, fget=isDisabled, fset=QWidget.setDisabled)  # type: pyqtProperty
    ariaLabel = pyqtProperty('QString', fget=getAriaLabel, fset=setAriaLabel)  # type: pyqtProperty
