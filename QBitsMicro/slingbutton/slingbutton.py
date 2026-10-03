# -*- coding: utf-8 -*-
"""
SlingButtonWidget: a slingshot send button, ported from React Bits "SlingButton" (Micro).
- Drag the pad away from its well: elastic bands stretch from the well to the pad (rubber-banded pull,
  maxPull), an arc on the well fills as you near armAt, and the arrow turns to face the launch direction.
- Release while armed to fire: the pad springs back past the center (launchSpeed, recoil bounce) and a
  burst of particles flies out opposite the pull. Release early and it just springs home.
- A plain click (tapSends) or Enter sends too; Escape cancels a pull.
"""
from ManyQt.QtCore import Qt, QRectF, QPointF, QSize, QTimer, pyqtSignal, pyqtSlot, pyqtProperty, Q_ENUMS, QByteArray, \
    QEasingCurve, QElapsedTimer
from ManyQt.QtGui import QPainter, QColor, QPen, QPainterPath, QIcon
from ManyQt.QtSvg import QSvgRenderer
from ManyQt.QtWidgets import QWidget
from math import atan2, acos, cos, sin, hypot, pi, degrees, sqrt, exp
from random import random
from enum import IntEnum
from os import environ

GAP = 4.0  # type: float
SLOP = 4.0  # type: float
FINGER_MAX = 3000.0  # type: float
HAND_MAX = 6000.0  # type: float
CANCEL = 0.5  # type: float
POWER_CAP = 1.5  # type: float
DOT_MS = 300.0  # type: float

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
    "ArrowUp02Icon": [["path", {"d": "M12 5.5V19", "stroke": "currentColor", "strokeLinecap": "round", "strokeLinejoin": "round", "strokeWidth": "1.5"}],
    ["path", {"d": "M18 11C18 11 13.5811 5.00001 12 5C10.4188 4.99999 6 11 6 11", "stroke": "currentColor", "strokeLinecap": "round", "strokeLinejoin": "round", "strokeWidth": "1.5"}]]}  # type: dict
_ICON_CACHE = {}  # type: dict


def rubberband(o, dim, c=0.55):
    """
    :param o: float | int
    :param dim: float | int
    :param c: float | int
    :return: float | int
    """
    return o * dim * c / (dim + c * abs(o))


