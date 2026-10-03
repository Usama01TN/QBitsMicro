# -*- coding: utf-8 -*-
"""
BranchedMenuWidget: a collapsible sidebar tree, ported from React Bits "BranchedMenu" (Micro).
- Section headers fold their children open / closed (height eased with cubic-bezier(0.23, 1, 0.32, 1)).
- Every child hangs off a trunk by a rounded branch; the active child's branch is drawn in the accent
  color from the top of the trunk (stroke-dashoffset style draw).
- A short accent marker on the left rail glides to the header of the active section.
items: list of dicts {'label', 'value', 'icon', 'children': [...]}; icon is a bundled Hugeicons name
(see ICONS), a QIcon, or None. Sections without children are leaves.
"""
from ManyQt.QtCore import Qt, QRectF, QPointF, QSize, QEvent, pyqtSignal, pyqtSlot, pyqtProperty, QEasingCurve, \
    QTimer, QElapsedTimer, QByteArray
from ManyQt.QtGui import QPainter, QColor, QPen, QPainterPath, QFont, QIcon, QLinearGradient, QFontMetricsF
from ManyQt.QtSvg import QSvgRenderer
from ManyQt.QtWidgets import QWidget
from math import sqrt, exp
from os import environ

PAD = 6  # type: int
MARK = 16  # type: int
DEFAULT_ITEMS = [
    {'label': 'Getting started', 'children': [
        {'value': 'install', 'label': 'Installation', 'icon': 'Download04Icon'},
        {'value': 'quick', 'label': 'Quick start', 'icon': 'Rocket01Icon'},
        {'value': 'config', 'label': 'Configuration', 'icon': 'Settings02Icon'},
        {'value': 'theming', 'label': 'Theming', 'icon': 'PaintBoardIcon'}]},
    {'label': 'Components', 'children': [
        {'value': 'buttons', 'label': 'Buttons', 'icon': 'CursorPointer01Icon'},
        {'value': 'typography', 'label': 'Typography', 'icon': 'TextFontIcon'},
        {'value': 'overlays', 'label': 'Overlays', 'icon': 'Layers01Icon'},
        {'value': 'toasts', 'label': 'Toasts', 'icon': 'Notification03Icon'}]},
]  # type: list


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
    "Download04Icon": [["path", {
        "d": "M16.9504 12.1817C17.1981 12.814 16.5076 13.5726 15.1267 15.0899C13.6702 16.6902 12.9201 17.4904 12 17.5C11.0799 17.4904 10.3298 16.6902 8.87331 15.0899C7.49239 13.5726 6.80193 12.814 7.04964 12.1817C7.05868 12.1586 7.06851 12.1359 7.0791 12.1135C7.34928 11.542 8.24477 11.5029 10 11.5002V4.99998C10 4.53501 10 4.30253 10.0511 4.11179C10.1898 3.59414 10.5941 3.1898 11.1118 3.05111C11.3025 3 11.535 3 12 3C12.4649 3 12.6974 3 12.8882 3.05111C13.4058 3.1898 13.8102 3.59414 13.9489 4.11179C14 4.30253 14 4.53501 14 4.99998V11.5002C15.7552 11.5029 16.6507 11.542 16.9209 12.1135C16.9315 12.1359 16.9413 12.1586 16.9504 12.1817Z",
        "stroke": "currentColor", "strokeLinecap": "round", "strokeLinejoin": "round", "strokeWidth": "1.5"}],
                       ["path", {"d": "M5.00006 21H19.0001", "stroke": "currentColor", "strokeLinecap": "round",
                                 "strokeLinejoin": "round", "strokeWidth": "1.5"}]], "Rocket01Icon": [["path", {
        "d": "M6.21875 11.618L3.31189 11.2378C2.71644 11.1606 2.31883 10.5841 2.58348 10.0458C3.42523 8.33365 5.6195 6.35437 9.73988 6.68079M6.21875 11.618C7.27445 9.85426 8.57175 8.00435 9.73988 6.68079M6.21875 11.618L11.882 17.2812M9.73988 6.68079C13.4105 2.58986 17.1745 1.728 19.5937 2.06685C20.5508 2.2009 21.2991 2.94917 21.4332 3.90626C21.772 6.32551 20.9101 10.0895 16.8192 13.7601M11.882 17.2812L12.2622 20.1881C12.3394 20.7836 12.9159 21.1812 13.4542 20.9165C15.1664 20.0748 17.1456 17.8805 16.8192 13.7601M11.882 17.2812C13.6457 16.2255 15.4956 14.9282 16.8192 13.7601",
        "stroke": "currentColor", "strokeLinecap": "round", "strokeLinejoin": "round", "strokeWidth": "1.5"}],
                                                                                                      ["path", {
                                                                                                          "d": "M17.5 8C17.5 6.89543 16.6046 6 15.5 6C14.3954 6 13.5 6.89543 13.5 8C13.5 9.10457 14.3954 10 15.5 10C16.6046 10 17.5 9.10457 17.5 8Z",
                                                                                                          "stroke": "currentColor",
                                                                                                          "strokeLinecap": "round",
                                                                                                          "strokeLinejoin": "round",
                                                                                                          "strokeWidth": "1.5"}],
                                                                                                      ["path", {
                                                                                                          "d": "M4 22L8 18M4 17L5.5 15.5",
                                                                                                          "stroke": "currentColor",
                                                                                                          "strokeLinecap": "round",
                                                                                                          "strokeLinejoin": "round",
                                                                                                          "strokeWidth": "1.5"}]],
    "Settings02Icon": [["path", {
        "d": "M15.5 12C15.5 13.933 13.933 15.5 12 15.5C10.067 15.5 8.5 13.933 8.5 12C8.5 10.067 10.067 8.5 12 8.5C13.933 8.5 15.5 10.067 15.5 12Z",
        "stroke": "currentColor", "strokeWidth": "1.5"}],
                       ["path", {
                           "d": "M21.011 14.0965C21.5329 13.9558 21.7939 13.8854 21.8969 13.7508C22 13.6163 22 13.3998 22 12.9669V11.0332C22 10.6003 22 10.3838 21.8969 10.2493C21.7938 10.1147 21.5329 10.0443 21.011 9.90358C19.0606 9.37759 17.8399 7.33851 18.3433 5.40087C18.4817 4.86799 18.5509 4.60156 18.4848 4.44529C18.4187 4.28902 18.2291 4.18134 17.8497 3.96596L16.125 2.98673C15.7528 2.77539 15.5667 2.66972 15.3997 2.69222C15.2326 2.71472 15.0442 2.90273 14.6672 3.27873C13.208 4.73448 10.7936 4.73442 9.33434 3.27864C8.95743 2.90263 8.76898 2.71463 8.60193 2.69212C8.43489 2.66962 8.24877 2.77529 7.87653 2.98663L6.15184 3.96587C5.77253 4.18123 5.58287 4.28891 5.51678 4.44515C5.45068 4.6014 5.51987 4.86787 5.65825 5.4008C6.16137 7.3385 4.93972 9.37763 2.98902 9.9036C2.46712 10.0443 2.20617 10.1147 2.10308 10.2492C2 10.3838 2 10.6003 2 11.0332V12.9669C2 13.3998 2 13.6163 2.10308 13.7508C2.20615 13.8854 2.46711 13.9558 2.98902 14.0965C4.9394 14.6225 6.16008 16.6616 5.65672 18.5992C5.51829 19.1321 5.44907 19.3985 5.51516 19.5548C5.58126 19.7111 5.77092 19.8188 6.15025 20.0341L7.87495 21.0134C8.24721 21.2247 8.43334 21.3304 8.6004 21.3079C8.76746 21.2854 8.95588 21.0973 9.33271 20.7213C10.7927 19.2644 13.2088 19.2643 14.6689 20.7212C15.0457 21.0973 15.2341 21.2853 15.4012 21.3078C15.5682 21.3303 15.7544 21.2246 16.1266 21.0133L17.8513 20.034C18.2307 19.8187 18.4204 19.711 18.4864 19.5547C18.5525 19.3984 18.4833 19.132 18.3448 18.5991C17.8412 16.6616 19.0609 14.6226 21.011 14.0965Z",
                           "stroke": "currentColor", "strokeLinecap": "round", "strokeWidth": "1.5"}]],
    "PaintBoardIcon": [["path", {
        "d": "M22 12C22 6.47715 17.5228 2 12 2C6.47715 2 2 6.47715 2 12C2 17.5228 6.47715 22 12 22C12.8417 22 14 22.1163 14 21C14 20.391 13.6832 19.9212 13.3686 19.4544C12.9082 18.7715 12.4523 18.0953 13 17C13.6667 15.6667 14.7778 15.6667 16.4815 15.6667C17.3334 15.6667 18.3334 15.6667 19.5 15.5C21.601 15.1999 22 13.9084 22 12Z",
        "stroke": "currentColor", "strokeWidth": "1.5"}],
                       ["circle",
                        {"cx": "9.5", "cy": "8.5", "r": "1.5", "stroke": "currentColor", "strokeWidth": "1.5"}],
                       ["circle",
                        {"cx": "16.5", "cy": "9.5", "r": "1.5", "stroke": "currentColor", "strokeWidth": "1.5"}],
                       ["path", {
                           "d": "M7.125 15H7M7.25 15C7.25 15.1381 7.13807 15.25 7 15.25C6.86193 15.25 6.75 15.1381 6.75 15C6.75 14.8619 6.86193 14.75 7 14.75C7.13807 14.75 7.25 14.8619 7.25 15Z",
                           "stroke": "currentColor", "strokeLinecap": "round", "strokeLinejoin": "round",
                           "strokeWidth": "1.5"}]], "CursorPointer01Icon": [["path", {
        "d": "M12.0033 19.4056L9.88486 13.3197L9.88485 13.3197C9.08816 11.031 8.68981 9.88664 9.28857 9.28834C9.88733 8.69005 11.0326 9.08809 13.3231 9.88417L19.401 11.9966C20.6716 12.4382 21.3069 12.659 21.4441 13.0867C21.4819 13.2045 21.4949 13.329 21.4824 13.4521C21.4369 13.8989 20.8612 14.2464 19.7097 14.9415C18.9714 15.3872 18.6023 15.61 18.5039 15.9462C18.476 16.0414 18.4641 16.1405 18.4686 16.2396C18.4845 16.5896 18.7902 16.8935 19.4018 17.5012L21.4116 19.4988L21.4117 19.4988C21.7125 19.7979 21.863 19.9474 21.932 20.1147C22.0223 20.3335 22.0227 20.5792 21.9329 20.7983C21.8644 20.9657 21.7143 21.1157 21.4142 21.4155L21.4142 21.4156C21.1148 21.7147 20.9652 21.8642 20.7979 21.9328C20.5791 22.0224 20.3337 22.0224 20.1149 21.9328C19.9476 21.8642 19.7979 21.7147 19.4986 21.4156L19.4986 21.4155L17.4812 19.3998L17.4812 19.3998C16.8797 18.7987 16.5789 18.4982 16.2338 18.4802C16.1293 18.4747 16.0247 18.4875 15.9246 18.5179C15.594 18.6185 15.3745 18.9825 14.9355 19.7106L14.9355 19.7106C14.2491 20.8492 13.9059 21.4185 13.4653 21.4686C13.3353 21.4833 13.2037 21.4696 13.0796 21.4284C12.6588 21.2887 12.4403 20.661 12.0033 19.4056Z",
        "stroke": "currentColor", "strokeLinecap": "round", "strokeLinejoin": "round", "strokeWidth": "1.5"}],
                                                                            ["path", {
                                                                                "d": "M10.8576 7.08329C11.0714 7.43808 11.5323 7.55239 11.8871 7.33861C12.2419 7.12483 12.3562 6.66392 12.1424 6.30913L10.8576 7.08329ZM6.30914 12.1424C6.66392 12.3562 7.12483 12.2419 7.33861 11.8871C7.55239 11.5323 7.43808 11.0714 7.08329 10.8576L6.30914 12.1424ZM5.75 8.5C5.75 6.98122 6.98123 5.75 8.5 5.75V4.25C6.15281 4.25 4.25 6.15279 4.25 8.5H5.75ZM8.5 5.75C9.49944 5.75 10.3752 6.28272 10.8576 7.08329L12.1424 6.30913C11.3999 5.07687 10.0469 4.25 8.5 4.25V5.75ZM7.08329 10.8576C6.28272 10.3752 5.75 9.49945 5.75 8.5H4.25C4.25 10.0469 5.07688 11.3999 6.30914 12.1424L7.08329 10.8576Z",
                                                                                "fill": "currentColor"}],
                                                                            ["path", {
                                                                                "d": "M14.2515 8.13498C14.2778 8.54836 14.6342 8.86216 15.0476 8.83587C15.461 8.80958 15.7748 8.45316 15.7485 8.03979L14.2515 8.13498ZM8.04118 15.7485C8.45457 15.7747 8.81093 15.4608 8.83714 15.0475C8.86335 14.6341 8.54948 14.2777 8.1361 14.2515L8.04118 15.7485ZM2.75 8.50661C2.75 5.32733 5.32736 2.75 8.50664 2.75V1.25C4.49895 1.25 1.25 4.49889 1.25 8.50661H2.75ZM8.50664 2.75C11.561 2.75 14.0604 5.12926 14.2515 8.13498L15.7485 8.03979C15.5074 4.24925 12.3576 1.25 8.50664 1.25V2.75ZM8.1361 14.2515C5.12986 14.0609 2.75 11.5614 2.75 8.50661H1.25C1.25 12.358 4.25002 15.5081 8.04118 15.7485L8.1361 14.2515Z",
                                                                                "fill": "currentColor"}]],
    "TextFontIcon": [["path", {
        "d": "M14 19L11.1069 10.7479C9.76348 6.91597 9.09177 5 8 5C6.90823 5 6.23652 6.91597 4.89309 10.7479L2 19M4.5 12H11.5",
        "stroke": "currentColor", "strokeLinecap": "round", "strokeLinejoin": "round", "strokeWidth": "1.5"}],
                     ["path", {
                         "d": "M21.9692 13.9392V18.4392M21.9692 13.9392C22.0164 13.1161 22.0182 12.4891 21.9194 11.9773C21.6864 10.7709 20.4258 10.0439 19.206 9.89599C18.0385 9.75447 17.1015 10.055 16.1535 11.4363M21.9692 13.9392L19.1256 13.9392C18.6887 13.9392 18.2481 13.9603 17.8272 14.0773C15.2545 14.7925 15.4431 18.4003 18.0233 18.845C18.3099 18.8944 18.6025 18.9156 18.8927 18.9026C19.5703 18.8724 20.1955 18.545 20.7321 18.1301C21.3605 17.644 21.9692 16.9655 21.9692 15.9392V13.9392Z",
                         "stroke": "currentColor", "strokeLinecap": "round", "strokeLinejoin": "round",
                         "strokeWidth": "1.5"}]], "Layers01Icon": [["path", {
        "d": "M8.64298 3.14559L6.93816 3.93362C4.31272 5.14719 3 5.75397 3 6.75C3 7.74603 4.31272 8.35281 6.93817 9.56638L8.64298 10.3544C10.2952 11.1181 11.1214 11.5 12 11.5C12.8786 11.5 13.7048 11.1181 15.357 10.3544L17.0618 9.56638C19.6873 8.35281 21 7.74603 21 6.75C21 5.75397 19.6873 5.14719 17.0618 3.93362L15.357 3.14559C13.7048 2.38186 12.8786 2 12 2C11.1214 2 10.2952 2.38186 8.64298 3.14559Z",
        "stroke": "currentColor", "strokeLinecap": "round", "strokeLinejoin": "round", "strokeWidth": "1.5"}],
                                                                   ["path", {
                                                                       "d": "M20.788 11.0972C20.9293 11.2959 21 11.5031 21 11.7309C21 12.7127 19.6873 13.3109 17.0618 14.5072L15.357 15.284C13.7048 16.0368 12.8786 16.4133 12 16.4133C11.1214 16.4133 10.2952 16.0368 8.64298 15.284L6.93817 14.5072C4.31272 13.3109 3 12.7127 3 11.7309C3 11.5031 3.07067 11.2959 3.212 11.0972",
                                                                       "stroke": "currentColor",
                                                                       "strokeLinecap": "round",
                                                                       "strokeLinejoin": "round",
                                                                       "strokeWidth": "1.5"}],
                                                                   ["path", {
                                                                       "d": "M20.3767 16.2661C20.7922 16.5971 21 16.927 21 17.3176C21 18.2995 19.6873 18.8976 17.0618 20.0939L15.357 20.8707C13.7048 21.6236 12.8786 22 12 22C11.1214 22 10.2952 21.6236 8.64298 20.8707L6.93817 20.0939C4.31272 18.8976 3 18.2995 3 17.3176C3 16.927 3.20778 16.5971 3.62334 16.2661",
                                                                       "stroke": "currentColor",
                                                                       "strokeLinecap": "round",
                                                                       "strokeLinejoin": "round",
                                                                       "strokeWidth": "1.5"}]], "Notification03Icon": [
        ["path", {
            "d": "M20 18.5011L18.349 7.93407C17.8603 4.80601 15.166 2.5 12 2.5C8.83398 2.5 6.13971 4.80601 5.65098 7.93407L4 18.5011",
            "stroke": "currentColor", "strokeLinecap": "round", "strokeLinejoin": "round", "strokeWidth": "1.5"}],
        ["path", {
            "d": "M20 18.5C20 16.8431 16.4183 15.5 12 15.5C7.58172 15.5 4 16.8431 4 18.5C4 20.1569 7.58172 21.5 12 21.5C16.4183 21.5 20 20.1569 20 18.5Z",
            "stroke": "currentColor", "strokeLinecap": "round", "strokeLinejoin": "round", "strokeWidth": "1.5"}],
        ["path", {"d": "M13 18.5H11", "stroke": "currentColor", "strokeLinecap": "round", "strokeLinejoin": "round",
                  "strokeWidth": "1.5"}]]}  # type: dict
