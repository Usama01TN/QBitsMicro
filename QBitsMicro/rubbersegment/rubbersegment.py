# -*- coding: utf-8 -*-
"""
RubberSegmentWidget: a segmented control, ported from React Bits "RubberSegment" (Micro).
- Clicking another segment first stretches the thumb over both slots (190 ms ease-out), then the
  leading edge springs into place and the trailing edge lands with a small squash.
- The thumb can be dragged with rubber-banding at the ends; release projects its momentum (glide)
  to choose a slot, and a flick always advances at least one slot.
- The active label is a copy clipped by the thumb, so text colors switch exactly at the thumb edge.
"""
from ManyQt.QtCore import Qt, QRectF, QPointF, QSize, QEvent, QTimer, pyqtSignal, pyqtSlot, pyqtProperty, Q_ENUMS, \
    QEasingCurve, QElapsedTimer
from ManyQt.QtGui import QPainter, QColor, QPainterPath, QFont, QFontMetricsF
from ManyQt.QtWidgets import QWidget
from math import sqrt, exp
from enum import IntEnum
from os import environ

DILATE = 0.19  # type: float
HANDOFF = 0.15  # type: float
FLICK = 110.0  # type: float
MAX_VELOCITY = 2000.0  # type: float
DEADZONE = 4.0  # type: float
SLOP = 10.0  # type: float
RUBBER = 0.55  # type: float
SIZES = {0: (28, 12, 10, 36), 1: (36, 13, 14, 44), 2: (44, 14, 18, 48)}  # type: dict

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


def rubber(over, dim):
    """
    :param over: (float | int) px past the end.
    :param dim: (float | int) thumb width.
    :return: float | int
    """
    return over * dim * RUBBER / (dim + RUBBER * abs(over))


def project(v, glide):
    """
    :param v: (float | int) px / s.
    :param glide: float | int
    :return: (float | int) projected travel, px.
    """
    d = 1.0 - 0.1 * pow(0.05, glide / 100.0)  # type: float
    return (v / 1000.0) * d / (1.0 - d)


def velocityOf(hist, now):
    """
    :param hist: (list) [(ms, x)]
    :param now: (float | int) ms.
    :return: (float | int) px / s.
    """
    recent = [h for h in hist if now - h[0] <= 100]  # type: list
    if len(recent) < 2:
        return 0.0
    (t0, x0), (t1, x1) = recent[0], recent[-1]
    return (x1 - x0) / (t1 - t0) * 1000.0 if t1 - t0 >= 8 else 0.0


def normItem(it):
    """
    :param it: str | dict
    :return: dict
    """
    if isinstance(it, dict):
        d = dict(it)  # type: dict
        d.setdefault('label', d.get('value', ''))
        d['value'] = u'{}'.format(d.get('value', d['label']))
        return d
    return {'value': u'{}'.format(it), 'label': u'{}'.format(it)}


