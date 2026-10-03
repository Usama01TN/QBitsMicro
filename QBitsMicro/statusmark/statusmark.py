# -*- coding: utf-8 -*-
"""
StatusMarkWidget: a task status mark, ported from React Bits "StatusMark" (Micro).
- pending: a muted dashed ring. running: the dashes merge (0.3 s ease-in-out) into an arc that spins
  (indeterminate) or shows progress. done / failed: the ring closes, tints and fills faintly, and a tick /
  cross draws itself; canceled draws the cross on the dashed ring.
- An optional label dims per status and is struck through when done.
"""
from ManyQt.QtCore import Qt, QRectF, QPointF, QSize, pyqtSlot, pyqtProperty, Q_ENUMS, QEasingCurve, QTimer, \
    QElapsedTimer
from ManyQt.QtGui import QPainter, QColor, QPen, QPainterPath, QFont, QFontMetricsF
from ManyQt.QtWidgets import QWidget
from math import pi, floor, sqrt, exp
from enum import IntEnum
from os import environ

TEXT = {0: 'Pending', 1: 'In progress', 2: 'Completed', 3: 'Failed', 4: 'Cancelled'}  # type: dict
LABEL_O = {0: 0.65, 1: 1.0, 2: 0.6, 3: 1.0, 4: 0.55}  # type: dict
IDLE_DASH = 0.3  # type: float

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
        f = max(0.01, f - env(f) / dv)  # type: float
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


def polyPortion(segments, frac):
    """
    First frac (by length) of a list of line segments, as one path.
    :param segments: list[tuple] ((x0, y0), (x1, y1))
    :param frac: float | int
    :return: QPainterPath
    """
    total = sum(((b[0] - a[0]) ** 2 + (b[1] - a[1]) ** 2) ** 0.5 for a, b in segments)  # type: float
    left = clamp01(frac) * total  # type: float
    path = QPainterPath()  # type: QPainterPath
    for a, b in segments:
        L = ((b[0] - a[0]) ** 2 + (b[1] - a[1]) ** 2) ** 0.5  # type: float
        if left <= 0 or L == 0:
            break
        k = min(1.0, left / L)  # type: float
        path.moveTo(a[0], a[1])
        path.lineTo(a[0] + (b[0] - a[0]) * k, a[1] + (b[1] - a[1]) * k)
        left -= L
    return path