class SlingButtonWidget(QWidget):
    """
    SlingButtonWidget class.
    """

    class Axis(IntEnum):
        """
        Axis enumeration class.
        """
        Any = 0  # type: int
        Horizontal = 1  # type: int
        Vertical = 2  # type: int

    Any = Axis.Any  # type: int
    Horizontal = Axis.Horizontal  # type: int
    Vertical = Axis.Vertical  # type: int

    sent = pyqtSignal()  # type: pyqtSignal

    def __init__(self, *args, **kwargs):
        """
        :param icon: (any) QIcon replacing the arrow (React children).
        :param padColor: QColor | Qt.GlobalColor | int | str | QString
        :param iconColor: QColor | Qt.GlobalColor | int | str | QString
        :param accentColor: QColor | Qt.GlobalColor | int | str | QString
        :param wellColor: QColor | Qt.GlobalColor | int | str | QString
        :param bandColor: QColor | Qt.GlobalColor | int | str | QString
        :param size: int
        :param strokeWidth: float | int
        :param armAt: (float | int) px of pull that arms it.
        :param maxPull: float | int
        :param launchSpeed: float | int
        :param recoil: float | int
        :param flight: (float | int) px the burst travels.
        :param particles: int
        :param spread: (float | int) degrees.
        :param axis: Axis | int | str
        :param tapSends: bool
        :param disabled: bool
        :param ariaLabel: str | unicode | QString
        :param sent: callable | None (alias: onSend)
        :param args: any
        :param kwargs: any
        """
        icon = kwargs.pop('icon', None)  # type: any
        padColor = kwargs.pop('padColor', '#f5f5f5')  # type: QColor
        iconColor = kwargs.pop('iconColor', '#18181b')  # type: QColor
        accentColor = kwargs.pop('accentColor', '#f5f5f5')  # type: QColor
        wellColor = kwargs.pop('wellColor', '#27272a')  # type: QColor
        bandColor = kwargs.pop('bandColor', '#52525b')  # type: QColor
        size = kwargs.pop('size', 56)  # type: int
        strokeWidth = kwargs.pop('strokeWidth', 3)  # type: float
        armAt = kwargs.pop('armAt', 48)  # type: float
        maxPull = kwargs.pop('maxPull', 160)  # type: float
        launchSpeed = kwargs.pop('launchSpeed', 2600)  # type: float
        recoil = kwargs.pop('recoil', 0.2)  # type: float
        flight = kwargs.pop('flight', 120)  # type: float
        particles = kwargs.pop('particles', 14)  # type: int
        spread = kwargs.pop('spread', 60)  # type: float
        axis = kwargs.pop('axis', 'any')  # type: Axis
        tapSends = kwargs.pop('tapSends', True)  # type: bool
        disabled = kwargs.pop('disabled', False)  # type: bool
        ariaLabel = kwargs.pop('ariaLabel', 'Send')  # type: str
        sent = kwargs.pop('sent', kwargs.pop('onSend', None))  # type: callable | None
        super(SlingButtonWidget, self).__init__(*args, **kwargs)
        # Options.
        self.__m_icon = icon  # type: any
        self.__m_padColor = padColor if isinstance(padColor, QColor) else QColor(padColor)  # type: QColor
        self.__m_iconColor = iconColor if isinstance(iconColor, QColor) else QColor(iconColor)  # type: QColor
        self.__m_accentColor = accentColor if isinstance(accentColor, QColor) else QColor(accentColor)  # type: QColor
        self.__m_wellColor = wellColor if isinstance(wellColor, QColor) else QColor(wellColor)  # type: QColor
        self.__m_bandColor = bandColor if isinstance(bandColor, QColor) else QColor(bandColor)  # type: QColor
        self.__m_size = max(16, int(size))  # type: int
        self.__m_strokeWidth = float(strokeWidth)  # type: float
        self.__m_armAt = float(armAt)  # type: float
        self.__m_maxPull = max(10.0, float(maxPull))  # type: float
        self.__m_launchSpeed = float(launchSpeed)  # type: float
        self.__m_recoil = float(recoil)  # type: float
        self.__m_flight = float(flight)  # type: float
        self.__m_particles = max(0, int(particles))  # type: int
        self.__m_spread = float(spread)  # type: float
        self.__m_axis = self._toAxis(axis)  # type: Axis
        self.__m_tapSends = bool(tapSends)  # type: bool
        self.__m_ariaLabel = '' if ariaLabel is None else u'{}'.format(ariaLabel)  # type: str
        if callable(sent):
            self.sent.connect(sent)
        self.__m_reduce = prefersReducedMotionEnv()  # type: bool
        self.__m_easeOut = bezierEasing(0.23, 1.0, 0.32, 1.0)  # type: QEasingCurve
        self.__m_ease = bezierEasing(0.25, 0.1, 0.25, 1.0)  # type: QEasingCurve
        self.__m_motion = MotionClock(self, self._frame)  # type: MotionClock
        self.__m_px = self.__m_motion.add(MotionValue(0.0))  # type: MotionValue
        self.__m_py = self.__m_motion.add(MotionValue(0.0))  # type: MotionValue
        self.__m_face = self.__m_motion.add(MotionValue(1.0))  # type: MotionValue
        self.__m_iconRot = self.__m_motion.add(MotionValue(0.0))  # type: MotionValue
        self.__m_bandW = self.__m_motion.add(MotionValue(1.0))  # type: MotionValue
        self.__m_sentMv = self.__m_motion.add(MotionValue(0.0))  # type: MotionValue
        self.__m_fxFade = self.__m_motion.add(MotionValue(1.0))  # type: MotionValue
        self.__m_dir = (0.0, -1.0)  # type: tuple
        self.__m_grip = None  # type: dict | None
        self.__m_armed = False  # type: bool
        self.__m_hovered = False  # type: bool
        self.__m_power = 0.0  # type: float
        self.__m_dotPending = False  # type: bool
        self.__m_dots = []  # type: list
        self.__m_dotTimer = QTimer(self)  # type: QTimer
        self.__m_dotTimer.setSingleShot(True)
        self.__m_dotTimer.timeout.connect(self._launchDots)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMouseTracking(True)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAccessibleName(self.__m_ariaLabel)
        self.setDisabled(bool(disabled))

    @staticmethod
    def _toAxis(value):
        """
        :param value: Axis | int | str
        :return: SlingButtonWidget.Axis
        """
        if hasattr(value, 'encode'):
            return {'any': SlingButtonWidget.Axis.Any, 'horizontal': SlingButtonWidget.Axis.Horizontal, 'vertical': SlingButtonWidget.Axis.Vertical}.get(value.strip().lower(), SlingButtonWidget.Axis.Any)
        return SlingButtonWidget.Axis(int(value))

    # ---------- Helpers ----------
    def _geo(self):
        """
        :return: (tuple) wellR, padR, ARM, R
        """
        s, st = float(self.__m_size), self.__m_strokeWidth
        R = self.__m_maxPull  # type: float
        return s / 2.0 + GAP + st, s / 2.0 - st / 2.0, min(self.__m_armAt, 0.8 * R), R

    def _center(self):
        """
        :return: QPointF
        """
        return QPointF(self.width() / 2.0, self.height() / 2.0)

    def _reset(self):
        """
        :return:
        """
        if hasattr(self, '_SlingButtonWidget__m_px'):
            self.__m_px.jump(0.0)
            self.__m_py.jump(0.0)
            self.update()

    def _setFace(self):
        """
        :return:
        """
        if self.__m_reduce:
            self.__m_face.jump(1.0)
            return
        t = 1.04 if self.__m_armed else 0.97 if self.__m_grip is not None else (1.02 if self.__m_hovered else 1.0)
        self.__m_face.tweenTo(t, self.__m_motion.now(), 0.16, self.__m_easeOut)
        self.__m_bandW.tweenTo(1.5 if self.__m_armed else 1.0, self.__m_motion.now(), 0.16, self.__m_easeOut)
        self.__m_motion.kick()

    def _relaxIcon(self):
        """
        :return:
        """
        if self.__m_reduce:
            self.__m_iconRot.jump(0.0)
        else:
            self.__m_iconRot.tweenTo(0.0, self.__m_motion.now(), 0.36, self.__m_easeOut)

    def _launchDots(self):
        """
        Particle burst opposite the pull.
        :return:
        """
        self.__m_dotPending = False  # type: bool
        self.__m_dotTimer.stop()
        ux, uy = self.__m_dir
        self._relaxIcon()
        base = atan2(-uy, -ux)  # type: float
        cone = self.__m_spread * pi / 180.0  # type: float
        push = 0.85 + 0.35 * self.__m_power  # type: float
        wellR = self._geo()[0]  # type: float
        now = self.__m_motion.now()  # type: float
        fl = self.__m_flight  # type: float
        for i in range(self.__m_particles):
            lead = i == 0  # type: bool
            a = base + (0.0 if lead else (random() + random() - 1) * (cone / 2))  # type: float
            cx, cy = cos(a), sin(a)
            reach = (fl if lead else fl * (0.3 + random())) * push  # type: float
            drift = 0.0 if lead else (random() - 0.5) * fl * 0.4  # type: float
            scale = 1.0 if lead else 0.3 + random() * 0.6  # type: float
            shrink = 0.6 if lead else scale * (0.2 + random() * 0.4)  # type: float
            dur = DOT_MS if lead else DOT_MS * (0.7 + random())  # type: float
            delay = 0.0 if lead else random() * 70  # type: float
            to = wellR + reach  # type: float
            self.__m_dots.append(dict(x0=cx * wellR, y0=cy * wellR, x1=cx * to - cy * drift, y1=cy * to + cx * drift,
                                      s0=scale, s1=shrink, start=now + delay / 1000.0, dur=dur / 1000.0))
        self.__m_motion.kick()

    def _frame(self, now, dt):
        """
        Dots, the delayed-launch check and paint.
        :param now: float | int
        :param dt: float | int
        :return: bool
        """
        self.__m_dots = [d for d in self.__m_dots if now < d['start'] + d['dur']]
        ux, uy = self.__m_dir
        proj = self.__m_px.get() * ux + self.__m_py.get() * uy  # type: float
        if self.__m_dotPending and proj <= self.__m_size / 4.0:
            self._launchDots()
        return bool(self.__m_dots) or self.__m_dotPending

    def _settle(self, vx, vy):
        """
        :param vx: float | int
        :param vy: float | int
        :return:
        """
        now = self.__m_motion.now()  # type: float
        if self.__m_reduce:
            self.__m_fxFade.jump(1.0)
            self.__m_fxFade.tweenTo(0.0, now, 0.2, self.__m_ease,
                                    onDone=lambda: (self.__m_px.jump(0), self.__m_py.jump(0), self.__m_fxFade.jump(1.0)))
        else:
            self.__m_px.springTo(0.0, now, 0.4, self.__m_recoil, velocity=vx)
            self.__m_py.springTo(0.0, now, 0.4, self.__m_recoil, velocity=vy)
        self.__m_motion.kick()

    def _onPad(self, pos):
        """
        :param pos: QPointF
        :return: bool
        """
        c = self._center()  # type: QPointF
        return hypot(pos.x() - c.x() - self.__m_px.get(), pos.y() - c.y() - self.__m_py.get()) <= self.__m_size / 2.0 + 6

    def _release(self, cancelled):
        """
        :param cancelled: bool
        :return:
        """
        g = self.__m_grip  # type: dict | None
        if g is None:
            return
        self.__m_grip = None  # type: dict | None
        wellR, padR, ARM, R = self._geo()
        x, y = self.__m_px.get(), self.__m_py.get()
        p = hypot(x, y) / ARM  # type: float
        ux, uy = self.__m_dir
        vx = vy = 0.0
        if not cancelled and len(g['hist']) > 1:
            a, b = g['hist'][0], g['hist'][-1]
            dt = b[2] - a[2]  # type: float
            if dt > 0 and self.__m_motion.now() - b[2] < 0.05:
                vx, vy = (b[0] - a[0]) / dt, (b[1] - a[1]) / dt
        fm = hypot(vx, vy)  # type: float
        if fm > FINGER_MAX:
            vx, vy = vx * FINGER_MAX / fm, vy * FINGER_MAX / fm
        if not g['moved']:
            self._relaxIcon()
            if self.__m_tapSends and not cancelled:
                self._send()
        else:
            fire = self.__m_armed and not cancelled  # type: bool
            launch = self.__m_launchSpeed * min(p, POWER_CAP) if fire else CANCEL * self.__m_launchSpeed * min(p, 1.0)
            v0x, v0y = vx - ux * launch, vy - uy * launch
            m = hypot(v0x, v0y)  # type: float
            if m > HAND_MAX:
                v0x, v0y = v0x * HAND_MAX / m, v0y * HAND_MAX / m
            if not fire:
                self._relaxIcon()
            else:
                self.sent.emit()
                if self.__m_reduce:
                    self._flash()
                else:
                    self.__m_power = clamp((min(p, POWER_CAP) - 1) / (POWER_CAP - 1), 0.0, 1.0)  # type: float
                    self.__m_dotPending = True  # type: bool
                    self.__m_dotTimer.start(150)
            self._settle(v0x, v0y)
        self.__m_armed = False  # type: bool
        self.setCursor(Qt.OpenHandCursor)
        self._setFace()

    def _send(self):
        """
        Tap / Enter send.
        :return:
        """
        self.sent.emit()
        if self.__m_reduce:
            self._flash()

    def _flash(self):
        """
        :return:
        """
        now = self.__m_motion.now()  # type: float
        self.__m_sentMv.keyframesTo([0.0, 1.0, 1.0, 0.0], now, 0.6, self.__m_ease, times=[0.0, 0.33, 0.66, 1.0])
        self.__m_motion.kick()

    # ---------- Qt overrides ----------
    def sizeHint(self):
        """
        :return: QSize
        """
        s = int(2 * (self.__m_maxPull * 0.75 + self._geo()[0] + 10))  # type: int
        return QSize(s, s)

    def minimumSizeHint(self):
        """
        :return: QSize
        """
        s = int(2 * self._geo()[0] + 20)  # type: int
        return QSize(s, s)

    def mouseMoveEvent(self, e):
        """
        :param e: QMouseEvent
        :return:
        """
        g = self.__m_grip  # type: dict | None
        if g is None:
            h = self.isEnabled() and self._onPad(e.localPos())  # type: bool
            if h != self.__m_hovered:
                self.__m_hovered = h  # type: bool
                self.setCursor(Qt.OpenHandCursor if h else Qt.ArrowCursor)
                self._setFace()
            super(SlingButtonWidget, self).mouseMoveEvent(e)
            return
        wellR, padR, ARM, R = self._geo()
        dx, dy = e.localPos().x() - g['sx'], e.localPos().y() - g['sy']
        rx, ry = g['ox'] + dx, g['oy'] + dy
        if self.__m_axis == SlingButtonWidget.Horizontal:
            ry = rubberband(ry, self.__m_size / 4.0)
        elif self.__m_axis == SlingButtonWidget.Vertical:
            rx = rubberband(rx, self.__m_size / 4.0)
        if not g['moved'] and hypot(dx, dy) > SLOP:
            g['moved'] = True
        raw = hypot(rx, ry)  # type: float
        if raw < 0.01:
            return
        d = R * raw / (R + raw)  # type: float
        ux, uy = rx / raw, ry / raw
        self.__m_dir = (ux, uy)  # type: tuple
        self.__m_px.jump(d * ux)
        self.__m_py.jump(d * uy)
        now = self.__m_motion.now()  # type: float
        g['hist'].append((d * ux, d * uy, now))
        while len(g['hist']) > 4 or now - g['hist'][0][2] > 0.08:
            g['hist'].pop(0)
        ang = degrees(atan2(-uy, -ux)) + 90.0  # type: float
        while ang > 180:
            ang -= 360
        self.__m_iconRot.jump(ang * clamp(d / 12.0, 0.0, 1.0))
        armed = d >= ARM  # type: bool
        if armed != self.__m_armed:
            self.__m_armed = armed  # type: bool
            self._setFace()
        self.__m_motion.kick()

    def leaveEvent(self, e):
        """
        :param e: QEvent
        :return:
        """
        if self.__m_hovered:
            self.__m_hovered = False  # type: bool
            self._setFace()
        super(SlingButtonWidget, self).leaveEvent(e)

    def mousePressEvent(self, e):
        """
        :param e: QMouseEvent
        :return:
        """
        if e.button() != Qt.LeftButton or self.__m_grip is not None or not self._onPad(e.localPos()):
            super(SlingButtonWidget, self).mousePressEvent(e)
            return
        self.setFocus(Qt.MouseFocusReason)
        R = self._geo()[3]  # type: float
        x, y = self.__m_px.get(), self.__m_py.get()
        self.__m_px.stop()
        self.__m_py.stop()
        dn = hypot(x, y)  # type: float
        dc = min(dn, 0.95 * R)  # type: float
        rawNow = R * dc / (R - dc) if dn > 0.5 else 0.0  # type: float
        self.__m_grip = dict(sx=e.localPos().x(), sy=e.localPos().y(), moved=False, hist=[],
                             ox=rawNow * x / dn if dn > 0.5 else 0.0, oy=rawNow * y / dn if dn > 0.5 else 0.0)
        self.setCursor(Qt.ClosedHandCursor)
        self._setFace()
        e.accept()

    def mouseReleaseEvent(self, e):
        """
        :param e: QMouseEvent
        :return:
        """
        if e.button() == Qt.LeftButton and self.__m_grip is not None:
            self._release(False)
            e.accept()
            return
        super(SlingButtonWidget, self).mouseReleaseEvent(e)

    def keyPressEvent(self, e):
        """
        :param e: QKeyEvent
        :return:
        """
        if e.key() == Qt.Key_Escape and self.__m_grip is not None:
            self._release(True)
        elif e.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space) and not e.isAutoRepeat():
            self._send()
        else:
            super(SlingButtonWidget, self).keyPressEvent(e)
            return
        e.accept()

    # ---------- Painting ----------
    def paintEvent(self, event):
        """
        :param event: QPaintEvent
        :return:
        """
        p = QPainter(self)  # type: QPainter
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform, True)
        if not self.isEnabled():
            p.setOpacity(0.5)
        wellR, padR, ARM, R = self._geo()
        c = self._center()  # type: QPointF
        x, y = self.__m_px.get(), self.__m_py.get()
        ux, uy = self.__m_dir
        proj = x * ux + y * uy  # type: float
        pr = clamp(proj / ARM, 0.0, 1.0)  # type: float
        dist = hypot(x, y)  # type: float
        st = self.__m_strokeWidth  # type: float
        p.translate(c)
        base = p.opacity()  # type: float
        fx = clamp(proj / 6.0, 0.0, 1.0) * clamp01(self.__m_fxFade.get())  # type: float
        if dist > 0.5 and fx > 0:
            a = atan2(y, x)  # type: float
            b = acos(clamp((wellR - padR) / dist, -1.0, 1.0))  # type: float
            band = QPainterPath()  # type: QPainterPath
            for t in (a + b, a - b):
                band.moveTo(wellR * cos(t), wellR * sin(t))
                band.lineTo(x + padR * cos(t), y + padR * sin(t))
            pen = QPen(self.__m_bandColor, st * self.__m_bandW.get())  # type: QPen
            pen.setCapStyle(Qt.RoundCap)
            p.setOpacity(base * fx)
            p.setPen(pen)
            p.drawPath(band)
            pen.setColor(self.__m_accentColor)
            p.setOpacity(base * fx * pr)
            p.setPen(pen)
            p.drawPath(band)
            p.setOpacity(base)
        p.setPen(Qt.NoPen)
        p.setBrush(mixColor(self.__m_accentColor, self.__m_wellColor, clamp01(self.__m_sentMv.get())))
        p.drawEllipse(QPointF(0, 0), wellR, wellR)
        if pr > 0.01:
            rot = degrees(atan2(-uy, -ux))  # type: float
            pen = QPen(self.__m_accentColor, st * self.__m_bandW.get())  # type: QPen
            pen.setCapStyle(Qt.FlatCap)
            p.setPen(pen)
            p.setBrush(Qt.NoBrush)
            span = pr * 360.0  # type: float
            p.drawArc(QRectF(-wellR, -wellR, 2 * wellR, 2 * wellR), int((-rot - span / 2.0) * 16), int(span * 16))
        p.setPen(Qt.NoPen)
        now = self.__m_motion.now()  # type: float
        dot = max(6.0, round(self.__m_size / 7.0))  # type: float
        for d in self.__m_dots:
            if now < d['start']:
                continue
            t = clamp01((now - d['start']) / d['dur'])  # type: float
            e = self.__m_easeOut.valueForProgress(t)  # type: float
            o = 1.0 if t <= 0.55 else 1.0 - (t - 0.55) / 0.45  # type: float
            s = lerp(d['s0'], d['s1'], e)  # type: float
            p.setOpacity(base * o)
            p.setBrush(self.__m_accentColor)
            p.drawEllipse(QPointF(lerp(d['x0'], d['x1'], e), lerp(d['y0'], d['y1'], e)), dot * s / 2.0, dot * s / 2.0)
        p.setOpacity(base)
        p.translate(x, y)
        sc = self.__m_face.get()  # type: float
        p.scale(sc, sc)
        r = self.__m_size / 2.0  # type: float
        p.setBrush(self.__m_padColor)
        p.drawEllipse(QPointF(0, 0), r, r)
        p.rotate(self.__m_iconRot.get())
        ic = round(self.__m_size * 0.4)  # type: float
        box = QRectF(-ic / 2.0, -ic / 2.0, ic, ic)  # type: QRectF
        if isinstance(self.__m_icon, QIcon):
            p.drawPixmap(box.toRect(), self.__m_icon.pixmap(int(ic), int(ic)))
        else:
            drawIcon(p, box, 'ArrowUp02Icon', self.__m_iconColor, 2.2)
        p.end()

    # ---------- Options ----------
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

    def getPadColor(self):
        """
        :return: QColor
        """
        return self.__m_padColor

    @pyqtSlot(QColor)
    @pyqtSlot(Qt.GlobalColor)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setPadColor(self, padColor):
        """
        :param padColor: QColor | Qt.GlobalColor | int | str | QString
        :return:
        """
        padColor = padColor if isinstance(padColor, QColor) else QColor(padColor)  # type: QColor
        if padColor == self.__m_padColor:
            return
        self.__m_padColor = padColor  # type: QColor
        self.update()

    def getIconColor(self):
        """
        :return: QColor
        """
        return self.__m_iconColor

    @pyqtSlot(QColor)
    @pyqtSlot(Qt.GlobalColor)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setIconColor(self, iconColor):
        """
        :param iconColor: QColor | Qt.GlobalColor | int | str | QString
        :return:
        """
        iconColor = iconColor if isinstance(iconColor, QColor) else QColor(iconColor)  # type: QColor
        if iconColor == self.__m_iconColor:
            return
        self.__m_iconColor = iconColor  # type: QColor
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

    def getWellColor(self):
        """
        :return: QColor
        """
        return self.__m_wellColor

    @pyqtSlot(QColor)
    @pyqtSlot(Qt.GlobalColor)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setWellColor(self, wellColor):
        """
        :param wellColor: QColor | Qt.GlobalColor | int | str | QString
        :return:
        """
        wellColor = wellColor if isinstance(wellColor, QColor) else QColor(wellColor)  # type: QColor
        if wellColor == self.__m_wellColor:
            return
        self.__m_wellColor = wellColor  # type: QColor
        self.update()

    def getBandColor(self):
        """
        :return: QColor
        """
        return self.__m_bandColor

    @pyqtSlot(QColor)
    @pyqtSlot(Qt.GlobalColor)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setBandColor(self, bandColor):
        """
        :param bandColor: QColor | Qt.GlobalColor | int | str | QString
        :return:
        """
        bandColor = bandColor if isinstance(bandColor, QColor) else QColor(bandColor)  # type: QColor
        if bandColor == self.__m_bandColor:
            return
        self.__m_bandColor = bandColor  # type: QColor
        self.update()

    def getPadSize(self):
        """
        :return: int
        """
        return self.__m_size

    @pyqtSlot(int)
    def setPadSize(self, size):
        """
        :param size: int
        :return:
        """
        size = max(16, int(size))  # type: int
        if size == self.__m_size:
            return
        self.__m_size = size  # type: int
        self._reset()

    def getStrokeWidth(self):
        """
        :return: float | int
        """
        return self.__m_strokeWidth

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setStrokeWidth(self, strokeWidth):
        """
        :param strokeWidth: float | int
        :return:
        """
        strokeWidth = float(strokeWidth)  # type: float
        if strokeWidth == self.__m_strokeWidth:
            return
        self.__m_strokeWidth = strokeWidth  # type: float
        self._reset()

    def getArmAt(self):
        """
        :return: float | int
        """
        return self.__m_armAt

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setArmAt(self, armAt):
        """
        :param armAt: float | int
        :return:
        """
        armAt = float(armAt)  # type: float
        if armAt == self.__m_armAt:
            return
        self.__m_armAt = armAt  # type: float
        self._reset()

    def getMaxPull(self):
        """
        :return: float | int
        """
        return self.__m_maxPull

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setMaxPull(self, maxPull):
        """
        :param maxPull: float | int
        :return:
        """
        maxPull = max(10.0, float(maxPull))  # type: float
        if maxPull == self.__m_maxPull:
            return
        self.__m_maxPull = maxPull  # type: float
        self._reset()

    def getLaunchSpeed(self):
        """
        :return: float | int
        """
        return self.__m_launchSpeed

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setLaunchSpeed(self, launchSpeed):
        """
        :param launchSpeed: float | int
        :return:
        """
        launchSpeed = float(launchSpeed)  # type: float
        if launchSpeed == self.__m_launchSpeed:
            return
        self.__m_launchSpeed = launchSpeed  # type: float
        self.update()

    def getRecoil(self):
        """
        :return: float | int
        """
        return self.__m_recoil

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setRecoil(self, recoil):
        """
        :param recoil: float | int
        :return:
        """
        recoil = float(recoil)  # type: float
        if recoil == self.__m_recoil:
            return
        self.__m_recoil = recoil  # type: float
        self.update()

    def getFlight(self):
        """
        :return: float | int
        """
        return self.__m_flight

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setFlight(self, flight):
        """
        :param flight: float | int
        :return:
        """
        flight = float(flight)  # type: float
        if flight == self.__m_flight:
            return
        self.__m_flight = flight  # type: float
        self.update()

    def getParticles(self):
        """
        :return: int
        """
        return self.__m_particles

    @pyqtSlot(int)
    def setParticles(self, particles):
        """
        :param particles: int
        :return:
        """
        particles = max(0, int(particles))  # type: int
        if particles == self.__m_particles:
            return
        self.__m_particles = particles  # type: int
        self.update()

    def getSpread(self):
        """
        :return: float | int
        """
        return self.__m_spread

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setSpread(self, spread):
        """
        :param spread: float | int
        :return:
        """
        spread = float(spread)  # type: float
        if spread == self.__m_spread:
            return
        self.__m_spread = spread  # type: float
        self.update()

    def getAxis(self):
        """
        :return: SlingButtonWidget.Axis
        """
        return self.__m_axis

    @pyqtSlot(Axis)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setAxis(self, axis):
        """
        :param axis: Axis | int | str
        :return:
        """
        axis = self._toAxis(axis)  # type: Axis
        if axis == self.__m_axis:
            return
        self.__m_axis = axis  # type: Axis
        self._reset()

    def isTapSends(self):
        """
        :return: bool
        """
        return self.__m_tapSends

    @pyqtSlot(bool)
    @pyqtSlot(int)
    def setTapSends(self, tapSends):
        """
        :param tapSends: bool
        :return:
        """
        tapSends = bool(tapSends)  # type: bool
        if tapSends == self.__m_tapSends:
            return
        self.__m_tapSends = tapSends  # type: bool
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
    Q_ENUMS(Axis)
    icon = pyqtProperty('QVariant', fget=getIcon, fset=setIcon)  # type: pyqtProperty
    padColor = pyqtProperty(QColor, fget=getPadColor, fset=setPadColor)  # type: pyqtProperty
    iconColor = pyqtProperty(QColor, fget=getIconColor, fset=setIconColor)  # type: pyqtProperty
    accentColor = pyqtProperty(QColor, fget=getAccentColor, fset=setAccentColor)  # type: pyqtProperty
    wellColor = pyqtProperty(QColor, fget=getWellColor, fset=setWellColor)  # type: pyqtProperty
    bandColor = pyqtProperty(QColor, fget=getBandColor, fset=setBandColor)  # type: pyqtProperty
    padSize = pyqtProperty(int, fget=getPadSize, fset=setPadSize)  # type: pyqtProperty
    strokeWidth = pyqtProperty(float, fget=getStrokeWidth, fset=setStrokeWidth)  # type: pyqtProperty
    armAt = pyqtProperty(float, fget=getArmAt, fset=setArmAt)  # type: pyqtProperty
    maxPull = pyqtProperty(float, fget=getMaxPull, fset=setMaxPull)  # type: pyqtProperty
    launchSpeed = pyqtProperty(float, fget=getLaunchSpeed, fset=setLaunchSpeed)  # type: pyqtProperty
    recoil = pyqtProperty(float, fget=getRecoil, fset=setRecoil)  # type: pyqtProperty
    flight = pyqtProperty(float, fget=getFlight, fset=setFlight)  # type: pyqtProperty
    particles = pyqtProperty(int, fget=getParticles, fset=setParticles)  # type: pyqtProperty
    spread = pyqtProperty(float, fget=getSpread, fset=setSpread)  # type: pyqtProperty
    axis = pyqtProperty(Axis, fget=getAxis, fset=setAxis)  # type: pyqtProperty
    tapSends = pyqtProperty(bool, fget=isTapSends, fset=setTapSends)  # type: pyqtProperty
    disabled = pyqtProperty(bool, fget=isDisabled, fset=QWidget.setDisabled)  # type: pyqtProperty
    ariaLabel = pyqtProperty('QString', fget=getAriaLabel, fset=setAriaLabel)  # type: pyqtProperty
