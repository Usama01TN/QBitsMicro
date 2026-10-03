# -*- coding: utf-8 -*-
"""
LatticeLoaderWidget: a dot-matrix status loader, ported from React Bits "LatticeLoader" (Micro).
- A 3x3 or 4x4 grid of cells lights up in a looping pattern (arrow, dots, ripple, spiral, orbit,
  snake, sweep, spin, rain, pulse, or a custom {'cells', 'loop', 'scale', 'lit'} dict); each cell runs
  the same opacity keyframes offset by its unit * step * scale.
- done / error: the pattern fades out and a tick / cross mark fades in; the label crossfades to
  "Done in" / "Failed after" and the tenths-of-a-second timer freezes.
"""
from ManyQt.QtCore import Qt, QRectF, QPointF, QSize, QEvent, pyqtSlot, pyqtProperty, Q_ENUMS, QEasingCurve, QTimer, \
    QElapsedTimer
from ManyQt.QtGui import QPainter, QColor, QPainterPath, QFont, QFontDatabase, QFontMetricsF
from ManyQt.QtWidgets import QWidget
from math import sqrt, exp
from enum import IntEnum
from os import environ

PATTERNS = {
    'arrow': {3: {'cells': [1, 2, 3, 0, 1, 2, 1, 2, 3], 'loop': 7.2, 'scale': 1}},
    'dots': {3: {'cells': [0, 1, 2, 0, 1, 2, 0, 1, 2], 'loop': 3, 'scale': 2.4}},
    'ripple': {3: {'cells': [2, 1, 2, 1, 0, 1, 2, 1, 2], 'loop': 4.8, 'scale': 1.5}},
    'spiral': {3: {'cells': [0, 1, 2, 7, 8, 3, 6, 5, 4], 'loop': 9, 'scale': 1.2, 'lit': 0.35}},
    'orbit': {3: {'cells': [0, 1, 2, 7, None, 3, 6, 5, 4], 'loop': 8, 'scale': 1.2},
              4: {'cells': [0, 1, 2, 3, 11, None, None, 4, 10, None, None, 5, 9, 8, 7, 6], 'loop': 6, 'scale': 1.2,
                  'lit': 0.45}},
    'snake': {3: {'cells': [0, 1, 2, 5, 4, 3, 6, 7, 8], 'loop': 9, 'scale': 1, 'lit': 0.35},
              4: {'cells': [0, 1, 2, 3, 7, 6, 5, 4, 8, 9, 10, 11, 15, 14, 13, 12], 'loop': 16, 'scale': 1,
                  'lit': 0.25}},
    'sweep': {4: {'cells': [0, 1, 2, 3, 1, 2, 3, 4, 2, 3, 4, 5, 3, 4, 5, 6], 'loop': 5, 'scale': 1, 'lit': 0.45}},
    'spin': {4: {'cells': [0, 0, 1, 1, 0, 0, 1, 1, 3, 3, 2, 2, 3, 3, 2, 2], 'loop': 4, 'scale': 1.6, 'lit': 0.35}},
    'rain': {4: {'cells': [0, 2, 1, 3, 1, 3, 2, 4, 2, 4, 3, 5, 3, 5, 4, 6], 'loop': 4, 'scale': 1.2, 'lit': 0.35}},
    'pulse': {4: {'cells': [2, 1, 1, 2, 1, 0, 0, 1, 1, 0, 0, 1, 2, 1, 1, 2], 'loop': 2.4, 'scale': 2.5, 'lit': 0.45}},
}  # type: dict
PATTERN_NAMES = ['arrow', 'dots', 'ripple', 'spiral', 'orbit', 'snake', 'sweep', 'spin', 'rain', 'pulse']  # type: list
DEFAULT_PATTERN = {3: 'orbit', 4: 'sweep'}  # type: dict
MARKS = {3: {'done': [2, 3, 5, 7], 'error': [0, 2, 4, 6, 8]},
         4: {'done': [7, 8, 10, 13], 'error': [0, 3, 5, 6, 9, 10, 12, 15]}}  # type: dict
LIT_KEYS = {62: (0.18, 0.42, 0.62), 45: (0.13, 0.31, 0.45), 35: (0.10, 0.24, 0.35), 25: (0.07, 0.17, 0.25)}  # type: dict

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