_ICON_CACHE = {}  # type: dict


def toSet(value):
    """
    :param value: (int | list[int]) open section index(es); negative = none.
    :return: set
    """
    if isinstance(value, (list, tuple, set)):
        return set(int(v) for v in value)
    return set([int(value)]) if value is not None and int(value) >= 0 else set()


def partialPath(path, frac, samples=48):
    """
    The first frac (0..1, by length) of path as a polyline.
    :param path: QPainterPath
    :param frac: float | int
    :param samples: int
    :return: QPainterPath
    """
    out = QPainterPath()  # type: QPainterPath
    if frac <= 0.0:
        return out
    frac = min(1.0, frac)  # type: float
    out.moveTo(path.pointAtPercent(0.0))
    n = max(2, int(samples * frac))  # type: int
    for i in range(1, n + 1):
        out.lineTo(path.pointAtPercent(frac * i / float(n)))
    return out


class BranchedMenuWidget(QWidget):
    """
    BranchedMenuWidget class.
    """

    itemSelected = pyqtSignal('QString', object)  # type: pyqtSignal
    sectionToggled = pyqtSignal(int, bool)  # type: pyqtSignal

    def __init__(self, *args, **kwargs):
        """
        :param items: list
        :param color: QColor | Qt.GlobalColor | int | str | QString
        :param accentColor: QColor | Qt.GlobalColor | int | str | QString
        :param lineColor: QColor | Qt.GlobalColor | int | str | QString
        :param width: int
        :param rowHeight: int
        :param indent: int
        :param trunk: int
        :param radius: int
        :param lineWidth: float | int
        :param fontSize: float | int
        :param drawDuration: (int) ms.
        :param foldDuration: (int) ms.
        :param itemSelected: callable | None (alias: onSelect)
        :param sectionToggled: callable | None (alias: onToggle)
        :param defaultOpen: int | list[int]
        :param defaultActive: str | unicode | QString
        :param args: any
        :param kwargs: any
        """
        items = kwargs.pop('items', DEFAULT_ITEMS)  # type: list
        color = kwargs.pop('color', '#f5f5f5')  # type: QColor
        accentColor = kwargs.pop('accentColor', '#f5f5f5')  # type: QColor
        lineColor = kwargs.pop('lineColor', '#3f3f46')  # type: QColor
        width = kwargs.pop('width', 240)  # type: int
        rowHeight = kwargs.pop('rowHeight', 36)  # type: int
        indent = kwargs.pop('indent', 40)  # type: int
        trunk = kwargs.pop('trunk', 14)  # type: int
        radius = kwargs.pop('radius', 10)  # type: int
        lineWidth = kwargs.pop('lineWidth', 1.5)  # type: float
        fontSize = kwargs.pop('fontSize', 14)  # type: float
        drawDuration = kwargs.pop('drawDuration', 400)  # type: int
        foldDuration = kwargs.pop('foldDuration', 300)  # type: int
        defaultOpen = kwargs.pop('defaultOpen', 0)  # type: int | list[int]
        defaultActive = kwargs.pop('defaultActive', '')  # type: str
        itemSelected = kwargs.pop('itemSelected', kwargs.pop('onSelect', None))  # type: callable | None
        sectionToggled = kwargs.pop('sectionToggled', kwargs.pop('onToggle', None))  # type: callable | None
        super(BranchedMenuWidget, self).__init__(*args, **kwargs)
        # Options.
        self.__m_items = list(items) if items is not None else []  # type: list
        self.__m_color = color if isinstance(color, QColor) else QColor(color)  # type: QColor
        self.__m_accentColor = accentColor if isinstance(accentColor, QColor) else QColor(accentColor)  # type: QColor
        self.__m_lineColor = lineColor if isinstance(lineColor, QColor) else QColor(lineColor)  # type: QColor
        self.__m_width = max(40, int(width))  # type: int
        self.__m_rowHeight = max(12, int(rowHeight))  # type: int
        self.__m_indent = max(0, int(indent))  # type: int
        self.__m_trunk = max(0, int(trunk))  # type: int
        self.__m_radius = max(0, int(radius))  # type: int
        self.__m_lineWidth = float(lineWidth)  # type: float
        self.__m_fontSize = float(fontSize)  # type: float
        self.__m_drawDuration = max(0, int(drawDuration))  # type: int
        self.__m_foldDuration = max(0, int(foldDuration))  # type: int
        if callable(itemSelected):
            self.itemSelected.connect(itemSelected)
        if callable(sectionToggled):
            self.sectionToggled.connect(sectionToggled)
        self.__m_reduce = prefersReducedMotionEnv()  # type: bool
        self.__m_easeOut = bezierEasing(0.23, 1.0, 0.32, 1.0)  # type: QEasingCurve
        self.__m_ease = bezierEasing(0.25, 0.1, 0.25, 1.0)  # type: QEasingCurve
        self.__m_motion = MotionClock(self)  # type: MotionClock
        self.__m_open = toSet(defaultOpen)  # type: set
        self.__m_active = u'{}'.format(defaultActive) if defaultActive else self._firstActive()  # type: str
        self.__m_hoverKey = None  # type: tuple | None
        self.__m_rects = []  # type: list
        self.__m_rowMv = {}  # type: dict
        self.__m_folds = []  # type: list
        self.__m_lines = []  # type: list
        self.__m_draws = {}  # type: dict
        self.__m_markerO = self.__m_motion.add(MotionValue(0.0))  # type: MotionValue
        self.__m_markerGlide = self.__m_motion.add(MotionValue(1.0))  # type: MotionValue
        self.__m_markerFrom = 0.0  # type: float
        self.__m_markerY = 0.0  # type: float
        self.__m_markerSection = -1  # type: int
        self._itemsChanged()
        self.setMouseTracking(True)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setSizePolicy(self.sizePolicy().horizontalPolicy(), self.sizePolicy().verticalPolicy())

    # ---------- Helpers ----------
    def _firstActive(self):
        """
        :return: str | unicode | QString
        """
        for i, it in enumerate(self.__m_items):
            if it.get('children') and i in self.__m_open:
                return u'{}'.format(it['children'][0].get('value', ''))
        return u''

    def _itemsChanged(self):
        """
        Rebuild the per-section motion values.
        :return:
        """
        for mv in self.__m_folds + self.__m_lines + list(self.__m_draws.values()) + list(self.__m_rowMv.values()):
            self.__m_motion.remove(mv)
        self.__m_folds = []  # type: list
        self.__m_lines = []  # type: list
        self.__m_draws = {}  # type: dict
        self.__m_rowMv = {}  # type: dict
        for i, it in enumerate(self.__m_items):
            on = 1.0 if (it.get('children') and i in self.__m_open) else 0.0  # type: float
            self.__m_folds.append(self.__m_motion.add(MotionValue(on)))
            self.__m_lines.append(self.__m_motion.add(MotionValue(on)))
            for kid in it.get('children') or []:
                v = u'{}'.format(kid.get('value', ''))  # type: str
                self.__m_draws[v] = self.__m_motion.add(MotionValue(1.0 if v == self.__m_active else 0.0))
        self.__m_markerSection = self._activeSection()  # type: int
        self.__m_markerO.jump(1.0 if self._markerShown() else 0.0)
        self.__m_markerGlide.jump(1.0)
        self.updateGeometry()
        self.update()

    def _rowMv(self, key, on):
        """
        Color transition (200 ms) of one row.
        :param key: tuple
        :param on: (bool) target state.
        :return: MotionValue
        """
        mv = self.__m_rowMv.get(key)  # type: MotionValue | None
        if mv is None:
            mv = self.__m_motion.add(MotionValue(1.0 if on else 0.0))
            self.__m_rowMv[key] = mv
        target = 1.0 if on else 0.0  # type: float
        if mv.target != target:
            mv.tweenTo(target, self.__m_motion.now(), 0.2, self.__m_ease)
            self.__m_motion.kick()
        return mv

    def _activeSection(self):
        """
        :return: int
        """
        for i, it in enumerate(self.__m_items):
            for kid in it.get('children') or []:
                if u'{}'.format(kid.get('value', '')) == self.__m_active:
                    return i
        return -1

    def _markerShown(self):
        """
        :return: bool
        """
        s = self._activeSection()  # type: int
        return s >= 0 and s in self.__m_open

    def _fonts(self):
        """
        :return: (tuple) head font, item font, active item font.
        """
        fs = self.__m_fontSize  # type: float
        return (pxFont(self, fs + 1, QFont.Weight(500)), pxFont(self, fs, QFont.Normal), pxFont(self, fs, QFont.Weight(500)))

    def _headHeight(self):
        """
        :return: float | int
        """
        return 18.0 + round(1.2 * (self.__m_fontSize + 1))

    def _bodyHeight(self, it):
        """
        :param it: dict
        :return: float | int
        """
        kids = it.get('children') or []  # type: list
        return float(PAD * 2 + len(kids) * self.__m_rowHeight) if kids else 0.0

    def _contentWidth(self):
        """
        :return: float | int
        """
        head, item, itemA = self._fonts()
        w = 0.0  # type: float
        for it in self.__m_items:
            w = max(w, textWidth(head, it.get('label', '')))
            for kid in it.get('children') or []:
                w = max(w, self.__m_indent + (24 if kid.get('icon') else 0) + textWidth(itemA, kid.get('label', '')))
        return min(float(self.__m_width), 14.0 + w)

    def _layout(self):
        """
        Current (animated) geometry: list of (kind, index, kid index, rect, tree top).
        :return: (tuple) (rows, heads, height)
        """
        rows = []  # type: list
        heads = []  # type: list
        y = 0.0  # type: float
        hh = self._headHeight()  # type: float
        for i, it in enumerate(self.__m_items):
            heads.append(QRectF(14.0, y, self.width() - 14.0, hh))
            rows.append(('head', i, -1, QRectF(14.0, y, self.width() - 14.0, hh)))
            y += hh
            kids = it.get('children') or []  # type: list
            if kids:
                vis = self._bodyHeight(it) * clamp01(self.__m_folds[i].get())  # type: float
                for k in range(len(kids)):
                    ry = y + PAD + k * self.__m_rowHeight  # type: float
                    if ry < y + vis:
                        rows.append(('kid', i, k, QRectF(14.0, ry, self.width() - 14.0, self.__m_rowHeight)))
                y += vis
        return rows, heads, y

    def _toggleSection(self, i):
        """
        :param i: int
        :return:
        """
        isOpen = i not in self.__m_open  # type: bool
        if isOpen:
            self.__m_open.add(i)
        else:
            self.__m_open.discard(i)
        now = self.__m_motion.now()  # type: float
        fold = self.__m_foldDuration / 1000.0  # type: float
        if self.__m_reduce:
            self.__m_folds[i].jump(1.0 if isOpen else 0.0)
        else:
            self.__m_folds[i].tweenTo(1.0 if isOpen else 0.0, now, fold, self.__m_easeOut)
        if isOpen:
            self.__m_lines[i].tweenTo(1.0, now, 0.25, self.__m_ease, 0.1)
        else:
            self.__m_lines[i].tweenTo(0.0, now, 0.2, self.__m_ease)
        self._placeMarker()
        self.__m_motion.kick()
        self.sectionToggled.emit(i, isOpen)

    def _placeMarker(self):
        """
        Glide the marker (220 ms) when the active section changes; fade it in / out (150 ms).
        :return:
        """
        now = self.__m_motion.now()  # type: float
        shown = self._markerShown()  # type: bool
        self.__m_markerO.tweenTo(1.0 if shown else 0.0, now, 0.15, self.__m_ease)
        s = self._activeSection()  # type: int
        if shown and s != self.__m_markerSection:
            self.__m_markerFrom = self.__m_markerY  # type: float
            self.__m_markerSection = s  # type: int
            if self.__m_reduce:
                self.__m_markerGlide.jump(1.0)
            else:
                self.__m_markerGlide.jump(0.0)
                self.__m_markerGlide.tweenTo(1.0, now, 0.22, self.__m_easeOut)
        self.__m_motion.kick()

    # ---------- Public API ----------
    def getActive(self):
        """
        :return: (str | unicode | QString) value of the active item.
        """
        return self.__m_active

    @pyqtSlot('QString')
    @pyqtSlot(str)
    def setActive(self, value):
        """
        :param value: str | unicode | QString
        :return:
        """
        value = u'{}'.format(value)  # type: str
        if value == self.__m_active:
            return
        old = self.__m_active  # type: str
        self.__m_active = value  # type: str
        now = self.__m_motion.now()  # type: float
        d = 0.0 if self.__m_reduce else self.__m_drawDuration / 1000.0  # type: float
        for v, mv in self.__m_draws.items():
            if v in (old, value):
                mv.tweenTo(1.0 if v == value else 0.0, now, d, self.__m_easeOut)
        self._placeMarker()

    def getOpenSections(self):
        """
        :return: list[int]
        """
        return sorted(self.__m_open)

    @pyqtSlot(int)
    def toggleSection(self, index):
        """
        :param index: int
        :return:
        """
        if 0 <= index < len(self.__m_items) and self.__m_items[index].get('children'):
            self._toggleSection(index)

    # ---------- Qt overrides ----------
    def sizeHint(self):
        """
        :return: QSize (height with every section open, so unfolding never pushes neighbours).
        """
        h = sum(self._headHeight() + self._bodyHeight(it) for it in self.__m_items)  # type: float
        return QSize(int(self._contentWidth() + 0.999), int(h + 0.999))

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
        super(BranchedMenuWidget, self).changeEvent(event)
        if event.type() == QEvent.FontChange:
            self.updateGeometry()

    def _rowAt(self, pos):
        """
        :param pos: QPointF
        :return: tuple | None
        """
        rows, heads, h = self._layout()
        for kind, i, k, rect in rows:
            if rect.contains(pos):
                return (kind, i, k)
        return None

    def mouseMoveEvent(self, e):
        """
        :param e: QMouseEvent
        :return:
        """
        key = self._rowAt(e.localPos())  # type: tuple | None
        if key != self.__m_hoverKey:
            self.__m_hoverKey = key  # type: tuple | None
            self.setCursor(Qt.PointingHandCursor if key else Qt.ArrowCursor)
            self.update()
        super(BranchedMenuWidget, self).mouseMoveEvent(e)

    def leaveEvent(self, e):
        """
        :param e: QEvent
        :return:
        """
        self.__m_hoverKey = None  # type: tuple | None
        self.update()
        super(BranchedMenuWidget, self).leaveEvent(e)

    def mousePressEvent(self, e):
        """
        :param e: QMouseEvent
        :return:
        """
        key = self._rowAt(e.localPos()) if e.button() == Qt.LeftButton else None  # type: tuple | None
        if key is None:
            super(BranchedMenuWidget, self).mousePressEvent(e)
            return
        kind, i, k = key
        it = self.__m_items[i]  # type: dict
        if kind == 'head':
            if it.get('children'):
                self._toggleSection(i)
            else:
                v = u'{}'.format(it.get('value', it.get('label', '')))  # type: str
                self.setActive(v)
                self.itemSelected.emit(v, it)
        else:
            kid = it['children'][k]  # type: dict
            v = u'{}'.format(kid.get('value', ''))  # type: str
            self.setActive(v)
            self.itemSelected.emit(v, kid)
        e.accept()

    # ---------- Painting ----------
    def paintEvent(self, event):
        """
        :param event: QPaintEvent
        :return:
        """
        p = QPainter(self)  # type: QPainter
        p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing, True)
        ink = self.__m_color  # type: QColor
        muted = withAlpha(ink, 0.55)  # type: QColor
        accent = self.__m_accentColor  # type: QColor
        headFont, itemFont, itemFontA = self._fonts()
        rows, heads, total = self._layout()
        # Rail.
        if total > 8:
            grad = QLinearGradient(0, 8, 0, total)  # type: QLinearGradient
            grad.setColorAt(0.0, self.__m_lineColor)
            grad.setColorAt(0.55, self.__m_lineColor)
            grad.setColorAt(1.0, withAlpha(self.__m_lineColor, 0.0))
            rail = QPainterPath()  # type: QPainterPath
            rail.addRoundedRect(QRectF(0, 8, 2, total - 8), 1, 1)
            p.fillPath(rail, grad)
        hh = self._headHeight()  # type: float
        y = 0.0  # type: float
        r = min(float(self.__m_radius), self.__m_rowHeight / 2.0 - 2)  # type: float
        r = max(0.0, r)  # type: float
        trunk = float(self.__m_trunk)  # type: float
        endX = self.__m_indent - 8.0  # type: float
        for i, it in enumerate(self.__m_items):
            kids = it.get('children') or []  # type: list
            isOpen = bool(kids) and i in self.__m_open  # type: bool
            leafValue = u'{}'.format(it.get('value', it.get('label', '')))  # type: str
            hovered = self.__m_hoverKey == ('head', i, -1)  # type: bool
            lit = isOpen or hovered or (not kids and leafValue == self.__m_active)  # type: bool
            mv = self._rowMv(('head', i), lit)  # type: MotionValue
            p.setFont(headFont)
            p.setPen(mixColor(ink, muted, mv.get()))
            p.drawText(QRectF(14.0, y + 9.0, self.width() - 14.0, hh - 18.0), Qt.AlignLeft | Qt.AlignVCenter,
                       it.get('label', ''))
            y += hh
            if not kids:
                continue
            bodyH = self._bodyHeight(it)  # type: float
            vis = bodyH * clamp01(self.__m_folds[i].get())  # type: float
            if vis <= 0.5:
                y += vis
                continue
            p.save()
            p.setClipRect(QRectF(0, y, self.width(), vis))
            p.translate(14.0, y)
            # Lines.
            lo = clamp01(self.__m_lines[i].get())  # type: float
            if lo > 0.0:
                p.save()
                p.setOpacity(lo)
                pen = QPen(self.__m_lineColor, self.__m_lineWidth)  # type: QPen
                pen.setCapStyle(Qt.RoundCap)
                pen.setJoinStyle(Qt.RoundJoin)
                p.setPen(pen)
                p.setBrush(Qt.NoBrush)
                rowY = [PAD + k * self.__m_rowHeight + self.__m_rowHeight / 2.0 for k in range(len(kids))]
                p.drawLine(QPointF(trunk, 0), QPointF(trunk, rowY[-1] - r))
                for k in range(len(kids)):
                    path = QPainterPath(QPointF(trunk, rowY[k] - r))  # type: QPainterPath
                    path.quadTo(QPointF(trunk, rowY[k]), QPointF(trunk + r, rowY[k])) if r <= 0 else \
                        path.arcTo(QRectF(trunk, rowY[k] - 2 * r, 2 * r, 2 * r), 180, 90)
                    path.lineTo(endX, rowY[k])
                    p.drawPath(path)
                pen.setColor(accent)
                p.setPen(pen)
                for k, kid in enumerate(kids):
                    d = self.__m_draws.get(u'{}'.format(kid.get('value', '')))  # type: MotionValue | None
                    if d is None or d.get() <= 0.001:
                        continue
                    reach = QPainterPath(QPointF(trunk, 0))  # type: QPainterPath
                    reach.lineTo(trunk, rowY[k] - r)
                    if r > 0:
                        reach.arcTo(QRectF(trunk, rowY[k] - 2 * r, 2 * r, 2 * r), 180, 90)
                    reach.lineTo(endX, rowY[k])
                    p.drawPath(partialPath(reach, d.get()))
                p.restore()
            # Items.
            for k, kid in enumerate(kids):
                v = u'{}'.format(kid.get('value', ''))  # type: str
                active = v == self.__m_active  # type: bool
                hov = self._rowMv(('kid', i, k), self.__m_hoverKey == ('kid', i, k))  # type: MotionValue
                act = self._rowMv(('act', v), active)  # type: MotionValue
                c = mixColor(accent, mixColor(ink, muted, hov.get()), act.get())  # type: QColor
                ry = PAD + k * self.__m_rowHeight  # type: float
                x = float(self.__m_indent)  # type: float
                icon = kid.get('icon')  # type: str | QIcon | None
                if icon:
                    box = QRectF(x, ry + (self.__m_rowHeight - 16) / 2.0, 16, 16)  # type: QRectF
                    if isinstance(icon, QIcon):
                        p.drawPixmap(box.toRect(), icon.pixmap(16, 16))
                    else:
                        drawIcon(p, box, icon, c, 1.8)
                    x += 24.0
                p.setFont(itemFontA if active else itemFont)
                p.setPen(c)
                p.drawText(QRectF(x, ry, self.width() - 14 - x, self.__m_rowHeight), Qt.AlignLeft | Qt.AlignVCenter,
                           kid.get('label', ''))
            p.restore()
            y += vis
        # Marker on the rail, following the active section's header.
        s = self.__m_markerSection  # type: int
        if 0 <= s < len(heads):
            target = heads[s].top() + (heads[s].height() - MARK) / 2.0  # type: float
            g = clamp01(self.__m_markerGlide.get())  # type: float
            self.__m_markerY = lerp(self.__m_markerFrom, target, g) if g < 1.0 else target  # type: float
            o = clamp01(self.__m_markerO.get())  # type: float
            if o > 0.0:
                p.setOpacity(o)
                m = QPainterPath()  # type: QPainterPath
                m.addRoundedRect(QRectF(0, self.__m_markerY, 2, MARK), 1, 1)
                p.fillPath(m, accent)
        p.end()

    # ---------- Options ----------
    def getItems(self):
        """
        :return: list
        """
        return self.__m_items

    @pyqtSlot('QVariant')
    def setItems(self, items):
        """
        :param items: list
        :return:
        """
        items = list(items) if items is not None else []  # type: list
        self.__m_items = items  # type: list
        self._itemsChanged()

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

    def getAccentColor(self):
        """
        :return: QColor
        """
        return self.__m_accentColor

    @pyqtSlot(QColor)
    @pyqtSlot(Qt.GlobalColor)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setAccentColor(self, accentColor):
        """
        :param accentColor: QColor | Qt.GlobalColor | int | str | QString
        :return:
        """
        accentColor = accentColor if isinstance(accentColor, QColor) else QColor(accentColor)  # type: QColor
        if accentColor == self.__m_accentColor:
            return
        self.__m_accentColor = accentColor  # type: QColor
        self.update()

    def getLineColor(self):
        """
        :return: QColor
        """
        return self.__m_lineColor

    @pyqtSlot(QColor)
    @pyqtSlot(Qt.GlobalColor)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setLineColor(self, lineColor):
        """
        :param lineColor: QColor | Qt.GlobalColor | int | str | QString
        :return:
        """
        lineColor = lineColor if isinstance(lineColor, QColor) else QColor(lineColor)  # type: QColor
        if lineColor == self.__m_lineColor:
            return
        self.__m_lineColor = lineColor  # type: QColor
        self.update()

    def getMenuWidth(self):
        """
        :return: int
        """
        return self.__m_width

    @pyqtSlot(int)
    def setMenuWidth(self, width):
        """
        :param width: int
        :return:
        """
        width = max(40, int(width))  # type: int
        if width == self.__m_width:
            return
        self.__m_width = width  # type: int
        self.updateGeometry()
        self.update()

    def getRowHeight(self):
        """
        :return: int
        """
        return self.__m_rowHeight

    @pyqtSlot(int)
    def setRowHeight(self, rowHeight):
        """
        :param rowHeight: int
        :return:
        """
        rowHeight = max(12, int(rowHeight))  # type: int
        if rowHeight == self.__m_rowHeight:
            return
        self.__m_rowHeight = rowHeight  # type: int
        self.updateGeometry()
        self.update()

    def getIndent(self):
        """
        :return: int
        """
        return self.__m_indent

    @pyqtSlot(int)
    def setIndent(self, indent):
        """
        :param indent: int
        :return:
        """
        indent = max(0, int(indent))  # type: int
        if indent == self.__m_indent:
            return
        self.__m_indent = indent  # type: int
        self.update()

    def getTrunk(self):
        """
        :return: int
        """
        return self.__m_trunk

    @pyqtSlot(int)
    def setTrunk(self, trunk):
        """
        :param trunk: int
        :return:
        """
        trunk = max(0, int(trunk))  # type: int
        if trunk == self.__m_trunk:
            return
        self.__m_trunk = trunk  # type: int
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

    def getLineWidth(self):
        """
        :return: float | int
        """
        return self.__m_lineWidth

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setLineWidth(self, lineWidth):
        """
        :param lineWidth: float | int
        :return:
        """
        lineWidth = float(lineWidth)  # type: float
        if lineWidth == self.__m_lineWidth:
            return
        self.__m_lineWidth = lineWidth  # type: float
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

    def getDrawDuration(self):
        """
        :return: int
        """
        return self.__m_drawDuration

    @pyqtSlot(int)
    def setDrawDuration(self, drawDuration):
        """
        :param drawDuration: int
        :return:
        """
        drawDuration = max(0, int(drawDuration))  # type: int
        if drawDuration == self.__m_drawDuration:
            return
        self.__m_drawDuration = drawDuration  # type: int
        self.update()

    def getFoldDuration(self):
        """
        :return: int
        """
        return self.__m_foldDuration

    @pyqtSlot(int)
    def setFoldDuration(self, foldDuration):
        """
        :param foldDuration: int
        :return:
        """
        foldDuration = max(0, int(foldDuration))  # type: int
        if foldDuration == self.__m_foldDuration:
            return
        self.__m_foldDuration = foldDuration  # type: int
        self.update()

    # ---------- Properties ----------
    items = pyqtProperty('QVariant', fget=getItems, fset=setItems)  # type: pyqtProperty
    color = pyqtProperty(QColor, fget=getColor, fset=setColor)  # type: pyqtProperty
    accentColor = pyqtProperty(QColor, fget=getAccentColor, fset=setAccentColor)  # type: pyqtProperty
    lineColor = pyqtProperty(QColor, fget=getLineColor, fset=setLineColor)  # type: pyqtProperty
    menuWidth = pyqtProperty(int, fget=getMenuWidth, fset=setMenuWidth)  # type: pyqtProperty
    rowHeight = pyqtProperty(int, fget=getRowHeight, fset=setRowHeight)  # type: pyqtProperty
    indent = pyqtProperty(int, fget=getIndent, fset=setIndent)  # type: pyqtProperty
    trunk = pyqtProperty(int, fget=getTrunk, fset=setTrunk)  # type: pyqtProperty
    radius = pyqtProperty(int, fget=getRadius, fset=setRadius)  # type: pyqtProperty
    lineWidth = pyqtProperty(float, fget=getLineWidth, fset=setLineWidth)  # type: pyqtProperty
    fontSize = pyqtProperty(float, fget=getFontSize, fset=setFontSize)  # type: pyqtProperty
    drawDuration = pyqtProperty(int, fget=getDrawDuration, fset=setDrawDuration)  # type: pyqtProperty
    foldDuration = pyqtProperty(int, fget=getFoldDuration, fset=setFoldDuration)  # type: pyqtProperty
    active = pyqtProperty('QString', fget=getActive, fset=setActive)  # type: pyqtProperty
