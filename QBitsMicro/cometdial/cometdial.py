# -*- coding: utf-8 -*-
"""
CometDialWidget: a circular value dial, ported from React Bits "CometDial" (Micro).
- Press anywhere on the ring (outside the center dead zone) to jump there with a spring; drag to follow
  with a short exponential lag; flick to throw the value with momentum.
- A comet of K arc segments trails the head, longer and wider the faster the reading moves.
- Keyboard: arrows (Shift = x10), PageUp / PageDown, Home / End.
"""
from ManyQt.QtCore import Qt, QRectF, QPointF, QSize, pyqtSignal, pyqtSlot, pyqtProperty, QTimer, QElapsedTimer
from ManyQt.QtGui import QPainter, QColor, QPen, QPainterPath, QFont, QFontMetricsF
from ManyQt.QtWidgets import QWidget
from math import cos, sin, atan2, hypot, pi, exp, sqrt
from os import environ

R = 80.0  # type: float
DEAD = 44.0  # type: float
K = 12  # type: int
V_FULL = 4.0  # type: float
V_FLICK = 2.0  # type: float
TAU_FOLLOW = 0.06  # type: float
TAU_V = 0.05  # type: float
DECEL = 0.99  # type: float
DRAG_PX = 10.0  # type: float
STALE_MS = 80.0  # type: float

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


def velocityOf(hist):
    """
    :param hist: (list) [(ms, value), ...]
    :return: (float | int) units / s.
    """
    if len(hist) < 2:
        return 0.0
    a, b = hist[0], hist[-1]
    return (b[1] - a[1]) / max(1.0, b[0] - a[0]) * 1000.0


def decimalsOf(step):
    """
    :param step: float | int
    :return: int
    """
    s = repr(float(step)) if not float(step).is_integer() else '1'  # type: str
    return len(s) - s.index('.') - 1 if '.' in s else 0


def pointAt(deg):
    """
    :param deg: (float | int) SVG angle (clockwise from +x).
    :return: QPointF
    """
    a = deg * pi / 180.0  # type: float
    return QPointF(100.0 + cos(a) * R, 100.0 + sin(a) * R)


def arcPath(a0, a1):
    """
    :param a0: (float | int) degrees.
    :param a1: (float | int) degrees.
    :return: QPainterPath
    """
    rect = QRectF(100.0 - R, 100.0 - R, 2 * R, 2 * R)  # type: QRectF
    path = QPainterPath()  # type: QPainterPath
    path.arcMoveTo(rect, -a0)
    path.arcTo(rect, -a0, -(a1 - a0))
    return path


