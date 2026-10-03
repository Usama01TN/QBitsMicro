# -*- coding: utf-8 -*-
"""
DodgeFieldWidget: a field whose pill flees the pointer, ported from React Bits "DodgeField" (Micro).
- Inside radius px of the center the pill springs away (fleeDuration, no bounce) by
  reach * (1 - d / radius) ** falloff, along both axes or one; outside it springs home (returnDuration,
  returnBounce). Walls clamp or bounce the offset inside the field.
- Each time the pointer crosses 55 % of the radius it counts a dodge and the label cycles through taunts;
  after patience dodges it relents and stays put. Clicking it "catches" it for 760 ms, then it resets.
- child: optionally any QWidget to move instead of the built-in pill (click detection via event filter).
"""
from ManyQt.QtCore import Qt, QRectF, QPointF, QSize, QEvent, QTimer, pyqtSignal, pyqtSlot, pyqtProperty, Q_ENUMS, \
    QEasingCurve, QElapsedTimer
from ManyQt.QtGui import QPainter, QColor, QPainterPath, QFont, QFontMetricsF
from ManyQt.QtWidgets import QSizePolicy, QWidget
from math import hypot, sqrt, exp
from enum import IntEnum
from os import environ

COUNT_LINE = 0.55  # type: float
DEAD_ZONE = 6.0  # type: float
CAUGHT_HOLD_MS = 760  # type: int
INSET = 12.0  # type: float
DEFAULT_TAUNTS = ['Catch me', 'Nope', 'Too slow', 'Almost', 'Okay, okay']  # type: list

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


def wallIt(t, room, wall):
    """
    :param t: (float | int) wanted offset.
    :param room: (float | int) half free space.
    :param wall: (int) 0 clamp, 1 bounce.
    :return: float | int
    """
    if wall == 1:
        if t > room:
            return max(-room, 2 * room - t)
        if t < -room:
            return min(room, -2 * room - t)
        return t
    return min(room, max(-room, t))


def sign(v):
    """
    :param v: float | int
    :return: int
    """
    return 1 if v > 0 else -1 if v < 0 else 0


