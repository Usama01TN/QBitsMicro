# -*- coding: utf-8 -*-
"""
WarmTooltipWidget: a "warm" tooltip group, ported from React Bits "WarmTooltip" + WarmTooltipGroup (Micro).
- attach(widget, content, shortcut='', **options) makes any widget a trigger (event filter);
  warmTooltip(widget, content, ...) gives a lone trigger its own group, like a WarmTooltip outside a group.
- Cold: hovering waits `delay` ms (an optional fuse line grows beside the trigger), then the tooltip pops
  in: scale popScale -> 1, a 4 px rise and a popBlur -> 0 blur over popDuration (cubic-bezier(.23,1,.32,1)).
- While it is open, and for warmWindow ms after it closes, the group is warm: entering another trigger
  opens it at once - the box springs to the new anchor and size (travel ms, bounce 0.1), the label slides
  and blurs over in the travel direction (140 ms) and the box can lean with its speed (lean degrees).
- Leaving the trigger closes it after an 80 ms grace (so neighbours stay warm); a click, a press outside,
  Escape or losing focus closes it. Tab focus opens it instantly. Touch: long-press (longPress ms) opens
  it and swallows the click.
The tooltip is a frameless, non-activating, input-transparent top-level window (a portal), placed
inside the screen with an 8 px margin, and follows its trigger when the window moves.
"""
from ManyQt.QtCore import Qt, QRectF, QPointF, QSize, QEvent, QTimer, QPoint, QRect, pyqtSignal, pyqtSlot, Q_ENUMS, \
    pyqtProperty, QEasingCurve, QElapsedTimer, QByteArray
from ManyQt.QtGui import QPainter, QColor, QPainterPath, QFont, QImage, QTransform, QIcon, QPixmap, QFontMetricsF
from ManyQt.QtWidgets import QApplication, QWidget
from ManyQt.QtSvg import QSvgRenderer
from math import hypot, sqrt, exp
from functools import partial
from enum import IntEnum
from os import environ

LEAN_SPRING = (260.0, 22.0, 0.4)  # type: tuple
FULL_LEAN_SPEED = 1200.0  # type: float
SIGN = {0: 1, 1: -1, 2: -1, 3: 1}  # type: dict
SIZES = {0: (11.5, 8, 5), 1: (12.5, 10, 6), 2: (13.5, 12, 7)}  # type: dict
MARGIN = 8  # type: int
HOLD_SLOP = 10.0  # type: float
SWAP = 0.14  # type: float
SWAP_SHIFT = 10.0  # type: float
SWAP_BLUR = 3.0  # type: float
RISE = 4.0  # type: float
GRACE = 80  # type: int
PAD = 40  # type: int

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
    "TextBoldIcon": [["path", {"d": "M5 6C5 4.58579 5 3.87868 5.43934 3.43934C5.87868 3 6.58579 3 8 3H12.5789C15.0206 3 17 5.01472 17 7.5C17 9.98528 15.0206 12 12.5789 12H5V6Z", "stroke": "currentColor", "fillRule": "evenodd", "clipRule": "evenodd", "strokeLinecap": "round", "strokeLinejoin": "round", "strokeWidth": "1.5"}],
    ["path", {"d": "M12.4286 12H13.6667C16.0599 12 18 14.0147 18 16.5C18 18.9853 16.0599 21 13.6667 21H8C6.58579 21 5.87868 21 5.43934 20.5607C5 20.1213 5 19.4142 5 18V12", "stroke": "currentColor", "strokeLinecap": "round", "strokeLinejoin": "round", "strokeWidth": "1.5"}]], "TextItalicIcon": [["path", {"d": "M12 4H19", "stroke": "currentColor", "strokeLinecap": "round", "strokeWidth": "1.5"}],
    ["path", {"d": "M8 20L16 4", "stroke": "currentColor", "strokeLinecap": "round", "strokeWidth": "1.5"}],
    ["path", {"d": "M5 20H12", "stroke": "currentColor", "strokeLinecap": "round", "strokeWidth": "1.5"}]], "TextUnderlineIcon": [["path", {"d": "M5.5 3V11.5C5.5 15.0899 8.41015 18 12 18C15.5899 18 18.5 15.0899 18.5 11.5V3", "stroke": "currentColor", "strokeLinecap": "round", "strokeLinejoin": "round", "strokeWidth": "1.5"}],
    ["path", {"d": "M3 21H21", "stroke": "currentColor", "strokeLinecap": "round", "strokeWidth": "1.5"}]], "Link01Icon": [["path", {"d": "M9.14339 10.691L9.35031 10.4841C11.329 8.50532 14.5372 8.50532 16.5159 10.4841C18.4947 12.4628 18.4947 15.671 16.5159 17.6497L13.6497 20.5159C11.671 22.4947 8.46279 22.4947 6.48405 20.5159C4.50532 18.5372 4.50532 15.329 6.48405 13.3503L6.9484 12.886", "stroke": "currentColor", "strokeLinecap": "round", "strokeWidth": "1.5"}],
    ["path", {"d": "M17.0516 11.114L17.5159 10.6497C19.4947 8.67095 19.4947 5.46279 17.5159 3.48405C15.5372 1.50532 12.329 1.50532 10.3503 3.48405L7.48405 6.35031C5.50532 8.32904 5.50532 11.5372 7.48405 13.5159C9.46279 15.4947 12.671 15.4947 14.6497 13.5159L14.8566 13.309", "stroke": "currentColor", "strokeLinecap": "round", "strokeWidth": "1.5"}]], "Image01Icon": [["circle", {"cx": "7.5", "cy": "7.5", "r": "1.5", "stroke": "currentColor", "strokeLinecap": "round", "strokeLinejoin": "round", "strokeWidth": "1.5"}],
    ["path", {"d": "M2.5 12C2.5 7.52166 2.5 5.28249 3.89124 3.89124C5.28249 2.5 7.52166 2.5 12 2.5C16.4783 2.5 18.7175 2.5 20.1088 3.89124C21.5 5.28249 21.5 7.52166 21.5 12C21.5 16.4783 21.5 18.7175 20.1088 20.1088C18.7175 21.5 16.4783 21.5 12 21.5C7.52166 21.5 5.28249 21.5 3.89124 20.1088C2.5 18.7175 2.5 16.4783 2.5 12Z", "stroke": "currentColor", "strokeWidth": "1.5"}],
    ["path", {"d": "M5 21C9.37246 15.775 14.2741 8.88406 21.4975 13.5424", "stroke": "currentColor", "strokeWidth": "1.5"}]], "MoreHorizontalIcon": [["path", {"d": "M6.00449 12.5V12M18.0045 12.5V12M12.0045 12.5V12M7.00449 12.5C7.00449 11.9477 6.55677 11.5 6.00449 11.5C5.4522 11.5 5.00449 11.9477 5.00449 12.5C5.00449 13.0523 5.4522 13.5 6.00449 13.5C6.55677 13.5 7.00449 13.0523 7.00449 12.5ZM19.0045 12.5C19.0045 11.9477 18.5568 11.5 18.0045 11.5C17.4522 11.5 17.0045 11.9477 17.0045 12.5C17.0045 13.0523 17.4522 13.5 18.0045 13.5C18.5568 13.5 19.0045 13.0523 19.0045 12.5ZM13.0045 12.5C13.0045 11.9477 12.5568 11.5 12.0045 11.5C11.4522 11.5 11.0045 11.9477 11.0045 12.5C11.0045 13.0523 11.4522 13.5 12.0045 13.5C12.5568 13.5 13.0045 13.0523 13.0045 12.5Z", "stroke": "currentColor", "strokeLinecap": "round", "strokeLinejoin": "round", "strokeWidth": "1.5"}]]}  # type: dict
