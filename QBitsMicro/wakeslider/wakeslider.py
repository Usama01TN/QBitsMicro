# -*- coding: utf-8 -*-
"""
WakeSliderWidget: a slider made of bars, ported from React Bits "WakeSlider" (Micro).
- The lit head follows the value through a critically damped spring (glide); its speed, smoothed by a
  second spring, raises a cosine-shaped wake around the head, longer behind than ahead (skew).
- Click or drag anywhere on the bars; arrows / PageUp / PageDown / Home / End step it (instantly).
"""
from ManyQt.QtCore import Qt, QRectF, QPointF, QSize, pyqtSignal, pyqtSlot, pyqtProperty, QEasingCurve, QTimer, \
    QElapsedTimer
from ManyQt.QtGui import QPainter, QColor, QPainterPath, QFont, QFontMetricsF
from ManyQt.QtWidgets import QSizePolicy, QWidget
from math import cos, pi, floor, sqrt, exp
from os import environ

SETTLE = 9.23  # type: float
FULL_SPEED = 320.0  # type: float
MIN_REACH = 1.5  # type: float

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


def smoothstep01(s):
    """
    :param s: float | int
    :return: float | int
    """
    return s * s * (3 - 2 * s)


def snapValue(v, lo, hi, step):
    """
    :param v: float | int
    :param lo: float | int
    :param hi: float | int
    :param step: float | int
    :return: float | int
    """
    if not hi > lo:
        return lo
    if not step > 0:
        return clamp(v, lo, hi)
    lastWhole = lo + floor(round((hi - lo) / step, 6)) * step  # type: float
    grid = clamp(round((v - lo) / step) * step + lo, lo, lastWhole)  # type: float
    return round(hi if (lastWhole < hi and abs(v - hi) <= abs(v - grid)) else grid, 6)


