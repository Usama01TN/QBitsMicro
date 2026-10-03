# -*- coding: utf-8 -*-
"""
ThoughtLineWidget: an AI reasoning status line, ported from React Bits "ThoughtLine" (Micro).
- While working the glyph breathes, the label shimmers (a moving highlight clipped to the text) and a
  tenths-of-a-second timer counts up; steps appear beneath it, the latest one pulsing.
- On settle (working=False, or settleAfter seconds) the label crossfades to "Thought for", the timer slides
  to follow it, the glyph dims and the trace folds away (collapseOnSettle); click the line to re-open it.
"""
from ManyQt.QtCore import Qt, QRectF, QPointF, QSize, pyqtSignal, pyqtSlot, pyqtProperty, Q_ENUMS, QEasingCurve, \
    QTimer, QElapsedTimer, QByteArray
from ManyQt.QtGui import QPainter, QColor, QFont, QLinearGradient, QPen, QBrush, QFontMetricsF
from ManyQt.QtSvg import QSvgRenderer
from ManyQt.QtWidgets import QWidget
from enum import IntEnum
from os import environ
from math import sqrt, exp

GLYPH_DONE = 0.55  # type: float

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
    "ArrowDown01Icon": [["path", {"d": "M18 9.00005C18 9.00005 13.5811 15 12 15C10.4188 15 6 9 6 9", "stroke": "currentColor", "strokeLinecap": "round", "strokeLinejoin": "round", "strokeWidth": "1.5"}]], "SparklesIcon": [["path", {"d": "M15 2L15.5387 4.39157C15.9957 6.42015 17.5798 8.00431 19.6084 8.46127L22 9L19.6084 9.53873C17.5798 9.99569 15.9957 11.5798 15.5387 13.6084L15 16L14.4613 13.6084C14.0043 11.5798 12.4202 9.99569 10.3916 9.53873L8 9L10.3916 8.46127C12.4201 8.00431 14.0043 6.42015 14.4613 4.39158L15 2Z", "stroke": "currentColor", "strokeLinejoin": "round", "strokeWidth": "1.5"}],
    ["path", {"d": "M7 12L7.38481 13.7083C7.71121 15.1572 8.84275 16.2888 10.2917 16.6152L12 17L10.2917 17.3848C8.84275 17.7112 7.71121 18.8427 7.38481 20.2917L7 22L6.61519 20.2917C6.28879 18.8427 5.15725 17.7112 3.70827 17.3848L2 17L3.70827 16.6152C5.15725 16.2888 6.28879 15.1573 6.61519 13.7083L7 12Z", "stroke": "currentColor", "strokeLinejoin": "round", "strokeWidth": "1.5"}]], "Tick02Icon": [["path", {"d": "M5 14L8.5 17.5L19 6.5", "stroke": "currentColor", "strokeLinecap": "round", "strokeLinejoin": "round", "strokeWidth": "1.5"}]]}  # type: dict
_ICON_CACHE = {}  # type: dict