class StatusMarkWidget(QWidget):
    """
    StatusMarkWidget class.
    """

    class Status(IntEnum):
        """
        Status enumeration class.
        """
        Pending = 0  # type: int
        Running = 1  # type: int
        Done = 2  # type: int
        Failed = 3  # type: int
        Cancelled = 4  # type: int

    Pending = Status.Pending  # type: int
    Running = Status.Running  # type: int
    Done = Status.Done  # type: int
    Failed = Status.Failed  # type: int
    Cancelled = Status.Cancelled  # type: int

    def __init__(self, *args, **kwargs):
        """
        :param status: Status | int | str
        :param progress: (any) float 0..1 while running, or None (indeterminate).
        :param label: (any) str | None.
        :param color: (QColor | Qt.GlobalColor | int | str | QString) '' = palette text (currentColor).
        :param doneColor: QColor | Qt.GlobalColor | int | str | QString
        :param errorColor: QColor | Qt.GlobalColor | int | str | QString
        :param size: int
        :param strokeWidth: float | int
        :param dashes: int
        :param fontSize: float | int
        :param spinDuration: (int) ms.
        :param arcLength: float | int
        :param drawDuration: (int) ms.
        :param fillOpacity: float | int
        :param strike: bool
        :param strikeDelay: (int) ms.
        :param args: any
        :param kwargs: any
        """
        status = kwargs.pop('status', 'pending')  # type: Status
        progress = kwargs.pop('progress', None)  # type: any
        label = kwargs.pop('label', None)  # type: any
        color = kwargs.pop('color', '')  # type: QColor
        doneColor = kwargs.pop('doneColor', '#22c55e')  # type: QColor
        errorColor = kwargs.pop('errorColor', '#ef4444')  # type: QColor
        size = kwargs.pop('size', 20)  # type: int
        strokeWidth = kwargs.pop('strokeWidth', 2)  # type: float
        dashes = kwargs.pop('dashes', 8)  # type: int
        fontSize = kwargs.pop('fontSize', 14)  # type: float
        spinDuration = kwargs.pop('spinDuration', 1100)  # type: int
        arcLength = kwargs.pop('arcLength', 0.68)  # type: float
        drawDuration = kwargs.pop('drawDuration', 240)  # type: int
        fillOpacity = kwargs.pop('fillOpacity', 0.06)  # type: float
        strike = kwargs.pop('strike', True)  # type: bool
        strikeDelay = kwargs.pop('strikeDelay', 60)  # type: int
        super(StatusMarkWidget, self).__init__(*args, **kwargs)
        # Options.
        self.__m_status = self._toStatus(status)  # type: Status
        self.__m_progress = progress  # type: any
        self.__m_label = label  # type: any
        self.__m_color = color if isinstance(color, QColor) else QColor(color)  # type: QColor
        self.__m_doneColor = doneColor if isinstance(doneColor, QColor) else QColor(doneColor)  # type: QColor
        self.__m_errorColor = errorColor if isinstance(errorColor, QColor) else QColor(errorColor)  # type: QColor
        self.__m_size = max(8, int(size))  # type: int
        self.__m_strokeWidth = float(strokeWidth)  # type: float
        self.__m_dashes = max(1, int(dashes))  # type: int
        self.__m_fontSize = float(fontSize)  # type: float
        self.__m_spinDuration = max(100, int(spinDuration))  # type: int
        self.__m_arcLength = float(arcLength)  # type: float
        self.__m_drawDuration = max(0, int(drawDuration))  # type: int
        self.__m_fillOpacity = float(fillOpacity)  # type: float
        self.__m_strike = bool(strike)  # type: bool
        self.__m_strikeDelay = max(0, int(strikeDelay))  # type: int
        self.__m_reduce = prefersReducedMotionEnv()  # type: bool
        self.__m_easeOut = bezierEasing(0.23, 1.0, 0.32, 1.0)  # type: QEasingCurve
        self.__m_ease = bezierEasing(0.25, 0.1, 0.25, 1.0)  # type: QEasingCurve
        self.__m_inOut = bezierEasing(0.77, 0.0, 0.175, 1.0)  # type: QEasingCurve
        self.__m_motion = MotionClock(self, self._frame)  # type: MotionClock
        solid = self._solid()  # type: bool
        self.__m_mode = self.__m_motion.add(MotionValue(1.0 if solid else 0.0))  # type: MotionValue
        self.__m_arc = self.__m_motion.add(MotionValue(self._targetArc()))  # type: MotionValue
        self.__m_travel = self.__m_motion.add(MotionValue(0.0))  # type: MotionValue
        self.__m_tint = self.__m_motion.add(MotionValue(0.0))  # type: MotionValue
        self.__m_err = self.__m_motion.add(MotionValue(0.0))  # type: MotionValue
        self.__m_trackO = self.__m_motion.add(MotionValue(0.0))  # type: MotionValue
        self.__m_fillO = self.__m_motion.add(MotionValue(0.0))  # type: MotionValue
        self.__m_ringO = self.__m_motion.add(MotionValue(1.0 if solid else 0.55))  # type: MotionValue
        self.__m_check = self.__m_motion.add(MotionValue(0.0))  # type: MotionValue
        self.__m_cross = self.__m_motion.add(MotionValue(0.0))  # type: MotionValue
        self.__m_labelO = self.__m_motion.add(MotionValue(LABEL_O[int(self.__m_status)]))  # type: MotionValue
        self.__m_strikeMv = self.__m_motion.add(MotionValue(0.0))  # type: MotionValue
        self.__m_spinFrom = None  # type: float | None
        self.__m_gen = 0  # type: int
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self._statusChanged(first=True)

    @staticmethod
    def _toStatus(value):
        """
        :param value: Status | int | str
        :return: StatusMarkWidget.Status
        """
        if hasattr(value, 'encode'):
            return {'pending': StatusMarkWidget.Status.Pending, 'running': StatusMarkWidget.Status.Running, 'done': StatusMarkWidget.Status.Done, 'failed': StatusMarkWidget.Status.Failed, 'cancelled': StatusMarkWidget.Status.Cancelled}.get(value.strip().lower(), StatusMarkWidget.Status.Pending)
        return StatusMarkWidget.Status(int(value))

    # ---------- Helpers ----------
    def _determinate(self):
        """
        :return: bool
        """
        return self.__m_status == StatusMarkWidget.Running and isinstance(self.__m_progress, (int, float))

    def _indeterminate(self):
        """
        :return: bool
        """
        return self.__m_status == StatusMarkWidget.Running and not self._determinate()

    def _solid(self):
        """
        :return: bool
        """
        return int(self.__m_status) in (1, 2, 3)

    def _targetArc(self):
        """
        :return: float | int
        """
        if self._indeterminate():
            return self.__m_arcLength
        if self._determinate():
            return clamp01(self.__m_progress)
        return 1.0

    def _geo(self):
        """
        :return: (tuple) r, C, P (viewBox units)
        """
        r = 10.0 - self.__m_strokeWidth / 2.0  # type: float
        C = 2 * pi * r  # type: float
        return r, C, C / max(1, self.__m_dashes)

    def _statusChanged(self, first=False):
        """
        :param first: bool
        :return:
        """
        if not hasattr(self, '_StatusMarkWidget__m_mode'):
            return
        self.__m_gen += 1
        g = self.__m_gen  # type: int
        now = self.__m_motion.now()  # type: float
        st = int(self.__m_status)  # type: int
        solid = self._solid()  # type: bool
        ta = self._targetArc()  # type: float
        r, C, P = self._geo()
        # Colours / opacities (CSS transitions).
        d = 0.0 if first else 1.0  # type: float
        self.__m_tint.tweenTo(1.0 if st == 2 else 0.0, now, 0.2 * d, self.__m_ease)
        self.__m_err.tweenTo(1.0 if st == 3 else 0.0, now, 0.2 * d, self.__m_ease)
        self.__m_trackO.tweenTo(0.2 if st == 1 else 0.0, now, 0.2 * d, self.__m_ease)
        self.__m_fillO.tweenTo(1.0 if st in (2, 3) else 0.0, now, 0.18 * d, self.__m_ease)
        self.__m_ringO.tweenTo(1.0 if solid else 0.55, now, 0.2 * d, self.__m_ease)
        self.__m_labelO.tweenTo(LABEL_O[st], now, 0.2 * d, self.__m_ease)
        for mv, on in ((self.__m_check, st == 2), (self.__m_cross, st in (3, 4))):
            if on and mv.target < 1.0:
                if self.__m_reduce or first:
                    mv.jump(1.0)
                else:
                    mv.tweenTo(1.0, now, self.__m_drawDuration / 1000.0, self.__m_easeOut, 0.12)
            elif not on and mv.target > 0.0:
                mv.tweenTo(0.0, now, 0.0 if self.__m_reduce else 0.16 * d, self.__m_easeOut)
        if st == 2 and self.__m_strike:
            self.__m_strikeMv.tweenTo(1.0, now, 0.28 * d, self.__m_easeOut, (120 + self.__m_strikeDelay) / 1000.0 * d)
        else:
            self.__m_strikeMv.tweenTo(0.0, now, 0.16 * d, self.__m_easeOut)
        # Ring morph.
        self.__m_spinFrom = None  # type: float | None
        if self.__m_reduce or first:
            self.__m_mode.jump(1.0 if solid else 0.0)
            self.__m_arc.jump(ta)
            self.__m_travel.jump(0.0)
            if self._indeterminate() and not self.__m_reduce:
                self.__m_spinFrom = now  # type: float | None
                self.__m_spinBase = 0.0  # type: float
            self.__m_motion.kick()
            return
        if self.__m_mode.get() == 0:
            self.__m_arc.jump(ta)
        self.__m_mode.tweenTo(1.0 if solid else 0.0, now, 0.3, self.__m_inOut)
        self.__m_arc.springTo(ta, now, 0.3, 0.0)
        if self._indeterminate():
            self.__m_travel.stop()
            self.__m_spinFrom = now  # type: float | None
            self.__m_spinBase = self.__m_travel.get()  # type: float
        else:
            unit = C if self._determinate() else P  # type: float
            to = floor(self.__m_travel.get() / unit) * unit  # type: float
            self.__m_travel.springTo(to, now, 0.3, 0.0,
                                     onDone=lambda: self.__m_travel.jump(0.0) if self.__m_gen == g else None)
        self.updateGeometry()
        self.__m_motion.kick()

    def _frame(self, now, dt):
        """
        Infinite spin while indeterminate.
        :param now: float | int
        :param dt: float | int
        :return: bool
        """
        if self.__m_spinFrom is None:
            return False
        C = self._geo()[1]  # type: float
        sd = self.__m_spinDuration / 1000.0  # type: float
        self.__m_travel.value = self.__m_spinBase - ((now - self.__m_spinFrom) % sd) / sd * C
        return True

    def _ink(self):
        """
        :return: QColor
        """
        return self.__m_color if self.__m_color.isValid() else self.palette().windowText().color()

    def _labelText(self):
        """
        :return: str | unicode | QString
        """
        return u'' if self.__m_label is None else u'{}'.format(self.__m_label)

    # ---------- Qt overrides ----------
    def sizeHint(self):
        """
        :return: QSize
        """
        s = self.__m_size  # type: int
        lw = (s * 0.5 + textWidth(pxFont(self, self.__m_fontSize), self._labelText())) if self._labelText() else 0.0
        return QSize(int(s + lw + 6), int(max(s, self.__m_fontSize * 1.25)) + 6)

    def minimumSizeHint(self):
        """
        :return: QSize
        """
        return self.sizeHint()

    # ---------- Painting ----------
    def paintEvent(self, event):
        """
        :param event: QPaintEvent
        :return:
        """
        p = QPainter(self)  # type: QPainter
        p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing, True)
        s = float(self.__m_size)  # type: float
        text = self._labelText()  # type: str
        font = pxFont(self, self.__m_fontSize)  # type: QFont
        tw = textWidth(font, text) if text else 0.0  # type: float
        total = s + ((s * 0.5 + tw) if text else 0.0)  # type: float
        x0 = (self.width() - total) / 2.0  # type: float
        cy = self.height() / 2.0  # type: float
        ink = self._ink()  # type: QColor
        color = mixColor(self.__m_doneColor, mixColor(self.__m_errorColor, ink, clamp01(self.__m_err.get())),
                         clamp01(self.__m_tint.get()))  # type: QColor
        r, C, P = self._geo()
        sw = self.__m_strokeWidth  # type: float
        p.save()
        p.translate(x0, cy - s / 2.0)
        p.scale(s / 24.0, s / 24.0)
        box = QRectF(12 - r, 12 - r, 2 * r, 2 * r)  # type: QRectF
        fo = clamp01(self.__m_fillO.get()) * self.__m_fillOpacity  # type: float
        if fo > 0:
            p.setPen(Qt.NoPen)
            p.setBrush(withAlpha(color, fo))
            p.drawEllipse(box)
        to = clamp01(self.__m_trackO.get())  # type: float
        if to > 0:
            p.setPen(QPen(withAlpha(color, to), sw))
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(box)
        m = clamp01(self.__m_mode.get())  # type: float
        a = clamp01(self.__m_arc.get())  # type: float
        dash = max(0.0, IDLE_DASH * P + (a * C - IDLE_DASH * P) * m)  # type: float
        gap = max(0.0, (1 - IDLE_DASH) * P + ((1 - a) * C - (1 - IDLE_DASH) * P) * m)  # type: float
        ring = QPainterPath()  # type: QPainterPath
        ring.arcMoveTo(box, 90)
        ring.arcTo(box, 90, -360)
        pen = QPen(withAlpha(color, clamp01(self.__m_ringO.get())), sw)  # type: QPen
        pen.setCapStyle(Qt.RoundCap)
        if gap > 0.01:
            pen.setDashPattern([max(0.001, dash / sw), max(0.001, gap / sw)])
            pen.setDashOffset(self.__m_travel.get() / sw)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        if dash > 0.01:
            p.drawPath(ring)
        pen = QPen(color, sw)  # type: QPen
        pen.setCapStyle(Qt.RoundCap)
        pen.setJoinStyle(Qt.RoundJoin)
        p.setPen(pen)
        ck = self.__m_check.get()  # type: float
        if ck > 0:
            p.drawPath(polyPortion([((7.5, 12.25), (10.5, 15.25)), ((10.5, 15.25), (16.75, 8.75))], ck))
        cr = self.__m_cross.get()  # type: float
        if cr > 0:
            p.drawPath(polyPortion([((8.5, 8.5), (15.5, 15.5)), ((15.5, 8.5), (8.5, 15.5))], cr))
        p.restore()
        if text:
            lx = x0 + s * 1.5  # type: float
            lh = self.__m_fontSize * 1.25  # type: float
            rect = QRectF(lx, cy - lh / 2.0, tw + 2, lh)  # type: QRectF
            p.setFont(font)
            p.setOpacity(clamp01(self.__m_labelO.get()))
            p.setPen(ink)
            p.drawText(rect, Qt.AlignLeft | Qt.AlignVCenter, text)
            sk = clamp01(self.__m_strikeMv.get())  # type: float
            if sk > 0:
                h = max(1.0, self.__m_fontSize / 14.0)  # type: float
                if self.__m_reduce:
                    p.setOpacity(p.opacity() * sk)
                    sk = 1.0
                p.fillRect(QRectF(lx, cy - h / 2.0, tw * sk, h), ink)
        p.end()

    # ---------- Options ----------
    def getStatus(self):
        """
        :return: StatusMarkWidget.Status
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

    def getProgress(self):
        """
        :return: any
        """
        return self.__m_progress

    @pyqtSlot('QVariant')
    @pyqtSlot('QString')
    def setProgress(self, progress):
        """
        :param progress: any
        :return:
        """
        progress = progress  # type: any
        self.__m_progress = progress  # type: any
        self._statusChanged()

    def getLabel(self):
        """
        :return: any
        """
        return self.__m_label

    @pyqtSlot('QVariant')
    @pyqtSlot('QString')
    def setLabel(self, label):
        """
        :param label: any
        :return:
        """
        label = label  # type: any
        self.__m_label = label  # type: any
        self.updateGeometry()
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

    def getMarkSize(self):
        """
        :return: int
        """
        return self.__m_size

    @pyqtSlot(int)
    def setMarkSize(self, size):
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
        self.update()

    def getDashes(self):
        """
        :return: int
        """
        return self.__m_dashes

    @pyqtSlot(int)
    def setDashes(self, dashes):
        """
        :param dashes: int
        :return:
        """
        dashes = max(1, int(dashes))  # type: int
        if dashes == self.__m_dashes:
            return
        self.__m_dashes = dashes  # type: int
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

    def getSpinDuration(self):
        """
        :return: int
        """
        return self.__m_spinDuration

    @pyqtSlot(int)
    def setSpinDuration(self, spinDuration):
        """
        :param spinDuration: int
        :return:
        """
        spinDuration = max(100, int(spinDuration))  # type: int
        if spinDuration == self.__m_spinDuration:
            return
        self.__m_spinDuration = spinDuration  # type: int
        self._statusChanged()

    def getArcLength(self):
        """
        :return: float | int
        """
        return self.__m_arcLength

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setArcLength(self, arcLength):
        """
        :param arcLength: float | int
        :return:
        """
        arcLength = float(arcLength)  # type: float
        if arcLength == self.__m_arcLength:
            return
        self.__m_arcLength = arcLength  # type: float
        self._statusChanged()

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

    def getFillOpacity(self):
        """
        :return: float | int
        """
        return self.__m_fillOpacity

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setFillOpacity(self, fillOpacity):
        """
        :param fillOpacity: float | int
        :return:
        """
        fillOpacity = float(fillOpacity)  # type: float
        if fillOpacity == self.__m_fillOpacity:
            return
        self.__m_fillOpacity = fillOpacity  # type: float
        self.update()

    def isStrike(self):
        """
        :return: bool
        """
        return self.__m_strike

    @pyqtSlot(bool)
    @pyqtSlot(int)
    def setStrike(self, strike):
        """
        :param strike: bool
        :return:
        """
        strike = bool(strike)  # type: bool
        if strike == self.__m_strike:
            return
        self.__m_strike = strike  # type: bool
        self.update()

    def getStrikeDelay(self):
        """
        :return: int
        """
        return self.__m_strikeDelay

    @pyqtSlot(int)
    def setStrikeDelay(self, strikeDelay):
        """
        :param strikeDelay: int
        :return:
        """
        strikeDelay = max(0, int(strikeDelay))  # type: int
        if strikeDelay == self.__m_strikeDelay:
            return
        self.__m_strikeDelay = strikeDelay  # type: int
        self.update()

    # ---------- Properties ----------
    Q_ENUMS(Status)
    status = pyqtProperty(Status, fget=getStatus, fset=setStatus)  # type: pyqtProperty
    progress = pyqtProperty('QVariant', fget=getProgress, fset=setProgress)  # type: pyqtProperty
    label = pyqtProperty('QVariant', fget=getLabel, fset=setLabel)  # type: pyqtProperty
    color = pyqtProperty(QColor, fget=getColor, fset=setColor)  # type: pyqtProperty
    doneColor = pyqtProperty(QColor, fget=getDoneColor, fset=setDoneColor)  # type: pyqtProperty
    errorColor = pyqtProperty(QColor, fget=getErrorColor, fset=setErrorColor)  # type: pyqtProperty
    markSize = pyqtProperty(int, fget=getMarkSize, fset=setMarkSize)  # type: pyqtProperty
    strokeWidth = pyqtProperty(float, fget=getStrokeWidth, fset=setStrokeWidth)  # type: pyqtProperty
    dashes = pyqtProperty(int, fget=getDashes, fset=setDashes)  # type: pyqtProperty
    fontSize = pyqtProperty(float, fget=getFontSize, fset=setFontSize)  # type: pyqtProperty
    spinDuration = pyqtProperty(int, fget=getSpinDuration, fset=setSpinDuration)  # type: pyqtProperty
    arcLength = pyqtProperty(float, fget=getArcLength, fset=setArcLength)  # type: pyqtProperty
    drawDuration = pyqtProperty(int, fget=getDrawDuration, fset=setDrawDuration)  # type: pyqtProperty
    fillOpacity = pyqtProperty(float, fget=getFillOpacity, fset=setFillOpacity)  # type: pyqtProperty
    strike = pyqtProperty(bool, fget=isStrike, fset=setStrike)  # type: pyqtProperty
    strikeDelay = pyqtProperty(int, fget=getStrikeDelay, fset=setStrikeDelay)  # type: pyqtProperty