_ICON_CACHE = {}  # type: dict


def horizontal(side):
    """
    :param side: (int) 0 top, 1 bottom, 2 left, 3 right.
    :return: bool
    """
    return side in (0, 1)


def anchorOf(rect, side, gap):
    """
    :param rect: (QRect) trigger, global coordinates.
    :param side: int
    :param gap: float | int
    :return: (tuple) x, y
    """
    if side == 0:
        return rect.left() + rect.width() / 2.0, rect.top() - gap
    if side == 1:
        return rect.left() + rect.width() / 2.0, rect.top() + rect.height() + gap
    if side == 2:
        return rect.left() - gap, rect.top() + rect.height() / 2.0
    return rect.left() + rect.width() + gap, rect.top() + rect.height() / 2.0


def blurImage(img, radius):
    """
    Approximate CSS blur(radius) (Gaussian, sigma = radius) with two box passes by rescaling.
    :param img: (QImage) premultiplied ARGB.
    :param radius: (float | int) px of the image.
    :return: QImage
    """
    if radius <= 0.25:
        return img
    W, H = img.width(), img.height()
    k = 1.0 + radius * 0.9  # type: float
    out = img  # type: QImage
    for _ in range(2):
        small = out.scaled(max(1, int(round(W / k))), max(1, int(round(H / k))), Qt.IgnoreAspectRatio,
                           Qt.SmoothTransformation)
        out = small.scaled(W, H, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    out.setDevicePixelRatio(img.devicePixelRatio())
    return out


def shadowImage(w, h, r, dpr):
    """
    The box-shadow pair 0 1px 2px rgba(0,0,0,.12), 0 8px 24px -8px rgba(0,0,0,.45), on a PAD margin.
    :param w: float | int
    :param h: float | int
    :param r: float | int
    :param dpr: float | int
    :return: QImage
    """
    W, H = int((w + 2 * PAD) * dpr) + 1, int((h + 2 * PAD) * dpr) + 1

    def layer(dy, blur, spread, alpha):
        """
        :return: QImage
        """
        im = QImage(W, H, QImage.Format_ARGB32_Premultiplied)  # type: QImage
        im.fill(Qt.transparent)
        p = QPainter(im)  # type: QPainter
        p.setRenderHint(QPainter.Antialiasing, True)
        p.scale(dpr, dpr)
        path = QPainterPath()  # type: QPainterPath
        rr = max(0.0, r + spread)  # type: float
        path.addRoundedRect(QRectF(PAD - spread, PAD - spread + dy, w + 2 * spread, h + 2 * spread), rr, rr)
        p.fillPath(path, QColor(0, 0, 0, int(255 * alpha)))
        p.end()
        return blurImage(im, blur / 2.0 * dpr)

    out = layer(8, 24, -8, 0.45)  # type: QImage
    p = QPainter(out)  # type: QPainter
    p.drawImage(0, 0, layer(1, 2, 0, 0.12))
    p.end()
    out.setDevicePixelRatio(dpr)
    return out


class FuseBar(QWidget):
    """
    FuseBar class: the arming line drawn beside a trigger while the cold delay (or long-press) runs.
    """

    def __init__(self, *args, **kwargs):
        """
        :param args: any
        :param kwargs: any
        """
        super(FuseBar, self).__init__(*args, **kwargs)
        self.__m_color = QColor('#f5f5f5')  # type: QColor
        self.__m_scale = 0.0  # type: float
        self.__m_opacity = 0.0  # type: float
        self.__m_vertical = False  # type: bool
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WA_TranslucentBackground, True)

    def setState(self, scale, opacity, color, vertical):
        """
        :param scale: (float | int) 0..1 (scaleX, or scaleY when vertical).
        :param opacity: (float | int) 0..1
        :param color: QColor
        :param vertical: bool
        :return:
        """
        self.__m_scale, self.__m_opacity = scale, opacity
        self.__m_color = QColor(color)  # type: QColor
        self.__m_vertical = vertical  # type: bool
        self.update()

    def paintEvent(self, event):
        """
        :param event: QPaintEvent
        :return:
        """
        if self.__m_opacity <= 0.0 or self.__m_scale <= 0.0:
            return
        p = QPainter(self)  # type: QPainter
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setOpacity(self.__m_opacity)
        r = QRectF(self.rect())  # type: QRectF
        if self.__m_vertical:
            r.setHeight(r.height() * self.__m_scale)
        else:
            r.setWidth(r.width() * self.__m_scale)
        path = QPainterPath()  # type: QPainterPath
        path.addRoundedRect(r, 1, 1)
        p.fillPath(path, self.__m_color)
        p.end()


def warmTooltip(widget, content, shortcut='', **options):
    """
    A lone tooltip with its own group (React <WarmTooltip> outside a <WarmTooltipGroup>).
    :param widget: (QWidget) the trigger.
    :param content: str | unicode | QString
    :param shortcut: str | unicode | QString
    :param options: group / tooltip options (delay, side, surfaceColor, ...).
    :return: (WarmTooltipWidget) the group, owned by widget.
    """
    group = WarmTooltipWidget(widget, **options)  # type: WarmTooltipWidget
    group.attach(widget, content, shortcut)
    return group


