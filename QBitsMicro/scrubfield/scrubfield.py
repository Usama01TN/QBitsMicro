# -*- coding: utf-8 -*-
"""
ScrubFieldWidget: a scrubbable numeric field, ported from React Bits "ScrubField" (Micro).
- Drag horizontally anywhere on the chip to change the value (sensitivity px per step; Shift = coarse,
  Alt = fine). Past min / max the shown value bends logarithmically (rubberReach % of the range), the
  chip leans and the number dims; on release it springs back to the limit (returnDuration).
- A ghost pill above the pointer shows the signed delta while scrubbing; Escape cancels the drag.
- Click without dragging to type (Enter / blur commits, Escape reverts); arrows, PageUp / PageDown,
  Home / End step the value.
"""
from ManyQt.QtCore import Qt, QRectF, QPointF, QSize, QEvent, pyqtSignal, pyqtSlot, pyqtProperty, Q_ENUMS, QTimer, \
    QEasingCurve, QElapsedTimer
from ManyQt.QtGui import QPainter, QColor, QPainterPath, QFont, QPalette, QFontMetricsF
from ManyQt.QtWidgets import QLineEdit, QWidget
from math import log1p, expm1, sqrt, exp
from enum import IntEnum
from os import environ
from re import sub

LEAN = 4.0  # type: float
SIZES = {0: (28, 12, 6, 104), 1: (34, 13, 8, 128), 2: (44, 16, 10, 160)}  # type: dict
GHOST = 28  # type: int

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
    p = 0.0 if p < 0.0 else 1.0 if p > 1.0 else float(p)  # type: float
    q = 1.0 - p  # type: float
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


def decimalsOf(n):
    """
    :param n: float | int
    :return: int
    """
    s = repr(float(n))  # type: str
    if 'e' in s or float(n).is_integer():
        return 0
    return len(s) - s.index('.') - 1


def sign(v):
    """
    :param v: float | int
    :return: int
    """
    return 1 if v > 0 else -1 if v < 0 else 0


def onColor(c):
    """
    Black or white text for a background (YIQ).
    :param c: QColor
    :return: QColor
    """
    yiq = (c.red() * 299 + c.green() * 587 + c.blue() * 114) / 1000.0  # type: float
    return QColor('#111111') if yiq >= 128 else QColor('#ffffff')


