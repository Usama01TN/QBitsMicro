# -*- coding: utf-8 -*-
"""
PromptBarWidget: an AI prompt composer, ported from React Bits "PromptBar" (Micro).
- Auto-growing input (up to maxRows lines). Typing "@" opens the sources menu, "/" the commands menu
  (filtered as you type); the + button, model picker and effort picker open their own menus. A glow
  glides to the active row; arrows / Enter / Tab / Escape drive it from the keyboard.
- Effort is a stepped slider; at the maximum the bar fills with a violet glow and rising sparks that
  speed up while you type.
- The send button morphs arrow -> stop square (with squash and tilt) while busy.
Async hooks of the original become signals + slots: attachRequested() -> addAttachment(name),
dictateRequested() -> finishDictation(text).
"""
from ManyQt.QtCore import Qt, QRectF, QPointF, QSize, QEvent, QPoint, pyqtSignal, pyqtSlot, pyqtProperty, QTimer, \
    QEasingCurve, QElapsedTimer, QByteArray
from ManyQt.QtGui import QPainter, QColor, QPainterPath, QFont, QFontMetricsF, QPolygonF, QRadialGradient, QPalette, \
    QTextOption
from ManyQt.QtWidgets import QApplication, QPlainTextEdit, QFrame, QWidget
from ManyQt.QtSvg import QSvgRenderer
from math import sin, pi, exp, sqrt
from random import random
from os import environ
from re import search

ARROW_UP = [12, 4.5, 18.5, 11, 14.25, 11, 14.25, 19.5, 9.75, 19.5, 9.75, 11, 5.5, 11]  # type: list
SQUARE = [12, 6, 18, 6, 18, 12, 18, 18, 6, 18, 6, 12, 6, 6]  # type: list
LINE = 22  # type: int
EDGE = 11  # type: int
PAD = 12  # type: int
SHADOW = 18  # type: int
DEFAULT_SOURCES = [
    {'key': 'files', 'name': 'Photos & files', 'description': 'Upload from this device', 'icon': 'Attachment01Icon',
     'attach': True},
    {'key': 'web', 'name': 'Web search', 'description': 'Live results', 'icon': 'Globe02Icon'},
    {'key': 'sales', 'name': 'Sales data', 'description': 'Revenue and churn', 'icon': 'ChartLineData01Icon'},
    {'key': 'docs', 'name': 'Documents', 'description': 'Specs, notes, briefs', 'icon': 'File02Icon'},
    {'key': 'mail', 'name': 'Mail', 'description': 'Read and draft mail', 'icon': 'Mail01Icon'},
    {'key': 'calendar', 'name': 'Calendar', 'description': 'Events and availability', 'icon': 'Calendar03Icon'},
]  # type: list
DEFAULT_COMMANDS = [
    {'key': 'summarize', 'name': '/summarize', 'description': 'Digest the thread so far'},
    {'key': 'compare', 'name': '/compare', 'description': 'Two options side by side'},
    {'key': 'draft', 'name': '/draft', 'description': 'Write a first version'},
    {'key': 'explain', 'name': '/explain', 'description': 'A plain-language walkthrough'},
    {'key': 'tasks', 'name': '/tasks', 'description': 'Turn this into a to-do list'},
]  # type: list
DEFAULT_MODELS = [
    {'key': 'nova-3', 'name': 'Nova 3', 'tag': 'Flagship'},
    {'key': 'nova-mini', 'name': 'Nova Mini', 'tag': 'Fast'},
    {'key': 'nova-2', 'name': 'Nova 2', 'tag': 'Legacy'},
]  # type: list
DEFAULT_EFFORTS = ['Low', 'Medium', 'High', 'Extra', 'Max']  # type: list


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
    "ArrowDown01Icon": [["path",
                         {"d": "M18 9.00005C18 9.00005 13.5811 15 12 15C10.4188 15 6 9 6 9", "stroke": "currentColor",
                          "strokeLinecap": "round", "strokeLinejoin": "round", "strokeWidth": "1.5"}]],
    "Attachment01Icon": [["path", {
        "d": "M5.82338 12L4.27922 10.4558C2.57359 8.75022 2.57359 5.98485 4.27922 4.27922C5.98485 2.57359 8.75022 2.57359 10.4558 4.27922L19.7208 13.5442C21.4264 15.2498 21.4264 18.0152 19.7208 19.7208C18.0152 21.4264 15.2498 21.4264 13.5442 19.7208L10.0698 16.2464C9.00379 15.1804 9.00379 13.4521 10.0698 12.386C11.1358 11.32 12.8642 11.32 13.9302 12.386L15.8604 14.3162",
        "stroke": "currentColor", "strokeLinecap": "round", "strokeLinejoin": "round", "strokeWidth": "1.5"}]],
    "Calendar03Icon": [["path", {"d": "M16 2V6M8 2V6", "stroke": "currentColor", "strokeLinecap": "round",
                                 "strokeLinejoin": "round", "strokeWidth": "1.5"}],
                       ["path", {
                           "d": "M13 4H11C7.22876 4 5.34315 4 4.17157 5.17157C3 6.34315 3 8.22876 3 12V14C3 17.7712 3 19.6569 4.17157 20.8284C5.34315 22 7.22876 22 11 22H13C16.7712 22 18.6569 22 19.8284 20.8284C21 19.6569 21 17.7712 21 14V12C21 8.22876 21 6.34315 19.8284 5.17157C18.6569 4 16.7712 4 13 4Z",
                           "stroke": "currentColor", "strokeLinecap": "round", "strokeLinejoin": "round",
                           "strokeWidth": "1.5"}],
                       ["path",
                        {"d": "M3 10H21", "stroke": "currentColor", "strokeLinecap": "round", "strokeLinejoin": "round",
                         "strokeWidth": "1.5"}],
                       ["path", {
                           "d": "M12.1258 14H12.0008M12.1258 18H12.0008M7.625 14H7.5M7.625 18H7.5M16.625 14H16.5M12.2508 14C12.2508 14.1381 12.1389 14.25 12.0008 14.25C11.8628 14.25 11.7508 14.1381 11.7508 14C11.7508 13.8619 11.8628 13.75 12.0008 13.75C12.1389 13.75 12.2508 13.8619 12.2508 14ZM12.2508 18C12.2508 18.1381 12.1389 18.25 12.0008 18.25C11.8628 18.25 11.7508 18.1381 11.7508 18C11.7508 17.8619 11.8628 17.75 12.0008 17.75C12.1389 17.75 12.2508 17.8619 12.2508 18ZM7.75 14C7.75 14.1381 7.63807 14.25 7.5 14.25C7.36193 14.25 7.25 14.1381 7.25 14C7.25 13.8619 7.36193 13.75 7.5 13.75C7.63807 13.75 7.75 13.8619 7.75 14ZM7.75 18C7.75 18.1381 7.63807 18.25 7.5 18.25C7.36193 18.25 7.25 18.1381 7.25 18C7.25 17.8619 7.36193 17.75 7.5 17.75C7.63807 17.75 7.75 17.8619 7.75 18ZM16.75 14C16.75 14.1381 16.6381 14.25 16.5 14.25C16.3619 14.25 16.25 14.1381 16.25 14C16.25 13.8619 16.3619 13.75 16.5 13.75C16.6381 13.75 16.75 13.8619 16.75 14Z",
                           "stroke": "currentColor", "strokeLinecap": "round", "strokeLinejoin": "round",
                           "strokeWidth": "1.5"}]], "Cancel01Icon": [["path", {
        "d": "M18 6L6.00081 17.9992M17.9992 18L6 6.00085", "stroke": "currentColor", "strokeLinecap": "round",
        "strokeLinejoin": "round", "strokeWidth": "1.5"}]], "ChartLineData01Icon": [["path", {
        "d": "M21 21H10C6.70017 21 5.05025 21 4.02513 19.9749C3 18.9497 3 17.2998 3 14V3", "stroke": "currentColor",
        "strokeLinecap": "round", "strokeWidth": "1.5"}],
                                                                                    ["path", {
                                                                                        "d": "M5 20C5.43938 16.8438 7.67642 8.7643 10.4282 8.7643C12.3301 8.7643 12.8226 12.6353 14.6864 12.6353C17.8931 12.6353 17.4282 4 21 4",
                                                                                        "stroke": "currentColor",
                                                                                        "strokeLinecap": "round",
                                                                                        "strokeLinejoin": "round",
                                                                                        "strokeWidth": "1.5"}]],
    "File02Icon": [["path",
                    {"d": "M8 17H16", "stroke": "currentColor", "strokeLinecap": "round", "strokeLinejoin": "round",
                     "strokeWidth": "1.5"}],
                   ["path",
                    {"d": "M8 13H12", "stroke": "currentColor", "strokeLinecap": "round", "strokeLinejoin": "round",
                     "strokeWidth": "1.5"}],
                   ["path", {
                       "d": "M13 2.5V3C13 5.82843 13 7.24264 13.8787 8.12132C14.7574 9 16.1716 9 19 9H19.5M20 10.6569V14C20 17.7712 20 19.6569 18.8284 20.8284C17.6569 22 15.7712 22 12 22C8.22876 22 6.34315 22 5.17157 20.8284C4 19.6569 4 17.7712 4 14V9.45584C4 6.21082 4 4.58831 4.88607 3.48933C5.06508 3.26731 5.26731 3.06508 5.48933 2.88607C6.58831 2 8.21082 2 11.4558 2C12.1614 2 12.5141 2 12.8372 2.11401C12.9044 2.13772 12.9702 2.165 13.0345 2.19575C13.3436 2.34355 13.593 2.593 14.0919 3.09188L18.8284 7.82843C19.4065 8.40649 19.6955 8.69552 19.8478 9.06306C20 9.4306 20 9.83935 20 10.6569Z",
                       "stroke": "currentColor", "strokeLinecap": "round", "strokeLinejoin": "round",
                       "strokeWidth": "1.5"}]],
    "Globe02Icon": [["circle", {"cx": "12", "cy": "12", "r": "10", "stroke": "currentColor", "strokeWidth": "1.5"}],
                    ["path", {"d": "M8 12C8 18 12 22 12 22C12 22 16 18 16 12C16 6 12 2 12 2C12 2 8 6 8 12Z",
                              "stroke": "currentColor", "strokeLinejoin": "round", "strokeWidth": "1.5"}],
                    ["path",
                     {"d": "M21 15H3", "stroke": "currentColor", "strokeLinecap": "round", "strokeLinejoin": "round",
                      "strokeWidth": "1.5"}],
                    ["path",
                     {"d": "M21 9H3", "stroke": "currentColor", "strokeLinecap": "round", "strokeLinejoin": "round",
                      "strokeWidth": "1.5"}]], "HelpCircleIcon": [["circle", {"cx": "12", "cy": "12", "r": "10",
                                                                              "stroke": "currentColor",
                                                                              "strokeLinecap": "round",
                                                                              "strokeLinejoin": "round",
                                                                              "strokeWidth": "1.5"}],
                                                                  ["path", {
                                                                      "d": "M9.5 9.5C9.5 8.11929 10.6193 7 12 7C13.3807 7 14.5 8.11929 14.5 9.5C14.5 10.3569 14.0689 11.1131 13.4117 11.5636C12.7283 12.0319 12 12.6716 12 13.5",
                                                                      "stroke": "currentColor",
                                                                      "strokeLinecap": "round",
                                                                      "strokeLinejoin": "round", "strokeWidth": "1.5"}],
                                                                  ["path", {
                                                                      "d": "M12.125 16.75H12M12.25 16.75C12.25 16.8881 12.1381 17 12 17C11.8619 17 11.75 16.8881 11.75 16.75C11.75 16.6119 11.8619 16.5 12 16.5C12.1381 16.5 12.25 16.6119 12.25 16.75Z",
                                                                      "stroke": "currentColor",
                                                                      "strokeLinecap": "round",
                                                                      "strokeLinejoin": "round",
                                                                      "strokeWidth": "1.5"}]], "Mail01Icon": [["path", {
        "d": "M2 6L8.91302 9.91697C11.4616 11.361 12.5384 11.361 15.087 9.91697L22 6", "stroke": "currentColor",
        "strokeLinejoin": "round", "strokeWidth": "1.5"}],
                                                                                                              ["path", {
                                                                                                                  "d": "M2.01577 13.4756C2.08114 16.5412 2.11383 18.0739 3.24496 19.2094C4.37608 20.3448 5.95033 20.3843 9.09883 20.4634C11.0393 20.5122 12.9607 20.5122 14.9012 20.4634C18.0497 20.3843 19.6239 20.3448 20.7551 19.2094C21.8862 18.0739 21.9189 16.5412 21.9842 13.4756C22.0053 12.4899 22.0053 11.5101 21.9842 10.5244C21.9189 7.45886 21.8862 5.92609 20.7551 4.79066C19.6239 3.65523 18.0497 3.61568 14.9012 3.53657C12.9607 3.48781 11.0393 3.48781 9.09882 3.53656C5.95033 3.61566 4.37608 3.65521 3.24495 4.79065C2.11382 5.92608 2.08114 7.45885 2.01576 10.5244C1.99474 11.5101 1.99475 12.4899 2.01577 13.4756Z",
                                                                                                                  "stroke": "currentColor",
                                                                                                                  "strokeLinejoin": "round",
                                                                                                                  "strokeWidth": "1.5"}]],
    "Mic01Icon": [["path", {
        "d": "M7 6.5C7 4.01472 9.01472 2 11.5 2C13.9853 2 16 4.01472 16 6.5V11.5C16 13.9853 13.9853 16 11.5 16C9.01472 16 7 13.9853 7 11.5V6.5Z",
        "stroke": "currentColor", "strokeLinecap": "round", "strokeLinejoin": "round", "strokeWidth": "1.5"}],
                  ["path", {
                      "d": "M11.5 19H11.0828C7.57267 19 4.57706 16.4623 4 13M11.5 19H11.9172C15.4273 19 18.4229 16.4623 19 13M11.5 19V22",
                      "stroke": "currentColor", "strokeLinecap": "round", "strokeLinejoin": "round",
                      "strokeWidth": "1.5"}]], "PlusSignIcon": [["path",
                                                                 {"d": "M12 4V20M20 12H4", "stroke": "currentColor",
                                                                  "strokeLinecap": "round", "strokeLinejoin": "round",
                                                                  "strokeWidth": "1.5"}]], "SparklesIcon": [["path", {
        "d": "M15 2L15.5387 4.39157C15.9957 6.42015 17.5798 8.00431 19.6084 8.46127L22 9L19.6084 9.53873C17.5798 9.99569 15.9957 11.5798 15.5387 13.6084L15 16L14.4613 13.6084C14.0043 11.5798 12.4202 9.99569 10.3916 9.53873L8 9L10.3916 8.46127C12.4201 8.00431 14.0043 6.42015 14.4613 4.39158L15 2Z",
        "stroke": "currentColor", "strokeLinejoin": "round", "strokeWidth": "1.5"}],
                                                                                                            ["path", {
                                                                                                                "d": "M7 12L7.38481 13.7083C7.71121 15.1572 8.84275 16.2888 10.2917 16.6152L12 17L10.2917 17.3848C8.84275 17.7112 7.71121 18.8427 7.38481 20.2917L7 22L6.61519 20.2917C6.28879 18.8427 5.15725 17.7112 3.70827 17.3848L2 17L3.70827 16.6152C5.15725 16.2888 6.28879 15.1573 6.61519 13.7083L7 12Z",
                                                                                                                "stroke": "currentColor",
                                                                                                                "strokeLinejoin": "round",
                                                                                                                "strokeWidth": "1.5"}]],
    "Tick02Icon": [["path", {"d": "M5 14L8.5 17.5L19 6.5", "stroke": "currentColor", "strokeLinecap": "round",
                             "strokeLinejoin": "round", "strokeWidth": "1.5"}]]}  # type: dict