class CometDialWidget(QWidget):
    """
    CometDialWidget class.
    """

    valueChanged = pyqtSignal(float)  # type: pyqtSignal
    changeEnded = pyqtSignal(float, object)  # type: pyqtSignal

    def __init__(self, *args, **kwargs):
        """
        :param value: (float | int) current value (defaultValue alias).
        :param min: float | int
        :param max: float | int
        :param step: float | int
        :param unit: str | unicode | QString
        :param label: str | unicode | QString
        :param accent: QColor | Qt.GlobalColor | int | str | QString
        :param ink: QColor | Qt.GlobalColor | int | str | QString
        :param size: int
        :param sweep: float | int
        :param thickness: float | int
        :param speed: (float | int) 0..100, spring stiffness.
        :param tapBounce: float | int
        :param flickBounce: float | int
        :param momentum: float | int
        :param cometReach: (float | int) degrees.
        :param cometWidth: float | int
        :param disabled: bool
        :param valueChanged: callable | None (alias: onChange)
        :param changeEnded: callable | None (alias: onChangeEnd)
        :param args: any
        :param kwargs: any
        """
        value = kwargs.pop('value', kwargs.pop('defaultValue', 62))  # type: float
        min_ = kwargs.pop('min', 0)  # type: float
        max_ = kwargs.pop('max', 100)  # type: float
        step_ = kwargs.pop('step', 1)  # type: float
        unit = kwargs.pop('unit', '%')  # type: str
        label = kwargs.pop('label', 'Level')  # type: str
        accent = kwargs.pop('accent', '#f5f5f5')  # type: QColor
        ink = kwargs.pop('ink', '#fdfdfd')  # type: QColor
        size = kwargs.pop('size', 250)  # type: int
        sweep = kwargs.pop('sweep', 320)  # type: float
        thickness = kwargs.pop('thickness', 5)  # type: float
        speed = kwargs.pop('speed', 25)  # type: float
        tapBounce = kwargs.pop('tapBounce', 0.2)  # type: float
        flickBounce = kwargs.pop('flickBounce', 0.1)  # type: float
        momentum = kwargs.pop('momentum', 1)  # type: float
        cometReach = kwargs.pop('cometReach', 180)  # type: float
        cometWidth = kwargs.pop('cometWidth', 12)  # type: float
        disabled = kwargs.pop('disabled', False)  # type: bool
        valueChanged = kwargs.pop('valueChanged', kwargs.pop('onChange', None))  # type: callable | None
        changeEnded = kwargs.pop('changeEnded', kwargs.pop('onChangeEnd', None))  # type: callable | None
        super(CometDialWidget, self).__init__(*args, **kwargs)
        # Options.
        self.__m_value = float(value)  # type: float
        self.__m_min = float(min_)  # type: float
        self.__m_max = float(max_)  # type: float
        self.__m_step = max(0.0, float(step_))  # type: float
        self.__m_unit = '' if unit is None else u'{}'.format(unit)  # type: str
        self.__m_label = '' if label is None else u'{}'.format(label)  # type: str
        self.__m_accent = accent if isinstance(accent, QColor) else QColor(accent)  # type: QColor
        self.__m_ink = ink if isinstance(ink, QColor) else QColor(ink)  # type: QColor
        self.__m_size = max(60, int(size))  # type: int
        self.__m_sweep = min(359.0, max(10.0, float(sweep)))  # type: float
        self.__m_thickness = max(0.5, float(thickness))  # type: float
        self.__m_speed = min(100.0, max(0.0, float(speed)))  # type: float
        self.__m_tapBounce = float(tapBounce)  # type: float
        self.__m_flickBounce = float(flickBounce)  # type: float
        self.__m_momentum = float(momentum)  # type: float
        self.__m_cometReach = float(cometReach)  # type: float
        self.__m_cometWidth = float(cometWidth)  # type: float
        if callable(valueChanged):
            self.valueChanged.connect(valueChanged)
        if callable(changeEnded):
            self.changeEnded.connect(changeEnded)
        self.__m_reduce = prefersReducedMotionEnv()  # type: bool
        self.__m_value = self._snap(self.__m_value)  # type: float
        self.__m_motion = MotionClock(self, self._frame)  # type: MotionClock
        self.__m_reading = self.__m_motion.add(MotionValue(self.__m_value))  # type: MotionValue
        self.__m_grip = None  # type: dict | None
        self.__m_v = 0.0  # type: float
        self.__m_rPrev = None  # type: float | None
        self.__m_comet = []  # type: list
        self.setFocusPolicy(Qt.StrongFocus)
        self.setCursor(Qt.OpenHandCursor)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAccessibleName(self.__m_label)
        self.setDisabled(bool(disabled))

    # ---------- Helpers ----------
    def _range(self):
        """
        :return: float | int
        """
        return max(1e-9, self.__m_max - self.__m_min)

    def _start(self):
        """
        :return: (float | int) start angle, degrees.
        """
        return 90.0 + (360.0 - self.__m_sweep) / 2.0

    def _k(self):
        """
        :return: float | int
        """
        return 200.0 + clamp(self.__m_speed, 0.0, 100.0) / 100.0 * 700.0

    def _snap(self, v):
        """
        :param v: float | int
        :return: float | int
        """
        lo, hi, st = self.__m_min, self.__m_max, self.__m_step
        if st > 0:
            v = round((v - lo) / st) * st + lo
            v = round(v, decimalsOf(st))
        return float(clamp(v, lo, hi))

    def _commit(self, v, finished, detail=None):
        """
        :param v: float | int
        :param finished: bool
        :param detail: dict | None
        :return:
        """
        s = self._snap(v)  # type: float
        if s != self.__m_value:
            self.__m_value = s  # type: float
            self.valueChanged.emit(s)
        if finished:
            self.changeEnded.emit(s, detail or {'velocity': 0.0, 'bounce': self.__m_tapBounce})

    def _launch(self, to, bounce, velocity=None):
        """
        :param to: float | int
        :param bounce: float | int
        :param velocity: (float | None) units / s.
        :return:
        """
        r = self.__m_reading  # type: MotionValue
        if velocity is None:
            velocity = r.velocity
        if self.__m_reduce:
            r.jump(to)
        else:
            k = self._k()  # type: float
            r.physicsTo(to, self.__m_motion.now(), k, 2.0 * sqrt(k) * (1.0 - clamp(bounce, 0.0, 0.9)), 1.0,
                        velocity=velocity)
        self.__m_rPrev = None  # type: float | None
        self.__m_motion.kick()

    def _external(self):
        """
        setValue() from outside: spring to it.
        :return:
        """
        self.__m_value = self._snap(self.__m_value)  # type: float
        if self.__m_grip is None:
            self._launch(self.__m_value, self.__m_tapBounce)

    def _relimit(self):
        """
        :return:
        """
        self.__m_value = self._snap(self.__m_value)  # type: float
        self.__m_reading.jump(self.__m_value)
        self.update()

    def _viewBox(self):
        """
        :return: (tuple) (origin QPointF, scale) mapping the 200x200 viewBox into the widget.
        """
        s = float(self.__m_size)  # type: float
        return QPointF((self.width() - s) / 2.0, (self.height() - s) / 2.0), s / 200.0

    def _local(self, pos):
        """
        :param pos: QPointF
        :return: (tuple) viewBox coordinates relative to the center.
        """
        o, k = self._viewBox()
        return (pos.x() - o.x()) / k - 100.0, (pos.y() - o.y()) / k - 100.0

    def _angleAt(self, pos):
        """
        :param pos: QPointF
        :return: (float | int) value under the pointer.
        """
        x, y = self._local(pos)
        sweep = self.__m_sweep  # type: float
        gap = 360.0 - sweep  # type: float
        rel = (atan2(y, x) * 180.0 / pi - self._start() + 720.0) % 360.0  # type: float
        g = self.__m_grip  # type: dict | None
        if rel > sweep:
            if g and g.get('side'):
                rel = sweep if g['side'] == 'hi' else 0.0
            else:
                rel = sweep if rel < sweep + gap / 2.0 else 0.0
        elif g is not None:
            g['side'] = 'hi' if rel > sweep / 2.0 else 'lo'
        return self.__m_min + rel / sweep * self._range()

    def _frame(self, now, dt):
        """
        Follow the pointer, measure the reading's velocity and rebuild the comet.
        :param now: float | int
        :param dt: float | int
        :return: (bool) still moving.
        """
        dt = clamp(dt, 0.0, 0.05)  # type: float
        r = self.__m_reading  # type: MotionValue
        g = self.__m_grip  # type: dict | None
        if g is not None and g.get('at') is not None:
            if self.__m_reduce:
                r.jump(g['at'])
            else:
                r.value += (g['at'] - r.value) * (1.0 - exp(-dt / TAU_FOLLOW))
        val = r.get()  # type: float
        vRaw = 0.0 if (self.__m_rPrev is None or dt == 0 or self.__m_reduce) else \
            (val - self.__m_rPrev) / dt / self._range()  # type: float
        self.__m_rPrev = val  # type: float
        if dt > 0:
            self.__m_v += (vRaw - self.__m_v) * (1.0 - exp(-dt / TAU_V))
        moving = g is not None or r.isAnimating() or abs(self.__m_v) > 0.002  # type: bool
        if not moving:
            self.__m_v = 0.0  # type: float
            self.__m_rPrev = None  # type: float | None
        return moving

    # ---------- Qt overrides ----------
    def sizeHint(self):
        """
        :return: QSize
        """
        return QSize(self.__m_size, self.__m_size)

    def minimumSizeHint(self):
        """
        :return: QSize
        """
        return self.sizeHint()

    def mousePressEvent(self, e):
        """
        :param e: QMouseEvent
        :return:
        """
        if e.button() != Qt.LeftButton or self.__m_grip is not None:
            super(CometDialWidget, self).mousePressEvent(e)
            return
        x, y = self._local(e.localPos())
        if hypot(x, y) < DEAD:
            super(CometDialWidget, self).mousePressEvent(e)
            return
        self.setFocus(Qt.MouseFocusReason)
        self.__m_grip = dict(at=None, hist=[], side=None, moved=False, x0=e.localPos().x(), y0=e.localPos().y())
        at = self._angleAt(e.localPos())  # type: float
        self.__m_grip['hist'].append((self.__m_motion.now() * 1000.0, at))
        self.setCursor(Qt.ClosedHandCursor)
        self._commit(at, False)
        self._launch(self._snap(at), self.__m_tapBounce)
        e.accept()

    def mouseMoveEvent(self, e):
        """
        :param e: QMouseEvent
        :return:
        """
        g = self.__m_grip  # type: dict | None
        if g is None:
            super(CometDialWidget, self).mouseMoveEvent(e)
            return
        pos = e.localPos()
        if not g['moved']:
            if hypot(pos.x() - g['x0'], pos.y() - g['y0']) < DRAG_PX:
                return
            g['moved'] = True
            self.__m_reading.stop()
        g['at'] = self._angleAt(pos)
        g['hist'].append((self.__m_motion.now() * 1000.0, g['at']))
        if len(g['hist']) > 4:
            g['hist'].pop(0)
        self._commit(g['at'], False)
        self.__m_motion.kick()

    def mouseReleaseEvent(self, e):
        """
        :param e: QMouseEvent
        :return:
        """
        g = self.__m_grip  # type: dict | None
        if g is None or e.button() != Qt.LeftButton:
            super(CometDialWidget, self).mouseReleaseEvent(e)
            return
        self.__m_grip = None  # type: dict | None
        self.setCursor(Qt.OpenHandCursor)
        if not g['moved']:
            self._commit(self.__m_value, True)
            return
        stale = self.__m_motion.now() * 1000.0 - g['hist'][-1][0] > STALE_MS  # type: bool
        v = 0.0 if stale else velocityOf(g['hist'])  # type: float
        tb, fb = self.__m_tapBounce, self.__m_flickBounce
        bounce = tb + (fb - tb) * clamp(abs(v) / self._range() / V_FLICK, 0.0, 1.0)  # type: float
        at = g['at'] if g['at'] is not None else self.__m_value  # type: float
        to = self._snap(at + v / 1000.0 * (DECEL / (1.0 - DECEL)) * self.__m_momentum)  # type: float
        self._commit(to, True, {'velocity': v, 'bounce': bounce})
        self._launch(to, bounce, v)
        e.accept()

    def keyPressEvent(self, e):
        """
        :param e: QKeyEvent
        :return:
        """
        t, st = self.__m_value, self.__m_step
        big = 10 if e.modifiers() & Qt.ShiftModifier else 1  # type: int
        k = e.key()  # type: int
        if k in (Qt.Key_Right, Qt.Key_Up):
            to = t + st * big  # type: float
        elif k in (Qt.Key_Left, Qt.Key_Down):
            to = t - st * big  # type: float
        elif k == Qt.Key_PageUp:
            to = t + st * 10  # type: float
        elif k == Qt.Key_PageDown:
            to = t - st * 10  # type: float
        elif k == Qt.Key_Home:
            to = self.__m_min  # type: float
        elif k == Qt.Key_End:
            to = self.__m_max  # type: float
        else:
            super(CometDialWidget, self).keyPressEvent(e)
            return
        to = self._snap(to)  # type: float
        self.__m_reading.jump(to)
        self._commit(to, True)
        self.__m_motion.kick()
        e.accept()

    # ---------- Painting ----------
    def paintEvent(self, event):
        """
        :param event: QPaintEvent
        :return:
        """
        p = QPainter(self)  # type: QPainter
        p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing, True)
        if not self.isEnabled():
            p.setOpacity(0.55)
        o, k = self._viewBox()
        p.save()
        p.translate(o)
        p.scale(k, k)
        start = self._start()  # type: float
        sweep = self.__m_sweep  # type: float
        end = start + sweep  # type: float
        th = self.__m_thickness  # type: float
        pen = QPen(withAlpha(self.__m_ink, 0.24), th)  # type: QPen
        pen.setCapStyle(Qt.RoundCap)
        p.setBrush(Qt.NoBrush)
        p.setPen(pen)
        p.drawPath(arcPath(start, end))
        val = self.__m_reading.get()  # type: float
        f = clamp((val - self.__m_min) / self._range(), 0.0, 1.0)  # type: float
        ang = start + f * sweep  # type: float
        if f > 0.0005:
            pen.setColor(withAlpha(self.__m_accent, 0.7))
            p.setPen(pen)
            p.drawPath(arcPath(start, ang))
        # Comet.
        v = self.__m_v  # type: float
        s = clamp(abs(v) / V_FULL, 0.0, 1.0)  # type: float
        direction = 1 if v >= 0 else -1  # type: int
        seg = self.__m_cometReach * s / K  # type: float
        if seg >= 0.01:
            for j in range(K):
                if direction > 0:
                    a0, a1 = ang - (j + 1) * seg, ang - j * seg
                else:
                    a0, a1 = ang + j * seg, ang + (j + 1) * seg
                a0, a1 = clamp(a0, start, end), clamp(a1, start, end)
                if a1 - a0 < 0.01:
                    continue
                w = 1.0 - j / float(K)  # type: float
                pen.setColor(withAlpha(self.__m_accent, w * s))
                pen.setWidthF(th + self.__m_cometWidth * w * s)
                p.setPen(pen)
                p.drawPath(arcPath(a0, a1))
        p.setPen(Qt.NoPen)
        p.setBrush(self.__m_accent)
        p.drawEllipse(pointAt(ang), th * 1.8, th * 1.8)
        p.restore()
        # Readout.
        fig = round(self.__m_size * 0.16)  # type: float
        big = pxFont(self, fig, QFont.Weight(500), -0.04)  # type: QFont
        small = pxFont(self, fig * 0.5, QFont.Weight(500), -0.04)  # type: QFont
        shown = '{:.{}f}'.format(clamp(val, self.__m_min, self.__m_max), decimalsOf(self.__m_step))  # type: str
        unit = self.__m_unit  # type: str
        wb = textWidth(big, shown)  # type: float
        ws = textWidth(small, unit) if unit else 0.0  # type: float
        gap = fig * 0.06 if unit else 0.0  # type: float
        total = wb + gap + ws  # type: float
        cx, cy = self.width() / 2.0, self.height() / 2.0
        from_ = QFontMetricsF(big)  # type: QFontMetricsF
        base = cy + (from_.ascent() - from_.descent()) / 2.0  # type: float
        p.setPen(self.__m_ink)
        p.setFont(big)
        p.drawText(QPointF(cx - total / 2.0, base), shown)
        if unit:
            p.setOpacity(p.opacity() * 0.5)
            p.setFont(small)
            p.drawText(QPointF(cx - total / 2.0 + wb + gap, base), unit)
        p.end()

    # ---------- Options ----------
    def getValue(self):
        """
        :return: float | int
        """
        return self.__m_value

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setValue(self, value):
        """
        :param value: float | int
        :return:
        """
        value = float(value)  # type: float
        if value == self.__m_value:
            return
        self.__m_value = value  # type: float
        self._external()

    def getMinimum(self):
        """
        :return: float | int
        """
        return self.__m_min

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setMinimum(self, min_):
        """
        :param min_: float | int
        :return:
        """
        min_ = float(min_)  # type: float
        if min_ == self.__m_min:
            return
        self.__m_min = min_  # type: float
        self._relimit()

    def getMaximum(self):
        """
        :return: float | int
        """
        return self.__m_max

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setMaximum(self, max_):
        """
        :param max_: float | int
        :return:
        """
        max_ = float(max_)  # type: float
        if max_ == self.__m_max:
            return
        self.__m_max = max_  # type: float
        self._relimit()

    def getStep(self):
        """
        :return: float | int
        """
        return self.__m_step

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setStep(self, step_):
        """
        :param step_: float | int
        :return:
        """
        step_ = max(0.0, float(step_))  # type: float
        if step_ == self.__m_step:
            return
        self.__m_step = step_  # type: float
        self._relimit()

    def getUnit(self):
        """
        :return: str | unicode | QString
        """
        return self.__m_unit

    @pyqtSlot('QString')
    @pyqtSlot(str)
    def setUnit(self, unit):
        """
        :param unit: str | unicode | QString
        :return:
        """
        unit = '' if unit is None else u'{}'.format(unit)  # type: str
        if unit == self.__m_unit:
            return
        self.__m_unit = unit  # type: str
        self.update()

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
        self.setAccessibleName(self.__m_label)

    def getAccent(self):
        """
        :return: QColor
        """
        return self.__m_accent

    @pyqtSlot(QColor)
    @pyqtSlot(Qt.GlobalColor)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setAccent(self, accent):
        """
        :param accent: QColor | Qt.GlobalColor | int | str | QString
        :return:
        """
        accent = accent if isinstance(accent, QColor) else QColor(accent)  # type: QColor
        if accent == self.__m_accent:
            return
        self.__m_accent = accent  # type: QColor
        self.update()

    def getInk(self):
        """
        :return: QColor
        """
        return self.__m_ink

    @pyqtSlot(QColor)
    @pyqtSlot(Qt.GlobalColor)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setInk(self, ink):
        """
        :param ink: QColor | Qt.GlobalColor | int | str | QString
        :return:
        """
        ink = ink if isinstance(ink, QColor) else QColor(ink)  # type: QColor
        if ink == self.__m_ink:
            return
        self.__m_ink = ink  # type: QColor
        self.update()

    def getDialSize(self):
        """
        :return: int
        """
        return self.__m_size

    @pyqtSlot(int)
    def setDialSize(self, size):
        """
        :param size: int
        :return:
        """
        size = max(60, int(size))  # type: int
        if size == self.__m_size:
            return
        self.__m_size = size  # type: int
        self.updateGeometry()
        self.update()

    def getSweep(self):
        """
        :return: float | int
        """
        return self.__m_sweep

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setSweep(self, sweep):
        """
        :param sweep: float | int
        :return:
        """
        sweep = min(359.0, max(10.0, float(sweep)))  # type: float
        if sweep == self.__m_sweep:
            return
        self.__m_sweep = sweep  # type: float
        self.update()

    def getThickness(self):
        """
        :return: float | int
        """
        return self.__m_thickness

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setThickness(self, thickness):
        """
        :param thickness: float | int
        :return:
        """
        thickness = max(0.5, float(thickness))  # type: float
        if thickness == self.__m_thickness:
            return
        self.__m_thickness = thickness  # type: float
        self.update()

    def getSpeed(self):
        """
        :return: float | int
        """
        return self.__m_speed

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setSpeed(self, speed):
        """
        :param speed: float | int
        :return:
        """
        speed = min(100.0, max(0.0, float(speed)))  # type: float
        if speed == self.__m_speed:
            return
        self.__m_speed = speed  # type: float
        self.update()

    def getTapBounce(self):
        """
        :return: float | int
        """
        return self.__m_tapBounce

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setTapBounce(self, tapBounce):
        """
        :param tapBounce: float | int
        :return:
        """
        tapBounce = float(tapBounce)  # type: float
        if tapBounce == self.__m_tapBounce:
            return
        self.__m_tapBounce = tapBounce  # type: float
        self.update()

    def getFlickBounce(self):
        """
        :return: float | int
        """
        return self.__m_flickBounce

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setFlickBounce(self, flickBounce):
        """
        :param flickBounce: float | int
        :return:
        """
        flickBounce = float(flickBounce)  # type: float
        if flickBounce == self.__m_flickBounce:
            return
        self.__m_flickBounce = flickBounce  # type: float
        self.update()

    def getMomentum(self):
        """
        :return: float | int
        """
        return self.__m_momentum

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setMomentum(self, momentum):
        """
        :param momentum: float | int
        :return:
        """
        momentum = float(momentum)  # type: float
        if momentum == self.__m_momentum:
            return
        self.__m_momentum = momentum  # type: float
        self.update()

    def getCometReach(self):
        """
        :return: float | int
        """
        return self.__m_cometReach

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setCometReach(self, cometReach):
        """
        :param cometReach: float | int
        :return:
        """
        cometReach = float(cometReach)  # type: float
        if cometReach == self.__m_cometReach:
            return
        self.__m_cometReach = cometReach  # type: float
        self.update()

    def getCometWidth(self):
        """
        :return: float | int
        """
        return self.__m_cometWidth

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setCometWidth(self, cometWidth):
        """
        :param cometWidth: float | int
        :return:
        """
        cometWidth = float(cometWidth)  # type: float
        if cometWidth == self.__m_cometWidth:
            return
        self.__m_cometWidth = cometWidth  # type: float
        self.update()

    def isDisabled(self):
        """
        :return: bool
        """
        return not self.isEnabled()

    # ---------- Properties ----------
    value = pyqtProperty(float, fget=getValue, fset=setValue)  # type: pyqtProperty
    minimum = pyqtProperty(float, fget=getMinimum, fset=setMinimum)  # type: pyqtProperty
    maximum = pyqtProperty(float, fget=getMaximum, fset=setMaximum)  # type: pyqtProperty
    step = pyqtProperty(float, fget=getStep, fset=setStep)  # type: pyqtProperty
    unit = pyqtProperty('QString', fget=getUnit, fset=setUnit)  # type: pyqtProperty
    label = pyqtProperty('QString', fget=getLabel, fset=setLabel)  # type: pyqtProperty
    accent = pyqtProperty(QColor, fget=getAccent, fset=setAccent)  # type: pyqtProperty
    ink = pyqtProperty(QColor, fget=getInk, fset=setInk)  # type: pyqtProperty
    dialSize = pyqtProperty(int, fget=getDialSize, fset=setDialSize)  # type: pyqtProperty
    sweep = pyqtProperty(float, fget=getSweep, fset=setSweep)  # type: pyqtProperty
    thickness = pyqtProperty(float, fget=getThickness, fset=setThickness)  # type: pyqtProperty
    speed = pyqtProperty(float, fget=getSpeed, fset=setSpeed)  # type: pyqtProperty
    tapBounce = pyqtProperty(float, fget=getTapBounce, fset=setTapBounce)  # type: pyqtProperty
    flickBounce = pyqtProperty(float, fget=getFlickBounce, fset=setFlickBounce)  # type: pyqtProperty
    momentum = pyqtProperty(float, fget=getMomentum, fset=setMomentum)  # type: pyqtProperty
    cometReach = pyqtProperty(float, fget=getCometReach, fset=setCometReach)  # type: pyqtProperty
    cometWidth = pyqtProperty(float, fget=getCometWidth, fset=setCometWidth)  # type: pyqtProperty
    disabled = pyqtProperty(bool, fget=isDisabled, fset=QWidget.setDisabled)  # type: pyqtProperty