class ScrubFieldWidget(QWidget):
    """
    ScrubFieldWidget class.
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

    valueChanged = pyqtSignal(float)  # type: pyqtSignal
    committed = pyqtSignal(float)  # type: pyqtSignal

    def __init__(self, *args, **kwargs):
        """
        :param label: str | unicode | QString
        :param suffix: str | unicode | QString
        :param value: (float | int) (defaultValue alias).
        :param min: float | int
        :param max: float | int
        :param step: float | int
        :param size: Size | int | str
        :param sensitivity: (float | int) px per step.
        :param rubberReach: (float | int) % of the range.
        :param returnDuration: (int) ms.
        :param coarseMultiplier: float | int
        :param fineMultiplier: float | int
        :param showDelta: bool
        :param showDirty: bool
        :param showFill: bool
        :param accent: QColor | Qt.GlobalColor | int | str | QString
        :param chipColor: QColor | Qt.GlobalColor | int | str | QString
        :param textColor: (QColor | Qt.GlobalColor | int | str | QString) '' = palette text (currentColor).
        :param disabled: bool
        :param valueChanged: callable | None (alias: onChange)
        :param committed: callable | None (alias: onCommit)
        :param args: any
        :param kwargs: any
        """
        label = kwargs.pop('label', 'Radius')  # type: str
        suffix = kwargs.pop('suffix', 'px')  # type: str
        value = kwargs.pop('value', kwargs.pop('defaultValue', 24))  # type: float
        min_ = kwargs.pop('min', 0)  # type: float
        max_ = kwargs.pop('max', 100)  # type: float
        step_ = kwargs.pop('step', 1)  # type: float
        size = kwargs.pop('size', 'md')  # type: Size
        sensitivity = kwargs.pop('sensitivity', 2)  # type: float
        rubberReach = kwargs.pop('rubberReach', 8)  # type: float
        returnDuration = kwargs.pop('returnDuration', 300)  # type: int
        coarseMultiplier = kwargs.pop('coarseMultiplier', 10)  # type: float
        fineMultiplier = kwargs.pop('fineMultiplier', 0.1)  # type: float
        showDelta = kwargs.pop('showDelta', True)  # type: bool
        showDirty = kwargs.pop('showDirty', False)  # type: bool
        showFill = kwargs.pop('showFill', True)  # type: bool
        accent = kwargs.pop('accent', '#f5f5f5')  # type: QColor
        chipColor = kwargs.pop('chipColor', '#27272a')  # type: QColor
        textColor = kwargs.pop('textColor', '')  # type: QColor
        disabled = kwargs.pop('disabled', False)  # type: bool
        valueChanged = kwargs.pop('valueChanged', kwargs.pop('onChange', None))  # type: callable | None
        committed = kwargs.pop('committed', kwargs.pop('onCommit', None))  # type: callable | None
        super(ScrubFieldWidget, self).__init__(*args, **kwargs)
        # Options.
        self.__m_label = '' if label is None else u'{}'.format(label)  # type: str
        self.__m_suffix = '' if suffix is None else u'{}'.format(suffix)  # type: str
        self.__m_value = float(value)  # type: float
        self.__m_min = float(min_)  # type: float
        self.__m_max = float(max_)  # type: float
        self.__m_step = max(1e-09, float(step_))  # type: float
        self.__m_size = self._toSize(size)  # type: Size
        self.__m_sensitivity = max(0.1, float(sensitivity))  # type: float
        self.__m_rubberReach = float(rubberReach)  # type: float
        self.__m_returnDuration = max(0, int(returnDuration))  # type: int
        self.__m_coarseMultiplier = float(coarseMultiplier)  # type: float
        self.__m_fineMultiplier = float(fineMultiplier)  # type: float
        self.__m_showDelta = bool(showDelta)  # type: bool
        self.__m_showDirty = bool(showDirty)  # type: bool
        self.__m_showFill = bool(showFill)  # type: bool
        self.__m_accent = accent if isinstance(accent, QColor) else QColor(accent)  # type: QColor
        self.__m_chipColor = chipColor if isinstance(chipColor, QColor) else QColor(chipColor)  # type: QColor
        self.__m_textColor = textColor if isinstance(textColor, QColor) else QColor(textColor)  # type: QColor
        if callable(valueChanged):
            self.valueChanged.connect(valueChanged)
        if callable(committed):
            self.committed.connect(committed)
        self.__m_reduce = prefersReducedMotionEnv()  # type: bool
        self.__m_easeOut = bezierEasing(0.23, 1.0, 0.32, 1.0)  # type: QEasingCurve
        self.__m_ease = bezierEasing(0.25, 0.1, 0.25, 1.0)  # type: QEasingCurve
        self.__m_motion = MotionClock(self)  # type: MotionClock
        self.__m_value = clamp(self.__m_value, self.__m_min, self.__m_max)  # type: float
        self.__m_default = self.__m_value  # type: float
        self.__m_display = self.__m_motion.add(MotionValue(self.__m_value))  # type: MotionValue
        self.__m_handle = self.__m_motion.add(MotionValue(0.0))  # type: MotionValue
        self.__m_hoverMv = self.__m_motion.add(MotionValue(0.0))  # type: MotionValue
        self.__m_ghostMv = self.__m_motion.add(MotionValue(0.0))  # type: MotionValue
        self.__m_drag = None  # type: dict | None
        self.__m_dragging = False  # type: bool
        self.__m_typing = False  # type: bool
        self.__m_ghostX = 0.0  # type: float
        self.__m_ghostText = u''  # type: str
        self.__m_edit = QLineEdit(self)  # type: QLineEdit
        self.__m_edit.setFrame(False)
        self.__m_edit.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.__m_edit.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.__m_edit.setFocusPolicy(Qt.ClickFocus)
        self.__m_edit.setStyleSheet('QLineEdit { background: transparent; border: 0; padding: 0; }')
        self.__m_edit.installEventFilter(self)
        self.__m_edit.editingFinished.connect(self._typed)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMouseTracking(True)
        self.setCursor(Qt.SizeHorCursor)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self._syncEdit()
        self._layoutEdit()
        self._showValue()
        self.setDisabled(bool(disabled))

    @staticmethod
    def _toSize(value):
        """
        :param value: Size | int | str
        :return: ScrubFieldWidget.Size
        """
        if hasattr(value, 'encode'):
            return {'sm': ScrubFieldWidget.Size.Sm, 'md': ScrubFieldWidget.Size.Md, 'lg': ScrubFieldWidget.Size.Lg}.get(value.strip().lower(), ScrubFieldWidget.Size.Sm)
        return ScrubFieldWidget.Size(int(value))

    # ---------- Helpers ----------
    def _ink(self):
        """
        :return: QColor
        """
        return self.__m_textColor if self.__m_textColor.isValid() else self.palette().windowText().color()

    def _fmt(self, v):
        """
        :param v: float | int
        :return: str | unicode | QString
        """
        bd = decimalsOf(self.__m_step)  # type: int
        fd = min(6, bd + decimalsOf(self.__m_fineMultiplier))  # type: int
        scaled = v * 10 ** bd  # type: float
        return '{:.{}f}'.format(v, bd if abs(scaled - round(scaled)) < 1e-6 else fd)

    def _fineDecimals(self):
        """
        :return: int
        """
        return min(6, decimalsOf(self.__m_step) + decimalsOf(self.__m_fineMultiplier))

    def _reach(self):
        """
        :return: float | int
        """
        return self.__m_rubberReach / 100.0 * max(self.__m_max - self.__m_min, 1e-12)

    def _toShown(self, raw):
        """
        :param raw: float | int
        :return: float | int
        """
        c = clamp(raw, self.__m_min, self.__m_max)  # type: float
        r = self._reach()  # type: float
        return c + (sign(raw - c) * r * log1p(abs(raw - c) / r) if r else 0.0)

    def _toRaw(self, shown):
        """
        :param shown: float | int
        :return: float | int
        """
        c = clamp(shown, self.__m_min, self.__m_max)  # type: float
        r = self._reach()  # type: float
        return c + (sign(shown - c) * r * expm1(abs(shown - c) / r) if r else 0.0)

    def _mult(self, mods):
        """
        :param mods: Qt.KeyboardModifiers
        :return: float | int
        """
        if mods & Qt.ShiftModifier:
            return self.__m_coarseMultiplier
        if mods & Qt.AltModifier:
            return self.__m_fineMultiplier
        return 1.0

    def _commitValue(self, nxt):
        """
        :param nxt: float | int
        :return: None
        """
        r = clamp(round(nxt, self._fineDecimals()), self.__m_min, self.__m_max)  # type: float
        if r == self.__m_value:
            return
        self.__m_value = r  # type: float
        self.valueChanged.emit(r)

    def _adopt(self, v):
        """
        :param v: float | int
        :return:
        """
        self.__m_value = v  # type: float
        self.__m_display.jump(v)
        self._showValue()

    def _showValue(self):
        """
        :return:
        """
        if not self.__m_typing:
            self.__m_edit.setText(self._fmt(self.__m_display.get()))
        self.update()

    def _chip(self):
        """
        :return: QRectF
        """
        h, fs, r, w = SIZES[int(self.__m_size)]
        return QRectF((self.width() - w) / 2.0, GHOST + (self.height() - GHOST - h) / 2.0, w, h)

    def _fonts(self):
        """
        :return: (tuple) label font, value font.
        """
        fs = SIZES[int(self.__m_size)][1]  # type: int
        return pxFont(self, fs, QFont.Weight(500)), pxFont(self, fs, QFont.Weight(500))

    def _syncEdit(self):
        """
        :return:
        """
        pal = self.__m_edit.palette()  # type: QPalette
        pal.setColor(QPalette.Text, self._ink())
        pal.setColor(QPalette.Base, QColor(0, 0, 0, 0))
        self.__m_edit.setPalette(pal)

    def _layoutEdit(self):
        """
        Place the line edit between the label and the suffix.
        :return:
        """
        lf, vf = self._fonts()
        self.__m_edit.setFont(vf)
        c = self._chip()  # type: QRectF
        left = c.left() + 4 + 12 + textWidth(lf, self.__m_label) + 4  # type: float
        right = c.right() - 8 - ((textWidth(vf, self.__m_suffix) + 4) if self.__m_suffix else 0)  # type: float
        self.__m_edit.setGeometry(int(left), int(c.top()), max(10, int(right - left)), int(c.height()))
        self.updateGeometry()

    def _typed(self):
        """
        Commit typed text (Enter / blur).
        :return: None
        """
        if not self.__m_typing:
            return
        txt = sub(r'[^\d.\-]', '', self.__m_edit.text())  # type: str
        try:
            n = float(txt)  # type: float
            self._commitValue(n)
            self.committed.emit(self.__m_value)
        except ValueError:
            pass
        self._leaveTyping()

    def _leaveTyping(self):
        """
        :return:
        """
        self.__m_typing = False  # type: bool
        self.__m_edit.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.__m_display.jump(self.__m_value)
        self._showValue()
        if self.__m_edit.hasFocus():
            self.setFocus(Qt.OtherFocusReason)

    def _endDrag(self, cancel=False):
        """
        :param cancel: bool
        :return:
        """
        g = self.__m_drag  # type: dict | None
        if g is None:
            return
        self.__m_drag = None  # type: dict | None
        self.__m_dragging = False  # type: bool
        now = self.__m_motion.now()  # type: float
        self.__m_handle.tweenTo(0.0, now, 0.16, self.__m_easeOut)
        self.__m_ghostMv.tweenTo(0.0, now, 0.125 if not self.__m_reduce else 0.2, self.__m_easeOut)
        if cancel:
            self._commitValue(g['before'])
            self.__m_display.jump(g['before'])
            self._showValue()
            return
        if not g['moved']:
            self.__m_typing = True  # type: bool
            self.__m_edit.setAttribute(Qt.WA_TransparentForMouseEvents, False)
            self.__m_edit.setFocus(Qt.MouseFocusReason)
            self.__m_edit.selectAll()
            self.update()
            return
        bound = clamp(self.__m_display.get(), self.__m_min, self.__m_max)  # type: float
        if self.__m_display.get() != bound:
            if self.__m_reduce:
                self.__m_display.jump(bound)
            else:
                self.__m_display.springTo(bound, now, self.__m_returnDuration / 1000.0, 0.0)
        if self.__m_value != g['before']:
            self.committed.emit(self.__m_value)
        self.__m_motion.kick()

    def _step(self, key, mods):
        """
        :param key: int
        :param mods: Qt.KeyboardModifiers
        :return: (bool) handled.
        """
        st = self.__m_step  # type: float
        deltas = {Qt.Key_Up: st * self._mult(mods), Qt.Key_Down: -st * self._mult(mods),
                  Qt.Key_PageUp: st * self.__m_coarseMultiplier, Qt.Key_PageDown: -st * self.__m_coarseMultiplier}
        if key not in deltas and key not in (Qt.Key_Home, Qt.Key_End):
            return False
        base = self.__m_value  # type: float
        if self.__m_typing:
            try:
                base = float(self.__m_edit.text())
            except ValueError:
                pass
            self.__m_typing = False  # type: bool
            self.__m_edit.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        if key in deltas:
            self._commitValue(base + deltas[key])
        else:
            self._commitValue(self.__m_min if key == Qt.Key_Home else self.__m_max)
        self.__m_display.jump(self.__m_value)
        self._showValue()
        self.committed.emit(self.__m_value)
        return True

    # ---------- Qt overrides ----------
    def sizeHint(self):
        """
        :return: QSize
        """
        h, fs, r, w = SIZES[int(self.__m_size)]
        return QSize(w + 2 * int(LEAN) + 60, h + GHOST + 4)

    def minimumSizeHint(self):
        """
        :return: QSize
        """
        return self.sizeHint()

    def resizeEvent(self, event):
        """
        :param event: QResizeEvent
        :return:
        """
        super(ScrubFieldWidget, self).resizeEvent(event)
        self._layoutEdit()

    def changeEvent(self, event):
        """
        :param event: QEvent
        :return:
        """
        super(ScrubFieldWidget, self).changeEvent(event)
        if event.type() in (QEvent.PaletteChange, QEvent.FontChange):
            self._syncEdit()
            self._layoutEdit()

    def eventFilter(self, obj, event):
        """
        Keyboard while typing in the line edit.
        :param obj: QObject
        :param event: QEvent
        :return: bool
        """
        if obj is self.__m_edit and event.type() == QEvent.KeyPress:
            if self._step(event.key(), event.modifiers()):
                return True
            if event.key() == Qt.Key_Escape:
                self.__m_edit.blockSignals(True)
                self._leaveTyping()
                self.__m_edit.blockSignals(False)
                return True
            if event.key() in (Qt.Key_Return, Qt.Key_Enter):
                self._typed()
                return True
        elif obj is self.__m_edit and event.type() == QEvent.FocusOut and self.__m_typing:
            self._typed()
        return super(ScrubFieldWidget, self).eventFilter(obj, event)

    def mouseMoveEvent(self, e):
        """
        :param e: QMouseEvent
        :return:
        """
        g = self.__m_drag  # type: dict | None
        if g is None:
            on = self._chip().contains(e.localPos()) and self.isEnabled()  # type: bool
            self.__m_hoverMv.tweenTo(1.0 if on else 0.0, self.__m_motion.now(), 0.12, self.__m_ease)
            self.__m_motion.kick()
            super(ScrubFieldWidget, self).mouseMoveEvent(e)
            return
        x = e.localPos().x()  # type: float
        if not g['moved']:
            if abs(x - g['x']) < 3:
                return
            g['moved'] = True
            g['x'] = x
            self.__m_dragging = True  # type: bool
            self.__m_ghostMv.tweenTo(1.0, self.__m_motion.now(), 0.125 if not self.__m_reduce else 0.2, self.__m_easeOut)
        m = self._mult(e.modifiers())  # type: float
        if m != g['mult']:
            g['mult'] = m
            g['raw'] = self._toRaw(self.__m_display.get())
            g['x'] = x
        raw = g['raw'] + round((x - g['x']) / self.__m_sensitivity) * self.__m_step * m  # type: float
        shown = self._toShown(raw)  # type: float
        self.__m_display.jump(shown)
        self._commitValue(clamp(raw, self.__m_min, self.__m_max))
        d = shown - g['before']  # type: float
        self.__m_ghostX = x  # type: float
        self.__m_ghostText = (u'\u2212' if d < 0 else u'+') + self._fmt(abs(d))  # type: str
        self._showValue()
        self.__m_motion.kick()

    def leaveEvent(self, e):
        """
        :param e: QEvent
        :return:
        """
        self.__m_hoverMv.tweenTo(0.0, self.__m_motion.now(), 0.12, self.__m_ease)
        self.__m_motion.kick()
        super(ScrubFieldWidget, self).leaveEvent(e)

    def mousePressEvent(self, e):
        """
        :param e: QMouseEvent
        :return:
        """
        if (e.button() != Qt.LeftButton or self.__m_drag is not None or self.__m_typing or
                not self._chip().contains(e.localPos())):
            super(ScrubFieldWidget, self).mousePressEvent(e)
            return
        self.setFocus(Qt.MouseFocusReason)
        self.__m_display.stop()
        self.__m_drag = dict(x=e.localPos().x(), raw=self._toRaw(self.__m_display.get()), mult=self._mult(e.modifiers()),
                             moved=False, before=self.__m_value)
        if not self.__m_reduce:
            self.__m_handle.tweenTo(1.0, self.__m_motion.now(), 0.16, self.__m_easeOut)
            self.__m_motion.kick()
        e.accept()

    def mouseReleaseEvent(self, e):
        """
        :param e: QMouseEvent
        :return:
        """
        if e.button() == Qt.LeftButton and self.__m_drag is not None:
            self._endDrag()
            e.accept()
            return
        super(ScrubFieldWidget, self).mouseReleaseEvent(e)

    def keyPressEvent(self, e):
        """
        :param e: QKeyEvent
        :return:
        """
        if e.key() == Qt.Key_Escape and self.__m_drag is not None:
            self._endDrag(True)
        elif not self._step(e.key(), e.modifiers()):
            super(ScrubFieldWidget, self).keyPressEvent(e)
            return
        e.accept()

    # ---------- Painting ----------
    def paintEvent(self, event):
        """
        :param event: QPaintEvent
        :return:
        """
        if not self.__m_typing:
            txt = self._fmt(self.__m_display.get())  # type: str
            if self.__m_edit.text() != txt:
                self.__m_edit.setText(txt)
        p = QPainter(self)  # type: QPainter
        p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing, True)
        if not self.isEnabled():
            p.setOpacity(0.5)
        h, fs, rad, w = SIZES[int(self.__m_size)]
        d = self.__m_display.get()  # type: float
        lo, hi = self.__m_min, self.__m_max
        r = self._reach()  # type: float
        lean = 0.0 if (self.__m_reduce or not r) else clamp((d - clamp(d, lo, hi)) / r, -1.0, 1.0) * LEAN  # type: float
        c = self._chip()  # type: QRectF
        self.__m_edit.move(int(self.__m_edit.x() - (self.__m_edit.property('lean') or 0) + lean), self.__m_edit.y())
        self.__m_edit.setProperty('lean', lean)
        c.translate(lean, 0)
        ink = self._ink()  # type: QColor
        chip = QPainterPath()  # type: QPainterPath
        chip.addRoundedRect(c, rad, rad)
        bg = mixColor(ink, self.__m_chipColor, 0.07) if self.__m_typing else self.__m_chipColor  # type: QColor
        p.fillPath(chip, bg)
        if self.__m_showFill:
            f = (clamp(d, lo, hi) - lo) / max(hi - lo, 1e-12)  # type: float
            p.save()
            p.setClipPath(chip)
            p.fillRect(QRectF(c.left(), c.top(), c.width() * f, c.height()), withAlpha(self.__m_accent, 0.16))
            p.restore()
        if self.__m_showDirty and self.__m_value != self.__m_default:
            pen = p.pen()
            pen.setColor(withAlpha(self.__m_accent, 0.55))
            pen.setWidthF(1.0)
            p.setPen(pen)
            p.setBrush(Qt.NoBrush)
            dp = QPainterPath()  # type: QPainterPath
            dp.addRoundedRect(c.adjusted(-0.5, -0.5, 0.5, 0.5), rad + 0.5, rad + 0.5)
            p.drawPath(dp)
        lf, vf = self._fonts()
        hv = 1.0 if (self.__m_dragging or self.__m_handle.get() > 0.5) else clamp01(self.__m_hoverMv.get())  # type: float
        lw = textWidth(lf, self.__m_label)  # type: float
        handle = QRectF(c.left() + 4, c.top(), lw + 12, c.height())  # type: QRectF
        sc = 1.0 - 0.04 * clamp01(self.__m_handle.get())  # type: float
        p.save()
        p.translate(handle.center())
        p.scale(sc, sc)
        p.translate(-handle.center())
        p.setFont(lf)
        p.setPen(withAlpha(ink, 0.55 + 0.3 * hv + (0.15 if self.__m_handle.get() > 0.5 else 0.0)))
        p.drawText(handle, Qt.AlignCenter, self.__m_label)
        p.restore()
        over = d < lo or d > hi  # type: bool
        pal = self.__m_edit.palette()  # type: QPalette
        want = withAlpha(ink, 0.55) if over else ink  # type: QColor
        if pal.color(QPalette.Text) != want:
            pal.setColor(QPalette.Text, want)
            self.__m_edit.setPalette(pal)
        if self.__m_suffix:
            p.setFont(vf)
            p.setPen(withAlpha(ink, 0.45))
            sw = textWidth(vf, self.__m_suffix)  # type: float
            p.drawText(QRectF(c.right() - 8 - sw, c.top(), sw + 2, c.height()), Qt.AlignLeft | Qt.AlignVCenter,
                       self.__m_suffix)
        go = clamp01(self.__m_ghostMv.get())  # type: float
        if self.__m_showDelta and go > 0 and self.__m_ghostText:
            gf = pxFont(self, 11, QFont.DemiBold)  # type: QFont
            gw = textWidth(gf, self.__m_ghostText) + 12  # type: float
            gh = 11 * 1.4 + 4  # type: float
            gr = QRectF(self.__m_ghostX - gw / 2.0, c.top() - 6 - gh, gw, gh)  # type: QRectF
            s2 = 1.0 if self.__m_reduce else 0.95 + 0.05 * go  # type: float
            p.setOpacity(p.opacity() * go)
            p.translate(gr.center().x(), gr.bottom())
            p.scale(s2, s2)
            p.translate(-gr.center().x(), -gr.bottom())
            gp = QPainterPath()  # type: QPainterPath
            gp.addRoundedRect(gr, gh / 2.0, gh / 2.0)
            p.fillPath(gp, self.__m_accent)
            p.setFont(gf)
            p.setPen(onColor(self.__m_accent))
            p.drawText(gr, Qt.AlignCenter, self.__m_ghostText)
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
        self.update()

    def getSuffix(self):
        """
        :return: str | unicode | QString
        """
        return self.__m_suffix

    @pyqtSlot('QString')
    @pyqtSlot(str)
    def setSuffix(self, suffix):
        """
        :param suffix: str | unicode | QString
        :return:
        """
        suffix = '' if suffix is None else u'{}'.format(suffix)  # type: str
        if suffix == self.__m_suffix:
            return
        self.__m_suffix = suffix  # type: str
        self.update()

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
        self._adopt(clamp(self.__m_value, self.__m_min, self.__m_max))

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
        self.update()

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
        step_ = max(1e-09, float(step_))  # type: float
        if step_ == self.__m_step:
            return
        self.__m_step = step_  # type: float
        self.update()

    def getFieldSize(self):
        """
        :return: ScrubFieldWidget.Size
        """
        return self.__m_size

    @pyqtSlot(Size)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setFieldSize(self, size):
        """
        :param size: Size | int | str
        :return:
        """
        size = self._toSize(size)  # type: Size
        if size == self.__m_size:
            return
        self.__m_size = size  # type: Size
        self._layoutEdit()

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
        sensitivity = max(0.1, float(sensitivity))  # type: float
        if sensitivity == self.__m_sensitivity:
            return
        self.__m_sensitivity = sensitivity  # type: float
        self.update()

    def getRubberReach(self):
        """
        :return: float | int
        """
        return self.__m_rubberReach

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setRubberReach(self, rubberReach):
        """
        :param rubberReach: float | int
        :return:
        """
        rubberReach = float(rubberReach)  # type: float
        if rubberReach == self.__m_rubberReach:
            return
        self.__m_rubberReach = rubberReach  # type: float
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
        returnDuration = max(0, int(returnDuration))  # type: int
        if returnDuration == self.__m_returnDuration:
            return
        self.__m_returnDuration = returnDuration  # type: int
        self.update()

    def getCoarseMultiplier(self):
        """
        :return: float | int
        """
        return self.__m_coarseMultiplier

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setCoarseMultiplier(self, coarseMultiplier):
        """
        :param coarseMultiplier: float | int
        :return:
        """
        coarseMultiplier = float(coarseMultiplier)  # type: float
        if coarseMultiplier == self.__m_coarseMultiplier:
            return
        self.__m_coarseMultiplier = coarseMultiplier  # type: float
        self.update()

    def getFineMultiplier(self):
        """
        :return: float | int
        """
        return self.__m_fineMultiplier

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setFineMultiplier(self, fineMultiplier):
        """
        :param fineMultiplier: float | int
        :return:
        """
        fineMultiplier = float(fineMultiplier)  # type: float
        if fineMultiplier == self.__m_fineMultiplier:
            return
        self.__m_fineMultiplier = fineMultiplier  # type: float
        self.update()

    def isShowDelta(self):
        """
        :return: bool
        """
        return self.__m_showDelta

    @pyqtSlot(bool)
    @pyqtSlot(int)
    def setShowDelta(self, showDelta):
        """
        :param showDelta: bool
        :return:
        """
        showDelta = bool(showDelta)  # type: bool
        if showDelta == self.__m_showDelta:
            return
        self.__m_showDelta = showDelta  # type: bool
        self.update()

    def isShowDirty(self):
        """
        :return: bool
        """
        return self.__m_showDirty

    @pyqtSlot(bool)
    @pyqtSlot(int)
    def setShowDirty(self, showDirty):
        """
        :param showDirty: bool
        :return:
        """
        showDirty = bool(showDirty)  # type: bool
        if showDirty == self.__m_showDirty:
            return
        self.__m_showDirty = showDirty  # type: bool
        self.update()

    def isShowFill(self):
        """
        :return: bool
        """
        return self.__m_showFill

    @pyqtSlot(bool)
    @pyqtSlot(int)
    def setShowFill(self, showFill):
        """
        :param showFill: bool
        :return:
        """
        showFill = bool(showFill)  # type: bool
        if showFill == self.__m_showFill:
            return
        self.__m_showFill = showFill  # type: bool
        self.update()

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

    def getChipColor(self):
        """
        :return: QColor
        """
        return self.__m_chipColor

    @pyqtSlot(QColor)
    @pyqtSlot(Qt.GlobalColor)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setChipColor(self, chipColor):
        """
        :param chipColor: QColor | Qt.GlobalColor | int | str | QString
        :return:
        """
        chipColor = chipColor if isinstance(chipColor, QColor) else QColor(chipColor)  # type: QColor
        if chipColor == self.__m_chipColor:
            return
        self.__m_chipColor = chipColor  # type: QColor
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
        self._syncEdit()
        self.update()

    def isDisabled(self):
        """
        :return: bool
        """
        return not self.isEnabled()

    # ---------- Properties ----------
    Q_ENUMS(Size)
    label = pyqtProperty('QString', fget=getLabel, fset=setLabel)  # type: pyqtProperty
    suffix = pyqtProperty('QString', fget=getSuffix, fset=setSuffix)  # type: pyqtProperty
    value = pyqtProperty(float, fget=getValue, fset=setValue)  # type: pyqtProperty
    minimum = pyqtProperty(float, fget=getMinimum, fset=setMinimum)  # type: pyqtProperty
    maximum = pyqtProperty(float, fget=getMaximum, fset=setMaximum)  # type: pyqtProperty
    step = pyqtProperty(float, fget=getStep, fset=setStep)  # type: pyqtProperty
    fieldSize = pyqtProperty(Size, fget=getFieldSize, fset=setFieldSize)  # type: pyqtProperty
    sensitivity = pyqtProperty(float, fget=getSensitivity, fset=setSensitivity)  # type: pyqtProperty
    rubberReach = pyqtProperty(float, fget=getRubberReach, fset=setRubberReach)  # type: pyqtProperty
    returnDuration = pyqtProperty(int, fget=getReturnDuration, fset=setReturnDuration)  # type: pyqtProperty
    coarseMultiplier = pyqtProperty(float, fget=getCoarseMultiplier, fset=setCoarseMultiplier)  # type: pyqtProperty
    fineMultiplier = pyqtProperty(float, fget=getFineMultiplier, fset=setFineMultiplier)  # type: pyqtProperty
    showDelta = pyqtProperty(bool, fget=isShowDelta, fset=setShowDelta)  # type: pyqtProperty
    showDirty = pyqtProperty(bool, fget=isShowDirty, fset=setShowDirty)  # type: pyqtProperty
    showFill = pyqtProperty(bool, fget=isShowFill, fset=setShowFill)  # type: pyqtProperty
    accent = pyqtProperty(QColor, fget=getAccent, fset=setAccent)  # type: pyqtProperty
    chipColor = pyqtProperty(QColor, fget=getChipColor, fset=setChipColor)  # type: pyqtProperty
    textColor = pyqtProperty(QColor, fget=getTextColor, fset=setTextColor)  # type: pyqtProperty
    disabled = pyqtProperty(bool, fget=isDisabled, fset=QWidget.setDisabled)  # type: pyqtProperty