def fmtDs(ds):
    """
    :param ds: (int) tenths of a second.
    :return: str | unicode | QString
    """
    return '{:.1f}s'.format(ds / 10.0) if ds < 600 else '{}m {:.1f}s'.format(ds // 600, (ds % 600) / 10.0)


class ThoughtLineWidget(QWidget):
    """
    ThoughtLineWidget class.
    """

    class Glyph(IntEnum):
        """
        Glyph enumeration class.
        """
        Sparkle = 0  # type: int
        Dot = 1  # type: int
        NoGlyph = 2  # type: int

    Sparkle = Glyph.Sparkle  # type: int
    Dot = Glyph.Dot  # type: int
    NoGlyph = Glyph.NoGlyph  # type: int

    settled = pyqtSignal(float)  # type: pyqtSignal

    def __init__(self, *args, **kwargs):
        """
        :param label: str | unicode | QString
        :param doneLabel: (str | unicode | QString) '' = 'Thought for' (or 'Done thinking').
        :param glyph: Glyph | int | str
        :param steps: list
        :param collapsible: bool
        :param collapseOnSettle: bool
        :param color: (QColor | Qt.GlobalColor | int | str | QString) '' = palette text.
        :param glyphColor: (QColor | Qt.GlobalColor | int | str | QString) '' = color.
        :param fontSize: float | int
        :param breathPeriod: (float | int) s.
        :param breathDepth: float | int
        :param shimmer: bool
        :param shimmerDuration: (float | int) s.
        :param settleDuration: (int) ms.
        :param settleBlur: (float | int) kept for API parity (crossfade is opacity only).
        :param working: bool
        :param settleAfter: (float | int) s, 0 = never auto-settle.
        :param elapsed: (any) float seconds to show instead of the timer, or None.
        :param showTimer: bool
        :param settled: callable | None (alias: onSettle)
        :param args: any
        :param kwargs: any
        """
        label = kwargs.pop('label', 'Thinking…')  # type: str
        doneLabel = kwargs.pop('doneLabel', '')  # type: str
        glyph = kwargs.pop('glyph', 'sparkle')  # type: Glyph
        steps = kwargs.pop('steps', [])  # type: list
        collapsible = kwargs.pop('collapsible', True)  # type: bool
        collapseOnSettle = kwargs.pop('collapseOnSettle', True)  # type: bool
        color = kwargs.pop('color', '')  # type: QColor
        glyphColor = kwargs.pop('glyphColor', '')  # type: QColor
        fontSize = kwargs.pop('fontSize', 16)  # type: float
        breathPeriod = kwargs.pop('breathPeriod', 1.6)  # type: float
        breathDepth = kwargs.pop('breathDepth', 0.45)  # type: float
        shimmer = kwargs.pop('shimmer', True)  # type: bool
        shimmerDuration = kwargs.pop('shimmerDuration', 1.8)  # type: float
        settleDuration = kwargs.pop('settleDuration', 350)  # type: int
        settleBlur = kwargs.pop('settleBlur', 2)  # type: float
        working = kwargs.pop('working', True)  # type: bool
        settleAfter = kwargs.pop('settleAfter', 0)  # type: float
        elapsed = kwargs.pop('elapsed', None)  # type: any
        showTimer = kwargs.pop('showTimer', True)  # type: bool
        settled = kwargs.pop('settled', kwargs.pop('onSettle', None))  # type: callable | None
        super(ThoughtLineWidget, self).__init__(*args, **kwargs)
        # Options.
        self.__m_label = '' if label is None else u'{}'.format(label)  # type: str
        self.__m_doneLabel = '' if doneLabel is None else u'{}'.format(doneLabel)  # type: str
        self.__m_glyph = self._toGlyph(glyph)  # type: Glyph
        self.__m_steps = list(steps) if steps is not None else []  # type: list
        self.__m_collapsible = bool(collapsible)  # type: bool
        self.__m_collapseOnSettle = bool(collapseOnSettle)  # type: bool
        self.__m_color = color if isinstance(color, QColor) else QColor(color)  # type: QColor
        self.__m_glyphColor = glyphColor if isinstance(glyphColor, QColor) else QColor(glyphColor)  # type: QColor
        self.__m_fontSize = float(fontSize)  # type: float
        self.__m_breathPeriod = max(0.2, float(breathPeriod))  # type: float
        self.__m_breathDepth = float(breathDepth)  # type: float
        self.__m_shimmer = bool(shimmer)  # type: bool
        self.__m_shimmerDuration = max(0.2, float(shimmerDuration))  # type: float
        self.__m_settleDuration = max(0, int(settleDuration))  # type: int
        self.__m_settleBlur = float(settleBlur)  # type: float
        self.__m_working = bool(working)  # type: bool
        self.__m_settleAfter = float(settleAfter)  # type: float
        self.__m_elapsed = elapsed  # type: any
        self.__m_showTimer = bool(showTimer)  # type: bool
        if callable(settled):
            self.settled.connect(settled)
        self.__m_reduce = prefersReducedMotionEnv()  # type: bool
        self.__m_easeOut = bezierEasing(0.23, 1.0, 0.32, 1.0)  # type: QEasingCurve
        self.__m_ease = bezierEasing(0.25, 0.1, 0.25, 1.0)  # type: QEasingCurve
        self.__m_inOut = bezierEasing(0.77, 0.0, 0.175, 1.0)  # type: QEasingCurve
        self.__m_motion = MotionClock(self, self._frame)  # type: MotionClock
        self.__m_auto = False  # type: bool
        self.__m_isWorking = self.__m_working  # type: bool
        self.__m_open = True  # type: bool
        self.__m_t0 = 0.0  # type: float
        self.__m_ds = 0  # type: int
        self.__m_breathStart = 0.0  # type: float
        w = 1.0 if self.__m_isWorking else 0.0  # type: float
        self.__m_workO = self.__m_motion.add(MotionValue(w))  # type: MotionValue
        self.__m_glyphDone = self.__m_motion.add(MotionValue(1.0 - w))  # type: MotionValue
        self.__m_timerX = self.__m_motion.add(MotionValue(0.0))  # type: MotionValue
        self.__m_fold = self.__m_motion.add(MotionValue(1.0))  # type: MotionValue
        self.__m_chev = self.__m_motion.add(MotionValue(1.0))  # type: MotionValue
        self.__m_stepMvs = []  # type: list
        self.setMouseTracking(True)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self._stepsChanged()
        self._workingChanged(first=True)

    @staticmethod
    def _toGlyph(value):
        """
        :param value: Glyph | int | str
        :return: ThoughtLineWidget.Glyph
        """
        if hasattr(value, 'encode'):
            return {'sparkle': ThoughtLineWidget.Glyph.Sparkle, 'dot': ThoughtLineWidget.Glyph.Dot, 'none': ThoughtLineWidget.Glyph.NoGlyph}.get(value.strip().lower(), ThoughtLineWidget.Glyph.Sparkle)
        return ThoughtLineWidget.Glyph(int(value))

    # ---------- Helpers ----------
    def _ink(self):
        """
        :return: QColor
        """
        return self.__m_color if self.__m_color.isValid() else self.palette().windowText().color()

    def _doneText(self):
        """
        :return: str | unicode | QString
        """
        return self.__m_doneLabel or ('Thought for' if self.__m_showTimer else 'Done thinking')

    def _fonts(self):
        """
        :return: (tuple) head, step
        """
        return pxFont(self, self.__m_fontSize, QFont.Weight(500)), pxFont(self, self.__m_fontSize * 0.875)

    def _depth(self):
        """
        :return: float | int
        """
        return min(self.__m_breathDepth, 0.2) if self.__m_reduce else self.__m_breathDepth

    def _period(self):
        """
        :return: float | int
        """
        return self.__m_breathPeriod * (1.5 if self.__m_reduce else 1.0)

    def _stepsChanged(self):
        """
        New steps fade / slide in (200 ms).
        :return:
        """
        if not hasattr(self, '_ThoughtLineWidget__m_stepMvs'):
            return
        now = self.__m_motion.now()  # type: float
        while len(self.__m_stepMvs) < len(self.__m_steps):
            mv = self.__m_motion.add(MotionValue(0.0))  # type: MotionValue
            mv.tweenTo(1.0, now, 0.2, self.__m_easeOut)
            self.__m_stepMvs.append(mv)
        while len(self.__m_stepMvs) > len(self.__m_steps):
            self.__m_motion.remove(self.__m_stepMvs.pop())
        self.updateGeometry()
        self.__m_motion.kick()

    def _workingChanged(self, first=False):
        """
        :param first: bool
        :return:
        """
        if not hasattr(self, '_ThoughtLineWidget__m_workO'):
            return
        if self.__m_working:
            self.__m_auto = False  # type: bool
        self._applyWorking(self.__m_working and not self.__m_auto, first)

    def _applyWorking(self, working, first=False):
        """
        :param working: bool
        :param first: bool
        :return:
        """
        was = self.__m_isWorking  # type: bool
        self.__m_isWorking = working  # type: bool
        now = self.__m_motion.now()  # type: float
        s = 0.0 if first else self.__m_settleDuration / 1000.0  # type: float
        self.__m_workO.tweenTo(1.0 if working else 0.0, now, s, self.__m_easeOut)
        self.__m_glyphDone.tweenTo(0.0 if working else 1.0, now, 0.2 if working else s, self.__m_easeOut)
        if working:
            self.__m_t0 = now  # type: float
            self.__m_ds = 0  # type: int
            self.__m_breathStart = now + 0.2  # type: float
            self.__m_open = True  # type: bool
        elif self.__m_collapseOnSettle:
            self.__m_open = False  # type: bool
        self.__m_fold.tweenTo(1.0 if self.__m_open else 0.0, now, s, self.__m_easeOut)
        self.__m_chev.tweenTo(1.0 if self.__m_open else 0.0, now, 0.2, self.__m_easeOut)
        self._placeTimer(glide=(was != working) and not first)
        if was and not working and not first:
            self.settled.emit(self.__m_ds / 10.0)
        self.__m_motion.kick()

    def _labelWidths(self):
        """
        :return: (tuple) working width, done width
        """
        hf = self._fonts()[0]  # type: QFont
        return textWidth(hf, self.__m_label), textWidth(hf, self._doneText())

    def _placeTimer(self, glide):
        """
        The timer follows the active label (the stack is as wide as the wider one).
        :param glide: bool
        :return:
        """
        a, b = self._labelWidths()
        active = a if self.__m_isWorking else b  # type: float
        shift = active - max(a, b)  # type: float
        if glide and not self.__m_reduce:
            self.__m_timerX.tweenTo(shift, self.__m_motion.now(), self.__m_settleDuration / 1000.0, self.__m_inOut)
        else:
            self.__m_timerX.jump(shift)

    def _frame(self, now, dt):
        """
        Timer, breath and shimmer clocks.
        :param now: float | int
        :param dt: float | int
        :return: bool
        """
        if self.__m_isWorking:
            self.__m_ds = int((now - self.__m_t0) * 10)  # type: int
            if self.__m_settleAfter > 0 and self.__m_ds >= round(self.__m_settleAfter * 10):
                self.__m_auto = True  # type: bool
                self._applyWorking(False)
            return True
        return bool(self.__m_steps) and self.__m_open and self.__m_isWorking

    def _headRect(self):
        """
        :return: QRectF
        """
        fs = self.__m_fontSize  # type: float
        return QRectF(2, 2, self.width() - 4, fs * 1.2)

    # ---------- Public API ----------
    def isWorkingNow(self):
        """
        :return: (bool) working and not auto-settled.
        """
        return self.__m_isWorking

    @pyqtSlot()
    def toggleTrace(self):
        """
        :return:
        """
        if not self.__m_steps or not self.__m_collapsible:
            return
        self.__m_open = not self.__m_open  # type: bool
        now = self.__m_motion.now()  # type: float
        self.__m_fold.tweenTo(1.0 if self.__m_open else 0.0, now, self.__m_settleDuration / 1000.0, self.__m_easeOut)
        self.__m_chev.tweenTo(1.0 if self.__m_open else 0.0, now, 0.2, self.__m_easeOut)
        self.__m_motion.kick()

    # ---------- Qt overrides ----------
    def sizeHint(self):
        """
        :return: QSize
        """
        fs = self.__m_fontSize  # type: float
        hf, sf = self._fonts()
        a, b = self._labelWidths()
        w = (fs * 1.3 + fs * 0.3 if self.__m_glyph != ThoughtLineWidget.NoGlyph else 0) + max(a, b)  # type: float
        if self.__m_showTimer:
            w += fs * 0.3 + textWidth(hf, '00.0s')
        w += fs * 0.3 + fs
        sw = max([textWidth(sf, u'{}'.format(t)) for t in self.__m_steps] or [0]) + fs * 1.6 + fs * 1.4  # type: float
        sfs = fs * 0.875  # type: float
        h = fs * 1.2 + (sfs * 0.6 + len(self.__m_steps) * sfs * 1.2 + max(0, len(self.__m_steps) - 1) * sfs * 0.45 +
                        sfs * 0.2 if self.__m_steps else 0)  # type: float
        return QSize(int(max(w, sw)) + 8, int(h) + 6)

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
        on = self.__m_collapsible and bool(self.__m_steps) and self._headRect().contains(e.localPos())  # type: bool
        self.setCursor(Qt.PointingHandCursor if on else Qt.ArrowCursor)
        super(ThoughtLineWidget, self).mouseMoveEvent(e)

    def mousePressEvent(self, e):
        """
        :param e: QMouseEvent
        :return:
        """
        if e.button() == Qt.LeftButton and self._headRect().contains(e.localPos()):
            self.toggleTrace()
            e.accept()
            return
        super(ThoughtLineWidget, self).mousePressEvent(e)

    # ---------- Painting ----------
    def paintEvent(self, event):
        """
        :param event: QPaintEvent
        :return:
        """
        p = QPainter(self)  # type: QPainter
        p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing, True)
        now = self.__m_motion.now()  # type: float
        ink = self._ink()  # type: QColor
        fs = self.__m_fontSize  # type: float
        hf, sf = self._fonts()
        head = self._headRect()  # type: QRectF
        x = head.left()  # type: float
        cy = head.center().y()  # type: float
        trough = 1.0 - self._depth()  # type: float
        period = self._period()  # type: float
        breathing = self.__m_isWorking and self._depth() > 0  # type: bool

        def breath(delay):
            """
            :param delay: float | int
            :return: float | int
            """
            t = now - self.__m_breathStart - delay  # type: float
            if t < 0:
                return trough + (1 - trough) * clamp01(-t / 0.2) if delay == 0 else 1.0
            ph = (t % period) / period  # type: float
            k = ph * 2 if ph < 0.5 else (1 - ph) * 2  # type: float
            return trough + (1 - trough) * self.__m_inOut.valueForProgress(k)

        if self.__m_glyph != ThoughtLineWidget.NoGlyph:
            gd = clamp01(self.__m_glyphDone.get())  # type: float
            go = (breath(0) if breathing else 1.0) * (1 - gd) + GLYPH_DONE * gd  # type: float
            gc = self.__m_glyphColor if self.__m_glyphColor.isValid() else ink  # type: QColor
            box = QRectF(x, cy - fs * 0.55, fs * 1.1, fs * 1.1)  # type: QRectF
            p.setOpacity(go)
            if self.__m_glyph == ThoughtLineWidget.Sparkle:
                drawIcon(p, box, 'SparklesIcon', gc, 2)
            else:
                p.setPen(Qt.NoPen)
                p.setBrush(gc)
                p.drawEllipse(box.center(), fs * 0.25, fs * 0.25)
            p.setOpacity(1.0)
            x = box.right() + fs * 0.2 + fs * 0.3
        a, b = self._labelWidths()
        stack = max(a, b)  # type: float
        wo = clamp01(self.__m_workO.get())  # type: float
        p.setFont(hf)
        if wo > 0:
            lr = QRectF(x, head.top(), a + 2, head.height())  # type: QRectF
            sheen = self.__m_shimmer and not self.__m_reduce and self.__m_isWorking  # type: bool
            if sheen:
                ph = (now % self.__m_shimmerDuration) / self.__m_shimmerDuration  # type: float
                pct = 1.25 - 2.5 * ph  # type: float
                off = x + (a - 2.5 * a) * pct  # type: float
                g = QLinearGradient(off, 0, off + 2.5 * a, 0)  # type: QLinearGradient
                g.setColorAt(0.0, withAlpha(ink, 0.5))
                g.setColorAt(0.3, withAlpha(ink, 0.5))
                g.setColorAt(0.5, ink)
                g.setColorAt(0.7, withAlpha(ink, 0.5))
                g.setColorAt(1.0, withAlpha(ink, 0.5))
                p.setOpacity(wo)
                p.setPen(QPen(QBrush(g), 1))
            else:
                p.setOpacity(wo * (breath(0.14) if breathing else 1.0))
                p.setPen(ink)
            p.drawText(lr, Qt.AlignLeft | Qt.AlignVCenter, self.__m_label)
        if wo < 1:
            p.setOpacity((1 - wo) * 0.75)
            p.setPen(ink)
            p.drawText(QRectF(x, head.top(), b + 2, head.height()), Qt.AlignLeft | Qt.AlignVCenter, self._doneText())
        x += stack + fs * 0.3
        if self.__m_showTimer:
            ds = int(round(self.__m_elapsed * 10)) if self.__m_elapsed is not None else self.__m_ds  # type: int
            txt = fmtDs(ds)  # type: str
            p.setOpacity(0.55 + 0.2 * (1 - wo))
            p.setPen(ink)
            tx = x + self.__m_timerX.get()  # type: float
            tw = textWidth(hf, txt)  # type: float
            p.drawText(QRectF(tx, head.top(), tw + 2, head.height()), Qt.AlignLeft | Qt.AlignVCenter, txt)
            x = tx + tw + fs * 0.3
        if self.__m_collapsible and self.__m_steps:
            box = QRectF(x + fs * 0.1, cy - fs * 0.5, fs, fs)  # type: QRectF
            p.save()
            p.setOpacity(0.55)
            p.translate(box.center())
            p.rotate(180.0 * clamp01(self.__m_chev.get()))
            p.translate(-box.center())
            drawIcon(p, box, 'ArrowDown01Icon', ink, 2.2)
            p.restore()
        # Trace.
        if self.__m_steps:
            sfs = fs * 0.875  # type: float
            full = sfs * 0.6 + len(self.__m_steps) * sfs * 1.2 + max(0, len(self.__m_steps) - 1) * sfs * 0.45 + sfs * 0.2
            vis = full * clamp01(self.__m_fold.get())  # type: float
            if vis > 0.5:
                p.save()
                p.setClipRect(QRectF(0, head.bottom(), self.width(), vis))
                y = head.bottom() + sfs * 0.6  # type: float
                p.setFont(sf)
                n = len(self.__m_steps)  # type: int
                for i, text in enumerate(self.__m_steps):
                    done = not self.__m_isWorking or i < n - 1  # type: bool
                    o = clamp01(self.__m_stepMvs[i].get()) if i < len(self.__m_stepMvs) else 1.0  # type: float
                    dy = 0.0 if self.__m_reduce else (1 - o) * -4  # type: float
                    rowR = QRectF(head.left() + sfs * 1.6, y + dy, self.width(), sfs * 1.2)  # type: QRectF
                    mark = QRectF(rowR.left(), rowR.center().y() - sfs / 2.0, sfs, sfs)  # type: QRectF
                    if done:
                        p.setOpacity(o * 0.55)
                        drawIcon(p, mark, 'Tick02Icon', ink, 2.5)
                    else:
                        ph = (now % 1.6) / 1.6 if not self.__m_reduce else (now % 2.4) / 2.4  # type: float
                        k = ph * 2 if ph < 0.5 else (1 - ph) * 2  # type: float
                        p.setOpacity(o * (0.55 + 0.45 * self.__m_inOut.valueForProgress(k)) * 0.55 / 0.55)
                        p.setPen(Qt.NoPen)
                        p.setBrush(ink)
                        p.drawEllipse(mark.center(), sfs * 0.2, sfs * 0.2)
                        self.__m_motion.kick()
                    p.setOpacity(o * (0.55 if done else 1.0))
                    p.setPen(ink)
                    p.drawText(QRectF(mark.right() + sfs * 0.5, rowR.top(), self.width(), rowR.height()),
                               Qt.AlignLeft | Qt.AlignVCenter, u'{}'.format(text))
                    y += sfs * 1.2 + sfs * 0.45
                p.restore()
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

    def getGlyph(self):
        """
        :return: ThoughtLineWidget.Glyph
        """
        return self.__m_glyph

    @pyqtSlot(Glyph)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setGlyph(self, glyph):
        """
        :param glyph: Glyph | int | str
        :return:
        """
        glyph = self._toGlyph(glyph)  # type: Glyph
        if glyph == self.__m_glyph:
            return
        self.__m_glyph = glyph  # type: Glyph
        self.updateGeometry()
        self.update()

    def getSteps(self):
        """
        :return: list
        """
        return self.__m_steps

    @pyqtSlot('QVariant')
    def setSteps(self, steps):
        """
        :param steps: list
        :return:
        """
        steps = list(steps) if steps is not None else []  # type: list
        self.__m_steps = steps  # type: list
        self._stepsChanged()

    def isCollapsible(self):
        """
        :return: bool
        """
        return self.__m_collapsible

    @pyqtSlot(bool)
    @pyqtSlot(int)
    def setCollapsible(self, collapsible):
        """
        :param collapsible: bool
        :return:
        """
        collapsible = bool(collapsible)  # type: bool
        if collapsible == self.__m_collapsible:
            return
        self.__m_collapsible = collapsible  # type: bool
        self.update()

    def isCollapseOnSettle(self):
        """
        :return: bool
        """
        return self.__m_collapseOnSettle

    @pyqtSlot(bool)
    @pyqtSlot(int)
    def setCollapseOnSettle(self, collapseOnSettle):
        """
        :param collapseOnSettle: bool
        :return:
        """
        collapseOnSettle = bool(collapseOnSettle)  # type: bool
        if collapseOnSettle == self.__m_collapseOnSettle:
            return
        self.__m_collapseOnSettle = collapseOnSettle  # type: bool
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

    def getGlyphColor(self):
        """
        :return: QColor
        """
        return self.__m_glyphColor

    @pyqtSlot(QColor)
    @pyqtSlot(Qt.GlobalColor)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setGlyphColor(self, glyphColor):
        """
        :param glyphColor: QColor | Qt.GlobalColor | int | str | QString
        :return:
        """
        glyphColor = glyphColor if isinstance(glyphColor, QColor) else QColor(glyphColor)  # type: QColor
        if glyphColor == self.__m_glyphColor:
            return
        self.__m_glyphColor = glyphColor  # type: QColor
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

    def getBreathPeriod(self):
        """
        :return: float | int
        """
        return self.__m_breathPeriod

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setBreathPeriod(self, breathPeriod):
        """
        :param breathPeriod: float | int
        :return:
        """
        breathPeriod = max(0.2, float(breathPeriod))  # type: float
        if breathPeriod == self.__m_breathPeriod:
            return
        self.__m_breathPeriod = breathPeriod  # type: float
        self.update()

    def getBreathDepth(self):
        """
        :return: float | int
        """
        return self.__m_breathDepth

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setBreathDepth(self, breathDepth):
        """
        :param breathDepth: float | int
        :return:
        """
        breathDepth = float(breathDepth)  # type: float
        if breathDepth == self.__m_breathDepth:
            return
        self.__m_breathDepth = breathDepth  # type: float
        self.update()

    def isShimmer(self):
        """
        :return: bool
        """
        return self.__m_shimmer

    @pyqtSlot(bool)
    @pyqtSlot(int)
    def setShimmer(self, shimmer):
        """
        :param shimmer: bool
        :return:
        """
        shimmer = bool(shimmer)  # type: bool
        if shimmer == self.__m_shimmer:
            return
        self.__m_shimmer = shimmer  # type: bool
        self.update()

    def getShimmerDuration(self):
        """
        :return: float | int
        """
        return self.__m_shimmerDuration

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setShimmerDuration(self, shimmerDuration):
        """
        :param shimmerDuration: float | int
        :return:
        """
        shimmerDuration = max(0.2, float(shimmerDuration))  # type: float
        if shimmerDuration == self.__m_shimmerDuration:
            return
        self.__m_shimmerDuration = shimmerDuration  # type: float
        self.update()

    def getSettleDuration(self):
        """
        :return: int
        """
        return self.__m_settleDuration

    @pyqtSlot(int)
    def setSettleDuration(self, settleDuration):
        """
        :param settleDuration: int
        :return:
        """
        settleDuration = max(0, int(settleDuration))  # type: int
        if settleDuration == self.__m_settleDuration:
            return
        self.__m_settleDuration = settleDuration  # type: int
        self.update()

    def getSettleBlur(self):
        """
        :return: float | int
        """
        return self.__m_settleBlur

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setSettleBlur(self, settleBlur):
        """
        :param settleBlur: float | int
        :return:
        """
        settleBlur = float(settleBlur)  # type: float
        if settleBlur == self.__m_settleBlur:
            return
        self.__m_settleBlur = settleBlur  # type: float
        self.update()

    def isWorking(self):
        """
        :return: bool
        """
        return self.__m_working

    @pyqtSlot(bool)
    @pyqtSlot(int)
    def setWorking(self, working):
        """
        :param working: bool
        :return:
        """
        working = bool(working)  # type: bool
        if working == self.__m_working:
            return
        self.__m_working = working  # type: bool
        self._workingChanged()

    def getSettleAfter(self):
        """
        :return: float | int
        """
        return self.__m_settleAfter

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setSettleAfter(self, settleAfter):
        """
        :param settleAfter: float | int
        :return:
        """
        settleAfter = float(settleAfter)  # type: float
        if settleAfter == self.__m_settleAfter:
            return
        self.__m_settleAfter = settleAfter  # type: float
        self.update()

    def getElapsed(self):
        """
        :return: any
        """
        return self.__m_elapsed

    @pyqtSlot('QVariant')
    @pyqtSlot('QString')
    def setElapsed(self, elapsed):
        """
        :param elapsed: any
        :return:
        """
        elapsed = elapsed  # type: any
        self.__m_elapsed = elapsed  # type: any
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
    Q_ENUMS(Glyph)
    label = pyqtProperty('QString', fget=getLabel, fset=setLabel)  # type: pyqtProperty
    doneLabel = pyqtProperty('QString', fget=getDoneLabel, fset=setDoneLabel)  # type: pyqtProperty
    glyph = pyqtProperty(Glyph, fget=getGlyph, fset=setGlyph)  # type: pyqtProperty
    steps = pyqtProperty('QVariant', fget=getSteps, fset=setSteps)  # type: pyqtProperty
    collapsible = pyqtProperty(bool, fget=isCollapsible, fset=setCollapsible)  # type: pyqtProperty
    collapseOnSettle = pyqtProperty(bool, fget=isCollapseOnSettle, fset=setCollapseOnSettle)  # type: pyqtProperty
    color = pyqtProperty(QColor, fget=getColor, fset=setColor)  # type: pyqtProperty
    glyphColor = pyqtProperty(QColor, fget=getGlyphColor, fset=setGlyphColor)  # type: pyqtProperty
    fontSize = pyqtProperty(float, fget=getFontSize, fset=setFontSize)  # type: pyqtProperty
    breathPeriod = pyqtProperty(float, fget=getBreathPeriod, fset=setBreathPeriod)  # type: pyqtProperty
    breathDepth = pyqtProperty(float, fget=getBreathDepth, fset=setBreathDepth)  # type: pyqtProperty
    shimmer = pyqtProperty(bool, fget=isShimmer, fset=setShimmer)  # type: pyqtProperty
    shimmerDuration = pyqtProperty(float, fget=getShimmerDuration, fset=setShimmerDuration)  # type: pyqtProperty
    settleDuration = pyqtProperty(int, fget=getSettleDuration, fset=setSettleDuration)  # type: pyqtProperty
    settleBlur = pyqtProperty(float, fget=getSettleBlur, fset=setSettleBlur)  # type: pyqtProperty
    working = pyqtProperty(bool, fget=isWorking, fset=setWorking)  # type: pyqtProperty
    settleAfter = pyqtProperty(float, fget=getSettleAfter, fset=setSettleAfter)  # type: pyqtProperty
    elapsed = pyqtProperty('QVariant', fget=getElapsed, fset=setElapsed)  # type: pyqtProperty
    showTimer = pyqtProperty(bool, fget=isShowTimer, fset=setShowTimer)  # type: pyqtProperty