def resolvePattern(pattern, grid):
    """
    :param pattern: (str | dict) name or custom {'cells', 'loop', 'scale', 'lit'}.
    :param grid: (int) 3 | 4.
    :return: dict
    """
    if isinstance(pattern, dict):
        cells = [pattern.get('cells', [])[i] if i < len(pattern.get('cells', [])) else None
                 for i in range(grid * grid)]
        top = max([0] + [v for v in cells if v is not None])
        return {'cells': cells, 'loop': pattern.get('loop', top + 4.2), 'scale': pattern.get('scale', 1),
                'lit': pattern.get('lit', 0.62)}
    named = PATTERNS.get(u'{}'.format(pattern), {}).get(grid)
    p = dict(named or PATTERNS[DEFAULT_PATTERN[grid]][grid])  # type: dict
    p.setdefault('lit', 0.62)
    return p


def fmtDs(ds):
    """
    :param ds: (int) tenths of a second.
    :return: str | unicode | QString
    """
    if ds < 600:
        return '{:.1f}s'.format(ds / 10.0)
    return '{}m {:.1f}s'.format(ds // 600, (ds % 600) / 10.0)


class LatticeLoaderWidget(QWidget):
    """
    LatticeLoaderWidget class.
    """

    class Status(IntEnum):
        """
        Status enumeration class.
        """
        Working = 0  # type: int
        Done = 1  # type: int
        Error = 2  # type: int

    Working = Status.Working  # type: int
    Done = Status.Done  # type: int
    Error = Status.Error  # type: int

    class Shape(IntEnum):
        """
        Shape enumeration class.
        """
        Round = 0  # type: int
        Square = 1  # type: int

    Round = Shape.Round  # type: int
    Square = Shape.Square  # type: int

    def __init__(self, *args, **kwargs):
        """
        :param label: str | unicode | QString
        :param doneLabel: str | unicode | QString
        :param errorLabel: str | unicode | QString
        :param status: Status | int | str
        :param pattern: (any) pattern name or custom dict.
        :param grid: (int) 3 | 4.
        :param shape: Shape | int | str
        :param color: (QColor | Qt.GlobalColor | int | str | QString) '' = palette text color.
        :param doneColor: QColor | Qt.GlobalColor | int | str | QString
        :param errorColor: QColor | Qt.GlobalColor | int | str | QString
        :param cellSize: float | int
        :param gap: float | int
        :param fontSize: float | int
        :param step: (float | int) ms per pattern unit.
        :param idleOpacity: float | int
        :param glow: bool
        :param glowColor: (QColor | Qt.GlobalColor | int | str | QString) '' = cell color.
        :param showTimer: bool
        :param elapsed: (any) float | None: seconds to display instead of the timer.
        :param args: any
        :param kwargs: any
        """
        label = kwargs.pop('label', 'Thinking')  # type: str
        doneLabel = kwargs.pop('doneLabel', 'Done in')  # type: str
        errorLabel = kwargs.pop('errorLabel', 'Failed after')  # type: str
        status = kwargs.pop('status', 'working')  # type: Status
        pattern = kwargs.pop('pattern', 'orbit')  # type: any
        grid = kwargs.pop('grid', 3)  # type: int
        shape = kwargs.pop('shape', 'round')  # type: Shape
        color = kwargs.pop('color', '')  # type: QColor
        doneColor = kwargs.pop('doneColor', '#22c55e')  # type: QColor
        errorColor = kwargs.pop('errorColor', '#ef4444')  # type: QColor
        cellSize = kwargs.pop('cellSize', 6)  # type: float
        gap = kwargs.pop('gap', 2)  # type: float
        fontSize = kwargs.pop('fontSize', 14)  # type: float
        step_ = kwargs.pop('step', 90)  # type: float
        idleOpacity = kwargs.pop('idleOpacity', 0.15)  # type: float
        glow = kwargs.pop('glow', False)  # type: bool
        glowColor = kwargs.pop('glowColor', '')  # type: QColor
        showTimer = kwargs.pop('showTimer', True)  # type: bool
        elapsed = kwargs.pop('elapsed', None)  # type: any
        super(LatticeLoaderWidget, self).__init__(*args, **kwargs)
        # Options.
        self.__m_label = '' if label is None else u'{}'.format(label)  # type: str
        self.__m_doneLabel = '' if doneLabel is None else u'{}'.format(doneLabel)  # type: str
        self.__m_errorLabel = '' if errorLabel is None else u'{}'.format(errorLabel)  # type: str
        self.__m_status = self._toStatus(status)  # type: Status
        self.__m_pattern = pattern  # type: any
        self.__m_grid = 4 if int(grid) == 4 else 3  # type: int
        self.__m_shape = self._toShape(shape)  # type: Shape
        self.__m_color = color if isinstance(color, QColor) else QColor(color)  # type: QColor
        self.__m_doneColor = doneColor if isinstance(doneColor, QColor) else QColor(doneColor)  # type: QColor
        self.__m_errorColor = errorColor if isinstance(errorColor, QColor) else QColor(errorColor)  # type: QColor
        self.__m_cellSize = max(1.0, float(cellSize))  # type: float
        self.__m_gap = max(0.0, float(gap))  # type: float
        self.__m_fontSize = max(4.0, float(fontSize))  # type: float
        self.__m_step = max(1.0, float(step_))  # type: float
        self.__m_idleOpacity = float(idleOpacity)  # type: float
        self.__m_glow = bool(glow)  # type: bool
        self.__m_glowColor = glowColor if isinstance(glowColor, QColor) else QColor(glowColor)  # type: QColor
        self.__m_showTimer = bool(showTimer)  # type: bool
        self.__m_elapsed = elapsed  # type: any
        self.__m_reduce = prefersReducedMotionEnv()  # type: bool
        self.__m_ease = bezierEasing(0.25, 0.1, 0.25, 1.0)  # type: QEasingCurve
        self.__m_easeOut = bezierEasing(0.23, 1.0, 0.32, 1.0)  # type: QEasingCurve
        self.__m_inOut = bezierEasing(0.77, 0.0, 0.175, 1.0)  # type: QEasingCurve
        self.__m_motion = MotionClock(self, self._frame)  # type: MotionClock
        work = 1.0 if self.__m_status == LatticeLoaderWidget.Working else 0.0  # type: float
        self.__m_run = self.__m_motion.add(MotionValue(work))  # type: MotionValue
        self.__m_markMv = self.__m_motion.add(MotionValue(1.0 - work))  # type: MotionValue
        self.__m_texts = [self.__m_motion.add(MotionValue(1.0 if i == int(self.__m_status) else 0.0)) for i in range(3)]
        self.__m_mark = 'done' if self.__m_status != LatticeLoaderWidget.Error else 'error'  # type: str
        self.__m_t0 = 0.0  # type: float
        self.__m_ds = 0  # type: int
        self.__m_started = None  # type: float | None
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self._statusChanged(first=True)

    @staticmethod
    def _toStatus(value):
        """
        :param value: Status | int | str
        :return: LatticeLoaderWidget.Status
        """
        if hasattr(value, 'encode'):
            return {'working': LatticeLoaderWidget.Status.Working, 'done': LatticeLoaderWidget.Status.Done, 'error': LatticeLoaderWidget.Status.Error}.get(value.strip().lower(), LatticeLoaderWidget.Status.Working)
        return LatticeLoaderWidget.Status(int(value))

    @staticmethod
    def _toShape(value):
        """
        :param value: Shape | int | str
        :return: LatticeLoaderWidget.Shape
        """
        if hasattr(value, 'encode'):
            return {'round': LatticeLoaderWidget.Shape.Round, 'square': LatticeLoaderWidget.Shape.Square}.get(value.strip().lower(), LatticeLoaderWidget.Shape.Round)
        return LatticeLoaderWidget.Shape(int(value))

    # ---------- Helpers ----------
    def _ink(self):
        """
        :return: QColor
        """
        return self.__m_color if self.__m_color.isValid() else self.palette().windowText().color()

    def _fonts(self):
        """
        :return: (tuple) label font, timer font.
        """
        mono = QFontDatabase.systemFont(QFontDatabase.FixedFont).family()  # type: str
        return (pxFont(self, self.__m_fontSize, QFont.Weight(500)),
                pxFont(self, self.__m_fontSize * 0.875, QFont.Normal, family=mono))

    def _labels(self):
        """
        :return: list[str]
        """
        return [self.__m_label, self.__m_doneLabel, self.__m_errorLabel]

    def _metrics(self):
        """
        :return: dict
        """
        lf, tf = self._fonts()
        n = self.__m_grid  # type: int
        gw = n * self.__m_cellSize + (n - 1) * self.__m_gap  # type: float
        gap = self.__m_fontSize * 0.625  # type: float
        lw = textWidth(lf, self._labels()[int(self.__m_status)])  # type: float
        tw = textWidth(tf, '00.0s') if self.__m_showTimer else 0.0  # type: float
        return dict(lf=lf, tf=tf, gw=gw, gap=gap, lw=lw, tw=tw,
                    w=gw + gap + lw + ((gap + tw) if self.__m_showTimer else 0.0),
                    h=max(gw, self.__m_fontSize * 1.2))

    def _statusChanged(self, first=False):
        """
        :param first: bool
        :return:
        """
        now = self.__m_motion.now()  # type: float
        work = self.__m_status == LatticeLoaderWidget.Working  # type: bool
        if not work:
            self.__m_mark = 'error' if self.__m_status == LatticeLoaderWidget.Error else 'done'  # type: str
        d = 0.0 if first else 1.0  # type: float
        self.__m_run.tweenTo(1.0 if work else 0.0, now, 0.2 * d, self.__m_ease)
        if work:
            self.__m_markMv.tweenTo(0.0, now, 0.16 * d, self.__m_easeOut)
            self.__m_started = now  # type: float | None
            self.__m_ds = 0  # type: int
        else:
            self.__m_markMv.tweenTo(1.0, now, 0.2 * d, self.__m_easeOut)
            self.__m_started = None  # type: float | None
        for i, mv in enumerate(self.__m_texts):
            mv.tweenTo(1.0 if i == int(self.__m_status) else 0.0, now, 0.2 * d, self.__m_ease)
        self.updateGeometry()
        self.__m_motion.kick()

    def _frame(self, now, dt):
        """
        :param now: float | int
        :param dt: float | int
        :return: (bool) keep running while working.
        """
        if self.__m_started is not None:
            self.__m_ds = int((now - self.__m_started) * 10)  # type: int
            return True
        return False

    def _cellOpacity(self, unit, now, pat):
        """
        :param unit: (float | None) pattern unit of the cell.
        :param now: (float | int) s.
        :param pat: dict
        :return: float | int
        """
        idle = self.__m_idleOpacity  # type: float
        if unit is None:
            return idle * 0.47
        peak = 0.7 if self.__m_reduce else 1.0  # type: float
        d = self.__m_step * pat['scale']  # type: float
        cycle = round(pat['loop'] * d) if not self.__m_reduce else 1400.0  # type: float
        delay = 0.0 if self.__m_reduce else round(unit * d)  # type: float
        t = now * 1000.0 - delay  # type: float
        if t < 0:
            return idle
        lit = int(round(pat.get('lit', 0.62) * 100))  # type: int
        a, b, c = LIT_KEYS.get(lit, LIT_KEYS[62])
        return sampleKeyframes([idle, peak, peak, idle, idle], [0.0, a, b, c, 1.0], (t % cycle) / cycle, self.__m_inOut)

    # ---------- Public API ----------
    def getElapsedSeconds(self):
        """
        :return: float | int
        """
        return self.__m_ds / 10.0

    # ---------- Qt overrides ----------
    def sizeHint(self):
        """
        :return: QSize
        """
        m = self._metrics()  # type: dict
        return QSize(int(m['w'] + 0.999) + 4, int(m['h'] + 0.999) + 8)

    def minimumSizeHint(self):
        """
        :return: QSize
        """
        return self.sizeHint()

    def showEvent(self, event):
        """
        :param event: QShowEvent
        :return:
        """
        super(LatticeLoaderWidget, self).showEvent(event)
        self.__m_motion.kick()

    def changeEvent(self, event):
        """
        :param event: QEvent
        :return:
        """
        super(LatticeLoaderWidget, self).changeEvent(event)
        if event.type() in (QEvent.FontChange, QEvent.PaletteChange):
            self.updateGeometry()
            self.update()

    # ---------- Painting ----------
    def paintEvent(self, event):
        """
        :param event: QPaintEvent
        :return:
        """
        m = self._metrics()  # type: dict
        p = QPainter(self)  # type: QPainter
        p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing, True)
        ink = self._ink()  # type: QColor
        x0 = (self.width() - m['w']) / 2.0  # type: float
        cy = self.height() / 2.0  # type: float
        n = self.__m_grid  # type: int
        cs, gp = self.__m_cellSize, self.__m_gap
        gy = cy - m['gw'] / 2.0  # type: float
        rad = cs / 2.0 if self.__m_shape == LatticeLoaderWidget.Round else max(1.0, cs * 0.25)  # type: float
        pat = resolvePattern(self.__m_pattern, n)  # type: dict
        now = self.__m_motion.now()  # type: float
        markColor = self.__m_errorColor if self.__m_mark == 'error' else self.__m_doneColor  # type: QColor

        def cell(i, color, alpha, glowColor):
            """
            :param i: int
            :param color: QColor
            :param alpha: float | int
            :param glowColor: QColor | None
            :return:
            """
            if alpha <= 0.002:
                return
            r = QRectF(x0 + (i % n) * (cs + gp), gy + (i // n) * (cs + gp), cs, cs)  # type: QRectF
            if glowColor is not None:
                for k in (1.2, 0.8, 0.45):
                    g = QPainterPath()  # type: QPainterPath
                    e = cs * k  # type: float
                    g.addRoundedRect(r.adjusted(-e, -e, e, e), rad + e, rad + e)
                    p.fillPath(g, withAlpha(glowColor, alpha * 0.12))
            path = QPainterPath()  # type: QPainterPath
            path.addRoundedRect(r, rad, rad)
            p.fillPath(path, withAlpha(color, alpha))

        run = clamp01(self.__m_run.get())  # type: float
        glowRun = (self.__m_glowColor if self.__m_glowColor.isValid() else ink) if self.__m_glow else None
        if run > 0:
            for i, unit in enumerate(pat['cells']):
                cell(i, ink, run * self._cellOpacity(unit, now, pat), glowRun if unit is not None else None)
        mk = clamp01(self.__m_markMv.get())  # type: float
        if mk > 0:
            p.save()
            c = QPointF(x0 + m['gw'] / 2.0, cy)  # type: QPointF
            sc = 1.0 if self.__m_reduce else 0.9 + 0.1 * self.__m_markMv.get()  # type: float
            p.translate(c)
            p.scale(sc, sc)
            p.translate(-c)
            on = MARKS[n][self.__m_mark]  # type: list
            glowMark = (self.__m_glowColor if self.__m_glowColor.isValid() else markColor) if self.__m_glow else None
            for i in range(n * n):
                if i in on:
                    cell(i, markColor, mk, glowMark)
                else:
                    cell(i, ink, mk * self.__m_idleOpacity, None)
            p.restore()
        x = x0 + m['gw'] + m['gap']  # type: float
        p.setFont(m['lf'])
        for i, text in enumerate(self._labels()):
            o = clamp01(self.__m_texts[i].get())  # type: float
            if o <= 0:
                continue
            p.setOpacity(o)
            p.setPen(ink)
            p.drawText(QRectF(x, cy - m['h'], textWidth(m['lf'], text) + 4, 2 * m['h']), Qt.AlignLeft | Qt.AlignVCenter, text)
        p.setOpacity(1.0)
        if self.__m_showTimer:
            ds = int(round(self.__m_elapsed * 10)) if self.__m_elapsed is not None else self.__m_ds  # type: int
            p.setFont(m['tf'])
            p.setOpacity(0.6)
            p.setPen(ink)
            p.drawText(QRectF(x + m['lw'] + m['gap'], cy - m['h'], m['tw'] + 40, 2 * m['h']),
                       Qt.AlignLeft | Qt.AlignVCenter, fmtDs(ds))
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

    def getErrorLabel(self):
        """
        :return: str | unicode | QString
        """
        return self.__m_errorLabel

    @pyqtSlot('QString')
    @pyqtSlot(str)
    def setErrorLabel(self, errorLabel):
        """
        :param errorLabel: str | unicode | QString
        :return:
        """
        errorLabel = '' if errorLabel is None else u'{}'.format(errorLabel)  # type: str
        if errorLabel == self.__m_errorLabel:
            return
        self.__m_errorLabel = errorLabel  # type: str
        self.updateGeometry()
        self.update()

    def getStatus(self):
        """
        :return: LatticeLoaderWidget.Status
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

    def getPattern(self):
        """
        :return: any
        """
        return self.__m_pattern

    @pyqtSlot('QVariant')
    @pyqtSlot('QString')
    def setPattern(self, pattern):
        """
        :param pattern: any
        :return:
        """
        pattern = pattern  # type: any
        self.__m_pattern = pattern  # type: any
        self.update()

    def getGrid(self):
        """
        :return: int
        """
        return self.__m_grid

    @pyqtSlot(int)
    def setGrid(self, grid):
        """
        :param grid: int
        :return:
        """
        grid = 4 if int(grid) == 4 else 3  # type: int
        if grid == self.__m_grid:
            return
        self.__m_grid = grid  # type: int
        self.updateGeometry()
        self.update()

    def getShape(self):
        """
        :return: LatticeLoaderWidget.Shape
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

    def getCellSize(self):
        """
        :return: float | int
        """
        return self.__m_cellSize

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setCellSize(self, cellSize):
        """
        :param cellSize: float | int
        :return:
        """
        cellSize = max(1.0, float(cellSize))  # type: float
        if cellSize == self.__m_cellSize:
            return
        self.__m_cellSize = cellSize  # type: float
        self.updateGeometry()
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
        gap = max(0.0, float(gap))  # type: float
        if gap == self.__m_gap:
            return
        self.__m_gap = gap  # type: float
        self.updateGeometry()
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
        fontSize = max(4.0, float(fontSize))  # type: float
        if fontSize == self.__m_fontSize:
            return
        self.__m_fontSize = fontSize  # type: float
        self.updateGeometry()
        self.update()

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
        step_ = max(1.0, float(step_))  # type: float
        if step_ == self.__m_step:
            return
        self.__m_step = step_  # type: float
        self.update()

    def getIdleOpacity(self):
        """
        :return: float | int
        """
        return self.__m_idleOpacity

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setIdleOpacity(self, idleOpacity):
        """
        :param idleOpacity: float | int
        :return:
        """
        idleOpacity = float(idleOpacity)  # type: float
        if idleOpacity == self.__m_idleOpacity:
            return
        self.__m_idleOpacity = idleOpacity  # type: float
        self.update()

    def isGlow(self):
        """
        :return: bool
        """
        return self.__m_glow

    @pyqtSlot(bool)
    @pyqtSlot(int)
    def setGlow(self, glow):
        """
        :param glow: bool
        :return:
        """
        glow = bool(glow)  # type: bool
        if glow == self.__m_glow:
            return
        self.__m_glow = glow  # type: bool
        self.update()

    def getGlowColor(self):
        """
        :return: QColor
        """
        return self.__m_glowColor

    @pyqtSlot(QColor)
    @pyqtSlot(Qt.GlobalColor)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setGlowColor(self, glowColor):
        """
        :param glowColor: QColor | Qt.GlobalColor | int | str | QString
        :return:
        """
        glowColor = glowColor if isinstance(glowColor, QColor) else QColor(glowColor)  # type: QColor
        if glowColor == self.__m_glowColor:
            return
        self.__m_glowColor = glowColor  # type: QColor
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

    # ---------- Properties ----------
    Q_ENUMS(Status)
    Q_ENUMS(Shape)
    label = pyqtProperty('QString', fget=getLabel, fset=setLabel)  # type: pyqtProperty
    doneLabel = pyqtProperty('QString', fget=getDoneLabel, fset=setDoneLabel)  # type: pyqtProperty
    errorLabel = pyqtProperty('QString', fget=getErrorLabel, fset=setErrorLabel)  # type: pyqtProperty
    status = pyqtProperty(Status, fget=getStatus, fset=setStatus)  # type: pyqtProperty
    pattern = pyqtProperty('QVariant', fget=getPattern, fset=setPattern)  # type: pyqtProperty
    grid = pyqtProperty(int, fget=getGrid, fset=setGrid)  # type: pyqtProperty
    shape = pyqtProperty(Shape, fget=getShape, fset=setShape)  # type: pyqtProperty
    color = pyqtProperty(QColor, fget=getColor, fset=setColor)  # type: pyqtProperty
    doneColor = pyqtProperty(QColor, fget=getDoneColor, fset=setDoneColor)  # type: pyqtProperty
    errorColor = pyqtProperty(QColor, fget=getErrorColor, fset=setErrorColor)  # type: pyqtProperty
    cellSize = pyqtProperty(float, fget=getCellSize, fset=setCellSize)  # type: pyqtProperty
    gap = pyqtProperty(float, fget=getGap, fset=setGap)  # type: pyqtProperty
    fontSize = pyqtProperty(float, fget=getFontSize, fset=setFontSize)  # type: pyqtProperty
    step = pyqtProperty(float, fget=getStep, fset=setStep)  # type: pyqtProperty
    idleOpacity = pyqtProperty(float, fget=getIdleOpacity, fset=setIdleOpacity)  # type: pyqtProperty
    glow = pyqtProperty(bool, fget=isGlow, fset=setGlow)  # type: pyqtProperty
    glowColor = pyqtProperty(QColor, fget=getGlowColor, fset=setGlowColor)  # type: pyqtProperty
    showTimer = pyqtProperty(bool, fget=isShowTimer, fset=setShowTimer)  # type: pyqtProperty
    elapsed = pyqtProperty('QVariant', fget=getElapsed, fset=setElapsed)  # type: pyqtProperty