class WarmTooltipWidget(QWidget):
    """
    WarmTooltipWidget class.
    """

    class Side(IntEnum):
        """
        Side enumeration class.
        """
        Top = 0  # type: int
        Bottom = 1  # type: int
        Left = 2  # type: int
        Right = 3  # type: int

    Top = Side.Top  # type: int
    Bottom = Side.Bottom  # type: int
    Left = Side.Left  # type: int
    Right = Side.Right  # type: int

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

    warmChanged = pyqtSignal(bool)  # type: pyqtSignal

    def __init__(self, *args, **kwargs):
        """
        :param delay: (int) ms before a cold tooltip opens.
        :param warmWindow: (int) ms the group stays warm after closing.
        :param travel: (int) ms of the glide between triggers (0 = hop).
        :param lean: (float | int) degrees of tilt while gliding.
        :param side: Side | int | str
        :param surfaceColor: QColor | Qt.GlobalColor | int | str | QString
        :param inkColor: QColor | Qt.GlobalColor | int | str | QString
        :param size: Size | int | str
        :param radius: int
        :param gap: float | int
        :param arrow: bool
        :param popDuration: (int) ms.
        :param popScale: float | int
        :param popBlur: (float | int) px of blur at the start of the pop.
        :param showFuse: bool
        :param longPress: (int) ms of a touch hold that opens it.
        :param warmChanged: callable | None (alias: onWarmChange)
        :param args: any
        :param kwargs: any
        """
        delay = kwargs.pop('delay', 400)  # type: int
        warmWindow = kwargs.pop('warmWindow', 300)  # type: int
        travel = kwargs.pop('travel', 320)  # type: int
        lean = kwargs.pop('lean', 0)  # type: float
        side = kwargs.pop('side', 'top')  # type: Side
        surfaceColor = kwargs.pop('surfaceColor', '#f5f5f5')  # type: QColor
        inkColor = kwargs.pop('inkColor', '#18181b')  # type: QColor
        size = kwargs.pop('size', 'md')  # type: Size
        radius = kwargs.pop('radius', 8)  # type: int
        gap = kwargs.pop('gap', 8)  # type: float
        arrow = kwargs.pop('arrow', True)  # type: bool
        popDuration = kwargs.pop('popDuration', 160)  # type: int
        popScale = kwargs.pop('popScale', 0.94)  # type: float
        popBlur = kwargs.pop('popBlur', 4)  # type: float
        showFuse = kwargs.pop('showFuse', False)  # type: bool
        longPress = kwargs.pop('longPress', 500)  # type: int
        warmChanged = kwargs.pop('warmChanged', kwargs.pop('onWarmChange', None))  # type: callable | None
        super(WarmTooltipWidget, self).__init__(*args, **kwargs)
        # Options.
        self.__m_delay = max(0, int(delay))  # type: int
        self.__m_warmWindow = max(0, int(warmWindow))  # type: int
        self.__m_travel = max(0, int(travel))  # type: int
        self.__m_lean = float(lean)  # type: float
        self.__m_side = self._toSide(side)  # type: Side
        self.__m_surfaceColor = surfaceColor if isinstance(surfaceColor, QColor) else QColor(surfaceColor)  # type: QColor
        self.__m_inkColor = inkColor if isinstance(inkColor, QColor) else QColor(inkColor)  # type: QColor
        self.__m_size = self._toSize(size)  # type: Size
        self.__m_radius = max(0, int(radius))  # type: int
        self.__m_gap = float(gap)  # type: float
        self.__m_arrow = bool(arrow)  # type: bool
        self.__m_popDuration = max(0, int(popDuration))  # type: int
        self.__m_popScale = float(popScale)  # type: float
        self.__m_popBlur = float(popBlur)  # type: float
        self.__m_showFuse = bool(showFuse)  # type: bool
        self.__m_longPress = max(50, int(longPress))  # type: int
        if callable(warmChanged):
            self.warmChanged.connect(warmChanged)
        self.__m_reduce = prefersReducedMotionEnv()  # type: bool
        self.__m_easeOut = bezierEasing(0.23, 1.0, 0.32, 1.0)  # type: QEasingCurve
        self.__m_motion = MotionClock(self, self._frame)  # type: MotionClock
        self.__m_ax = self.__m_motion.add(MotionValue(0.0))  # type: MotionValue
        self.__m_ay = self.__m_motion.add(MotionValue(0.0))  # type: MotionValue
        self.__m_w = self.__m_motion.add(MotionValue(0.0))  # type: MotionValue
        self.__m_h = self.__m_motion.add(MotionValue(0.0))  # type: MotionValue
        self.__m_presence = self.__m_motion.add(MotionValue(0.0))  # type: MotionValue
        self.__m_leanMv = self.__m_motion.add(MotionValue(0.0))  # type: MotionValue
        self.__m_fuseScale = self.__m_motion.add(MotionValue(0.0))  # type: MotionValue
        self.__m_fuseO = self.__m_motion.add(MotionValue(0.0))  # type: MotionValue
        self.__m_layers = []  # type: list
        self.__m_triggers = {}  # type: dict
        self.__m_current = None  # type: dict | None
        self.__m_state = 'closed'  # type: str
        self.__m_mode = 'cold'  # type: str
        self.__m_instant = False  # type: bool
        self.__m_warmUntil = -1e9  # type: float
        self.__m_warm = False  # type: bool
        self.__m_swap = (0, False)  # type: tuple
        self.__m_arming = None  # type: dict | None
        self.__m_press = None  # type: dict | None
        self.__m_suppress = None  # type: QWidget | None
        self.__m_fuse = None  # type: FuseBar | None
        self.__m_fuseFor = None  # type: dict | None
        self.__m_win = QPoint(0, 0)  # type: QPoint
        self.__m_box = (0.0, 0.0)  # type: tuple
        self.__m_watched = None  # type: QWidget | None
        self.__m_shadow = None  # type: tuple | None
        self.__m_openTimer = QTimer(self)  # type: QTimer
        self.__m_openTimer.setSingleShot(True)
        self.__m_openTimer.timeout.connect(self._coldOpen)
        self.__m_pressTimer = QTimer(self)  # type: QTimer
        self.__m_pressTimer.setSingleShot(True)
        self.__m_pressTimer.timeout.connect(self._pressOpen)
        self.__m_leaveTimer = QTimer(self)  # type: QTimer
        self.__m_leaveTimer.setSingleShot(True)
        self.__m_leaveTimer.timeout.connect(lambda: self._beginClose(False))
        self.__m_closeTimer = QTimer(self)  # type: QTimer
        self.__m_closeTimer.setSingleShot(True)
        self.__m_closeTimer.timeout.connect(self._finishClose)
        self.__m_warmTimer = QTimer(self)  # type: QTimer
        self.__m_warmTimer.setSingleShot(True)
        self.__m_warmTimer.setTimerType(Qt.PreciseTimer)
        self.__m_warmTimer.timeout.connect(self._notify)
        self.__m_leaveTimer.setTimerType(Qt.PreciseTimer)
        self.setWindowFlags(Qt.ToolTip | Qt.FramelessWindowHint | Qt.WindowDoesNotAcceptFocus |
                            Qt.WindowTransparentForInput)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)

    @staticmethod
    def _toSide(value):
        """
        :param value: Side | int | str
        :return: WarmTooltipWidget.Side
        """
        if hasattr(value, 'encode'):
            return {'top': WarmTooltipWidget.Side.Top, 'bottom': WarmTooltipWidget.Side.Bottom, 'left': WarmTooltipWidget.Side.Left, 'right': WarmTooltipWidget.Side.Right}.get(value.strip().lower(), WarmTooltipWidget.Side.Top)
        return WarmTooltipWidget.Side(int(value))

    @staticmethod
    def _toSize(value):
        """
        :param value: Size | int | str
        :return: WarmTooltipWidget.Size
        """
        if hasattr(value, 'encode'):
            return {'sm': WarmTooltipWidget.Size.Sm, 'md': WarmTooltipWidget.Size.Md, 'lg': WarmTooltipWidget.Size.Lg}.get(value.strip().lower(), WarmTooltipWidget.Size.Sm)
        return WarmTooltipWidget.Size(int(value))

    # ---------- Helpers: options / geometry ----------
    def _now(self):
        """
        :return: (float | int) s.
        """
        return self.__m_motion.now()

    def _opt(self, c, name):
        """
        Per-trigger option, else the group's.
        :param c: dict
        :param name: str | unicode | QString
        :return: any
        """
        v = c['options'].get(name)
        return v if v is not None else getattr(self, '_WarmTooltipWidget__m_' + name)

    def _payload(self, widget):
        """
        :param widget: QWidget
        :return: dict
        """
        t = self.__m_triggers[id(widget)]  # type: dict
        o = t['options']  # type: dict
        side = int(self._toSide(o['side'])) if o.get('side') is not None else int(self.__m_side)
        size = int(self._toSize(o['size'])) if o.get('size') is not None else int(self.__m_size)
        fs, px, py = SIZES[size]
        return dict(id=id(widget), widget=widget, content=t['content'], shortcut=t['shortcut'], options=o, side=side,
                    font=fs, px=px, py=py)

    def _fonts(self, c):
        """
        :param c: dict
        :return: (tuple) label font, keycap font
        """
        return pxFont(self, c['font'], QFont.Weight(500), -0.01), pxFont(self, c['font'] * 0.86, QFont.Weight(500), 0.02)

    def _textSize(self, c):
        """
        Size of the label + keycap (the source's .warm-tooltip__text).
        :param c: dict
        :return: (tuple) width, height, label width, keycap width
        """
        tf, kf = self._fonts(c)
        tw = textWidth(tf, c['content'])  # type: float
        h = c['font'] * 1.2  # type: float
        kw = 0.0  # type: float
        if c['shortcut']:
            ks = c['font'] * 0.86  # type: float
            kw = textWidth(kf, c['shortcut']) + 0.9 * ks
            h = max(h, 1.55 * ks)
        return tw + ((7 + kw) if c['shortcut'] else 0.0), h, tw, kw

    def _boxSize(self, c):
        """
        :param c: dict
        :return: (tuple) width, height
        """
        w, h, tw, kw = self._textSize(c)
        return w + c['px'] * 2, h + c['py'] * 2

    def _anchor(self, c):
        """
        :param c: dict
        :return: (tuple) global anchor x, y
        """
        w = c['widget']  # type: QWidget
        return anchorOf(QRect(w.mapToGlobal(QPoint(0, 0)), w.size()), c['side'], float(self._opt(c, 'gap')))

    def _screen(self, x, y):
        """
        :return: QRect
        """
        scr = QApplication.screenAt(QPoint(int(x), int(y))) if hasattr(QApplication, 'screenAt') else None
        if scr is None:
            scr = QApplication.primaryScreen()
        return scr.availableGeometry() if scr is not None else QRect(0, 0, 100000, 100000)

    def _layout(self, x, y, w, h, side):
        """
        The source's layoutOf(): clamp the box inside the screen (MARGIN), on the anchored side.
        :return: (tuple) X, Y
        """
        scr = self._screen(x, y)  # type: QRect
        if horizontal(side):
            X = clamp(x - w / 2.0, scr.left() + MARGIN, max(scr.left() + MARGIN, scr.right() + 1 - MARGIN - w))
            return X, (y - h if side == 0 else y)
        Y = clamp(y - h / 2.0, scr.top() + MARGIN, max(scr.top() + MARGIN, scr.bottom() + 1 - MARGIN - h))
        return (x - w if side == 2 else x), Y

    # ---------- Helpers: group state machine ----------
    def _isWarm(self):
        """
        :return: bool
        """
        return self.__m_state != 'closed' or self._now() < self.__m_warmUntil

    def _notify(self):
        """
        :return:
        """
        nxt = self._isWarm()  # type: bool
        left = self.__m_warmUntil - self._now()  # type: float
        if self.__m_state == 'closed' and left > 0 and not self.__m_warmTimer.isActive():
            self.__m_warmTimer.start(int(left * 1000) + 1)
        if nxt != self.__m_warm:
            self.__m_warm = nxt  # type: bool
            self.warmChanged.emit(nxt)

    def _pushLayer(self, c):
        """
        The label layer for c enters; the others exit (AnimatePresence with custom swap).
        :param c: dict
        :return:
        """
        now = self._now()  # type: float
        d, across = self.__m_swap
        dur = 0.0 if self.__m_reduce else SWAP  # type: float
        for L in self.__m_layers:
            if L['exiting']:
                continue
            L['exiting'] = True
            L['o'].tweenTo(0.0, now, dur, self.__m_easeOut)
            L['off'].tweenTo(-SWAP_SHIFT * d, now, dur, self.__m_easeOut)
            L['blur'].tweenTo(SWAP_BLUR, now, dur, self.__m_easeOut)
            L['across'] = across
        first = not self.__m_layers  # type: bool
        L = dict(payload=c, exiting=False, across=across, o=MotionValue(1.0 if (d == 0 or first) else 0.0),
                 off=MotionValue(0.0 if (first or d == 0) else SWAP_SHIFT * d),
                 blur=MotionValue(0.0 if (d == 0 or first) else SWAP_BLUR))  # type: dict
        for mv in (L['o'], L['off'], L['blur']):
            self.__m_motion.add(mv)
        L['o'].tweenTo(1.0, now, dur, self.__m_easeOut)
        L['off'].tweenTo(0.0, now, dur, self.__m_easeOut)
        L['blur'].tweenTo(0.0, now, dur, self.__m_easeOut)
        self.__m_layers.append(L)

    def _clearLayers(self):
        """
        :return:
        """
        for L in self.__m_layers:
            self.__m_motion.remove(L['o'], L['off'], L['blur'])
        self.__m_layers = []  # type: list

    def _show(self, c, mode):
        """
        The group's show(): cold / warm / instant.
        :param c: dict
        :param mode: str | unicode | QString
        :return:
        """
        self.__m_closeTimer.stop()
        self.__m_leaveTimer.stop()
        prev = self.__m_current  # type: dict | None
        fresh = self.__m_state == 'closed'  # type: bool
        across = not horizontal(c['side'])  # type: bool
        if prev is not None and prev['id'] != c['id']:
            px, py = self._anchor(prev)
            nx, ny = self._anchor(c)
            dv = (ny - py) if across else (nx - px)  # type: float
            self.__m_swap = (1 if dv > 0 else -1 if dv < 0 else 1, across)  # type: tuple
        else:
            self.__m_swap = (0, across)  # type: tuple
        self.__m_mode = mode if fresh else ('instant' if mode == 'instant' else 'move')  # type: str
        self.__m_instant = mode == 'instant'  # type: bool
        if fresh:
            self._clearLayers()
        if not self.__m_layers or self.__m_layers[-1]['payload']['id'] != c['id'] or \
                self.__m_layers[-1]['exiting']:
            self._pushLayer(c)
        else:
            self.__m_layers[-1]['payload'] = c
        self.__m_current = c  # type: dict | None
        self.__m_state = 'open'  # type: str
        tx, ty = self._anchor(c)
        tw, th = self._boxSize(c)
        now = self._now()  # type: float
        if self.__m_mode == 'move' and not self.__m_reduce and self.__m_travel > 0:
            d = self.__m_travel / 1000.0  # type: float
            for mv, v in ((self.__m_ax, tx), (self.__m_ay, ty), (self.__m_w, tw), (self.__m_h, th)):
                mv.springTo(v, now, d, 0.1)
            self.__m_presence.tweenTo(1.0, now, 0.12, self.__m_easeOut)
        else:
            for mv, v in ((self.__m_ax, tx), (self.__m_ay, ty), (self.__m_w, tw), (self.__m_h, th)):
                mv.jump(v)
            if self.__m_mode == 'cold':
                self.__m_presence.jump(0.0)
                self.__m_presence.tweenTo(1.0, now, self._opt(c, 'popDuration') / 1000.0, self.__m_easeOut)
            else:
                self.__m_presence.jump(1.0)
        self._watch(c['widget'])
        QApplication.instance().installEventFilter(self)
        self._place()
        self.show()
        self._notify()
        self.__m_motion.kick()

    def _beginClose(self, instant):
        """
        :param instant: bool
        :return:
        """
        c = self.__m_current  # type: dict | None
        if c is None or self.__m_state != 'open':
            return
        self.__m_state = 'closing'  # type: str
        ww = int(self._opt(c, 'warmWindow'))  # type: int
        self.__m_warmUntil = self._now() + ww / 1000.0  # type: float
        self.__m_warmTimer.start(ww + 1)
        if instant:
            self.__m_presence.jump(0.0)
            self._finishClose()
            return
        ms = int(round(self._opt(c, 'popDuration') * 0.8))  # type: int
        self.__m_presence.tweenTo(0.0, self._now(), ms / 1000.0, self.__m_easeOut)
        self.__m_closeTimer.start(ms)
        self.__m_motion.kick()

    def _finishClose(self):
        """
        :return:
        """
        self.__m_state = 'closed'  # type: str
        self.__m_current = None  # type: dict | None
        self._clearLayers()
        self._watch(None)
        QApplication.instance().removeEventFilter(self)
        self.hide()
        self._notify()

    def _hideFor(self, widget, instant):
        """
        The trigger's hide(): cancel its arming, close it if it is the open one (80 ms grace).
        :param widget: QWidget
        :param instant: bool
        :return:
        """
        if self.__m_arming is not None and self.__m_arming['payload']['id'] == id(widget):
            self._disarm()
        c = self.__m_current  # type: dict | None
        if c is None or c['id'] != id(widget) or self.__m_state != 'open':
            return
        self.__m_leaveTimer.stop()
        if instant or self.__m_instant:
            self._beginClose(True)
            return
        self.__m_leaveTimer.start(GRACE)

    def _arm(self, widget):
        """
        Hover enter: warm -> show now, cold -> start the delay (and the fuse).
        :param widget: QWidget
        :return:
        """
        c = self._payload(widget)  # type: dict
        if self._isWarm():
            self._show(c, 'warm')
            return
        self.__m_arming = dict(payload=c)  # type: dict | None
        delay = int(self._opt(c, 'delay'))  # type: int
        self.__m_openTimer.start(delay)
        self._fuseStart(c, delay)

    def _disarm(self):
        """
        :return:
        """
        self.__m_openTimer.stop()
        self.__m_arming = None  # type: dict | None
        self._fuseIdle()

    def _coldOpen(self):
        """
        :return:
        """
        a = self.__m_arming  # type: dict | None
        self.__m_arming = None  # type: dict | None
        self._fuseIdle()
        if a is not None:
            self._show(a['payload'], 'cold')

    def _pressOpen(self):
        """
        Touch long-press elapsed.
        :return:
        """
        pr = self.__m_press  # type: dict | None
        self.__m_press = None  # type: dict | None
        self._fuseIdle()
        if pr is not None:
            self.__m_suppress = pr['payload']['widget']  # type: QWidget | None
            self._show(pr['payload'], 'cold')

    def _cancelPress(self):
        """
        :return:
        """
        if self.__m_press is None:
            return
        self.__m_pressTimer.stop()
        self.__m_press = None  # type: dict | None
        self._fuseIdle()

    # ---------- Helpers: fuse ----------
    def _fuseStart(self, c, ms):
        """
        data-fuse='arming': scale 0 -> 1 linear over ms, opacity 1 in 80 ms.
        :param c: dict
        :param ms: int
        :return:
        """
        if not self._opt(c, 'showFuse'):
            return
        w = c['widget']  # type: QWidget
        host = w.window()  # type: QWidget
        if self.__m_fuse is None or self.__m_fuse.parentWidget() is not host:
            self.__m_fuse = FuseBar(host)  # type: FuseBar | None
        tl = w.mapTo(host, QPoint(0, 0))  # type: QPoint
        side = c['side']  # type: int
        if horizontal(side):
            y = tl.y() - 4 if side == 0 else tl.y() + w.height() + 4 - 2  # type: int
            self.__m_fuse.setGeometry(tl.x() + 4, y, max(1, w.width() - 8), 2)
        else:
            x = tl.x() - 4 if side == 2 else tl.x() + w.width() + 4 - 2  # type: int
            self.__m_fuse.setGeometry(x, tl.y() + 4, 2, max(1, w.height() - 8))
        self.__m_fuseFor = c  # type: dict | None
        now = self._now()  # type: float
        self.__m_fuseScale.jump(0.0)
        self.__m_fuseScale.tweenTo(1.0, now, ms / 1000.0)
        self.__m_fuseO.tweenTo(1.0, now, 0.08, self.__m_easeOut)
        self.__m_fuse.show()
        self.__m_fuse.raise_()
        self.__m_motion.kick()

    def _fuseIdle(self):
        """
        data-fuse='idle': scale and opacity back to 0 in 125 ms.
        :return:
        """
        if self.__m_fuseFor is None:
            return
        now = self._now()  # type: float
        self.__m_fuseScale.tweenTo(0.0, now, 0.125, self.__m_easeOut)
        self.__m_fuseO.tweenTo(0.0, now, 0.125, self.__m_easeOut)
        self.__m_motion.kick()

    # ---------- Helpers: frame / window ----------
    def _watch(self, widget):
        """
        Follow the open trigger's window (the source's scroll / resize listeners).
        :param widget: QWidget | None
        :return:
        """
        win = widget.window() if widget is not None else None
        if self.__m_watched is not None and self.__m_watched is not win:
            try:
                self.__m_watched.removeEventFilter(self)
            except RuntimeError:
                pass
        if win is not None and win is not self.__m_watched:
            win.installEventFilter(self)
        self.__m_watched = win  # type: QWidget | None

    def _follow(self):
        """
        :return:
        """
        c = self.__m_current  # type: dict | None
        if c is None:
            return
        tx, ty = self._anchor(c)
        self.__m_ax.jump(tx)
        self.__m_ay.jump(ty)
        self._place()
        self.update()

    def _place(self):
        """
        Size / move the window around the (animated) box.
        :return:
        """
        c = self.__m_current  # type: dict | None
        if c is None:
            return
        w, h = self.__m_w.get(), self.__m_h.get()
        X, Y = self._layout(self.__m_ax.get(), self.__m_ay.get(), w, h, c['side'])
        self.__m_box = (X, Y)  # type: tuple
        self.__m_win = QPoint(int(X) - PAD, int(Y) - PAD)  # type: QPoint
        self.setGeometry(QRect(self.__m_win, QSize(int(w) + 2 * PAD + 2, int(h) + 2 * PAD + 2)))

    def _frame(self, now, dt):
        """
        Lean from the anchor's animation velocity, fuse, layers, window placement.
        :param now: float | int
        :param dt: float | int
        :return: bool
        """
        busy = False  # type: bool
        if self.__m_fuse is not None and self.__m_fuseFor is not None:
            c = self.__m_fuseFor  # type: dict
            o = self.__m_fuseO.get()  # type: float
            try:
                self.__m_fuse.setState(clamp01(self.__m_fuseScale.get()), clamp01(o), self._opt(c, 'surfaceColor'),
                                       not horizontal(c['side']))
                if o <= 0.0 and not self.__m_fuseO.isAnimating():
                    self.__m_fuse.hide()
                    self.__m_fuseFor = None  # type: dict | None
            except RuntimeError:
                self.__m_fuse = None  # type: FuseBar | None
                self.__m_fuseFor = None  # type: dict | None
        c = self.__m_current  # type: dict | None
        if c is not None:
            v = self.__m_ax.velocity if horizontal(c['side']) else self.__m_ay.velocity  # type: float
            unit = clamp(-v / FULL_LEAN_SPEED, -1.0, 1.0)  # type: float
            if abs(unit - self.__m_leanMv.target) > 1e-4 or self.__m_leanMv.isAnimating():
                self.__m_leanMv.physicsTo(unit, now, *LEAN_SPRING)
            self._place()
        for L in list(self.__m_layers):
            if L['exiting'] and not L['o'].isAnimating():
                self.__m_motion.remove(L['o'], L['off'], L['blur'])
                self.__m_layers.remove(L)
        return busy

    # ---------- Public API ----------
    def attach(self, widget, content, shortcut='', **options):
        """
        Make widget a trigger of this group.
        :param widget: QWidget
        :param content: (str | unicode | QString) tooltip text.
        :param shortcut: (str | unicode | QString) optional keycap, e.g. u'\u2318B'.
        :param options: per-trigger overrides: side, delay, warmWindow, surfaceColor, inkColor, size, radius, gap,
                        arrow, popDuration, popScale, popBlur, showFuse, longPress, disabled.
        :return:
        """
        for k in ('surfaceColor', 'inkColor'):
            if k in options and options[k] is not None and not isinstance(options[k], QColor):
                options[k] = QColor(options[k])
        key = id(widget)  # type: int
        known = key in self.__m_triggers  # type: bool
        self.__m_triggers[key] = dict(widget=widget, content=u'{}'.format(content), shortcut=u'{}'.format(shortcut or ''),
                                      options=options)
        widget.setAccessibleDescription(u'{}'.format(content))
        if not known:
            widget.installEventFilter(self)
            widget.destroyed.connect(partial(self._forget, key))

    def detach(self, widget):
        """
        :param widget: QWidget
        :return:
        """
        key = id(widget)  # type: int
        if key in self.__m_triggers:
            widget.removeEventFilter(self)
            if self.__m_current is not None and self.__m_current['id'] == key:
                self._beginClose(True)
            del self.__m_triggers[key]

    def _forget(self, key, *args):
        """
        A trigger was destroyed.
        :param key: int
        :param args: any
        :return:
        """
        try:
            self.isVisible()
        except RuntimeError:
            return
        self.__m_triggers.pop(key, None)
        if self.__m_arming is not None and self.__m_arming['payload']['id'] == key:
            self._disarm()
        if self.__m_current is not None and self.__m_current['id'] == key:
            self.__m_current = None  # type: dict | None
            self.__m_state = 'closed'  # type: str
            self._clearLayers()
            self.__m_watched = None  # type: QWidget | None
            self.hide()

    def setContent(self, widget, content, shortcut=None):
        """
        Change a trigger's label (and keycap) - live if it is showing.
        :param widget: QWidget
        :param content: str | unicode | QString
        :param shortcut: (str | None) None keeps the current one.
        :return:
        """
        t = self.__m_triggers.get(id(widget))  # type: dict | None
        if t is None:
            return
        t['content'] = u'{}'.format(content)
        if shortcut is not None:
            t['shortcut'] = u'{}'.format(shortcut)
        widget.setAccessibleDescription(t['content'])
        c = self.__m_current  # type: dict | None
        if c is not None and c['id'] == id(widget) and self.__m_state == 'open':
            self._show(self._payload(widget), 'instant' if self.__m_instant else 'warm')

    def isWarm(self):
        """
        :return: bool
        """
        return self._isWarm()

    @pyqtSlot()
    def reset(self):
        """
        The group ref's reset(): close at once and cool down.
        :return:
        """
        if self.__m_current is not None:
            self._hideFor(self.__m_current['widget'], True)
        self.__m_warmUntil = -1e9  # type: float
        self.__m_warmTimer.stop()
        self._notify()

    @staticmethod
    def toolIcon(name, color, size=20, strokeWidth=None):
        """
        A bundled Hugeicons glyph as a QIcon (used by the demo toolbar).
        :param name: (str | unicode | QString) key of ICONS.
        :param color: QColor | str
        :param size: int
        :param strokeWidth: float | None
        :return: QIcon
        """
        pm = QPixmap(size * 2, size * 2)  # type: QPixmap
        pm.setDevicePixelRatio(2.0)
        pm.fill(Qt.transparent)
        p = QPainter(pm)  # type: QPainter
        p.setRenderHint(QPainter.Antialiasing, True)
        drawIcon(p, QRectF(0, 0, size, size), name, QColor(color), strokeWidth)
        p.end()
        return QIcon(pm)

    # ---------- Qt overrides ----------
    def eventFilter(self, obj, event):
        """
        Trigger events, outside presses and window moves.
        :param obj: QObject
        :param event: QEvent
        :return: bool
        """
        t = event.type()  # type: int
        rec = self.__m_triggers.get(id(obj)) if isinstance(obj, QWidget) else None  # type: dict | None
        if rec is not None and rec['widget'] is obj:
            usable = obj.isEnabled() and not rec['options'].get('disabled')  # type: bool
            if not usable:
                if t in (QEvent.EnabledChange, QEvent.Enter, QEvent.FocusIn):
                    self._cancelPress()
                    self._hideFor(obj, True)
                return super(WarmTooltipWidget, self).eventFilter(obj, event)
            if t == QEvent.Enter:
                if not (QApplication.mouseButtons() & Qt.LeftButton):
                    self._arm(obj)
            elif t == QEvent.Leave:
                self._hideFor(obj, False)
            elif t == QEvent.MouseButtonPress and event.button() == Qt.LeftButton:
                if event.source() == Qt.MouseEventNotSynthesized:
                    self._hideFor(obj, False)
                else:
                    c = self._payload(obj)  # type: dict
                    self.__m_press = dict(payload=c, x=event.globalPos().x(), y=event.globalPos().y())  # type: dict | None
                    ms = int(self._opt(c, 'longPress'))  # type: int
                    self.__m_pressTimer.start(ms)
                    self._fuseStart(c, ms)
            elif t == QEvent.MouseMove and self.__m_press is not None:
                if hypot(event.globalPos().x() - self.__m_press['x'], event.globalPos().y() - self.__m_press['y']) > HOLD_SLOP:
                    self._cancelPress()
            elif t == QEvent.MouseButtonRelease:
                self._cancelPress()
                if self.__m_suppress is obj:
                    self.__m_suppress = None  # type: QWidget | None
                    return True
            elif t == QEvent.ContextMenu and self.__m_press is not None:
                return True
            elif t == QEvent.FocusIn and event.reason() in (Qt.TabFocusReason, Qt.BacktabFocusReason,
                                                             Qt.ShortcutFocusReason):
                self._show(self._payload(obj), 'instant')
            elif t in (QEvent.FocusOut, QEvent.Hide):
                self._hideFor(obj, True)
            elif t == QEvent.KeyPress and event.key() == Qt.Key_Escape:
                self._hideFor(obj, True)
            return super(WarmTooltipWidget, self).eventFilter(obj, event)
        if obj is self.__m_watched and t in (QEvent.Move, QEvent.Resize) and self.__m_current is not None:
            self._follow()
        elif t == QEvent.MouseButtonPress and self.__m_current is not None and self.__m_state == 'open':
            w = self.__m_current['widget']  # type: QWidget
            try:
                inside = QRect(w.mapToGlobal(QPoint(0, 0)), w.size()).contains(event.globalPos())  # type: bool
            except (RuntimeError, AttributeError):
                inside = False
            if not inside:
                self._hideFor(w, False)
        return super(WarmTooltipWidget, self).eventFilter(obj, event)

    # ---------- Painting ----------
    def _paintLayer(self, p, L, box):
        """
        One label layer (text + keycap), centred in the box, offset across / along the travel.
        :param p: QPainter
        :param L: dict
        :param box: QRectF
        :return:
        """
        c = L['payload']  # type: dict
        tf, kf = self._fonts(c)
        total, th, tw, kw = self._textSize(c)
        off = L['off'].get()  # type: float
        x0 = box.center().x() - total / 2.0 + (0.0 if L['across'] else off)  # type: float
        cy = box.center().y() + (off if L['across'] else 0.0)  # type: float
        ink = self._opt(c, 'inkColor')  # type: QColor
        p.setFont(tf)
        p.setPen(ink)
        lh = c['font'] * 1.2  # type: float
        p.drawText(QRectF(x0, cy - lh / 2.0, tw + 4, lh), Qt.AlignLeft | Qt.AlignVCenter, c['content'])
        if c['shortcut']:
            ks = c['font'] * 0.86  # type: float
            kh = 1.55 * ks  # type: float
            kr = QRectF(x0 + tw + 7, cy - kh / 2.0, kw, kh)  # type: QRectF
            kp = QPainterPath()  # type: QPainterPath
            kp.addRoundedRect(kr, 0.4 * ks, 0.4 * ks)
            p.fillPath(kp, withAlpha(ink, 0.09))
            edge = QPainterPath()  # type: QPainterPath
            edge.addRoundedRect(kr, 0.4 * ks, 0.4 * ks)
            inner = QPainterPath()  # type: QPainterPath
            inner.addRoundedRect(kr.adjusted(0, 0, 0, -1), 0.4 * ks, 0.4 * ks)
            p.fillPath(edge.subtracted(inner), withAlpha(ink, 0.12))
            p.setFont(kf)
            p.setPen(withAlpha(ink, 0.72))
            p.drawText(kr, Qt.AlignCenter, c['shortcut'])

    def paintEvent(self, event):
        """
        Render the box (shadow, surface, arrow, label layers) to an image, blur it for the pop, then draw it
        with the pop / rise / lean transform.
        :param event: QPaintEvent
        :return:
        """
        c = self.__m_current  # type: dict | None
        if c is None:
            return
        dpr = self.devicePixelRatioF()  # type: float
        w, h = self.__m_w.get(), self.__m_h.get()
        X, Y = self.__m_box
        side = c['side']  # type: int
        r = float(self._opt(c, 'radius'))  # type: float
        surface = self._opt(c, 'surfaceColor')  # type: QColor
        pr = clamp01(self.__m_presence.get())  # type: float
        if pr <= 0.0:
            return
        W, H = int((w + 2 * PAD) * dpr) + 1, int((h + 2 * PAD) * dpr) + 1
        img = QImage(W, H, QImage.Format_ARGB32_Premultiplied)  # type: QImage
        img.setDevicePixelRatio(dpr)
        img.fill(Qt.transparent)
        ip = QPainter(img)  # type: QPainter
        ip.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing | QPainter.SmoothPixmapTransform, True)
        key = (int(w), int(h), int(r), dpr)  # type: tuple
        if self.__m_shadow is None or self.__m_shadow[0] != key:
            self.__m_shadow = (key, shadowImage(int(w), int(h), r, dpr))
        ip.drawImage(QPointF(0, 0), self.__m_shadow[1])
        box = QRectF(PAD, PAD, w, h)  # type: QRectF
        path = QPainterPath()  # type: QPainterPath
        path.addRoundedRect(box, r, r)
        if self._opt(c, 'arrow'):
            ax, ay = self.__m_ax.get() - X + PAD, self.__m_ay.get() - Y + PAD
            if horizontal(side):
                cx = PAD + clamp(ax - PAD, 10.0, max(10.0, w - 10.0))  # type: float
                cy = box.bottom() - 1 if side == 0 else box.top() + 1  # type: float
            else:
                cy = PAD + clamp(ay - PAD, 10.0, max(10.0, h - 10.0))
                cx = box.right() - 1 if side == 2 else box.left() + 1
            diamond = QPainterPath()  # type: QPainterPath
            diamond.addRoundedRect(QRectF(-4, -4, 8, 8), 2, 2)
            t = QTransform()  # type: QTransform
            t.translate(cx, cy)
            t.rotate(45)
            path = path.united(t.map(diamond))
        ip.fillPath(path, surface)
        for L in self.__m_layers:
            o = clamp01(L['o'].get())  # type: float
            if o <= 0.0:
                continue
            b = 0.0 if self.__m_reduce else L['blur'].get()  # type: float
            if b > 0.25:
                li = QImage(W, H, QImage.Format_ARGB32_Premultiplied)  # type: QImage
                li.setDevicePixelRatio(dpr)
                li.fill(Qt.transparent)
                lp = QPainter(li)  # type: QPainter
                lp.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing, True)
                self._paintLayer(lp, L, box)
                lp.end()
                ip.setOpacity(o)
                ip.drawImage(QPointF(0, 0), blurImage(li, b * dpr))
            else:
                ip.setOpacity(o)
                self._paintLayer(ip, L, box)
        ip.end()
        pb = 0.0 if self.__m_reduce else float(self._opt(c, 'popBlur')) * (1.0 - pr)  # type: float
        if pb > 0.25:
            img = blurImage(img, pb * dpr)
        p = QPainter(self)  # type: QPainter
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform, True)
        p.setOpacity(pr)
        ox, oy = X - self.__m_win.x(), Y - self.__m_win.y()
        if not self.__m_reduce:
            ps = float(self._opt(c, 'popScale'))  # type: float
            sc = ps + (1.0 - ps) * pr  # type: float
            rise = (1.0 - pr) * RISE * SIGN[side] * (-1 if side == 2 else 1)  # type: float
            rot = self.__m_leanMv.get() * self.__m_lean * SIGN[side]  # type: float
            origin = {0: QPointF(ox + w / 2.0, oy + h), 1: QPointF(ox + w / 2.0, oy),
                      2: QPointF(ox + w, oy + h / 2.0), 3: QPointF(ox, oy + h / 2.0)}[side]
            p.translate(0.0 if horizontal(side) else rise, rise if horizontal(side) else 0.0)
            p.translate(origin)
            p.scale(sc, sc)
            p.rotate(rot)
            p.translate(-origin)
        p.drawImage(QRectF(ox - PAD, oy - PAD, w + 2 * PAD, h + 2 * PAD), img)
        p.end()

    # ---------- Options ----------
    def getDelay(self):
        """
        :return: int
        """
        return self.__m_delay

    @pyqtSlot(int)
    def setDelay(self, delay):
        """
        :param delay: int
        :return:
        """
        delay = max(0, int(delay))  # type: int
        if delay == self.__m_delay:
            return
        self.__m_delay = delay  # type: int
        self.update()

    def getWarmWindow(self):
        """
        :return: int
        """
        return self.__m_warmWindow

    @pyqtSlot(int)
    def setWarmWindow(self, warmWindow):
        """
        :param warmWindow: int
        :return:
        """
        warmWindow = max(0, int(warmWindow))  # type: int
        if warmWindow == self.__m_warmWindow:
            return
        self.__m_warmWindow = warmWindow  # type: int
        self.update()

    def getTravel(self):
        """
        :return: int
        """
        return self.__m_travel

    @pyqtSlot(int)
    def setTravel(self, travel):
        """
        :param travel: int
        :return:
        """
        travel = max(0, int(travel))  # type: int
        if travel == self.__m_travel:
            return
        self.__m_travel = travel  # type: int
        self.update()

    def getLean(self):
        """
        :return: float | int
        """
        return self.__m_lean

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setLean(self, lean):
        """
        :param lean: float | int
        :return:
        """
        lean = float(lean)  # type: float
        if lean == self.__m_lean:
            return
        self.__m_lean = lean  # type: float
        self.update()

    def getSide(self):
        """
        :return: WarmTooltipWidget.Side
        """
        return self.__m_side

    @pyqtSlot(Side)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setSide(self, side):
        """
        :param side: Side | int | str
        :return:
        """
        side = self._toSide(side)  # type: Side
        if side == self.__m_side:
            return
        self.__m_side = side  # type: Side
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

    def getInkColor(self):
        """
        :return: QColor
        """
        return self.__m_inkColor

    @pyqtSlot(QColor)
    @pyqtSlot(Qt.GlobalColor)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setInkColor(self, inkColor):
        """
        :param inkColor: QColor | Qt.GlobalColor | int | str | QString
        :return:
        """
        inkColor = inkColor if isinstance(inkColor, QColor) else QColor(inkColor)  # type: QColor
        if inkColor == self.__m_inkColor:
            return
        self.__m_inkColor = inkColor  # type: QColor
        self.update()

    def getTipSize(self):
        """
        :return: WarmTooltipWidget.Size
        """
        return self.__m_size

    @pyqtSlot(Size)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setTipSize(self, size):
        """
        :param size: Size | int | str
        :return:
        """
        size = self._toSize(size)  # type: Size
        if size == self.__m_size:
            return
        self.__m_size = size  # type: Size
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

    def getGap(self):
        """
        :return: float | int
        """
        return self.__m_gap

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setGap(self, gap):
        """
        :param gap: float | int
        :return:
        """
        gap = float(gap)  # type: float
        if gap == self.__m_gap:
            return
        self.__m_gap = gap  # type: float
        self.update()

    def isArrow(self):
        """
        :return: bool
        """
        return self.__m_arrow

    @pyqtSlot(bool)
    @pyqtSlot(int)
    def setArrow(self, arrow):
        """
        :param arrow: bool
        :return:
        """
        arrow = bool(arrow)  # type: bool
        if arrow == self.__m_arrow:
            return
        self.__m_arrow = arrow  # type: bool
        self.update()

    def getPopDuration(self):
        """
        :return: int
        """
        return self.__m_popDuration

    @pyqtSlot(int)
    def setPopDuration(self, popDuration):
        """
        :param popDuration: int
        :return:
        """
        popDuration = max(0, int(popDuration))  # type: int
        if popDuration == self.__m_popDuration:
            return
        self.__m_popDuration = popDuration  # type: int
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

    def getPopBlur(self):
        """
        :return: float | int
        """
        return self.__m_popBlur

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setPopBlur(self, popBlur):
        """
        :param popBlur: float | int
        :return:
        """
        popBlur = float(popBlur)  # type: float
        if popBlur == self.__m_popBlur:
            return
        self.__m_popBlur = popBlur  # type: float
        self.update()

    def isShowFuse(self):
        """
        :return: bool
        """
        return self.__m_showFuse

    @pyqtSlot(bool)
    @pyqtSlot(int)
    def setShowFuse(self, showFuse):
        """
        :param showFuse: bool
        :return:
        """
        showFuse = bool(showFuse)  # type: bool
        if showFuse == self.__m_showFuse:
            return
        self.__m_showFuse = showFuse  # type: bool
        self.update()

    def getLongPress(self):
        """
        :return: int
        """
        return self.__m_longPress

    @pyqtSlot(int)
    def setLongPress(self, longPress):
        """
        :param longPress: int
        :return:
        """
        longPress = max(50, int(longPress))  # type: int
        if longPress == self.__m_longPress:
            return
        self.__m_longPress = longPress  # type: int
        self.update()

    # ---------- Properties ----------
    Q_ENUMS(Side)
    Q_ENUMS(Size)
    delay = pyqtProperty(int, fget=getDelay, fset=setDelay)  # type: pyqtProperty
    warmWindow = pyqtProperty(int, fget=getWarmWindow, fset=setWarmWindow)  # type: pyqtProperty
    travel = pyqtProperty(int, fget=getTravel, fset=setTravel)  # type: pyqtProperty
    lean = pyqtProperty(float, fget=getLean, fset=setLean)  # type: pyqtProperty
    side = pyqtProperty(Side, fget=getSide, fset=setSide)  # type: pyqtProperty
    surfaceColor = pyqtProperty(QColor, fget=getSurfaceColor, fset=setSurfaceColor)  # type: pyqtProperty
    inkColor = pyqtProperty(QColor, fget=getInkColor, fset=setInkColor)  # type: pyqtProperty
    tipSize = pyqtProperty(Size, fget=getTipSize, fset=setTipSize)  # type: pyqtProperty
    radius = pyqtProperty(int, fget=getRadius, fset=setRadius)  # type: pyqtProperty
    gap = pyqtProperty(float, fget=getGap, fset=setGap)  # type: pyqtProperty
    arrow = pyqtProperty(bool, fget=isArrow, fset=setArrow)  # type: pyqtProperty
    popDuration = pyqtProperty(int, fget=getPopDuration, fset=setPopDuration)  # type: pyqtProperty
    popScale = pyqtProperty(float, fget=getPopScale, fset=setPopScale)  # type: pyqtProperty
    popBlur = pyqtProperty(float, fget=getPopBlur, fset=setPopBlur)  # type: pyqtProperty
    showFuse = pyqtProperty(bool, fget=isShowFuse, fset=setShowFuse)  # type: pyqtProperty
    longPress = pyqtProperty(int, fget=getLongPress, fset=setLongPress)  # type: pyqtProperty