_ICON_CACHE = {}  # type: dict


def parseToken(draft):
    """
    @ / slash token at the end of the draft.
    :param draft: str | unicode | QString
    :return: dict | None
    """
    m = search(r'(^|\s)([@/])([\w-]*)$', draft)
    if not m:
        return None
    return {'kind': 'at' if m.group(2) == '@' else 'slash', 'query': m.group(3).lower(), 'start': m.start(2)}


def glyphPolygon(t, box):
    """
    Arrow (t = 0) to stop square (t = 1), in a 24x24 viewBox mapped onto box.
    :param t: float | int
    :param box: QRectF
    :return: QPolygonF
    """
    k = box.width() / 24.0  # type: float
    poly = QPolygonF()  # type: QPolygonF
    for i in range(0, len(ARROW_UP), 2):
        x = ARROW_UP[i] + (SQUARE[i] - ARROW_UP[i]) * t
        y = ARROW_UP[i + 1] + (SQUARE[i + 1] - ARROW_UP[i + 1]) * t
        poly.append(QPointF(box.left() + x * k, box.top() + y * k))
    return poly


class PromptMenu(QWidget):
    """
    PromptMenu class: floating, non-activating menu window painted by its PromptBarWidget.
    """

    def __init__(self, *args, **kwargs):
        """
        :param owner: PromptBarWidget
        :param args: any
        :param kwargs: any
        """
        owner = kwargs.pop('owner', None)  # type: QWidget | None
        super(PromptMenu, self).__init__(*args, **kwargs)
        self.__m_owner = owner  # type: QWidget | None
        self.setWindowFlags(Qt.ToolTip | Qt.FramelessWindowHint | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.setMouseTracking(True)

    def paintEvent(self, event):
        """
        :param event: QPaintEvent
        :return:
        """
        p = QPainter(self)  # type: QPainter
        self.__m_owner._paintMenu(p)
        p.end()

    def mousePressEvent(self, e):
        """
        :param e: QMouseEvent
        :return:
        """
        self.__m_owner._menuMouse('down', e.localPos(), e.buttons())

    def mouseMoveEvent(self, e):
        """
        :param e: QMouseEvent
        :return:
        """
        self.__m_owner._menuMouse('move', e.localPos(), e.buttons())

    def mouseReleaseEvent(self, e):
        """
        :param e: QMouseEvent
        :return:
        """
        self.__m_owner._menuMouse('up', e.localPos(), e.buttons())


class PromptInput(QPlainTextEdit):
    """
    PromptInput class: the transparent, frameless text area of the bar.
    """

    def __init__(self, *args, **kwargs):
        """
        :param args: any
        :param kwargs: any
        """
        super(PromptInput, self).__init__(*args, **kwargs)
        self.setFrameShape(QFrame.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setWordWrapMode(QTextOption.WrapAtWordBoundaryOrAnywhere)
        self.setTabChangesFocus(False)
        self.viewport().setAutoFillBackground(False)
        self.setStyleSheet('QPlainTextEdit { background: transparent; border: 0; padding: 0; }')
        self.document().setDocumentMargin(0)


class PromptBarWidget(QWidget):
    """
    PromptBarWidget class.
    """

    sent = pyqtSignal('QString', object)  # type: pyqtSignal
    stopped = pyqtSignal()  # type: pyqtSignal
    attachRequested = pyqtSignal()  # type: pyqtSignal
    dictateRequested = pyqtSignal()  # type: pyqtSignal
    effortChanged = pyqtSignal('QString')  # type: pyqtSignal

    def __init__(self, *args, **kwargs):
        """
        :param placeholder: str | unicode | QString
        :param sources: list
        :param commands: list
        :param models: list
        :param efforts: list
        :param busy: bool
        :param dictation: (bool) show the mic button (React: onDictate given).
        :param background: QColor | Qt.GlobalColor | int | str | QString
        :param color: QColor | Qt.GlobalColor | int | str | QString
        :param menuBackground: QColor | Qt.GlobalColor | int | str | QString
        :param sparkColor: QColor | Qt.GlobalColor | int | str | QString
        :param sparkBoost: float | int
        :param width: int
        :param radius: int
        :param maxRows: int
        :param morphDuration: (int) ms.
        :param squash: float | int
        :param tilt: (float | int) degrees.
        :param pressScale: float | int
        :param sent: callable | None (alias: onSend)
        :param stopped: callable | None (alias: onStop)
        :param attachRequested: callable | None (alias: onAttach)
        :param dictateRequested: callable | None (alias: onDictate)
        :param effortChanged: callable | None (alias: onEffortChange)
        :param defaultModel: str | unicode | QString
        :param defaultEffort: str | unicode | QString
        :param args: any
        :param kwargs: any
        """
        placeholder = kwargs.pop('placeholder', 'Ask anything')  # type: str
        sources = kwargs.pop('sources', DEFAULT_SOURCES)  # type: list
        commands = kwargs.pop('commands', DEFAULT_COMMANDS)  # type: list
        models = kwargs.pop('models', DEFAULT_MODELS)  # type: list
        efforts = kwargs.pop('efforts', DEFAULT_EFFORTS)  # type: list
        busy = kwargs.pop('busy', False)  # type: bool
        dictation = kwargs.pop('dictation', False)  # type: bool
        background = kwargs.pop('background', '#27272a')  # type: QColor
        color = kwargs.pop('color', '#f5f5f5')  # type: QColor
        menuBackground = kwargs.pop('menuBackground', '#323236')  # type: QColor
        sparkColor = kwargs.pop('sparkColor', '#b39dff')  # type: QColor
        sparkBoost = kwargs.pop('sparkBoost', 1)  # type: float
        width = kwargs.pop('width', 400)  # type: int
        radius = kwargs.pop('radius', 16)  # type: int
        maxRows = kwargs.pop('maxRows', 5)  # type: int
        morphDuration = kwargs.pop('morphDuration', 240)  # type: int
        squash = kwargs.pop('squash', 0.12)  # type: float
        tilt = kwargs.pop('tilt', 8)  # type: float
        pressScale = kwargs.pop('pressScale', 0.96)  # type: float
        defaultModel = kwargs.pop('defaultModel', '')  # type: str
        defaultEffort = kwargs.pop('defaultEffort', '')  # type: str
        sent = kwargs.pop('sent', kwargs.pop('onSend', None))  # type: callable | None
        stopped = kwargs.pop('stopped', kwargs.pop('onStop', None))  # type: callable | None
        attachRequested = kwargs.pop('attachRequested', kwargs.pop('onAttach', None))  # type: callable | None
        dictateRequested = kwargs.pop('dictateRequested', kwargs.pop('onDictate', None))  # type: callable | None
        effortChanged = kwargs.pop('effortChanged', kwargs.pop('onEffortChange', None))  # type: callable | None
        super(PromptBarWidget, self).__init__(*args, **kwargs)
        # Options.
        self.__m_placeholder = '' if placeholder is None else u'{}'.format(placeholder)  # type: str
        self.__m_sources = list(sources) if sources is not None else []  # type: list
        self.__m_commands = list(commands) if commands is not None else []  # type: list
        self.__m_models = list(models) if models is not None else []  # type: list
        self.__m_efforts = list(efforts) if efforts is not None else []  # type: list
        self.__m_busy = bool(busy)  # type: bool
        self.__m_dictation = bool(dictation)  # type: bool
        self.__m_background = background if isinstance(background, QColor) else QColor(background)  # type: QColor
        self.__m_color = color if isinstance(color, QColor) else QColor(color)  # type: QColor
        self.__m_menuBackground = menuBackground if isinstance(menuBackground, QColor) else QColor(
            menuBackground)  # type: QColor
        self.__m_sparkColor = sparkColor if isinstance(sparkColor, QColor) else QColor(sparkColor)  # type: QColor
        self.__m_sparkBoost = float(sparkBoost)  # type: float
        self.__m_width = max(160, int(width))  # type: int
        self.__m_radius = max(0, int(radius))  # type: int
        self.__m_maxRows = max(1, int(maxRows))  # type: int
        self.__m_morphDuration = max(0, int(morphDuration))  # type: int
        self.__m_squash = float(squash)  # type: float
        self.__m_tilt = float(tilt)  # type: float
        self.__m_pressScale = float(pressScale)  # type: float
        if callable(sent):
            self.sent.connect(sent)
        if callable(stopped):
            self.stopped.connect(stopped)
        if callable(attachRequested):
            self.attachRequested.connect(attachRequested)
        if callable(dictateRequested):
            self.dictateRequested.connect(dictateRequested)
        if callable(effortChanged):
            self.effortChanged.connect(effortChanged)
        self.__m_reduce = prefersReducedMotionEnv()  # type: bool
        self.__m_easeOut = bezierEasing(0.23, 1.0, 0.32, 1.0)  # type: QEasingCurve
        self.__m_ease = bezierEasing(0.25, 0.1, 0.25, 1.0)  # type: QEasingCurve
        self.__m_inOut = bezierEasing(0.77, 0.0, 0.175, 1.0)  # type: QEasingCurve
        self.__m_motion = MotionClock(self, self._frame)  # type: MotionClock
        self.__m_attachments = []  # type: list
        keys = [m.get('key') for m in self.__m_models]  # type: list
        self.__m_modelKey = defaultModel if defaultModel in keys else (keys[0] if keys else '')  # type: str
        n = len(self.__m_efforts)  # type: int
        self.__m_effort = self.__m_efforts.index(defaultEffort) if defaultEffort in self.__m_efforts else \
            max(0, (n - 1) // 2)  # type: int
        self.__m_plusOpen = False  # type: bool
        self.__m_modelOpen = False  # type: bool
        self.__m_effortOpen = False  # type: bool
        self.__m_dismissed = False  # type: bool
        self.__m_active = 0  # type: int
        self.__m_listening = False  # type: bool
        self.__m_dictSeq = 0  # type: int
        self.__m_hoverKey = None  # type: str | None
        self.__m_pressedSend = False  # type: bool
        self.__m_lastOpen = None  # type: str | None
        self.__m_rects = {}  # type: dict
        self.__m_menuRect = QRectF()  # type: QRectF
        self.__m_rowRects = []  # type: list
        self.__m_trackRect = QRectF()  # type: QRectF
        self.__m_glowY = self.__m_motion.add(MotionValue(0.0))  # type: MotionValue
        self.__m_glowO = self.__m_motion.add(MotionValue(0.0))  # type: MotionValue
        self.__m_pop = self.__m_motion.add(MotionValue(0.0))  # type: MotionValue
        self.__m_morph = self.__m_motion.add(MotionValue(1.0 if self.__m_busy else 0.0))  # type: MotionValue
        self.__m_morphDir = 1  # type: int
        self.__m_press = self.__m_motion.add(MotionValue(1.0))  # type: MotionValue
        self.__m_armMv = self.__m_motion.add(MotionValue(1.0 if self.__m_busy else 0.0))  # type: MotionValue
        self.__m_effortX = self.__m_motion.add(MotionValue(float(self.__m_effort)))  # type: MotionValue
        self.__m_maxMv = self.__m_motion.add(MotionValue(1.0 if self._maxed() else 0.0))  # type: MotionValue
        self.__m_hoverMvs = {}  # type: dict
        self.__m_parts = []  # type: list
        self.__m_energy = 0.0  # type: float
        self.__m_strokes = 0  # type: int
        self.__m_speed = 1.0  # type: float
        self.__m_pulse = 0.0  # type: float
        self.__m_due = 0.0  # type: float
        self.__m_menu = PromptMenu(self, owner=self)  # type: PromptMenu
        self.__m_input = PromptInput(self)  # type: PromptInput
        self.__m_input.textChanged.connect(self._onText)
        self.__m_input.installEventFilter(self)
        self.__m_input.focusIn = None
        self.setMouseTracking(True)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setFocusProxy(self.__m_input)
        self._syncInput()
        self._syncPlaceholder()
        self._layoutInput()
        if self._maxed():
            self._seedSparks()

    # ---------- Helpers ----------
    def _maxed(self):
        """
        :return: bool
        """
        n = len(self.__m_efforts)  # type: int
        return n > 1 and self.__m_effort == n - 1

    def _level(self):
        """
        :return: str | unicode | QString
        """
        return u'{}'.format(self.__m_efforts[self.__m_effort]) if self.__m_efforts else u''

    def _model(self):
        """
        :return: dict | None
        """
        for m in self.__m_models:
            if m.get('key') == self.__m_modelKey:
                return m
        return self.__m_models[0] if self.__m_models else None

    def _draft(self):
        """
        :return: str | unicode | QString
        """
        return self.__m_input.toPlainText()

    def _token(self):
        """
        :return: dict | None
        """
        return None if self.__m_dismissed else parseToken(self._draft())

    def _openKind(self):
        """
        :return: (str | None) 'at' | 'slash' | 'model' | 'effort'.
        """
        if self.__m_plusOpen:
            return 'at'
        t = self._token()  # type: dict | None
        if t:
            return t['kind']
        if self.__m_modelOpen:
            return 'model'
        if self.__m_effortOpen:
            return 'effort'
        return None

    def _list(self):
        """
        :return: list
        """
        kind = self._openKind()  # type: str | None
        q = '' if self.__m_plusOpen else ((self._token() or {}).get('query', ''))  # type: str
        if kind == 'at':
            return [s for s in self.__m_sources if q in u'{}'.format(s.get('name', '')).lower()]
        if kind == 'slash':
            return [c for c in self.__m_commands if u'{}'.format(c.get('name', '')).lstrip('/').lower().startswith(q)]
        if kind == 'model':
            return list(self.__m_models)
        return []

    def _cursor(self):
        """
        :return: int
        """
        return min(self.__m_active, max(0, len(self._list()) - 1))

    def _canSend(self):
        """
        :return: bool
        """
        return bool(self._draft().strip()) or bool(self.__m_attachments)

    def _armed(self):
        """
        :return: bool
        """
        return self.__m_busy or self._canSend()

    def _syncInput(self):
        """
        :return:
        """
        pal = self.__m_input.palette()  # type: QPalette
        pal.setColor(QPalette.Text, self.__m_color)
        pal.setColor(QPalette.Base, QColor(0, 0, 0, 0))
        if hasattr(QPalette, 'PlaceholderText'):
            pal.setColor(QPalette.PlaceholderText, withAlpha(self.__m_color, 0.45))
        self.__m_input.setPalette(pal)
        self.__m_input.setFont(pxFont(self, 14))

    def _syncPlaceholder(self):
        """
        :return:
        """
        self.__m_input.setPlaceholderText(u'Listening\u2026' if self.__m_listening else self.__m_placeholder)

    def _chipsHeight(self):
        """
        :return: float | int
        """
        return 26.0 + 8.0 if self.__m_attachments else 0.0

    def _inputHeight(self):
        """
        :return: int
        """
        doc = self.__m_input.document()
        doc.setTextWidth(max(10, self.__m_width - 2 * PAD))
        lh = QFontMetricsF(self.__m_input.font()).lineSpacing()  # type: float
        lines = max(1, int(round(doc.size().height() / max(1.0, lh))))  # type: int
        return LINE * min(lines, self.__m_maxRows)

    def _fieldRect(self):
        """
        :return: QRectF
        """
        h = PAD * 2 + self._chipsHeight() + self._inputHeight() + 8 + 28  # type: float
        w = min(float(self.__m_width), float(self.width()))  # type: float
        return QRectF((self.width() - w) / 2.0, self.height() - h, w, h)

    def _layoutInput(self):
        """
        :return:
        """
        f = self._fieldRect()  # type: QRectF
        ih = self._inputHeight()  # type: int
        self.__m_input.setGeometry(int(f.left() + PAD), int(f.top() + PAD + self._chipsHeight()),
                                   int(f.width() - 2 * PAD),
                                   ih)
        self.__m_input.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.updateGeometry()
        self.update()
        self._placeMenu()

    def _closeMenus(self):
        """
        :return:
        """
        self.__m_plusOpen = self.__m_modelOpen = self.__m_effortOpen = False
        self._refreshMenu()

    def _onText(self):
        """
        :return:
        """
        self.__m_energy = min(1.6, self.__m_energy + 0.22)  # type: float
        self.__m_strokes = min(4, self.__m_strokes + 1)  # type: int
        self.__m_dismissed = False  # type: bool
        self.__m_plusOpen = self.__m_modelOpen = self.__m_effortOpen = False
        self.__m_active = 0  # type: int
        self._layoutInput()
        self._armChanged()
        self._refreshMenu()

    def _armChanged(self):
        """
        :return:
        """
        self.__m_armMv.tweenTo(1.0 if self._armed() else 0.0, self.__m_motion.now(), 0.2, self.__m_ease)
        self.__m_motion.kick()

    def _busyChanged(self):
        """
        :return:
        """
        target = 1.0 if self.__m_busy else 0.0  # type: float
        self.__m_morphDir = 1 if self.__m_busy else -1  # type: int
        d = 0.0 if self.__m_reduce else self.__m_morphDuration / 1000.0  # type: float
        self.__m_morph.tweenTo(target, self.__m_motion.now(), d, self.__m_inOut)
        self._armChanged()

    def _menuHeight(self, kind):
        """
        :param kind: str | unicode | QString
        :return: float | int
        """
        if kind == 'effort':
            return 12 + 18 + 12 + 16 + 8 + 22 + 14.0
        n = len(self._list())  # type: int
        return 8.0 + max(1, n) * 36

    def _placeMenu(self):
        """
        :return:
        """
        kind = self._openKind()  # type: str | None
        if kind is None:
            return
        f = self._fieldRect()  # type: QRectF
        w = 200.0 if kind == 'model' else 248.0 if kind == 'effort' else f.width()  # type: float
        h = self._menuHeight(kind)  # type: float
        tl = self.mapToGlobal(QPoint(int(f.left()), int(f.top())))  # type: QPoint
        self.__m_menu.setGeometry(tl.x() - SHADOW, int(tl.y() - 8 - h) - SHADOW, int(w) + 2 * SHADOW,
                                  int(h) + 2 * SHADOW)
        self.__m_menuRect = QRectF(SHADOW, SHADOW, w, h)  # type: QRectF
        self.__m_rowRects = [QRectF(SHADOW + 4, SHADOW + 4 + i * 36, w - 8, 36) for i in range(len(self._list()))]
        self.__m_trackRect = QRectF(SHADOW + 14, SHADOW + 12 + 18 + 12 + 16 + 8, w - 28, 22)  # type: QRectF

    def _refreshMenu(self):
        """
        Show / hide / re-place the menu window after any state change.
        :return:
        """
        if not hasattr(self, '_PromptBarWidget__m_menu'):
            return
        kind = self._openKind()  # type: str | None
        now = self.__m_motion.now()  # type: float
        if kind is None:
            if self.__m_menu.isVisible():
                self.__m_menu.hide()
                QApplication.instance().removeEventFilter(self)
            self.__m_lastOpen = None  # type: str | None
            self.update()
            return
        self._placeMenu()
        fresh = self.__m_lastOpen != kind  # type: bool
        if not self.__m_menu.isVisible():
            self.__m_pop.jump(0.0)
            self.__m_pop.tweenTo(1.0, now, 0.0 if self.__m_reduce else 0.18, self.__m_easeOut)
            self.__m_menu.show()
            QApplication.instance().installEventFilter(self)
        self.__m_lastOpen = kind  # type: str | None
        rows = self._list()  # type: list
        if kind != 'effort':
            if rows:
                y = float(self._cursor() * 36)  # type: float
                if fresh or self.__m_reduce:
                    self.__m_glowY.jump(y)
                else:
                    self.__m_glowY.tweenTo(y, now, 0.22, self.__m_easeOut)
                self.__m_glowO.tweenTo(1.0, now, 0.15, self.__m_ease)
            else:
                self.__m_glowO.jump(0.0)
        self.__m_menu.update()
        self.update()
        self.__m_motion.kick()

    def _setEffort(self, i):
        """
        :param i: int
        :return:
        """
        nxt = int(clamp(i, 0, max(0, len(self.__m_efforts) - 1)))  # type: int
        if nxt == self.__m_effort:
            return
        wasMax = self._maxed()  # type: bool
        self.__m_effort = nxt  # type: int
        now = self.__m_motion.now()  # type: float
        self.__m_effortX.tweenTo(float(nxt), now, 0.0 if self.__m_reduce else 0.22, self.__m_easeOut)
        self.__m_maxMv.tweenTo(1.0 if self._maxed() else 0.0, now, 0.5, self.__m_ease)
        if self._maxed() and not wasMax:
            self._seedSparks()
        self.effortChanged.emit(self._level())
        self.__m_menu.update()
        self.__m_motion.kick()

    def _seedSparks(self):
        """
        :return:
        """
        self.__m_parts = []  # type: list
        self.__m_strokes = 0  # type: int
        f = self._fieldRect()  # type: QRectF
        for _ in range(26):
            self._spawn(True, f)

    def _spawn(self, burst, f):
        """
        :param burst: bool
        :param f: QRectF
        :return:
        """
        w, h = f.width(), f.height()
        self.__m_parts.append(dict(x=random() * w, y=h * (0.2 + random() * 0.8) if burst else h + 3,
                                   r=0.9 + random() * 1.1, vy=-(7 + random() * 9), sway=(random() - 0.5) * 10,
                                   phase=random() * pi * 2, life=random() * 1.2 if burst else 0.0,
                                   span=2.4 + random() * 2.4))

    def _frame(self, now, dt):
        """
        Sparks (while maxed) and the dictation equaliser.
        :param now: float | int
        :param dt: float | int
        :return: bool
        """
        if self.__m_menu.isVisible():
            self.__m_menu.update()
        busy = self.__m_listening  # type: bool
        if self._maxed() and not self.__m_reduce:
            dt = min(0.05, dt)  # type: float
            f = self._fieldRect()  # type: QRectF
            self.__m_energy *= exp(-dt / 0.8)
            self.__m_pulse *= exp(-dt / 0.16)
            if self.__m_strokes > 0:
                self.__m_strokes = 0  # type: int
                if self.__m_sparkBoost > 0:
                    self.__m_pulse = 1.0  # type: float
            energy = self.__m_energy * self.__m_sparkBoost  # type: float
            self.__m_speed += (1 + energy * 6 - self.__m_speed) * (1 - exp(-dt / 0.15))
            self.__m_due += dt
            while self.__m_due > 0.14:
                self.__m_due -= 0.14
                if len(self.__m_parts) < 30:
                    self._spawn(False, f)
            alive = []  # type: list
            for pt in self.__m_parts:
                pt['life'] += dt
                if pt['life'] > pt['span']:
                    continue
                pt['y'] += pt['vy'] * dt * self.__m_speed
                if pt['y'] < -4:
                    pt['y'] = f.height() + 3
                    pt['x'] = random() * f.width()
                alive.append(pt)
            self.__m_parts = alive  # type: list
            busy = True
        return busy

    def _pick(self, row):
        """
        :param row: dict
        :return:
        """
        kind = self._openKind()  # type: str | None
        if kind == 'model':
            self.__m_modelKey = row.get('key', '')  # type: str
            self.__m_modelOpen = False  # type: bool
            self._refreshMenu()
            self.__m_input.setFocus()
            return
        tok = self._token()  # type: dict | None
        draft = self._draft()  # type: str
        head = draft[:tok['start']] if tok else draft  # type: str
        if row.get('attach'):
            self._setDraft(head)
            self.attachRequested.emit()
        elif kind == 'at':
            self._setDraft(u'{}@{} '.format(head, row.get('name', '')))
        else:
            self._setDraft(u'{}{} '.format(head, row.get('name', '')))
        self.__m_plusOpen = False  # type: bool
        self.__m_dismissed = False  # type: bool
        self._refreshMenu()
        self.__m_input.setFocus()

    def _setDraft(self, text):
        """
        :param text: str | unicode | QString
        :return:
        """
        self.__m_input.blockSignals(True)
        self.__m_input.setPlainText(text)
        self.__m_input.blockSignals(False)
        c = self.__m_input.textCursor()
        c.movePosition(c.End)
        self.__m_input.setTextCursor(c)
        self._layoutInput()
        self._armChanged()

    def _send(self):
        """
        :return:
        """
        if not self._canSend() or self.__m_busy:
            return
        self.sent.emit(self._draft().strip(), {'attachments': list(self.__m_attachments), 'model': self._model(),
                                               'effort': self._level()})
        self.__m_attachments = []  # type: list
        self._setDraft(u'')
        self.__m_dismissed = False  # type: bool
        self._closeMenus()
        self.__m_input.setFocus()

    def _toggleListen(self):
        """
        :return:
        """
        self.__m_dictSeq += 1
        self.__m_listening = not self.__m_listening  # type: bool
        self._syncPlaceholder()
        if self.__m_listening:
            self.dictateRequested.emit()
        self.__m_motion.kick()

    def _toolbar(self):
        """
        Rects of the toolbar items, keyed by name.
        :return: dict
        """
        f = self._fieldRect()  # type: QRectF
        y = f.bottom() - PAD - 28  # type: float
        x = f.left() + PAD  # type: float
        out = {'plus': QRectF(x, y, 28, 28)}  # type: dict
        x += 28 + 4
        small = pxFont(self, 12, QFont.Weight(500))  # type: QFont
        m = self._model()  # type: dict | None
        if m is not None:
            w = 16 + textWidth(small, u'{}'.format(m.get('name', ''))) + 4 + 12  # type: float
            out['model'] = QRectF(x, y, w, 28)
            x += w + 4
        if self.__m_efforts:
            w = 16 + 13 + 4 + textWidth(small, self._level())  # type: float
            out['effort'] = QRectF(x, y, w, 28)
        right = f.right() - PAD  # type: float
        out['send'] = QRectF(right - 28, y, 28, 28)
        if self.__m_dictation:
            out['mic'] = QRectF(right - 28 - 4 - 28, y, 28, 28)
        for i, name in enumerate(self.__m_attachments):
            pass
        return out

    def _chipRects(self):
        """
        :return: list[tuple] (chip rect, close rect)
        """
        f = self._fieldRect()  # type: QRectF
        font = pxFont(self, 12)  # type: QFont
        x, y = f.left() + PAD, f.top() + PAD
        out = []  # type: list
        for name in self.__m_attachments:
            tw = min(144.0, textWidth(font, u'{}'.format(name)))  # type: float
            w = 8 + 12 + 6 + tw + 6 + 18 + 4  # type: float
            if x + w > f.right() - PAD and out:
                break
            r = QRectF(x, y, w, 26)  # type: QRectF
            out.append((r, QRectF(r.right() - 4 - 18, y + 4, 18, 18)))
            x += w + 6
        return out

    def _hover(self, key):
        """
        :param key: str | None
        :return:
        """
        if key == self.__m_hoverKey:
            return
        now = self.__m_motion.now()  # type: float
        for k in (self.__m_hoverKey, key):
            if k is None:
                continue
            mv = self.__m_hoverMvs.setdefault(k, self.__m_motion.add(MotionValue(0.0)))  # type: MotionValue
            mv.tweenTo(1.0 if k == key else 0.0, now, 0.15, self.__m_ease)
        self.__m_hoverKey = key  # type: str | None
        self.__m_motion.kick()

    def _hv(self, key):
        """
        :param key: str | unicode | QString
        :return: float | int
        """
        mv = self.__m_hoverMvs.get(key)  # type: MotionValue | None
        return clamp01(mv.get()) if mv is not None else 0.0

    def _menuMouse(self, kind, pos, buttons):
        """
        :param kind: str | unicode | QString
        :param pos: QPointF
        :param buttons: Qt.MouseButtons
        :return:
        """
        open_ = self._openKind()  # type: str | None
        if open_ == 'effort':
            t = self.__m_trackRect  # type: QRectF
            if (kind == 'down' and t.adjusted(0, -4, 0, 4).contains(pos)) or (
                    kind == 'move' and buttons & Qt.LeftButton):
                k = (pos.x() - t.left() - EDGE) / max(1.0, t.width() - 2 * EDGE)  # type: float
                self._setEffort(int(round(k * (len(self.__m_efforts) - 1))))
            return
        for i, r in enumerate(self.__m_rowRects):
            if r.contains(pos):
                if kind == 'move' and i != self.__m_active:
                    self.__m_active = i  # type: int
                    self._refreshMenu()
                elif kind == 'up':
                    self._pick(self._list()[i])
                return

    # ---------- Public API ----------
    def getDraft(self):
        """
        :return: str | unicode | QString
        """
        return self._draft()

    @pyqtSlot('QString')
    @pyqtSlot(str)
    def setDraft(self, text):
        """
        :param text: str | unicode | QString
        :return:
        """
        self._setDraft(u'{}'.format(text))

    @pyqtSlot('QString')
    @pyqtSlot(str)
    def addAttachment(self, name):
        """
        Answer to attachRequested().
        :param name: str | unicode | QString
        :return:
        """
        self.__m_attachments.append(u'{}'.format(name))
        self._layoutInput()
        self._armChanged()

    def getAttachments(self):
        """
        :return: list[str]
        """
        return list(self.__m_attachments)

    @pyqtSlot('QString')
    @pyqtSlot(str)
    def finishDictation(self, text):
        """
        Answer to dictateRequested(): append the text and stop listening.
        :param text: str | unicode | QString
        :return:
        """
        if not self.__m_listening:
            return
        self.__m_listening = False  # type: bool
        self._syncPlaceholder()
        if text:
            d = self._draft()  # type: str
            self._setDraft(u'{} {}'.format(d.rstrip(), text) if d.strip() else u'{}'.format(text))
        self.__m_input.setFocus()

    def getEffort(self):
        """
        :return: str | unicode | QString
        """
        return self._level()

    def getModel(self):
        """
        :return: dict | None
        """
        return self._model()

    # ---------- Qt overrides ----------
    def sizeHint(self):
        """
        :return: QSize
        """
        h = PAD * 2 + self._chipsHeight() + LINE * self.__m_maxRows + 8 + 28  # type: float
        return QSize(self.__m_width, int(h))

    def minimumSizeHint(self):
        """
        :return: QSize
        """
        return QSize(160, int(PAD * 2 + self._chipsHeight() + LINE * self.__m_maxRows + 36))

    def resizeEvent(self, event):
        """
        :param event: QResizeEvent
        :return:
        """
        super(PromptBarWidget, self).resizeEvent(event)
        self._layoutInput()

    def hideEvent(self, event):
        """
        :param event: QHideEvent
        :return:
        """
        self.__m_menu.hide()
        super(PromptBarWidget, self).hideEvent(event)

    def eventFilter(self, obj, event):
        """
        Keyboard of the input; outside presses / window moves close the menus.
        :param obj: QObject
        :param event: QEvent
        :return: bool
        """
        t = event.type()  # type: int
        if obj is self.__m_input and t == QEvent.KeyPress:
            return self._inputKey(event)
        if obj is self.__m_input and t == QEvent.FocusIn:
            self.__m_plusOpen = self.__m_modelOpen = self.__m_effortOpen = False
            QApplication.instance() and self._refreshMenu()
        if t == QEvent.MouseButtonPress and self.__m_menu.isVisible() and obj is not self.__m_menu:
            gp = event.globalPos()  # type: QPoint
            if not self.__m_menu.geometry().contains(gp) and not self.rect().contains(self.mapFromGlobal(gp)):
                self.__m_dismissed = True  # type: bool
                self._closeMenus()
        elif t in (QEvent.Move, QEvent.Resize) and obj is self.window():
            self._placeMenu()
        return super(PromptBarWidget, self).eventFilter(obj, event)

    def _inputKey(self, e):
        """
        :param e: QKeyEvent
        :return: (bool) consumed.
        """
        k = e.key()  # type: int
        kind = self._openKind()  # type: str | None
        rows = self._list()  # type: list
        shift = bool(e.modifiers() & Qt.ShiftModifier)  # type: bool
        if kind == 'effort' and k in (Qt.Key_Left, Qt.Key_Right, Qt.Key_Up, Qt.Key_Down, Qt.Key_Home, Qt.Key_End):
            if k in (Qt.Key_Home, Qt.Key_End):
                self._setEffort(0 if k == Qt.Key_Home else len(self.__m_efforts) - 1)
            else:
                self._setEffort(self.__m_effort + (1 if k in (Qt.Key_Right, Qt.Key_Up) else -1))
            return True
        if kind and rows:
            if k in (Qt.Key_Down, Qt.Key_Up):
                self.__m_active = (self._cursor() + (1 if k == Qt.Key_Down else len(rows) - 1)) % len(rows)  # type: int
                self._refreshMenu()
                return True
            if (k in (Qt.Key_Return, Qt.Key_Enter) and not shift) or k == Qt.Key_Tab:
                self._pick(rows[self._cursor()])
                return True
        if k == Qt.Key_Escape:
            if kind:
                self.__m_dismissed = True  # type: bool
                self._closeMenus()
            return True
        if k in (Qt.Key_Return, Qt.Key_Enter) and not shift:
            self._send()
            return True
        return False

    def mouseMoveEvent(self, e):
        """
        :param e: QMouseEvent
        :return:
        """
        pos = e.localPos()  # type: QPointF
        key = None  # type: str | None
        for name, r in self._toolbar().items():
            if r.contains(pos):
                key = name
        for i, (chip, x) in enumerate(self._chipRects()):
            if x.contains(pos):
                key = 'chip{}'.format(i)
        self._hover(key)
        self.setCursor(Qt.PointingHandCursor if key else (Qt.IBeamCursor if self._fieldRect().contains(pos)
                                                          else Qt.ArrowCursor))
        super(PromptBarWidget, self).mouseMoveEvent(e)

    def leaveEvent(self, e):
        """
        :param e: QEvent
        :return:
        """
        self._hover(None)
        if self.__m_pressedSend:
            self.__m_pressedSend = False  # type: bool
            self.__m_press.tweenTo(1.0, self.__m_motion.now(), 0.16, self.__m_easeOut)
        super(PromptBarWidget, self).leaveEvent(e)

    def mousePressEvent(self, e):
        """
        :param e: QMouseEvent
        :return:
        """
        if e.button() != Qt.LeftButton:
            super(PromptBarWidget, self).mousePressEvent(e)
            return
        pos = e.localPos()  # type: QPointF
        tb = self._toolbar()  # type: dict
        if tb['send'].contains(pos) and self._armed():
            self.__m_pressedSend = True  # type: bool
            if not self.__m_reduce:
                self.__m_press.tweenTo(self.__m_pressScale, self.__m_motion.now(), 0.16, self.__m_easeOut)
                self.__m_motion.kick()
        elif self._fieldRect().contains(pos) and not any(r.contains(pos) for r in tb.values()):
            self._closeMenus()
        e.accept()

    def mouseReleaseEvent(self, e):
        """
        :param e: QMouseEvent
        :return:
        """
        if e.button() != Qt.LeftButton:
            super(PromptBarWidget, self).mouseReleaseEvent(e)
            return
        pos = e.localPos()  # type: QPointF
        tb = self._toolbar()  # type: dict
        if self.__m_pressedSend:
            self.__m_pressedSend = False  # type: bool
            self.__m_press.tweenTo(1.0, self.__m_motion.now(), 0.16, self.__m_easeOut)
            self.__m_motion.kick()
            if tb['send'].contains(pos):
                if self.__m_busy:
                    self.stopped.emit()
                else:
                    self._send()
            return
        for i, (chip, x) in enumerate(self._chipRects()):
            if x.contains(pos):
                del self.__m_attachments[i]
                self._layoutInput()
                self._armChanged()
                return
        if tb['plus'].contains(pos):
            self.__m_modelOpen = self.__m_effortOpen = False
            self.__m_active = 0  # type: int
            self.__m_plusOpen = not self.__m_plusOpen  # type: bool
        elif 'model' in tb and tb['model'].contains(pos):
            self.__m_plusOpen = self.__m_effortOpen = False
            m = self._model()  # type: dict | None
            self.__m_active = max(0, self.__m_models.index(m)) if m in self.__m_models else 0  # type: int
            self.__m_modelOpen = not self.__m_modelOpen  # type: bool
        elif 'effort' in tb and tb['effort'].contains(pos):
            self.__m_plusOpen = self.__m_modelOpen = False
            self.__m_effortOpen = not self.__m_effortOpen  # type: bool
        elif 'mic' in tb and tb['mic'].contains(pos):
            self._toggleListen()
        else:
            self.__m_input.setFocus()
            return
        self.__m_input.blockSignals(True)
        self.__m_input.setFocus()
        self.__m_input.blockSignals(False)
        self._refreshMenu()

    # ---------- Painting ----------
    def paintEvent(self, event):
        """
        :param event: QPaintEvent
        :return:
        """
        p = QPainter(self)  # type: QPainter
        p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing, True)
        f = self._fieldRect()  # type: QRectF
        ink, bg = self.__m_color, self.__m_background
        r = float(self.__m_radius)  # type: float
        field = QPainterPath()  # type: QPainterPath
        field.addRoundedRect(f, r, r)
        p.fillPath(field, bg)
        p.save()
        p.setClipPath(field)
        mx = clamp01(self.__m_maxMv.get())  # type: float
        if mx > 0:
            g = QRadialGradient(f.bottomLeft(), max(f.width(), f.height()) * 1.3)  # type: QRadialGradient
            g.setColorAt(0.0, withAlpha(self.__m_sparkColor, 0.26 * mx))
            g.setColorAt(0.62, withAlpha(self.__m_sparkColor, 0.0))
            p.fillRect(f, g)
        if self._maxed() and not self.__m_reduce and self.__m_parts:
            now = self.__m_motion.now()  # type: float
            energy = self.__m_energy * self.__m_sparkBoost  # type: float
            h = f.height()  # type: float
            p.setPen(Qt.NoPen)
            for pt in self.__m_parts:
                k = pt['life'] / pt['span']  # type: float
                tw = 0.7 + 0.3 * sin(now * 1000.0 / 160.0 * (1 + energy) + pt['phase'])  # type: float
                edge = min(1.0, max(0.0, pt['y'] / 14.0), max(0.0, (h - pt['y']) / 14.0))  # type: float
                a = min(1.0, sin(k * pi) * (0.9 + energy * 0.25) * tw) * edge  # type: float
                if a <= 0:
                    continue
                cx = f.left() + pt['x'] + sin(now * 1000.0 / 900.0 * (1 + energy * 0.8) + pt['phase']) * pt['sway']
                rad = pt['r'] * tw * (1 + energy * 0.35)  # type: float
                glow = 6 + energy * 10 + self.__m_pulse * 6  # type: float
                p.setBrush(withAlpha(self.__m_sparkColor, a * 0.12))
                p.drawEllipse(QPointF(cx, f.top() + pt['y']), rad + glow * 0.35, rad + glow * 0.35)
                p.setBrush(withAlpha(self.__m_sparkColor, a))
                p.drawEllipse(QPointF(cx, f.top() + pt['y']), rad, rad)
        p.restore()
        # Chips.
        cf = pxFont(self, 12)  # type: QFont
        for i, (chip, x) in enumerate(self._chipRects()):
            path = QPainterPath()  # type: QPainterPath
            path.addRoundedRect(chip, 8, 8)
            p.fillPath(path, withAlpha(ink, 0.08))
            drawIcon(p, QRectF(chip.left() + 8, chip.center().y() - 6, 12, 12), 'File02Icon', ink, 2)
            name = QFontMetricsF(cf).elidedText(self.__m_attachments[i], Qt.ElideRight, 144)  # type: str
            p.setFont(cf)
            p.setPen(ink)
            p.drawText(QRectF(chip.left() + 26, chip.top(), 150, 26), Qt.AlignLeft | Qt.AlignVCenter, name)
            hv = self._hv('chip{}'.format(i))  # type: float
            if hv > 0:
                xp = QPainterPath()  # type: QPainterPath
                xp.addRoundedRect(x, 5, 5)
                p.fillPath(xp, withAlpha(ink, 0.1 * hv))
            drawIcon(p, x.adjusted(4, 4, -4, -4), 'Cancel01Icon', withAlpha(ink, 0.6 + 0.4 * hv), 2.5)
        # Toolbar.
        tb = self._toolbar()  # type: dict
        small = pxFont(self, 12, QFont.Weight(500))  # type: QFont
        for name in ('plus', 'model', 'effort', 'mic'):
            if name not in tb:
                continue
            rr = tb[name]  # type: QRectF
            on = {'plus': self.__m_plusOpen, 'model': self.__m_modelOpen, 'effort': self.__m_effortOpen,
                  'mic': self.__m_listening}[name]  # type: bool
            hv = max(self._hv(name), 1.0 if on else 0.0)  # type: float
            if hv > 0:
                hp = QPainterPath()  # type: QPainterPath
                hp.addRoundedRect(rr, 8, 8)
                p.fillPath(hp, withAlpha(ink, 0.08 * hv))
            base = 0.6 if name in ('plus', 'mic') else 0.7  # type: float
            c = withAlpha(ink, base + (1 - base) * hv)  # type: QColor
            if name == 'effort' and self._maxed():
                c = self.__m_sparkColor
            if name == 'plus':
                drawIcon(p, QRectF(rr.center().x() - 8, rr.center().y() - 8, 16, 16), 'PlusSignIcon', c, 2)
            elif name == 'mic':
                if self.__m_listening:
                    now = self.__m_motion.now()  # type: float
                    for j in range(3):
                        ph = ((now - j * 0.15) % 0.9) / 0.9  # type: float
                        s = 0.35 + 0.65 * self.__m_inOut.valueForProgress(1 - abs(1 - 2 * ph))  # type: float
                        bar = QRectF(rr.center().x() - 6.25 + j * 5, rr.center().y() - 7 * s, 2.5,
                                     14 * s)  # type: QRectF
                        bp = QPainterPath()  # type: QPainterPath
                        bp.addRoundedRect(bar, 1.25, 1.25)
                        p.fillPath(bp, c)
                    self.__m_motion.kick()
                else:
                    drawIcon(p, QRectF(rr.center().x() - 7.5, rr.center().y() - 7.5, 15, 15), 'Mic01Icon', c, 2)
            elif name == 'model':
                p.setFont(small)
                p.setPen(c)
                label = u'{}'.format(self._model().get('name', ''))  # type: str
                tw = textWidth(small, label)  # type: float
                p.drawText(QRectF(rr.left() + 8, rr.top(), tw + 2, 28), Qt.AlignLeft | Qt.AlignVCenter, label)
                drawIcon(p, QRectF(rr.left() + 8 + tw + 4, rr.center().y() - 6, 12, 12), 'ArrowDown01Icon', c, 2.4)
            else:
                drawIcon(p, QRectF(rr.left() + 8, rr.center().y() - 6.5, 13, 13), 'SparklesIcon', c, 2)
                p.setFont(small)
                p.setPen(c)
                p.drawText(QRectF(rr.left() + 8 + 13 + 4, rr.top(), rr.width(), 28), Qt.AlignLeft | Qt.AlignVCenter,
                           self._level())
        # Send.
        sr = tb['send']  # type: QRectF
        sc = self.__m_press.get()  # type: float
        p.save()
        p.translate(sr.center())
        p.scale(sc, sc)
        p.translate(-sr.center())
        arm = clamp01(self.__m_armMv.get())  # type: float
        sbg = mixColor(ink, mixColor(ink, bg, 0.12), arm)  # type: QColor
        sfg = mixColor(bg, mixColor(ink, bg, 0.55), arm)  # type: QColor
        sp = QPainterPath()  # type: QPainterPath
        sp.addRoundedRect(sr, 8, 8)
        p.fillPath(sp, sbg)
        t = self.__m_morph.get()  # type: float
        goo = 0.0 if self.__m_reduce else sin(t * pi)  # type: float
        box = QRectF(sr.center().x() - 8, sr.center().y() - 8, 16, 16)  # type: QRectF
        p.translate(box.center())
        if goo:
            sx = 1 - self.__m_squash * goo  # type: float
            p.rotate(self.__m_morphDir * self.__m_tilt * goo)
            p.scale(sx, 1.0 / sx)
        p.translate(-box.center())
        pen = p.pen()
        pen.setColor(sfg)
        pen.setWidthF(2.0 * 16 / 24.0)
        pen.setJoinStyle(Qt.RoundJoin)
        p.setPen(pen)
        p.setBrush(sfg)
        p.drawPolygon(glyphPolygon(t, box))
        p.restore()
        p.end()

    def _paintMenu(self, p):
        """
        Paint the floating menu.
        :param p: QPainter
        :return:
        """
        kind = self._openKind()  # type: str | None
        if kind is None:
            return
        p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing, True)
        m = self.__m_menuRect  # type: QRectF
        ink = self.__m_color  # type: QColor
        muted = withAlpha(ink, 0.55)  # type: QColor
        pop = clamp01(self.__m_pop.get())  # type: float
        p.setOpacity(pop)
        if not self.__m_reduce:
            ox = m.center().x() if kind in ('at', 'slash') else m.left()  # type: float
            p.translate(ox, m.bottom())
            sc = 0.98 + 0.02 * pop  # type: float
            p.scale(sc, sc)
            p.translate(-ox, -m.bottom() + (1 - pop) * 4)
        for k in range(6):
            g = 2.0 + k * 2.6  # type: float
            sh = QPainterPath()  # type: QPainterPath
            sh.addRoundedRect(m.adjusted(-g * 0.4, -g * 0.2 + 6, g * 0.4, g * 0.6 + 6), 12 + g, 12 + g)
            p.fillPath(sh, QColor(0, 0, 0, 10))
        body = QPainterPath()  # type: QPainterPath
        body.addRoundedRect(m, 12, 12)
        p.fillPath(body, self.__m_menuBackground)
        if kind == 'effort':
            x0, w = m.left() + 14, m.width() - 28
            y = m.top() + 12  # type: float
            f13 = pxFont(self, 13)  # type: QFont
            f13m = pxFont(self, 13, QFont.Weight(500))  # type: QFont
            p.setFont(f13)
            p.setPen(muted)
            tw = textWidth(f13, 'Effort')  # type: float
            p.drawText(QRectF(x0, y, tw + 2, 18), Qt.AlignLeft | Qt.AlignVCenter, 'Effort')
            p.setFont(f13m)
            p.setPen(ink)
            p.drawText(QRectF(x0 + tw + 8, y, w, 18), Qt.AlignLeft | Qt.AlignVCenter, self._level())
            drawIcon(p, QRectF(x0 + w - 14, y + 2, 14, 14), 'HelpCircleIcon', muted, 1.8)
            y += 18 + 12
            f12 = pxFont(self, 12)  # type: QFont
            p.setFont(f12)
            p.setPen(muted)
            p.drawText(QRectF(x0, y, w, 16), Qt.AlignLeft | Qt.AlignVCenter, 'Faster')
            p.drawText(QRectF(x0, y, w, 16), Qt.AlignRight | Qt.AlignVCenter, 'Smarter')
            t = self.__m_trackRect  # type: QRectF
            tp = QPainterPath()  # type: QPainterPath
            tp.addRoundedRect(t, 11, 11)
            p.fillPath(tp, withAlpha(ink, 0.08))
            n = max(1, len(self.__m_efforts) - 1)  # type: int
            ex = self.__m_effortX.get()  # type: float
            stepX = lambda i: t.left() + EDGE + (t.width() - 2 * EDGE) * i / float(n)
            mx = clamp01(self.__m_maxMv.get())  # type: float
            fillW = (stepX(ex) + 7 - t.left()) if ex < n - 0.001 else t.width()  # type: float
            fp = QPainterPath()  # type: QPainterPath
            fp.addRoundedRect(QRectF(t.left(), t.top(), min(t.width(), fillW), t.height()), 11, 11)
            p.fillPath(fp, mixColor(withAlpha(self.__m_sparkColor, 0.35), withAlpha(ink, 0.18), mx))
            p.setPen(Qt.NoPen)
            p.setBrush(withAlpha(ink, 0.3))
            for i in range(len(self.__m_efforts)):
                p.drawEllipse(QPointF(stepX(i), t.center().y()), 2, 2)
            th = QRectF(stepX(ex) - 7, t.top() - 3, 14, 28)  # type: QRectF
            for k in range(3):
                sh = QPainterPath()  # type: QPainterPath
                sh.addRoundedRect(th.adjusted(-k, -k + 2, k, k + 2), 7 + k, 7 + k)
                p.fillPath(sh, QColor(0, 0, 0, 18))
            thp = QPainterPath()  # type: QPainterPath
            thp.addRoundedRect(th, 7, 7)
            p.fillPath(thp, mixColor(self.__m_sparkColor, ink, mx))
            return
        rows = self._list()  # type: list
        go = clamp01(self.__m_glowO.get())  # type: float
        if rows and go > 0:
            gp = QPainterPath()  # type: QPainterPath
            gp.addRoundedRect(QRectF(m.left() + 4, m.top() + 4 + self.__m_glowY.get(), m.width() - 8, 36), 8, 8)
            p.fillPath(gp, withAlpha(ink, 0.08 * go))
        name = pxFont(self, 13, QFont.Weight(500))  # type: QFont
        desc = pxFont(self, 12)  # type: QFont
        tagF = pxFont(self, 11)  # type: QFont
        model = self._model()  # type: dict | None
        if not rows:
            p.setFont(desc)
            p.setPen(muted)
            q = (self._token() or {}).get('query', '')  # type: str
            p.drawText(QRectF(m.left() + 12, m.top() + 4, m.width() - 24, 36), Qt.AlignLeft | Qt.AlignVCenter,
                       u'No matches for \u201c{}\u201d'.format(q))
            return
        for i, row in enumerate(rows):
            rr = QRectF(m.left() + 12, m.top() + 4 + i * 36, m.width() - 24, 36)  # type: QRectF
            x = rr.left()  # type: float
            if kind == 'at':
                drawIcon(p, QRectF(x + 2.5, rr.center().y() - 7.5, 15, 15), row.get('icon') or 'File02Icon',
                         withAlpha(ink, 0.7), 1.8)
                x += 30
            p.setFont(name)
            p.setPen(ink)
            nm = u'{}'.format(row.get('name', ''))  # type: str
            nw = textWidth(name, nm)  # type: float
            p.drawText(QRectF(x, rr.top(), nw + 2, 36), Qt.AlignLeft | Qt.AlignVCenter, nm)
            x += nw + 10
            right = rr.right()  # type: float
            if kind == 'model':
                if row.get('key') == (model or {}).get('key'):
                    drawIcon(p, QRectF(right - 14.5, rr.center().y() - 6.5, 13, 13), 'Tick02Icon', ink, 2.5)
                right -= 16 + 10
                tg = u'{}'.format(row.get('tag', ''))  # type: str
                p.setFont(tagF)
                p.setPen(muted)
                p.drawText(QRectF(x, rr.top(), right - x, 36), Qt.AlignRight | Qt.AlignVCenter, tg)
            if row.get('description'):
                p.setFont(desc)
                p.setPen(muted)
                text = QFontMetricsF(desc).elidedText(u'{}'.format(row['description']), Qt.ElideRight,
                                                      max(0.0, right - x))
                p.drawText(QRectF(x, rr.top(), max(0.0, right - x), 36), Qt.AlignLeft | Qt.AlignVCenter, text)

    # ---------- Options ----------
    def getPlaceholder(self):
        """
        :return: str | unicode | QString
        """
        return self.__m_placeholder

    @pyqtSlot('QString')
    @pyqtSlot(str)
    def setPlaceholder(self, placeholder):
        """
        :param placeholder: str | unicode | QString
        :return:
        """
        placeholder = '' if placeholder is None else u'{}'.format(placeholder)  # type: str
        if placeholder == self.__m_placeholder:
            return
        self.__m_placeholder = placeholder  # type: str
        self._syncPlaceholder()

    def getSources(self):
        """
        :return: list
        """
        return self.__m_sources

    @pyqtSlot('QVariant')
    def setSources(self, sources):
        """
        :param sources: list
        :return:
        """
        sources = list(sources) if sources is not None else []  # type: list
        self.__m_sources = sources  # type: list
        self._refreshMenu()

    def getCommands(self):
        """
        :return: list
        """
        return self.__m_commands

    @pyqtSlot('QVariant')
    def setCommands(self, commands):
        """
        :param commands: list
        :return:
        """
        commands = list(commands) if commands is not None else []  # type: list
        self.__m_commands = commands  # type: list
        self._refreshMenu()

    def getModels(self):
        """
        :return: list
        """
        return self.__m_models

    @pyqtSlot('QVariant')
    def setModels(self, models):
        """
        :param models: list
        :return:
        """
        models = list(models) if models is not None else []  # type: list
        self.__m_models = models  # type: list
        self.update()

    def getEfforts(self):
        """
        :return: list
        """
        return self.__m_efforts

    @pyqtSlot('QVariant')
    def setEfforts(self, efforts):
        """
        :param efforts: list
        :return:
        """
        efforts = list(efforts) if efforts is not None else []  # type: list
        self.__m_efforts = efforts  # type: list
        self.update()

    def isBusy(self):
        """
        :return: bool
        """
        return self.__m_busy

    @pyqtSlot(bool)
    @pyqtSlot(int)
    def setBusy(self, busy):
        """
        :param busy: bool
        :return:
        """
        busy = bool(busy)  # type: bool
        if busy == self.__m_busy:
            return
        self.__m_busy = busy  # type: bool
        self._busyChanged()

    def isDictation(self):
        """
        :return: bool
        """
        return self.__m_dictation

    @pyqtSlot(bool)
    @pyqtSlot(int)
    def setDictation(self, dictation):
        """
        :param dictation: bool
        :return:
        """
        dictation = bool(dictation)  # type: bool
        if dictation == self.__m_dictation:
            return
        self.__m_dictation = dictation  # type: bool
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
        self._syncInput()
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
        self._syncInput()
        self.update()

    def getMenuBackground(self):
        """
        :return: QColor
        """
        return self.__m_menuBackground

    @pyqtSlot(QColor)
    @pyqtSlot(Qt.GlobalColor)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setMenuBackground(self, menuBackground):
        """
        :param menuBackground: QColor | Qt.GlobalColor | int | str | QString
        :return:
        """
        menuBackground = menuBackground if isinstance(menuBackground, QColor) else QColor(
            menuBackground)  # type: QColor
        if menuBackground == self.__m_menuBackground:
            return
        self.__m_menuBackground = menuBackground  # type: QColor
        self.update()

    def getSparkColor(self):
        """
        :return: QColor
        """
        return self.__m_sparkColor

    @pyqtSlot(QColor)
    @pyqtSlot(Qt.GlobalColor)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setSparkColor(self, sparkColor):
        """
        :param sparkColor: QColor | Qt.GlobalColor | int | str | QString
        :return:
        """
        sparkColor = sparkColor if isinstance(sparkColor, QColor) else QColor(sparkColor)  # type: QColor
        if sparkColor == self.__m_sparkColor:
            return
        self.__m_sparkColor = sparkColor  # type: QColor
        self.update()

    def getSparkBoost(self):
        """
        :return: float | int
        """
        return self.__m_sparkBoost

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setSparkBoost(self, sparkBoost):
        """
        :param sparkBoost: float | int
        :return:
        """
        sparkBoost = float(sparkBoost)  # type: float
        if sparkBoost == self.__m_sparkBoost:
            return
        self.__m_sparkBoost = sparkBoost  # type: float
        self.update()

    def getBarWidth(self):
        """
        :return: int
        """
        return self.__m_width

    @pyqtSlot(int)
    def setBarWidth(self, width):
        """
        :param width: int
        :return:
        """
        width = max(160, int(width))  # type: int
        if width == self.__m_width:
            return
        self.__m_width = width  # type: int
        self.updateGeometry()
        self._layoutInput()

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

    def getMaxRows(self):
        """
        :return: int
        """
        return self.__m_maxRows

    @pyqtSlot(int)
    def setMaxRows(self, maxRows):
        """
        :param maxRows: int
        :return:
        """
        maxRows = max(1, int(maxRows))  # type: int
        if maxRows == self.__m_maxRows:
            return
        self.__m_maxRows = maxRows  # type: int
        self._layoutInput()

    def getMorphDuration(self):
        """
        :return: int
        """
        return self.__m_morphDuration

    @pyqtSlot(int)
    def setMorphDuration(self, morphDuration):
        """
        :param morphDuration: int
        :return:
        """
        morphDuration = max(0, int(morphDuration))  # type: int
        if morphDuration == self.__m_morphDuration:
            return
        self.__m_morphDuration = morphDuration  # type: int
        self.update()

    def getSquash(self):
        """
        :return: float | int
        """
        return self.__m_squash

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setSquash(self, squash):
        """
        :param squash: float | int
        :return:
        """
        squash = float(squash)  # type: float
        if squash == self.__m_squash:
            return
        self.__m_squash = squash  # type: float
        self.update()

    def getTilt(self):
        """
        :return: float | int
        """
        return self.__m_tilt

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setTilt(self, tilt):
        """
        :param tilt: float | int
        :return:
        """
        tilt = float(tilt)  # type: float
        if tilt == self.__m_tilt:
            return
        self.__m_tilt = tilt  # type: float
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

    # ---------- Properties ----------
    placeholder = pyqtProperty('QString', fget=getPlaceholder, fset=setPlaceholder)  # type: pyqtProperty
    sources = pyqtProperty('QVariant', fget=getSources, fset=setSources)  # type: pyqtProperty
    commands = pyqtProperty('QVariant', fget=getCommands, fset=setCommands)  # type: pyqtProperty
    models = pyqtProperty('QVariant', fget=getModels, fset=setModels)  # type: pyqtProperty
    efforts = pyqtProperty('QVariant', fget=getEfforts, fset=setEfforts)  # type: pyqtProperty
    busy = pyqtProperty(bool, fget=isBusy, fset=setBusy)  # type: pyqtProperty
    dictation = pyqtProperty(bool, fget=isDictation, fset=setDictation)  # type: pyqtProperty
    background = pyqtProperty(QColor, fget=getBackground, fset=setBackground)  # type: pyqtProperty
    color = pyqtProperty(QColor, fget=getColor, fset=setColor)  # type: pyqtProperty
    menuBackground = pyqtProperty(QColor, fget=getMenuBackground, fset=setMenuBackground)  # type: pyqtProperty
    sparkColor = pyqtProperty(QColor, fget=getSparkColor, fset=setSparkColor)  # type: pyqtProperty
    sparkBoost = pyqtProperty(float, fget=getSparkBoost, fset=setSparkBoost)  # type: pyqtProperty
    barWidth = pyqtProperty(int, fget=getBarWidth, fset=setBarWidth)  # type: pyqtProperty
    radius = pyqtProperty(int, fget=getRadius, fset=setRadius)  # type: pyqtProperty
    maxRows = pyqtProperty(int, fget=getMaxRows, fset=setMaxRows)  # type: pyqtProperty
    morphDuration = pyqtProperty(int, fget=getMorphDuration, fset=setMorphDuration)  # type: pyqtProperty
    squash = pyqtProperty(float, fget=getSquash, fset=setSquash)  # type: pyqtProperty
    tilt = pyqtProperty(float, fget=getTilt, fset=setTilt)  # type: pyqtProperty
    pressScale = pyqtProperty(float, fget=getPressScale, fset=setPressScale)  # type: pyqtProperty
    draft = pyqtProperty('QString', fget=getDraft, fset=setDraft)  # type: pyqtProperty