class WakeSliderWidget(QWidget):
    """
    WakeSliderWidget class.
    """

    valueChanged = pyqtSignal(float)  # type: pyqtSignal

    def __init__(self, *args, **kwargs):
        """
        :param value: (float | int) (defaultValue alias).
        :param min: float | int
        :param max: float | int
        :param step: float | int
        :param bars: int
        :param height: int
        :param restHeight: float | int
        :param gap: float | int
        :param fillColor: QColor | Qt.GlobalColor | int | str | QString
        :param trackColor: QColor | Qt.GlobalColor | int | str | QString
        :param crestColor: (QColor | Qt.GlobalColor | int | str | QString) '' = no crest tint.
        :param sensitivity: float | int
        :param reach: (float | int) bars.
        :param skew: float | int
        :param glide: (float | int) s.
        :param smoothing: float | int
        :param showValue: bool
        :param valueColor: (QColor | Qt.GlobalColor | int | str | QString) '' = palette text (CSS inherit).
        :param formatValue: (any) callable(value) -> str.
        :param disabled: bool
        :param ariaLabel: str | unicode | QString
        :param valueChanged: callable | None (alias: onChange)
        :param args: any
        :param kwargs: any
        """
        value = kwargs.pop('value', kwargs.pop('defaultValue', 50))  # type: float
        min_ = kwargs.pop('min', 0)  # type: float
        max_ = kwargs.pop('max', 100)  # type: float
        step_ = kwargs.pop('step', 1)  # type: float
        bars = kwargs.pop('bars', 32)  # type: int
        height = kwargs.pop('height', 56)  # type: int
        restHeight = kwargs.pop('restHeight', 12)  # type: float
        gap = kwargs.pop('gap', 4)  # type: float
        fillColor = kwargs.pop('fillColor', '#f5f5f5')  # type: QColor
        trackColor = kwargs.pop('trackColor', '#27272a')  # type: QColor
        crestColor = kwargs.pop('crestColor', '')  # type: QColor
        sensitivity = kwargs.pop('sensitivity', 1)  # type: float
        reach = kwargs.pop('reach', 6)  # type: float
        skew = kwargs.pop('skew', 0.6)  # type: float
        glide = kwargs.pop('glide', 0.3)  # type: float
        smoothing = kwargs.pop('smoothing', 100)  # type: float
        showValue = kwargs.pop('showValue', False)  # type: bool
        valueColor = kwargs.pop('valueColor', '')  # type: QColor
        formatValue = kwargs.pop('formatValue', None)  # type: any
        disabled = kwargs.pop('disabled', False)  # type: bool
        ariaLabel = kwargs.pop('ariaLabel', 'Value')  # type: str
        valueChanged = kwargs.pop('valueChanged', kwargs.pop('onChange', None))  # type: callable | None
        super(WakeSliderWidget, self).__init__(*args, **kwargs)
        # Options.
        self.__m_value = float(value)  # type: float
        self.__m_min = float(min_)  # type: float
        self.__m_max = float(max_)  # type: float
        self.__m_step = max(0.0, float(step_))  # type: float
        self.__m_bars = max(2, int(bars))  # type: int
        self.__m_height = max(8, int(height))  # type: int
        self.__m_restHeight = float(restHeight)  # type: float
        self.__m_gap = float(gap)  # type: float
        self.__m_fillColor = fillColor if isinstance(fillColor, QColor) else QColor(fillColor)  # type: QColor
        self.__m_trackColor = trackColor if isinstance(trackColor, QColor) else QColor(trackColor)  # type: QColor
        self.__m_crestColor = crestColor if isinstance(crestColor, QColor) else QColor(crestColor)  # type: QColor
        self.__m_sensitivity = float(sensitivity)  # type: float
        self.__m_reach = float(reach)  # type: float
        self.__m_skew = float(skew)  # type: float
        self.__m_glide = max(0.02, float(glide))  # type: float
        self.__m_smoothing = max(1.0, float(smoothing))  # type: float
        self.__m_showValue = bool(showValue)  # type: bool
        self.__m_valueColor = valueColor if isinstance(valueColor, QColor) else QColor(valueColor)  # type: QColor
        self.__m_formatValue = formatValue  # type: any
        self.__m_ariaLabel = '' if ariaLabel is None else u'{}'.format(ariaLabel)  # type: str
        if callable(valueChanged):
            self.valueChanged.connect(valueChanged)
        self.__m_reduce = prefersReducedMotionEnv()  # type: bool
        self.__m_ease = bezierEasing(0.25, 0.1, 0.25, 1.0)  # type: QEasingCurve
        self.__m_motion = MotionClock(self, self._frame)  # type: MotionClock
        self.__m_value = clamp(self.__m_value, self.__m_min, self.__m_max)  # type: float
        self.__m_head = self.__m_motion.add(MotionValue(self._pct()))  # type: MotionValue
        self.__m_speed = self.__m_motion.add(MotionValue(0.0))  # type: MotionValue
        self.__m_prevHead = self.__m_head.get()  # type: float
        self.__m_lit = []  # type: list
        self.__m_drag = False  # type: bool
        self.setFocusPolicy(Qt.StrongFocus)
        self.setCursor(Qt.OpenHandCursor)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setAccessibleName(self.__m_ariaLabel)
        self._rebuild()
        self.setDisabled(bool(disabled))

    # ---------- Helpers ----------
    def _pct(self):
        """
        :return: float | int
        """
        lo, hi = self.__m_min, self.__m_max
        return (clamp(self.__m_value, lo, hi) - lo) / (hi - lo) * 100.0 if hi > lo else 0.0

    def _rebuild(self):
        """
        :return:
        """
        if not hasattr(self, '_WakeSliderWidget__m_lit'):
            return
        for mv in self.__m_lit:
            self.__m_motion.remove(mv)
        h = self.__m_head.get() / 100.0 * (self.__m_bars - 1)  # type: float
        self.__m_lit = [self.__m_motion.add(MotionValue(1.0 if i <= round(h) else 0.0)) for i in range(self.__m_bars)]
        self.update()

    def _target(self):
        """
        Spring the head to the value (useSpring(target)).
        :return:
        """
        if not hasattr(self, '_WakeSliderWidget__m_head'):
            return
        w0 = SETTLE / self.__m_glide  # type: float
        self.__m_head.physicsTo(self._pct(), self.__m_motion.now(), w0 * w0, 2 * w0, 1.0)
        self.__m_motion.kick()

    def _frame(self, now, dt):
        """
        Velocity of the head -> smoothed speed spring; bar on/off fades.
        :param now: float | int
        :param dt: float | int
        :return: bool
        """
        hv = self.__m_head.get()  # type: float
        raw = (hv - self.__m_prevHead) / dt if dt > 0 else 0.0  # type: float
        self.__m_prevHead = hv  # type: float
        wv = 2000.0 / self.__m_smoothing  # type: float
        self.__m_speed.physicsTo(raw, now, wv * wv, 2.5 * wv, 1.0)
        lit = int(round(hv / 100.0 * (self.__m_bars - 1)))  # type: int
        for i, mv in enumerate(self.__m_lit):
            t = 1.0 if i <= lit else 0.0  # type: float
            if mv.target != t:
                mv.tweenTo(t, now, 0.12, self.__m_ease)
        return abs(raw) > 0.01 or abs(self.__m_speed.get()) > 0.05

    def _track(self):
        """
        :return: QRectF
        """
        vw = 40.0 if self.__m_showValue else 0.0  # type: float
        h = float(max(self.__m_height, 44))  # type: float
        return QRectF(0, (self.height() - h) / 2.0, self.width() - vw, h)

    def _fmt(self, v):
        """
        :param v: float | int
        :return: str | unicode | QString
        """
        if callable(self.__m_formatValue):
            return u'{}'.format(self.__m_formatValue(v))
        return '{:g}'.format(v)

    def _commit(self, nxt):
        """
        :param nxt: float | int
        :return:
        """
        clean = snapValue(nxt, self.__m_min, self.__m_max, self.__m_step)  # type: float
        if clean == self.__m_value:
            return
        self.__m_value = clean  # type: float
        self._target()
        self.valueChanged.emit(clean)

    def _fromX(self, x):
        """
        :param x: float | int
        :return:
        """
        t = self._track()  # type: QRectF
        ratio = clamp((x - t.left()) / max(1.0, t.width()), 0.0, 1.0)  # type: float
        if self.layoutDirection() == Qt.RightToLeft:
            ratio = 1 - ratio
        self._commit(self.__m_min + ratio * (self.__m_max - self.__m_min))

    # ---------- Qt overrides ----------
    def sizeHint(self):
        """
        :return: QSize
        """
        return QSize(360, max(self.__m_height, 44) + 4)

    def minimumSizeHint(self):
        """
        :return: QSize
        """
        return QSize(self.__m_bars * 4, max(self.__m_height, 44))

    def mousePressEvent(self, e):
        """
        :param e: QMouseEvent
        :return:
        """
        if e.button() == Qt.LeftButton and self._track().contains(e.localPos()):
            self.setFocus(Qt.MouseFocusReason)
            self.__m_drag = True  # type: bool
            self.setCursor(Qt.ClosedHandCursor)
            self._fromX(e.localPos().x())
            e.accept()
            return
        super(WakeSliderWidget, self).mousePressEvent(e)

    def mouseMoveEvent(self, e):
        """
        :param e: QMouseEvent
        :return:
        """
        if self.__m_drag:
            self._fromX(e.localPos().x())
            return
        super(WakeSliderWidget, self).mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        """
        :param e: QMouseEvent
        :return:
        """
        if self.__m_drag and e.button() == Qt.LeftButton:
            self.__m_drag = False  # type: bool
            self.setCursor(Qt.OpenHandCursor)
            return
        super(WakeSliderWidget, self).mouseReleaseEvent(e)

    def keyPressEvent(self, e):
        """
        :param e: QKeyEvent
        :return:
        """
        v, st = self.__m_value, self.__m_step
        jumps = {Qt.Key_Right: v + st, Qt.Key_Up: v + st, Qt.Key_Left: v - st, Qt.Key_Down: v - st,
                 Qt.Key_PageUp: v + st * 10, Qt.Key_PageDown: v - st * 10, Qt.Key_Home: self.__m_min,
                 Qt.Key_End: self.__m_max}
        if e.key() not in jumps:
            super(WakeSliderWidget, self).keyPressEvent(e)
            return
        clean = snapValue(jumps[e.key()], self.__m_min, self.__m_max, st)  # type: float
        if clean != self.__m_value:
            self.__m_value = clean  # type: float
            p = self._pct()  # type: float
            self.__m_head.jump(p)
            self.__m_prevHead = p  # type: float
            self.__m_speed.jump(0.0)
            for i, mv in enumerate(self.__m_lit):
                mv.jump(1.0 if i <= round(p / 100.0 * (self.__m_bars - 1)) else 0.0)
            self.valueChanged.emit(clean)
            self.update()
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
            p.setOpacity(0.5)
        t = self._track()  # type: QRectF
        n = self.__m_bars  # type: int
        H = float(self.__m_height)  # type: float
        rest = min(self.__m_restHeight, H - 1) / H  # type: float
        h = self.__m_head.get() / 100.0 * (n - 1)  # type: float
        v = 0.0 if self.__m_reduce else self.__m_speed.get()  # type: float
        amp = smoothstep01(clamp(abs(v) * self.__m_sensitivity / FULL_SPEED, 0.0, 1.0))  # type: float
        d0 = 1 if v >= 0 else -1  # type: int
        r = MIN_REACH + (self.__m_reach - MIN_REACH) * amp  # type: float
        behind, ahead = r * (1 + self.__m_skew), r * (1 - 0.5 * self.__m_skew)
        gap = self.__m_gap  # type: float
        bw = (t.width() - gap * (n - 1)) / n  # type: float
        rtl = self.layoutDirection() == Qt.RightToLeft  # type: bool
        for i in range(n):
            d = i - h  # type: float
            R = behind if d * d0 < 0 else ahead  # type: float
            lift = amp * cos(pi * d / (2 * R)) ** 2 if abs(d) < R else 0.0  # type: float
            sc = rest + lift * (1 - rest)  # type: float
            bh = H * sc  # type: float
            col = i if not rtl else n - 1 - i  # type: int
            rect = QRectF(t.left() + col * (bw + gap), t.center().y() - bh / 2.0, bw, bh)  # type: QRectF
            rr = min(bw, bh) / 2.0  # type: float
            path = QPainterPath()  # type: QPainterPath
            path.addRoundedRect(rect, rr, rr)
            on = clamp01(self.__m_lit[i].get()) if i < len(self.__m_lit) else 0.0  # type: float
            p.fillPath(path, mixColor(self.__m_fillColor, self.__m_trackColor, on))
            if self.__m_crestColor.isValid() and lift > 0:
                p.fillPath(path, withAlpha(self.__m_crestColor, lift))
        if self.__m_showValue:
            p.setFont(pxFont(self, 13))
            p.setOpacity(p.opacity() * 0.6)
            p.setPen(self.__m_valueColor if self.__m_valueColor.isValid() else self.palette().windowText().color())
            p.drawText(QRectF(t.right(), t.top(), 40, t.height()), Qt.AlignRight | Qt.AlignVCenter, self._fmt(self.__m_value))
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
        self._target()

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
        self._target()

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
        self._target()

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
        self.update()

    def getBars(self):
        """
        :return: int
        """
        return self.__m_bars

    @pyqtSlot(int)
    def setBars(self, bars):
        """
        :param bars: int
        :return:
        """
        bars = max(2, int(bars))  # type: int
        if bars == self.__m_bars:
            return
        self.__m_bars = bars  # type: int
        self._rebuild()

    def getBarHeight(self):
        """
        :return: int
        """
        return self.__m_height

    @pyqtSlot(int)
    def setBarHeight(self, height):
        """
        :param height: int
        :return:
        """
        height = max(8, int(height))  # type: int
        if height == self.__m_height:
            return
        self.__m_height = height  # type: int
        self.updateGeometry()
        self.update()

    def getRestHeight(self):
        """
        :return: float | int
        """
        return self.__m_restHeight

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setRestHeight(self, restHeight):
        """
        :param restHeight: float | int
        :return:
        """
        restHeight = float(restHeight)  # type: float
        if restHeight == self.__m_restHeight:
            return
        self.__m_restHeight = restHeight  # type: float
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

    def getFillColor(self):
        """
        :return: QColor
        """
        return self.__m_fillColor

    @pyqtSlot(QColor)
    @pyqtSlot(Qt.GlobalColor)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setFillColor(self, fillColor):
        """
        :param fillColor: QColor | Qt.GlobalColor | int | str | QString
        :return:
        """
        fillColor = fillColor if isinstance(fillColor, QColor) else QColor(fillColor)  # type: QColor
        if fillColor == self.__m_fillColor:
            return
        self.__m_fillColor = fillColor  # type: QColor
        self.update()

    def getTrackColor(self):
        """
        :return: QColor
        """
        return self.__m_trackColor

    @pyqtSlot(QColor)
    @pyqtSlot(Qt.GlobalColor)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setTrackColor(self, trackColor):
        """
        :param trackColor: QColor | Qt.GlobalColor | int | str | QString
        :return:
        """
        trackColor = trackColor if isinstance(trackColor, QColor) else QColor(trackColor)  # type: QColor
        if trackColor == self.__m_trackColor:
            return
        self.__m_trackColor = trackColor  # type: QColor
        self.update()

    def getCrestColor(self):
        """
        :return: QColor
        """
        return self.__m_crestColor

    @pyqtSlot(QColor)
    @pyqtSlot(Qt.GlobalColor)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setCrestColor(self, crestColor):
        """
        :param crestColor: QColor | Qt.GlobalColor | int | str | QString
        :return:
        """
        crestColor = crestColor if isinstance(crestColor, QColor) else QColor(crestColor)  # type: QColor
        if crestColor == self.__m_crestColor:
            return
        self.__m_crestColor = crestColor  # type: QColor
        self.update()

    def getSensitivity(self):
        """
        :return: float | int
        """
        return self.__m_sensitivity

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setSensitivity(self, sensitivity):
        """
        :param sensitivity: float | int
        :return:
        """
        sensitivity = float(sensitivity)  # type: float
        if sensitivity == self.__m_sensitivity:
            return
        self.__m_sensitivity = sensitivity  # type: float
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

    def getSkew(self):
        """
        :return: float | int
        """
        return self.__m_skew

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setSkew(self, skew):
        """
        :param skew: float | int
        :return:
        """
        skew = float(skew)  # type: float
        if skew == self.__m_skew:
            return
        self.__m_skew = skew  # type: float
        self.update()

    def getGlide(self):
        """
        :return: float | int
        """
        return self.__m_glide

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setGlide(self, glide):
        """
        :param glide: float | int
        :return:
        """
        glide = max(0.02, float(glide))  # type: float
        if glide == self.__m_glide:
            return
        self.__m_glide = glide  # type: float
        self.update()

    def getSmoothing(self):
        """
        :return: float | int
        """
        return self.__m_smoothing

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setSmoothing(self, smoothing):
        """
        :param smoothing: float | int
        :return:
        """
        smoothing = max(1.0, float(smoothing))  # type: float
        if smoothing == self.__m_smoothing:
            return
        self.__m_smoothing = smoothing  # type: float
        self.update()

    def isShowValue(self):
        """
        :return: bool
        """
        return self.__m_showValue

    @pyqtSlot(bool)
    @pyqtSlot(int)
    def setShowValue(self, showValue):
        """
        :param showValue: bool
        :return:
        """
        showValue = bool(showValue)  # type: bool
        if showValue == self.__m_showValue:
            return
        self.__m_showValue = showValue  # type: bool
        self.updateGeometry()
        self.update()

    def getValueColor(self):
        """
        :return: QColor
        """
        return self.__m_valueColor

    @pyqtSlot(QColor)
    @pyqtSlot(Qt.GlobalColor)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setValueColor(self, valueColor):
        """
        :param valueColor: QColor | Qt.GlobalColor | int | str | QString
        :return:
        """
        valueColor = valueColor if isinstance(valueColor, QColor) else QColor(valueColor)  # type: QColor
        if valueColor == self.__m_valueColor:
            return
        self.__m_valueColor = valueColor  # type: QColor
        self.update()

    def getFormatValue(self):
        """
        :return: any
        """
        return self.__m_formatValue

    @pyqtSlot('QVariant')
    @pyqtSlot('QString')
    def setFormatValue(self, formatValue):
        """
        :param formatValue: any
        :return:
        """
        formatValue = formatValue  # type: any
        self.__m_formatValue = formatValue  # type: any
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
    value = pyqtProperty(float, fget=getValue, fset=setValue)  # type: pyqtProperty
    minimum = pyqtProperty(float, fget=getMinimum, fset=setMinimum)  # type: pyqtProperty
    maximum = pyqtProperty(float, fget=getMaximum, fset=setMaximum)  # type: pyqtProperty
    step = pyqtProperty(float, fget=getStep, fset=setStep)  # type: pyqtProperty
    bars = pyqtProperty(int, fget=getBars, fset=setBars)  # type: pyqtProperty
    barHeight = pyqtProperty(int, fget=getBarHeight, fset=setBarHeight)  # type: pyqtProperty
    restHeight = pyqtProperty(float, fget=getRestHeight, fset=setRestHeight)  # type: pyqtProperty
    gap = pyqtProperty(float, fget=getGap, fset=setGap)  # type: pyqtProperty
    fillColor = pyqtProperty(QColor, fget=getFillColor, fset=setFillColor)  # type: pyqtProperty
    trackColor = pyqtProperty(QColor, fget=getTrackColor, fset=setTrackColor)  # type: pyqtProperty
    crestColor = pyqtProperty(QColor, fget=getCrestColor, fset=setCrestColor)  # type: pyqtProperty
    sensitivity = pyqtProperty(float, fget=getSensitivity, fset=setSensitivity)  # type: pyqtProperty
    reach = pyqtProperty(float, fget=getReach, fset=setReach)  # type: pyqtProperty
    skew = pyqtProperty(float, fget=getSkew, fset=setSkew)  # type: pyqtProperty
    glide = pyqtProperty(float, fget=getGlide, fset=setGlide)  # type: pyqtProperty
    smoothing = pyqtProperty(float, fget=getSmoothing, fset=setSmoothing)  # type: pyqtProperty
    showValue = pyqtProperty(bool, fget=isShowValue, fset=setShowValue)  # type: pyqtProperty
    valueColor = pyqtProperty(QColor, fget=getValueColor, fset=setValueColor)  # type: pyqtProperty
    formatValue = pyqtProperty('QVariant', fget=getFormatValue, fset=setFormatValue)  # type: pyqtProperty
    disabled = pyqtProperty(bool, fget=isDisabled, fset=QWidget.setDisabled)  # type: pyqtProperty
    ariaLabel = pyqtProperty('QString', fget=getAriaLabel, fset=setAriaLabel)  # type: pyqtProperty