class DodgeFieldWidget(QWidget):
    """
    DodgeFieldWidget class.
    """

    class Axis(IntEnum):
        """
        Axis enumeration class.
        """
        Both = 0  # type: int
        X = 1  # type: int
        Y = 2  # type: int

    Both = Axis.Both  # type: int
    X = Axis.X  # type: int
    Y = Axis.Y  # type: int

    class Wall(IntEnum):
        """
        Wall enumeration class.
        """
        Clamp = 0  # type: int
        Bounce = 1  # type: int

    Clamp = Wall.Clamp  # type: int
    Bounce = Wall.Bounce  # type: int

    dodged = pyqtSignal(int)  # type: pyqtSignal
    relented = pyqtSignal()  # type: pyqtSignal
    caught = pyqtSignal()  # type: pyqtSignal

    def __init__(self, *args, **kwargs):
        """
        :param taunts: list
        :param inkColor: QColor | Qt.GlobalColor | int | str | QString
        :param contrastColor: QColor | Qt.GlobalColor | int | str | QString
        :param fieldHeight: int
        :param reach: (float | int) px.
        :param radius: (float | int) px.
        :param falloff: float | int
        :param fleeDuration: (int) ms.
        :param returnDuration: (int) ms.
        :param returnBounce: float | int
        :param axis: Axis | int | str
        :param wall: Wall | int | str
        :param patience: int
        :param disabled: bool
        :param dodged: callable | None (alias: onDodge)
        :param relented: callable | None (alias: onRelent)
        :param caught: callable | None (alias: onCatch)
        :param child: QWidget | None
        :param args: any
        :param kwargs: any
        """
        taunts = kwargs.pop('taunts', DEFAULT_TAUNTS)  # type: list
        inkColor = kwargs.pop('inkColor', '#f5f5f5')  # type: QColor
        contrastColor = kwargs.pop('contrastColor', '#18181b')  # type: QColor
        fieldHeight = kwargs.pop('fieldHeight', 240)  # type: int
        reach = kwargs.pop('reach', 72)  # type: float
        radius = kwargs.pop('radius', 120)  # type: float
        falloff = kwargs.pop('falloff', 2)  # type: float
        fleeDuration = kwargs.pop('fleeDuration', 130)  # type: int
        returnDuration = kwargs.pop('returnDuration', 620)  # type: int
        returnBounce = kwargs.pop('returnBounce', 0.1)  # type: float
        axis = kwargs.pop('axis', 'both')  # type: Axis
        wall = kwargs.pop('wall', 'clamp')  # type: Wall
        patience = kwargs.pop('patience', 4)  # type: int
        disabled = kwargs.pop('disabled', False)  # type: bool
        child = kwargs.pop('child', None)  # type: QWidget | None
        dodged = kwargs.pop('dodged', kwargs.pop('onDodge', None))  # type: callable | None
        relented = kwargs.pop('relented', kwargs.pop('onRelent', None))  # type: callable | None
        caught = kwargs.pop('caught', kwargs.pop('onCatch', None))  # type: callable | None
        super(DodgeFieldWidget, self).__init__(*args, **kwargs)
        # Options.
        self.__m_taunts = list(taunts) if taunts is not None else []  # type: list
        self.__m_inkColor = inkColor if isinstance(inkColor, QColor) else QColor(inkColor)  # type: QColor
        self.__m_contrastColor = contrastColor if isinstance(contrastColor, QColor) else QColor(contrastColor)  # type: QColor
        self.__m_fieldHeight = max(60, int(fieldHeight))  # type: int
        self.__m_reach = float(reach)  # type: float
        self.__m_radius = max(1.0, float(radius))  # type: float
        self.__m_falloff = float(falloff)  # type: float
        self.__m_fleeDuration = max(1, int(fleeDuration))  # type: int
        self.__m_returnDuration = max(1, int(returnDuration))  # type: int
        self.__m_returnBounce = float(returnBounce)  # type: float
        self.__m_axis = self._toAxis(axis)  # type: Axis
        self.__m_wall = self._toWall(wall)  # type: Wall
        self.__m_patience = max(1, int(patience))  # type: int
        if callable(dodged):
            self.dodged.connect(dodged)
        if callable(relented):
            self.relented.connect(relented)
        if callable(caught):
            self.caught.connect(caught)
        self.__m_reduce = prefersReducedMotionEnv()  # type: bool
        self.__m_ease = bezierEasing(0.25, 0.1, 0.25, 1.0)  # type: QEasingCurve
        self.__m_easeOut = bezierEasing(0.23, 1.0, 0.32, 1.0)  # type: QEasingCurve
        self.__m_motion = MotionClock(self)  # type: MotionClock
        self.__m_x = self.__m_motion.add(MotionValue(0.0))  # type: MotionValue
        self.__m_y = self.__m_motion.add(MotionValue(0.0))  # type: MotionValue
        self.__m_press = self.__m_motion.add(MotionValue(1.0))  # type: MotionValue
        self.__m_hoverMv = self.__m_motion.add(MotionValue(0.0))  # type: MotionValue
        self.__m_relentMv = self.__m_motion.add(MotionValue(0.0))  # type: MotionValue
        self.__m_caughtMv = self.__m_motion.add(MotionValue(0.0))  # type: MotionValue
        self.__m_labelMvs = []  # type: list
        self.__m_pointer = None  # type: QPointF | None
        self.__m_bearing = (1.0, 0.0)  # type: tuple
        self.__m_armed = True  # type: bool
        self.__m_inside = False  # type: bool
        self.__m_dodges = 0  # type: int
        self.__m_caught = False  # type: bool
        self.__m_down = False  # type: bool
        self.__m_hovered = False  # type: bool
        self.__m_index = 0  # type: int
        self.__m_pill = QSize(0, 52)  # type: QSize
        self.__m_hold = QTimer(self)  # type: QTimer
        self.__m_hold.setSingleShot(True)
        self.__m_hold.timeout.connect(self._release)
        self.__m_child = None  # type: QWidget | None
        self.setMouseTracking(True)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self._measure()
        if child is not None:
            self.setChild(child)
        self.setDisabled(bool(disabled))

    @staticmethod
    def _toAxis(value):
        """
        :param value: Axis | int | str
        :return: DodgeFieldWidget.Axis
        """
        if hasattr(value, 'encode'):
            return {'both': DodgeFieldWidget.Axis.Both, 'x': DodgeFieldWidget.Axis.X, 'y': DodgeFieldWidget.Axis.Y}.get(value.strip().lower(), DodgeFieldWidget.Axis.Both)
        return DodgeFieldWidget.Axis(int(value))

    @staticmethod
    def _toWall(value):
        """
        :param value: Wall | int | str
        :return: DodgeFieldWidget.Wall
        """
        if hasattr(value, 'encode'):
            return {'clamp': DodgeFieldWidget.Wall.Clamp, 'bounce': DodgeFieldWidget.Wall.Bounce}.get(value.strip().lower(), DodgeFieldWidget.Wall.Clamp)
        return DodgeFieldWidget.Wall(int(value))

    # ---------- Helpers ----------
    def _font(self):
        """
        :return: QFont
        """
        return pxFont(self, 18, QFont.Weight(500), -0.012)

    def _measure(self):
        """
        Pill size = widest taunt (labels are stacked) + padding.
        :return:
        """
        f = self._font()  # type: QFont
        w = max([textWidth(f, u'{}'.format(t)) for t in self.__m_taunts] or [0])  # type: float
        self.__m_pill = QSize(int(w + 56 + 0.999), 52)  # type: QSize
        for mv in self.__m_labelMvs:
            self.__m_motion.remove(mv)
        self.__m_labelMvs = [self.__m_motion.add(MotionValue(1.0 if i == self._index() else 0.0))
                             for i in range(len(self.__m_taunts))]
        self.update()

    def _moverSize(self):
        """
        :return: QSize
        """
        return self.__m_child.size() if self.__m_child is not None else self.__m_pill

    def _gave(self):
        """
        :return: bool
        """
        return self.__m_dodges >= max(1, self.__m_patience)

    def _still(self):
        """
        :return: bool
        """
        return self._gave() or self.__m_caught or (not self.isEnabled()) or self.__m_reduce

    def _index(self):
        """
        :return: (int) active taunt.
        """
        n = len(self.__m_taunts)  # type: int
        if self._gave() or self.__m_caught:
            return n - 1
        return min(self.__m_dodges, max(0, n - 2))

    def _room(self):
        """
        :return: (tuple) free half-space in x / y.
        """
        s = self._moverSize()  # type: QSize
        return (max(0.0, (self.width() - s.width()) / 2.0 - INSET),
                max(0.0, (self.height() - s.height()) / 2.0 - INSET))

    def _syncStates(self):
        """
        Color / label transitions (CSS 200 - 220 ms).
        :return:
        """
        now = self.__m_motion.now()  # type: float
        self.__m_relentMv.tweenTo(1.0 if self._gave() else 0.0, now, 0.22, self.__m_ease)
        self.__m_caughtMv.tweenTo(1.0 if self.__m_caught else 0.0, now, 0.22, self.__m_ease)
        idx = self._index()  # type: int
        if idx != self.__m_index:
            self.__m_index = idx  # type: int
            for i, mv in enumerate(self.__m_labelMvs):
                mv.tweenTo(1.0 if i == idx else 0.0, now, 0.2, self.__m_ease)
        self.__m_motion.kick()

    def _frame(self):
        """
        One pointer evaluation (the React rAF frame).
        :return:
        """
        p = self.__m_pointer  # type: QPointF | None
        cx, cy = self.width() / 2.0, self.height() / 2.0
        dx = p.x() - cx if p is not None else float('inf')  # type: float
        dy = p.y() - cy if p is not None else float('inf')  # type: float
        d = hypot(dx, dy) if p is not None else float('inf')  # type: float
        isInside = d <= self.__m_radius  # type: bool
        if not isInside and not self.__m_inside:
            return
        still = self._still()  # type: bool
        if not still:
            if d < self.__m_radius * COUNT_LINE:
                if self.__m_armed:
                    self.__m_armed = False  # type: bool
                    self.__m_dodges += 1
                    self.dodged.emit(self.__m_dodges)
                    if self.__m_dodges == max(1, self.__m_patience):
                        self.relented.emit()
                    self._syncStates()
            elif d > self.__m_radius:
                self.__m_armed = True  # type: bool
        if p is not None and d > DEAD_ZONE:
            ax = int(self.__m_axis)  # type: int
            if ax == 1:
                self.__m_bearing = (float(sign(dx) or 1), 0.0)  # type: tuple
            elif ax == 2:
                self.__m_bearing = (0.0, float(sign(dy) or 1))  # type: tuple
            else:
                self.__m_bearing = (dx / d, dy / d)  # type: tuple
        flee = (1.0 - d / self.__m_radius) ** self.__m_falloff if (isInside and not self._still()) else 0.0
        rx, ry = self._room()
        wall = int(self.__m_wall)  # type: int
        tx = wallIt(-self.__m_bearing[0] * flee * self.__m_reach, rx, wall)  # type: float
        ty = wallIt(-self.__m_bearing[1] * flee * self.__m_reach, ry, wall)  # type: float
        now = self.__m_motion.now()  # type: float
        if self.__m_reduce:
            self.__m_x.jump(0)
            self.__m_y.jump(0)
        elif flee > 0:
            self.__m_x.springTo(tx, now, self.__m_fleeDuration / 1000.0, 0.0)
            self.__m_y.springTo(ty, now, self.__m_fleeDuration / 1000.0, 0.0)
        else:
            self.__m_x.springTo(tx, now, self.__m_returnDuration / 1000.0, self.__m_returnBounce)
            self.__m_y.springTo(ty, now, self.__m_returnDuration / 1000.0, self.__m_returnBounce)
        self.__m_inside = isInside  # type: bool
        self.__m_motion.kick()

    def _moverRect(self):
        """
        :return: QRectF
        """
        s = self._moverSize()  # type: QSize
        return QRectF((self.width() - s.width()) / 2.0 + self.__m_x.get(),
                      (self.height() - s.height()) / 2.0 + self.__m_y.get(), s.width(), s.height())

    def _catch(self):
        """
        :return:
        """
        self.__m_caught = True  # type: bool
        self.caught.emit()
        self.__m_hold.start(CAUGHT_HOLD_MS)
        self._syncStates()
        self._frame()

    def _release(self):
        """
        :return:
        """
        self.__m_caught = False  # type: bool
        self.__m_dodges = 0  # type: int
        self.__m_armed = False  # type: bool
        self._syncStates()
        self._frame()

    # ---------- Public API ----------
    def getDodges(self):
        """
        :return: int
        """
        return self.__m_dodges

    @pyqtSlot()
    def reset(self):
        """
        Forget the dodges (the pill flees again).
        :return:
        """
        self.__m_dodges = 0  # type: int
        self.__m_armed = True  # type: bool
        self._syncStates()

    def getChild(self):
        """
        :return: QWidget | None
        """
        return self.__m_child

    @pyqtSlot('QVariant')
    def setChild(self, child):
        """
        Move a custom widget instead of the built-in pill.
        :param child: QWidget | None
        :return:
        """
        if self.__m_child is not None:
            self.__m_child.removeEventFilter(self)
        self.__m_child = child  # type: QWidget | None
        if child is not None:
            child.setParent(self)
            child.adjustSize()
            child.installEventFilter(self)
            child.show()
        self.update()

    # ---------- Qt overrides ----------
    def sizeHint(self):
        """
        :return: QSize
        """
        return QSize(max(320, self._moverSize().width() + 200), self.__m_fieldHeight)

    def minimumSizeHint(self):
        """
        :return: QSize
        """
        return QSize(self._moverSize().width() + 24, self.__m_fieldHeight)

    def eventFilter(self, obj, event):
        """
        :param obj: QObject
        :param event: QEvent
        :return: bool
        """
        if obj is self.__m_child:
            if event.type() == QEvent.MouseMove:
                self.__m_pointer = QPointF(obj.mapTo(self, event.pos()))  # type: QPointF
                self._frame()
            elif event.type() == QEvent.MouseButtonRelease and event.button() == Qt.LeftButton:
                self._catch()
            elif event.type() == QEvent.Resize:
                self.update()
        return super(DodgeFieldWidget, self).eventFilter(obj, event)

    def changeEvent(self, event):
        """
        :param event: QEvent
        :return:
        """
        super(DodgeFieldWidget, self).changeEvent(event)
        if event.type() == QEvent.FontChange:
            self._measure()
        elif event.type() == QEvent.EnabledChange:
            self._frame()

    def mouseMoveEvent(self, e):
        """
        :param e: QMouseEvent
        :return:
        """
        self.__m_pointer = e.localPos()  # type: QPointF
        hovered = self.__m_child is None and self._moverRect().contains(e.localPos())  # type: bool
        if hovered != self.__m_hovered:
            self.__m_hovered = hovered  # type: bool
            self.__m_hoverMv.tweenTo(1.0 if hovered else 0.0, self.__m_motion.now(), 0.22, self.__m_ease)
            self.setCursor(Qt.PointingHandCursor if hovered else Qt.ArrowCursor)
        self._frame()
        super(DodgeFieldWidget, self).mouseMoveEvent(e)

    def leaveEvent(self, e):
        """
        :param e: QEvent
        :return:
        """
        self.__m_pointer = None  # type: QPointF | None
        self.__m_hovered = False  # type: bool
        self.__m_hoverMv.tweenTo(0.0, self.__m_motion.now(), 0.22, self.__m_ease)
        self._frame()
        super(DodgeFieldWidget, self).leaveEvent(e)

    def mousePressEvent(self, e):
        """
        :param e: QMouseEvent
        :return:
        """
        if e.button() == Qt.LeftButton and self.__m_child is None and self._moverRect().contains(e.localPos()):
            self.__m_down = True  # type: bool
            if not self.__m_reduce:
                self.__m_press.tweenTo(0.97, self.__m_motion.now(), 0.16, self.__m_easeOut)
                self.__m_motion.kick()
            e.accept()
            return
        super(DodgeFieldWidget, self).mousePressEvent(e)

    def mouseReleaseEvent(self, e):
        """
        :param e: QMouseEvent
        :return:
        """
        if e.button() == Qt.LeftButton and self.__m_down:
            self.__m_down = False  # type: bool
            self.__m_press.tweenTo(1.0, self.__m_motion.now(), 0.16, self.__m_easeOut)
            if self._moverRect().contains(e.localPos()):
                self._catch()
            e.accept()
            return
        super(DodgeFieldWidget, self).mouseReleaseEvent(e)

    # ---------- Painting ----------
    def paintEvent(self, event):
        """
        :param event: QPaintEvent
        :return:
        """
        rect = self._moverRect()  # type: QRectF
        if self.__m_child is not None:
            self.__m_child.move(int(round(rect.x())), int(round(rect.y())))
            return
        p = QPainter(self)  # type: QPainter
        p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing, True)
        sc = self.__m_press.get()  # type: float
        p.translate(rect.center())
        p.scale(sc, sc)
        p.translate(-rect.center())
        ink = self.__m_inkColor  # type: QColor
        caught = clamp01(self.__m_caughtMv.get())  # type: float
        bg = mixColor(ink, withAlpha(ink, 0.08), caught)  # type: QColor
        a = 0.72 + 0.18 * clamp01(self.__m_hoverMv.get())  # type: float
        a = a + (1.0 - a) * clamp01(self.__m_relentMv.get())  # type: float
        fg = mixColor(self.__m_contrastColor, withAlpha(ink, a), caught)  # type: QColor
        path = QPainterPath()  # type: QPainterPath
        path.addRoundedRect(rect, rect.height() / 2.0, rect.height() / 2.0)
        p.fillPath(path, bg)
        p.setFont(self._font())
        for i, t in enumerate(self.__m_taunts):
            o = clamp01(self.__m_labelMvs[i].get()) if i < len(self.__m_labelMvs) else 0.0  # type: float
            if o <= 0.0:
                continue
            p.setOpacity(o)
            p.setPen(fg)
            p.drawText(rect, Qt.AlignCenter, u'{}'.format(t))
        p.end()

    # ---------- Options ----------
    def getTaunts(self):
        """
        :return: list
        """
        return self.__m_taunts

    @pyqtSlot('QVariant')
    def setTaunts(self, taunts):
        """
        :param taunts: list
        :return:
        """
        taunts = list(taunts) if taunts is not None else []  # type: list
        self.__m_taunts = taunts  # type: list
        self._measure()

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

    def getContrastColor(self):
        """
        :return: QColor
        """
        return self.__m_contrastColor

    @pyqtSlot(QColor)
    @pyqtSlot(Qt.GlobalColor)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setContrastColor(self, contrastColor):
        """
        :param contrastColor: QColor | Qt.GlobalColor | int | str | QString
        :return:
        """
        contrastColor = contrastColor if isinstance(contrastColor, QColor) else QColor(contrastColor)  # type: QColor
        if contrastColor == self.__m_contrastColor:
            return
        self.__m_contrastColor = contrastColor  # type: QColor
        self.update()

    def getFieldHeight(self):
        """
        :return: int
        """
        return self.__m_fieldHeight

    @pyqtSlot(int)
    def setFieldHeight(self, fieldHeight):
        """
        :param fieldHeight: int
        :return:
        """
        fieldHeight = max(60, int(fieldHeight))  # type: int
        if fieldHeight == self.__m_fieldHeight:
            return
        self.__m_fieldHeight = fieldHeight  # type: int
        self.updateGeometry()
        self.update()

    def getReach(self):
        """
        :return: float | int
        """
        return self.__m_reach

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setReach(self, reach):
        """
        :param reach: float | int
        :return:
        """
        reach = float(reach)  # type: float
        if reach == self.__m_reach:
            return
        self.__m_reach = reach  # type: float
        self.update()

    def getRadius(self):
        """
        :return: float | int
        """
        return self.__m_radius

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setRadius(self, radius):
        """
        :param radius: float | int
        :return:
        """
        radius = max(1.0, float(radius))  # type: float
        if radius == self.__m_radius:
            return
        self.__m_radius = radius  # type: float
        self.update()

    def getFalloff(self):
        """
        :return: float | int
        """
        return self.__m_falloff

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setFalloff(self, falloff):
        """
        :param falloff: float | int
        :return:
        """
        falloff = float(falloff)  # type: float
        if falloff == self.__m_falloff:
            return
        self.__m_falloff = falloff  # type: float
        self.update()

    def getFleeDuration(self):
        """
        :return: int
        """
        return self.__m_fleeDuration

    @pyqtSlot(int)
    def setFleeDuration(self, fleeDuration):
        """
        :param fleeDuration: int
        :return:
        """
        fleeDuration = max(1, int(fleeDuration))  # type: int
        if fleeDuration == self.__m_fleeDuration:
            return
        self.__m_fleeDuration = fleeDuration  # type: int
        self.update()

    def getReturnDuration(self):
        """
        :return: int
        """
        return self.__m_returnDuration

    @pyqtSlot(int)
    def setReturnDuration(self, returnDuration):
        """
        :param returnDuration: int
        :return:
        """
        returnDuration = max(1, int(returnDuration))  # type: int
        if returnDuration == self.__m_returnDuration:
            return
        self.__m_returnDuration = returnDuration  # type: int
        self.update()

    def getReturnBounce(self):
        """
        :return: float | int
        """
        return self.__m_returnBounce

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setReturnBounce(self, returnBounce):
        """
        :param returnBounce: float | int
        :return:
        """
        returnBounce = float(returnBounce)  # type: float
        if returnBounce == self.__m_returnBounce:
            return
        self.__m_returnBounce = returnBounce  # type: float
        self.update()

    def getAxis(self):
        """
        :return: DodgeFieldWidget.Axis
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
        self.update()

    def getWall(self):
        """
        :return: DodgeFieldWidget.Wall
        """
        return self.__m_wall

    @pyqtSlot(Wall)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setWall(self, wall):
        """
        :param wall: Wall | int | str
        :return:
        """
        wall = self._toWall(wall)  # type: Wall
        if wall == self.__m_wall:
            return
        self.__m_wall = wall  # type: Wall
        self.update()

    def getPatience(self):
        """
        :return: int
        """
        return self.__m_patience

    @pyqtSlot(int)
    def setPatience(self, patience):
        """
        :param patience: int
        :return:
        """
        patience = max(1, int(patience))  # type: int
        if patience == self.__m_patience:
            return
        self.__m_patience = patience  # type: int
        self.update()

    def isDisabled(self):
        """
        :return: bool
        """
        return not self.isEnabled()

    # ---------- Properties ----------
    Q_ENUMS(Axis)
    Q_ENUMS(Wall)
    taunts = pyqtProperty('QVariant', fget=getTaunts, fset=setTaunts)  # type: pyqtProperty
    inkColor = pyqtProperty(QColor, fget=getInkColor, fset=setInkColor)  # type: pyqtProperty
    contrastColor = pyqtProperty(QColor, fget=getContrastColor, fset=setContrastColor)  # type: pyqtProperty
    fieldHeight = pyqtProperty(int, fget=getFieldHeight, fset=setFieldHeight)  # type: pyqtProperty
    reach = pyqtProperty(float, fget=getReach, fset=setReach)  # type: pyqtProperty
    radius = pyqtProperty(float, fget=getRadius, fset=setRadius)  # type: pyqtProperty
    falloff = pyqtProperty(float, fget=getFalloff, fset=setFalloff)  # type: pyqtProperty
    fleeDuration = pyqtProperty(int, fget=getFleeDuration, fset=setFleeDuration)  # type: pyqtProperty
    returnDuration = pyqtProperty(int, fget=getReturnDuration, fset=setReturnDuration)  # type: pyqtProperty
    returnBounce = pyqtProperty(float, fget=getReturnBounce, fset=setReturnBounce)  # type: pyqtProperty
    axis = pyqtProperty(Axis, fget=getAxis, fset=setAxis)  # type: pyqtProperty
    wall = pyqtProperty(Wall, fget=getWall, fset=setWall)  # type: pyqtProperty
    patience = pyqtProperty(int, fget=getPatience, fset=setPatience)  # type: pyqtProperty
    disabled = pyqtProperty(bool, fget=isDisabled, fset=QWidget.setDisabled)  # type: pyqtProperty
    child = pyqtProperty('QVariant', fget=getChild, fset=setChild)  # type: pyqtProperty