class RubberSegmentWidget(QWidget):
    """
    RubberSegmentWidget class.
    """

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

    currentChanged = pyqtSignal('QString', int)  # type: pyqtSignal

    def __init__(self, *args, **kwargs):
        """
        :param items: list
        :param value: (str | unicode | QString) selected value (defaultValue alias); external changes jump.
        :param trackColor: QColor | Qt.GlobalColor | int | str | QString
        :param thumbColor: QColor | Qt.GlobalColor | int | str | QString
        :param textColor: QColor | Qt.GlobalColor | int | str | QString
        :param activeTextColor: QColor | Qt.GlobalColor | int | str | QString
        :param size: Size | int | str
        :param radius: int
        :param inset: int
        :param equalSlots: bool
        :param stretch: (float | int) % the thumb spans both slots while travelling.
        :param squash: (float | int) px.
        :param speed: float | int
        :param glide: float | int
        :param draggable: bool
        :param disabled: bool
        :param ariaLabel: str | unicode | QString
        :param currentChanged: callable | None (alias: onChange)
        :param args: any
        :param kwargs: any
        """
        items = kwargs.pop('items', ['Day', 'Week', 'Month', 'Year'])  # type: list
        value = kwargs.pop('value', kwargs.pop('defaultValue', ''))  # type: str
        trackColor = kwargs.pop('trackColor', '#27272a')  # type: QColor
        thumbColor = kwargs.pop('thumbColor', '#fafafa')  # type: QColor
        textColor = kwargs.pop('textColor', '#fafafa')  # type: QColor
        activeTextColor = kwargs.pop('activeTextColor', '#18181b')  # type: QColor
        size = kwargs.pop('size', 'md')  # type: Size
        radius = kwargs.pop('radius', 10)  # type: int
        inset = kwargs.pop('inset', 3)  # type: int
        equalSlots = kwargs.pop('equalSlots', True)  # type: bool
        stretch = kwargs.pop('stretch', 100)  # type: float
        squash = kwargs.pop('squash', 3)  # type: float
        speed = kwargs.pop('speed', 1)  # type: float
        glide = kwargs.pop('glide', 75)  # type: float
        draggable = kwargs.pop('draggable', True)  # type: bool
        disabled = kwargs.pop('disabled', False)  # type: bool
        ariaLabel = kwargs.pop('ariaLabel', 'Segmented control')  # type: str
        currentChanged = kwargs.pop('currentChanged', kwargs.pop('onChange', None))  # type: callable | None
        super(RubberSegmentWidget, self).__init__(*args, **kwargs)
        # Options.
        self.__m_items = [normItem(o) for o in (items or [])]  # type: list
        self.__m_value = '' if value is None else u'{}'.format(value)  # type: str
        self.__m_trackColor = trackColor if isinstance(trackColor, QColor) else QColor(trackColor)  # type: QColor
        self.__m_thumbColor = thumbColor if isinstance(thumbColor, QColor) else QColor(thumbColor)  # type: QColor
        self.__m_textColor = textColor if isinstance(textColor, QColor) else QColor(textColor)  # type: QColor
        self.__m_activeTextColor = activeTextColor if isinstance(activeTextColor, QColor) else QColor(activeTextColor)  # type: QColor
        self.__m_size = self._toSize(size)  # type: Size
        self.__m_radius = max(0, int(radius))  # type: int
        self.__m_inset = max(0, int(inset))  # type: int
        self.__m_equalSlots = bool(equalSlots)  # type: bool
        self.__m_stretch = float(stretch)  # type: float
        self.__m_squash = float(squash)  # type: float
        self.__m_speed = max(0.05, float(speed))  # type: float
        self.__m_glide = float(glide)  # type: float
        self.__m_draggable = bool(draggable)  # type: bool
        self.__m_ariaLabel = '' if ariaLabel is None else u'{}'.format(ariaLabel)  # type: str
        if callable(currentChanged):
            self.currentChanged.connect(currentChanged)
        self.__m_reduce = prefersReducedMotionEnv()  # type: bool
        self.__m_easeOut = bezierEasing(0.23, 1.0, 0.32, 1.0)  # type: QEasingCurve
        self.__m_ease = bezierEasing(0.25, 0.1, 0.25, 1.0)  # type: QEasingCurve
        self.__m_motion = MotionClock(self)  # type: MotionClock
        self.__m_edgeL = self.__m_motion.add(MotionValue(0.0))  # type: MotionValue
        self.__m_edgeR = self.__m_motion.add(MotionValue(0.0))  # type: MotionValue
        self.__m_slots = []  # type: list
        self.__m_hover = {}  # type: dict
        self.__m_hoverIdx = -1  # type: int
        self.__m_press = {}  # type: dict
        self.__m_drag = None  # type: dict | None
        self.__m_gen = 0  # type: int
        self.__m_handoff = QTimer(self)  # type: QTimer
        self.__m_handoff.setSingleShot(True)
        self.__m_pending = None  # type: int | None
        self.__m_handoff.timeout.connect(self._handoff)
        if not self.__m_value and self.__m_items:
            self.__m_value = self.__m_items[0]['value']  # type: str
        self.__m_committed = self._index()  # type: int
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMouseTracking(True)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAccessibleName(self.__m_ariaLabel)
        self._measure()
        self.setDisabled(bool(disabled))

    @staticmethod
    def _toSize(value):
        """
        :param value: Size | int | str
        :return: RubberSegmentWidget.Size
        """
        if hasattr(value, 'encode'):
            return {'sm': RubberSegmentWidget.Size.Sm, 'md': RubberSegmentWidget.Size.Md, 'lg': RubberSegmentWidget.Size.Lg}.get(value.strip().lower(), RubberSegmentWidget.Size.Sm)
        return RubberSegmentWidget.Size(int(value))

    # ---------- Helpers ----------
    def _index(self):
        """
        :return: int
        """
        for i, it in enumerate(self.__m_items):
            if it['value'] == self.__m_value:
                return i
        return 0

    def _font(self):
        """
        :return: QFont
        """
        return pxFont(self, SIZES[int(self.__m_size)][1], QFont.Weight(500))

    def _measure(self):
        """
        Slot geometry (inner coordinates, after the inset).
        :return:
        """
        if not hasattr(self, '_RubberSegmentWidget__m_edgeL'):
            return
        h, fs, pad, mn = SIZES[int(self.__m_size)]
        f = self._font()  # type: QFont
        widths = [max(float(mn), pad * 2 + textWidth(f, it['label'])) for it in self.__m_items]  # type: list
        if self.__m_equalSlots and widths:
            widths = [max(widths)] * len(widths)
        x = 0.0  # type: float
        self.__m_slots = []  # type: list
        for w in widths:
            self.__m_slots.append((x, x + w))
            x += w
        for i in range(len(self.__m_items)):
            self.__m_hover.setdefault(i, self.__m_motion.add(MotionValue(0.0)))
            self.__m_press.setdefault(i, self.__m_motion.add(MotionValue(1.0)))
        self._jumpTo(self.__m_committed)
        self.updateGeometry()
        self.update()

    def _innerW(self):
        """
        :return: float | int
        """
        return self.__m_slots[-1][1] if self.__m_slots else 0.0

    def _track(self):
        """
        :return: QRectF
        """
        h = float(SIZES[int(self.__m_size)][0])  # type: float
        w = self._innerW() + 2 * self.__m_inset  # type: float
        return QRectF((self.width() - w) / 2.0, (self.height() - h) / 2.0, w, h)

    def _t(self, s):
        """
        :param s: (float | int) s at speed 1.
        :return: float | int
        """
        return s / self.__m_speed

    def _jumpTo(self, i):
        """
        :param i: int
        :return:
        """
        if not (0 <= i < len(self.__m_slots)):
            return
        self.__m_handoff.stop()
        self.__m_gen += 1
        self.__m_edgeL.jump(self.__m_slots[i][0])
        self.__m_edgeR.jump(self.__m_slots[i][1])
        self.update()

    def _external(self):
        """
        :return:
        """
        i = self._index()  # type: int
        if self.__m_drag is None and i != self.__m_committed:
            self.__m_committed = i  # type: int
            self._jumpTo(i)

    def _commit(self, i):
        """
        :param i: int
        :return:
        """
        self.__m_committed = i  # type: int
        if self.__m_items[i]['value'] == self.__m_value:
            return
        self.__m_value = self.__m_items[i]['value']  # type: str
        self.currentChanged.emit(self.__m_value, i)

    def _land(self, to, v, flick, withSquash):
        """
        :param to: int
        :param v: (float | None) release velocity, px / s.
        :param flick: bool
        :param withSquash: bool
        :return:
        """
        if not (0 <= to < len(self.__m_slots)):
            return
        l, r = self.__m_slots[to]
        self.__m_gen += 1
        g = self.__m_gen  # type: int
        now = self.__m_motion.now()  # type: float
        eL, eR = self.__m_edgeL, self.__m_edgeR
        d = (1 if (l + r) / 2.0 - (eL.get() + eR.get()) / 2.0 >= 0 else -1)  # type: int
        lead, leadTo, trail, trailTo = (eR, r, eL, l) if d > 0 else (eL, l, eR, r)

        def vel(mv):
            """
            :param mv: MotionValue
            :return: float | int
            """
            return clamp(mv.velocity if v is None else v, -MAX_VELOCITY, MAX_VELOCITY)

        if flick:
            lead.springTo(leadTo, now, self._t(0.4), 0.2, velocity=vel(lead))
        else:
            lead.springTo(leadTo, now, self._t(0.3), 0.0, velocity=vel(lead))
        tv = vel(trail)  # type: float
        if not withSquash or self.__m_squash <= 0:
            trail.springTo(trailTo, now, self._t(0.3), 0.0, velocity=tv)
        else:
            def relax():
                """
                :return:
                """
                if self.__m_gen == g:
                    trail.springTo(trailTo, self.__m_motion.now(), self._t(0.16), 0.0)
                    self.__m_motion.kick()

            trail.springTo(trailTo + d * self.__m_squash, now, self._t(0.3), 0.0, velocity=tv, onDone=relax)
        self.__m_motion.kick()

    def _travel(self, a, b):
        """
        :param a: (int) from slot.
        :param b: (int) to slot.
        :return:
        """
        self.__m_handoff.stop()
        self.__m_gen += 1
        al, ar = self.__m_slots[a]
        bl, br = self.__m_slots[b]
        if self.__m_reduce:
            self._jumpTo(b)
            return
        u = self.__m_stretch / 100.0  # type: float
        now = self.__m_motion.now()  # type: float
        self.__m_edgeL.tweenTo(bl + (min(al, bl) - bl) * u, now, self._t(DILATE), self.__m_easeOut)
        self.__m_edgeR.tweenTo(br + (max(ar, br) - br) * u, now, self._t(DILATE), self.__m_easeOut)
        self.__m_pending = b  # type: int | None
        self.__m_handoff.start(int(self._t(HANDOFF) * 1000))
        self.__m_motion.kick()

    def _handoff(self):
        """
        :return:
        """
        if self.__m_pending is not None:
            self._land(self.__m_pending, None, False, True)

    def _localX(self, pos):
        """
        :param pos: QPointF
        :return: float | int
        """
        return pos.x() - self._track().left() - self.__m_inset

    def _slotAt(self, pos):
        """
        :param pos: QPointF
        :return: int
        """
        if not self._track().contains(pos):
            return -1
        x = self._localX(pos)  # type: float
        for i, (l, r) in enumerate(self.__m_slots):
            if l <= x < r:
                return i
        return -1

    def _nearest(self, x):
        """
        :param x: float | int
        :return: int
        """
        best = 0  # type: int
        for i, (l, r) in enumerate(self.__m_slots):
            bl, br = self.__m_slots[best]
            if abs((l + r) / 2.0 - x) < abs((bl + br) / 2.0 - x):
                best = i
        return best

    # ---------- Qt overrides ----------
    def sizeHint(self):
        """
        :return: QSize
        """
        t = self._track()  # type: QRectF
        return QSize(int(t.width() + 0.999) + 8, int(t.height()) + 8)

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
        super(RubberSegmentWidget, self).changeEvent(event)
        if event.type() == QEvent.FontChange:
            self._measure()

    def mousePressEvent(self, e):
        """
        :param e: QMouseEvent
        :return:
        """
        i = self._slotAt(e.localPos()) if e.button() == Qt.LeftButton else -1  # type: int
        if i < 0 or self.__m_drag is not None:
            super(RubberSegmentWidget, self).mousePressEvent(e)
            return
        self.setFocus(Qt.MouseFocusReason)
        x = self._localX(e.localPos())  # type: float
        now = self.__m_motion.now() * 1000.0  # type: float
        onThumb = self.__m_draggable and self.__m_edgeL.get() <= x <= self.__m_edgeR.get()  # type: bool
        self.__m_drag = dict(x0=x, slot=i, onThumb=onThumb, live=False, offset=0.0, w=0.0, hist=[(now, x)])
        if onThumb:
            self.__m_handoff.stop()
            self.__m_gen += 1
            self.__m_edgeL.stop()
            self.__m_edgeR.stop()
        elif not self.__m_reduce:
            self.__m_press[i].tweenTo(0.96, self.__m_motion.now(), 0.16, self.__m_easeOut)
            self.__m_motion.kick()
        e.accept()

    def mouseMoveEvent(self, e):
        """
        :param e: QMouseEvent
        :return:
        """
        d = self.__m_drag  # type: dict | None
        if d is None:
            i = self._slotAt(e.localPos())  # type: int
            if i != self.__m_hoverIdx:
                now = self.__m_motion.now()  # type: float
                for k in (self.__m_hoverIdx, i):
                    if k in self.__m_hover:
                        self.__m_hover[k].tweenTo(1.0 if k == i else 0.0, now, 0.16, self.__m_ease)
                self.__m_hoverIdx = i  # type: int
                self.__m_motion.kick()
            x = self._localX(e.localPos())  # type: float
            onThumb = i >= 0 and self.__m_edgeL.get() <= x <= self.__m_edgeR.get()  # type: bool
            self.setCursor(Qt.OpenHandCursor if (onThumb and self.__m_draggable) else
                           Qt.PointingHandCursor if i >= 0 else Qt.ArrowCursor)
            super(RubberSegmentWidget, self).mouseMoveEvent(e)
            return
        if not d['onThumb']:
            return
        x = self._localX(e.localPos())  # type: float
        d['hist'].append((self.__m_motion.now() * 1000.0, x))
        if len(d['hist']) > 8:
            d['hist'].pop(0)
        if not d['live']:
            if abs(x - d['x0']) < DEADZONE:
                return
            d['live'] = True
            d['offset'] = x - self.__m_edgeL.get()
            d['w'] = self.__m_edgeR.get() - self.__m_edgeL.get()
            self.setCursor(Qt.ClosedHandCursor)
        width = self._innerW()  # type: float
        l = x - d['offset']  # type: float
        maxL = width - d['w']  # type: float
        eL, eR = self.__m_edgeL, self.__m_edgeR
        if self.__m_reduce:
            c = clamp(l, 0.0, maxL)  # type: float
            eL.value, eR.value = c, c + d['w']
        elif l < 0:
            eL.value, eR.value = 0.0, d['w'] - rubber(-l, d['w'])
        elif l > maxL:
            eR.value, eL.value = width, maxL + rubber(l - maxL, d['w'])
        else:
            eL.value, eR.value = l, l + d['w']
        now = self.__m_motion.now() * 1000.0  # type: float
        v = velocityOf(d['hist'], now)  # type: float
        eL.velocity = eR.velocity = v
        self.update()

    def mouseReleaseEvent(self, e):
        """
        :param e: QMouseEvent
        :return:
        """
        d = self.__m_drag  # type: dict | None
        if d is None or e.button() != Qt.LeftButton:
            super(RubberSegmentWidget, self).mouseReleaseEvent(e)
            return
        self.__m_drag = None  # type: dict | None
        self.__m_press[d['slot']].tweenTo(1.0, self.__m_motion.now(), 0.16, self.__m_easeOut)
        self.__m_motion.kick()
        x = self._localX(e.localPos())  # type: float
        if not d['live']:
            if abs(x - d['x0']) <= SLOP and d['slot'] != self.__m_committed:
                a = self.__m_committed  # type: int
                self._commit(d['slot'])
                self._travel(a, d['slot'])
            return
        v = velocityOf(d['hist'], self.__m_motion.now() * 1000.0)  # type: float
        flick = abs(v) > FLICK  # type: bool
        to = self._nearest((self.__m_edgeL.get() + self.__m_edgeR.get()) / 2.0 + project(v, self.__m_glide))  # type: int
        if flick and to == self.__m_committed:
            to = int(clamp(to + (1 if v > 0 else -1), 0, len(self.__m_items) - 1))
        self._commit(to)
        if self.__m_reduce:
            self._jumpTo(to)
        else:
            self._land(to, v, flick, flick)

    def leaveEvent(self, e):
        """
        :param e: QEvent
        :return:
        """
        for k, mv in self.__m_hover.items():
            mv.tweenTo(0.0, self.__m_motion.now(), 0.16, self.__m_ease)
        self.__m_hoverIdx = -1  # type: int
        self.__m_motion.kick()
        super(RubberSegmentWidget, self).leaveEvent(e)

    def keyPressEvent(self, e):
        """
        :param e: QKeyEvent
        :return:
        """
        k = e.key()  # type: int
        i = self._index()  # type: int
        last = len(self.__m_items) - 1  # type: int
        if k in (Qt.Key_Right, Qt.Key_Down):
            nxt = min(last, i + 1)  # type: int
        elif k in (Qt.Key_Left, Qt.Key_Up):
            nxt = max(0, i - 1)  # type: int
        elif k == Qt.Key_Home:
            nxt = 0  # type: int
        elif k == Qt.Key_End:
            nxt = last  # type: int
        else:
            super(RubberSegmentWidget, self).keyPressEvent(e)
            return
        if nxt != i:
            self._commit(nxt)
            self._jumpTo(nxt)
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
        track = QPainterPath()  # type: QPainterPath
        track.addRoundedRect(t, self.__m_radius, self.__m_radius)
        p.fillPath(track, self.__m_trackColor)
        ins = float(self.__m_inset)  # type: float
        ox, oy = t.left() + ins, t.top() + ins
        ih = t.height() - 2 * ins  # type: float
        tr = max(0.0, self.__m_radius - ins)  # type: float
        font = self._font()  # type: QFont
        p.setFont(font)
        base = p.opacity()  # type: float
        for i, it in enumerate(self.__m_items):
            l, r = self.__m_slots[i]
            cell = QRectF(ox + l, oy, r - l, ih)  # type: QRectF
            on = i == self._index()  # type: bool
            hv = 0.0 if on else clamp01(self.__m_hover[i].get())  # type: float
            sc = self.__m_press[i].get()  # type: float
            p.save()
            p.translate(cell.center())
            p.scale(sc, sc)
            p.translate(-cell.center())
            p.setOpacity(base * (0.7 + 0.2 * hv))
            p.setPen(self.__m_textColor)
            p.drawText(cell, Qt.AlignCenter, it['label'])
            p.restore()
        eL = max(0.0, self.__m_edgeL.get())  # type: float
        eR = min(self._innerW(), self.__m_edgeR.get())  # type: float
        if eR > eL:
            thumb = QRectF(ox + eL, oy, eR - eL, ih)  # type: QRectF
            tp = QPainterPath()  # type: QPainterPath
            tp.addRoundedRect(thumb, tr, tr)
            p.save()
            p.setClipPath(tp)
            p.fillPath(tp, self.__m_thumbColor)
            p.setOpacity(base)
            p.setPen(self.__m_activeTextColor)
            for i, it in enumerate(self.__m_items):
                l, r = self.__m_slots[i]
                p.drawText(QRectF(ox + l, oy, r - l, ih), Qt.AlignCenter, it['label'])
            p.restore()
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
        items = [normItem(o) for o in (items or [])]  # type: list
        self.__m_items = items  # type: list
        self._measure()

    def getValue(self):
        """
        :return: str | unicode | QString
        """
        return self.__m_value

    @pyqtSlot('QString')
    @pyqtSlot(str)
    def setValue(self, value):
        """
        :param value: str | unicode | QString
        :return:
        """
        value = '' if value is None else u'{}'.format(value)  # type: str
        if value == self.__m_value:
            return
        self.__m_value = value  # type: str
        self._external()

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

    def getThumbColor(self):
        """
        :return: QColor
        """
        return self.__m_thumbColor

    @pyqtSlot(QColor)
    @pyqtSlot(Qt.GlobalColor)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setThumbColor(self, thumbColor):
        """
        :param thumbColor: QColor | Qt.GlobalColor | int | str | QString
        :return:
        """
        thumbColor = thumbColor if isinstance(thumbColor, QColor) else QColor(thumbColor)  # type: QColor
        if thumbColor == self.__m_thumbColor:
            return
        self.__m_thumbColor = thumbColor  # type: QColor
        self.update()

    def getTextColor(self):
        """
        :return: QColor
        """
        return self.__m_textColor

    @pyqtSlot(QColor)
    @pyqtSlot(Qt.GlobalColor)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setTextColor(self, textColor):
        """
        :param textColor: QColor | Qt.GlobalColor | int | str | QString
        :return:
        """
        textColor = textColor if isinstance(textColor, QColor) else QColor(textColor)  # type: QColor
        if textColor == self.__m_textColor:
            return
        self.__m_textColor = textColor  # type: QColor
        self.update()

    def getActiveTextColor(self):
        """
        :return: QColor
        """
        return self.__m_activeTextColor

    @pyqtSlot(QColor)
    @pyqtSlot(Qt.GlobalColor)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setActiveTextColor(self, activeTextColor):
        """
        :param activeTextColor: QColor | Qt.GlobalColor | int | str | QString
        :return:
        """
        activeTextColor = activeTextColor if isinstance(activeTextColor, QColor) else QColor(activeTextColor)  # type: QColor
        if activeTextColor == self.__m_activeTextColor:
            return
        self.__m_activeTextColor = activeTextColor  # type: QColor
        self.update()

    def getSegmentSize(self):
        """
        :return: RubberSegmentWidget.Size
        """
        return self.__m_size

    @pyqtSlot(Size)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setSegmentSize(self, size):
        """
        :param size: Size | int | str
        :return:
        """
        size = self._toSize(size)  # type: Size
        if size == self.__m_size:
            return
        self.__m_size = size  # type: Size
        self._measure()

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

    def getInset(self):
        """
        :return: int
        """
        return self.__m_inset

    @pyqtSlot(int)
    def setInset(self, inset):
        """
        :param inset: int
        :return:
        """
        inset = max(0, int(inset))  # type: int
        if inset == self.__m_inset:
            return
        self.__m_inset = inset  # type: int
        self._measure()

    def isEqualSlots(self):
        """
        :return: bool
        """
        return self.__m_equalSlots

    @pyqtSlot(bool)
    @pyqtSlot(int)
    def setEqualSlots(self, equalSlots):
        """
        :param equalSlots: bool
        :return:
        """
        equalSlots = bool(equalSlots)  # type: bool
        if equalSlots == self.__m_equalSlots:
            return
        self.__m_equalSlots = equalSlots  # type: bool
        self._measure()

    def getStretch(self):
        """
        :return: float | int
        """
        return self.__m_stretch

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setStretch(self, stretch):
        """
        :param stretch: float | int
        :return:
        """
        stretch = float(stretch)  # type: float
        if stretch == self.__m_stretch:
            return
        self.__m_stretch = stretch  # type: float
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
        speed = max(0.05, float(speed))  # type: float
        if speed == self.__m_speed:
            return
        self.__m_speed = speed  # type: float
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
        glide = float(glide)  # type: float
        if glide == self.__m_glide:
            return
        self.__m_glide = glide  # type: float
        self.update()

    def isDraggable(self):
        """
        :return: bool
        """
        return self.__m_draggable

    @pyqtSlot(bool)
    @pyqtSlot(int)
    def setDraggable(self, draggable):
        """
        :param draggable: bool
        :return:
        """
        draggable = bool(draggable)  # type: bool
        if draggable == self.__m_draggable:
            return
        self.__m_draggable = draggable  # type: bool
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
    Q_ENUMS(Size)
    items = pyqtProperty('QVariant', fget=getItems, fset=setItems)  # type: pyqtProperty
    value = pyqtProperty('QString', fget=getValue, fset=setValue)  # type: pyqtProperty
    trackColor = pyqtProperty(QColor, fget=getTrackColor, fset=setTrackColor)  # type: pyqtProperty
    thumbColor = pyqtProperty(QColor, fget=getThumbColor, fset=setThumbColor)  # type: pyqtProperty
    textColor = pyqtProperty(QColor, fget=getTextColor, fset=setTextColor)  # type: pyqtProperty
    activeTextColor = pyqtProperty(QColor, fget=getActiveTextColor, fset=setActiveTextColor)  # type: pyqtProperty
    segmentSize = pyqtProperty(Size, fget=getSegmentSize, fset=setSegmentSize)  # type: pyqtProperty
    radius = pyqtProperty(int, fget=getRadius, fset=setRadius)  # type: pyqtProperty
    inset = pyqtProperty(int, fget=getInset, fset=setInset)  # type: pyqtProperty
    equalSlots = pyqtProperty(bool, fget=isEqualSlots, fset=setEqualSlots)  # type: pyqtProperty
    stretch = pyqtProperty(float, fget=getStretch, fset=setStretch)  # type: pyqtProperty
    squash = pyqtProperty(float, fget=getSquash, fset=setSquash)  # type: pyqtProperty
    speed = pyqtProperty(float, fget=getSpeed, fset=setSpeed)  # type: pyqtProperty
    glide = pyqtProperty(float, fget=getGlide, fset=setGlide)  # type: pyqtProperty
    draggable = pyqtProperty(bool, fget=isDraggable, fset=setDraggable)  # type: pyqtProperty
    disabled = pyqtProperty(bool, fget=isDisabled, fset=QWidget.setDisabled)  # type: pyqtProperty
    ariaLabel = pyqtProperty('QString', fget=getAriaLabel, fset=setAriaLabel)  # type: pyqtProperty
