# -*- coding: utf-8 -*-
"""
JellyRadioWidget: a row of radio chips, ported from React Bits "JellyRadio" (Micro).
- Picking a chip swells it (1 + swell) while its neighbours shrink (1 - shrink) and are barged away
  from it; every chip springs on x, scaleX and scaleY with slightly different stiffness / mass so the
  shapes wobble like jelly, staggered by distance from the pick.
- Keyboard: arrows move (skipping disabled items), Home / End, Space / Enter (no motion, like the source).
"""
from ManyQt.QtCore import Qt, QRectF, QPointF, QSize, QEvent, pyqtSignal, pyqtSlot, pyqtProperty, Q_ENUMS, QTimer, \
    QEasingCurve, QElapsedTimer
from ManyQt.QtGui import QPainter, QColor, QPainterPath, QFont, QIcon, QFontMetricsF
from ManyQt.QtWidgets import QWidget
from math import sqrt, ceil, exp
from enum import IntEnum
from os import environ

DEFAULT_ITEMS = ['Off', 'Low', 'Medium', 'High', 'Max']  # type: list
SIZES = {0: (28, 12, 12), 1: (36, 13, 16), 2: (44, 14, 20)}  # type: dict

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


def springCfg(k, m, bounce):
    """
    Same mapping as the source: damping = 2 sqrt(k m) (1 - bounce).
    :param k: float | int
    :param m: float | int
    :param bounce: float | int
    :return: (tuple) stiffness, damping, mass.
    """
    return k, 2.0 * sqrt(k * m) * (1.0 - bounce), m


class JellyRadioWidget(QWidget):
    """
    JellyRadioWidget class.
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
        :param items: (list) str or {value, label, icon, disabled}.
        :param value: (str | unicode | QString) selected value (defaultValue alias); external changes jump.
        :param chipColor: QColor | Qt.GlobalColor | int | str | QString
        :param activeColor: QColor | Qt.GlobalColor | int | str | QString
        :param textColor: QColor | Qt.GlobalColor | int | str | QString
        :param activeTextColor: QColor | Qt.GlobalColor | int | str | QString
        :param size: Size | int | str
        :param gap: int
        :param radius: int
        :param swell: float | int
        :param barge: (float | int) px.
        :param shrink: float | int
        :param jelly: float | int
        :param bounce: float | int
        :param stagger: (int) ms per chip of distance.
        :param stiffness: float | int
        :param disabled: bool
        :param ariaLabel: str | unicode | QString
        :param currentChanged: callable | None (alias: onChange)
        :param args: any
        :param kwargs: any
        """
        items = kwargs.pop('items', DEFAULT_ITEMS)  # type: list
        value = kwargs.pop('value', kwargs.pop('defaultValue', ''))  # type: str
        chipColor = kwargs.pop('chipColor', '#27272a')  # type: QColor
        activeColor = kwargs.pop('activeColor', '#f5f5f5')  # type: QColor
        textColor = kwargs.pop('textColor', '#f5f5f5')  # type: QColor
        activeTextColor = kwargs.pop('activeTextColor', '#18181b')  # type: QColor
        size = kwargs.pop('size', 'md')  # type: Size
        gap = kwargs.pop('gap', 8)  # type: int
        radius = kwargs.pop('radius', 18)  # type: int
        swell = kwargs.pop('swell', 0.2)  # type: float
        barge = kwargs.pop('barge', 6)  # type: float
        shrink = kwargs.pop('shrink', 0.05)  # type: float
        jelly = kwargs.pop('jelly', 1)  # type: float
        bounce = kwargs.pop('bounce', 0.25)  # type: float
        stagger = kwargs.pop('stagger', 22)  # type: int
        stiffness = kwargs.pop('stiffness', 580)  # type: float
        disabled = kwargs.pop('disabled', False)  # type: bool
        ariaLabel = kwargs.pop('ariaLabel', 'Options')  # type: str
        currentChanged = kwargs.pop('currentChanged', kwargs.pop('onChange', None))  # type: callable | None
        super(JellyRadioWidget, self).__init__(*args, **kwargs)
        # Options.
        self.__m_items = [normItem(o) for o in (items or [])]  # type: list
        self.__m_value = '' if value is None else u'{}'.format(value)  # type: str
        self.__m_chipColor = chipColor if isinstance(chipColor, QColor) else QColor(chipColor)  # type: QColor
        self.__m_activeColor = activeColor if isinstance(activeColor, QColor) else QColor(activeColor)  # type: QColor
        self.__m_textColor = textColor if isinstance(textColor, QColor) else QColor(textColor)  # type: QColor
        self.__m_activeTextColor = activeTextColor if isinstance(activeTextColor, QColor) else QColor(activeTextColor)  # type: QColor
        self.__m_size = self._toSize(size)  # type: Size
        self.__m_gap = max(0, int(gap))  # type: int
        self.__m_radius = max(0, int(radius))  # type: int
        self.__m_swell = float(swell)  # type: float
        self.__m_barge = float(barge)  # type: float
        self.__m_shrink = float(shrink)  # type: float
        self.__m_jelly = float(jelly)  # type: float
        self.__m_bounce = float(bounce)  # type: float
        self.__m_stagger = max(0, int(stagger))  # type: int
        self.__m_stiffness = float(stiffness)  # type: float
        self.__m_ariaLabel = '' if ariaLabel is None else u'{}'.format(ariaLabel)  # type: str
        if callable(currentChanged):
            self.currentChanged.connect(currentChanged)
        self.__m_reduce = prefersReducedMotionEnv()  # type: bool
        self.__m_ease = bezierEasing(0.25, 0.1, 0.25, 1.0)  # type: QEasingCurve
        self.__m_easeOut = bezierEasing(0.23, 1.0, 0.32, 1.0)  # type: QEasingCurve
        self.__m_motion = MotionClock(self)  # type: MotionClock
        self.__m_chips = []  # type: list
        self.__m_widths = []  # type: list
        self.__m_hover = -1  # type: int
        self.__m_down = -1  # type: int
        self.__m_focusIdx = 0  # type: int
        self._applied = None  # type: int | None
        if not self.__m_value and self.__m_items:
            self.__m_value = self.__m_items[0]['value']  # type: str
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMouseTracking(True)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAccessibleName(self.__m_ariaLabel)
        self._itemsChanged()
        self.setDisabled(bool(disabled))

    @staticmethod
    def _toSize(value):
        """
        :param value: Size | int | str
        :return: JellyRadioWidget.Size
        """
        if hasattr(value, 'encode'):
            return {'sm': JellyRadioWidget.Size.Sm, 'md': JellyRadioWidget.Size.Md, 'lg': JellyRadioWidget.Size.Lg}.get(value.strip().lower(), JellyRadioWidget.Size.Sm)
        return JellyRadioWidget.Size(int(value))

    # ---------- Helpers ----------
    def _font(self):
        """
        :return: QFont
        """
        return pxFont(self, SIZES[int(self.__m_size)][1], QFont.Weight(500))

    def _at(self):
        """
        :return: (int) selected index.
        """
        for i, it in enumerate(self.__m_items):
            if it['value'] == self.__m_value:
                return i
        return 0

    def _itemsChanged(self):
        """
        Measure chips and rebuild motion values (React measure + settle).
        :return:
        """
        for c in self.__m_chips:
            self.__m_motion.remove(c['x'], c['sx'], c['sy'], c['on'], c['hover'], c['press'])
        h, fs, px = SIZES[int(self.__m_size)]
        f = self._font()  # type: QFont
        self.__m_widths = []  # type: list
        for it in self.__m_items:
            w = px * 2 + textWidth(f, it['label']) + ((fs + 0.4 * fs) if it.get('icon') else 0)  # type: float
            self.__m_widths.append(w)
        at = self._at()  # type: int
        self.__m_chips = []  # type: list
        for i in range(len(self.__m_items)):
            on = 1.0 if i == at else 0.0  # type: float
            self.__m_chips.append(dict(x=self.__m_motion.add(MotionValue(0.0)), sx=self.__m_motion.add(MotionValue(1.0)),
                                       sy=self.__m_motion.add(MotionValue(1.0)), on=self.__m_motion.add(MotionValue(on)),
                                       hover=self.__m_motion.add(MotionValue(0.0)),
                                       press=self.__m_motion.add(MotionValue(1.0))))
        self._applied = at  # type: int | None
        self._apply(at, True)
        self.updateGeometry()
        self.update()

    def _pads(self):
        """
        :return: (tuple) padding x / y reserved for the swell.
        """
        h = SIZES[int(self.__m_size)][0]  # type: int
        maxW = max(self.__m_widths or [0])  # type: float
        return (int(ceil(maxW * self.__m_swell * 1.3 / 2.0 + self.__m_barge)) + 2,
                int(ceil(h * self.__m_swell / 2.0)) + 2)

    def _rowWidth(self):
        """
        :return: float | int
        """
        return sum(self.__m_widths) + max(0, len(self.__m_widths) - 1) * self.__m_gap

    def _baseRects(self):
        """
        Un-transformed chip rects (flex layout), centred.
        :return: list[QRectF]
        """
        h = float(SIZES[int(self.__m_size)][0])  # type: float
        x = (self.width() - self._rowWidth()) / 2.0  # type: float
        y = (self.height() - h) / 2.0  # type: float
        out = []  # type: list
        for w in self.__m_widths:
            out.append(QRectF(x, y, w, h))
            x += w + self.__m_gap
        return out

    def _apply(self, sel, instant):
        """
        :param sel: int
        :param instant: bool
        :return:
        """
        if not self.__m_chips or sel is None:
            return
        now = self.__m_motion.now()  # type: float
        rtl = self.layoutDirection() == Qt.RightToLeft  # type: bool
        push = (self.__m_widths[sel] if sel < len(self.__m_widths) else 0) * self.__m_swell / 2.0 + self.__m_barge
        j = self.__m_jelly  # type: float
        for i, c in enumerate(self.__m_chips):
            on = i == sel  # type: bool
            far = abs(i - sel)  # type: int
            d = (1 if i > sel else -1 if i < sel else 0) * (-1 if rtl else 1)  # type: int
            x = d * push  # type: float
            s = 1.0 + self.__m_swell if on else 1.0 - self.__m_shrink  # type: float
            c['on'].tweenTo(1.0 if on else 0.0, now, 0.2, self.__m_ease)
            if instant or self.__m_reduce:
                c['x'].jump(x)
                c['sx'].jump(s)
                c['sy'].jump(s)
                continue
            k = self.__m_stiffness * (1.0 - 0.12 * min(far, 3))  # type: float
            inFlight = c['x'].isAnimating() or c['sx'].isAnimating() or c['sy'].isAnimating()  # type: bool
            delay = 0.0 if inFlight else far * self.__m_stagger / 1000.0  # type: float
            b = self.__m_bounce  # type: float
            c['x'].physicsTo(x, now, *springCfg(k, 0.9, b), delay=delay)
            c['sx'].physicsTo(s, now, *springCfg(k * (1 + 0.24 * j), 0.9 - 0.1 * j, min(0.85, b + 0.3 * j)), delay=delay)
            c['sy'].physicsTo(s, now, *springCfg(k * (1 - 0.14 * j), 0.9 + 0.05 * j, b), delay=delay + 0.05 * j)
        self.__m_motion.kick()

    def _commit(self, i, instant):
        """
        :param i: int
        :param instant: bool
        :return:
        """
        if not self.isEnabled() or i == self._at() or not (0 <= i < len(self.__m_items)) or \
                self.__m_items[i].get('disabled'):
            return
        self._applied = i  # type: int | None
        self.__m_value = self.__m_items[i]['value']  # type: str
        self._apply(i, instant)
        self.currentChanged.emit(self.__m_value, i)

    def _stepFrom(self, i, d):
        """
        :param i: int
        :param d: (int) +1 / -1.
        :return: int
        """
        n = len(self.__m_items)  # type: int
        j = i  # type: int
        for _ in range(n):
            j = (j + d + n) % n
            if not self.__m_items[j].get('disabled'):
                return j
        return i

    def _chipAt(self, pos):
        """
        :param pos: QPointF
        :return: int
        """
        for i, r in enumerate(self._baseRects()):
            if r.translated(self.__m_chips[i]['x'].get(), 0).contains(pos):
                return i
        return -1

    def _hoverTo(self, i):
        """
        :param i: int
        :return:
        """
        if i == self.__m_hover:
            return
        now = self.__m_motion.now()  # type: float
        if 0 <= self.__m_hover < len(self.__m_chips):
            self.__m_chips[self.__m_hover]['hover'].tweenTo(0.0, now, 0.16, self.__m_ease)
        self.__m_hover = i  # type: int
        if i >= 0:
            self.__m_chips[i]['hover'].tweenTo(1.0, now, 0.16, self.__m_ease)
        usable = i >= 0 and i != self._at() and not self.__m_items[i].get('disabled')  # type: bool
        self.setCursor(Qt.PointingHandCursor if usable else Qt.ArrowCursor)
        self.__m_motion.kick()

    # ---------- Qt overrides ----------
    def sizeHint(self):
        """
        :return: QSize
        """
        px, py = self._pads()
        return QSize(int(self._rowWidth() + 2 * px + 0.999), SIZES[int(self.__m_size)][0] + 2 * py)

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
        super(JellyRadioWidget, self).changeEvent(event)
        if event.type() == QEvent.FontChange:
            self._itemsChanged()
        elif event.type() == QEvent.EnabledChange:
            self.update()

    def mouseMoveEvent(self, e):
        """
        :param e: QMouseEvent
        :return:
        """
        self._hoverTo(self._chipAt(e.localPos()))
        super(JellyRadioWidget, self).mouseMoveEvent(e)

    def leaveEvent(self, e):
        """
        :param e: QEvent
        :return:
        """
        self._hoverTo(-1)
        super(JellyRadioWidget, self).leaveEvent(e)

    def mousePressEvent(self, e):
        """
        :param e: QMouseEvent
        :return:
        """
        i = self._chipAt(e.localPos()) if e.button() == Qt.LeftButton else -1  # type: int
        if i >= 0 and not self.__m_items[i].get('disabled'):
            self.__m_down = i  # type: int
            self.setFocus(Qt.MouseFocusReason)
            if not self.__m_reduce:
                self.__m_chips[i]['press'].tweenTo(0.97, self.__m_motion.now(), 0.16, self.__m_easeOut)
                self.__m_motion.kick()
            e.accept()
            return
        super(JellyRadioWidget, self).mousePressEvent(e)

    def mouseReleaseEvent(self, e):
        """
        :param e: QMouseEvent
        :return:
        """
        i = self.__m_down  # type: int
        if i >= 0 and e.button() == Qt.LeftButton:
            self.__m_down = -1  # type: int
            self.__m_chips[i]['press'].tweenTo(1.0, self.__m_motion.now(), 0.16, self.__m_easeOut)
            self.__m_motion.kick()
            if self._chipAt(e.localPos()) == i:
                self.__m_focusIdx = i  # type: int
                self._commit(i, False)
            e.accept()
            return
        super(JellyRadioWidget, self).mouseReleaseEvent(e)

    def keyPressEvent(self, e):
        """
        :param e: QKeyEvent
        :return:
        """
        i = self._at()  # type: int
        k = e.key()  # type: int
        nxt = None  # type: int | None
        if k in (Qt.Key_Right, Qt.Key_Down):
            nxt = self._stepFrom(i, 1)
        elif k in (Qt.Key_Left, Qt.Key_Up):
            nxt = self._stepFrom(i, -1)
        elif k == Qt.Key_Home:
            nxt = self._stepFrom(-1, 1)
        elif k == Qt.Key_End:
            nxt = self._stepFrom(len(self.__m_items), -1)
        if nxt is None:
            super(JellyRadioWidget, self).keyPressEvent(e)
            return
        self._commit(nxt, True)
        e.accept()

    # ---------- Painting ----------
    def paintEvent(self, event):
        """
        :param event: QPaintEvent
        :return:
        """
        p = QPainter(self)  # type: QPainter
        p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing | QPainter.SmoothPixmapTransform, True)
        if not self.isEnabled():
            p.setOpacity(0.5)
        font = self._font()  # type: QFont
        p.setFont(font)
        fs = SIZES[int(self.__m_size)][1]  # type: int
        base = p.opacity()  # type: float
        for i, r in enumerate(self._baseRects()):
            c = self.__m_chips[i]  # type: dict
            it = self.__m_items[i]  # type: dict
            p.save()
            p.setOpacity(base * (0.4 if (it.get('disabled') and self.isEnabled()) else 1.0))
            cc = r.center()  # type: QPointF
            p.translate(cc.x() + c['x'].get(), cc.y())
            p.scale(c['sx'].get() * c['press'].get(), c['sy'].get() * c['press'].get())
            p.translate(-cc)
            rad = min(float(self.__m_radius), r.height() / 2.0, r.width() / 2.0)  # type: float
            path = QPainterPath()  # type: QPainterPath
            path.addRoundedRect(r, rad, rad)
            on = clamp01(c['on'].get())  # type: float
            p.fillPath(path, mixColor(self.__m_activeColor, self.__m_chipColor, on))
            hv = clamp01(c['hover'].get()) * (1.0 - on)  # type: float
            if hv > 0 and self.isEnabled() and not it.get('disabled'):
                p.fillPath(path, withAlpha(self.__m_textColor, 0.11 * hv))
            ink = mixColor(self.__m_activeTextColor, self.__m_textColor, on)  # type: QColor
            tw = textWidth(font, it['label'])  # type: float
            icon = it.get('icon')
            x = cc.x() - (tw + (fs * 1.4 if icon else 0)) / 2.0  # type: float
            if icon:
                box = QRectF(x, cc.y() - fs / 2.0, fs, fs)  # type: QRectF
                if isinstance(icon, QIcon):
                    p.drawPixmap(box.toRect(), icon.pixmap(fs, fs))
                x += fs * 1.4
            p.setPen(ink)
            p.drawText(QRectF(x, r.top(), tw + 2, r.height()), Qt.AlignLeft | Qt.AlignVCenter, it['label'])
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
        self._itemsChanged()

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
        self._applied = None
        self._apply(self._at(), True)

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

    def getActiveColor(self):
        """
        :return: QColor
        """
        return self.__m_activeColor

    @pyqtSlot(QColor)
    @pyqtSlot(Qt.GlobalColor)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setActiveColor(self, activeColor):
        """
        :param activeColor: QColor | Qt.GlobalColor | int | str | QString
        :return:
        """
        activeColor = activeColor if isinstance(activeColor, QColor) else QColor(activeColor)  # type: QColor
        if activeColor == self.__m_activeColor:
            return
        self.__m_activeColor = activeColor  # type: QColor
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

    def getChipSize(self):
        """
        :return: JellyRadioWidget.Size
        """
        return self.__m_size

    @pyqtSlot(Size)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setChipSize(self, size):
        """
        :param size: Size | int | str
        :return:
        """
        size = self._toSize(size)  # type: Size
        if size == self.__m_size:
            return
        self.__m_size = size  # type: Size
        self._itemsChanged()

    def getGap(self):
        """
        :return: int
        """
        return self.__m_gap

    @pyqtSlot(int)
    def setGap(self, gap):
        """
        :param gap: int
        :return:
        """
        gap = max(0, int(gap))  # type: int
        if gap == self.__m_gap:
            return
        self.__m_gap = gap  # type: int
        self._itemsChanged()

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

    def getSwell(self):
        """
        :return: float | int
        """
        return self.__m_swell

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setSwell(self, swell):
        """
        :param swell: float | int
        :return:
        """
        swell = float(swell)  # type: float
        if swell == self.__m_swell:
            return
        self.__m_swell = swell  # type: float
        self._itemsChanged()

    def getBarge(self):
        """
        :return: float | int
        """
        return self.__m_barge

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setBarge(self, barge):
        """
        :param barge: float | int
        :return:
        """
        barge = float(barge)  # type: float
        if barge == self.__m_barge:
            return
        self.__m_barge = barge  # type: float
        self._itemsChanged()

    def getShrink(self):
        """
        :return: float | int
        """
        return self.__m_shrink

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setShrink(self, shrink):
        """
        :param shrink: float | int
        :return:
        """
        shrink = float(shrink)  # type: float
        if shrink == self.__m_shrink:
            return
        self.__m_shrink = shrink  # type: float
        self._itemsChanged()

    def getJelly(self):
        """
        :return: float | int
        """
        return self.__m_jelly

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setJelly(self, jelly):
        """
        :param jelly: float | int
        :return:
        """
        jelly = float(jelly)  # type: float
        if jelly == self.__m_jelly:
            return
        self.__m_jelly = jelly  # type: float
        self.update()

    def getBounce(self):
        """
        :return: float | int
        """
        return self.__m_bounce

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setBounce(self, bounce):
        """
        :param bounce: float | int
        :return:
        """
        bounce = float(bounce)  # type: float
        if bounce == self.__m_bounce:
            return
        self.__m_bounce = bounce  # type: float
        self.update()

    def getStagger(self):
        """
        :return: int
        """
        return self.__m_stagger

    @pyqtSlot(int)
    def setStagger(self, stagger):
        """
        :param stagger: int
        :return:
        """
        stagger = max(0, int(stagger))  # type: int
        if stagger == self.__m_stagger:
            return
        self.__m_stagger = stagger  # type: int
        self.update()

    def getStiffness(self):
        """
        :return: float | int
        """
        return self.__m_stiffness

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setStiffness(self, stiffness):
        """
        :param stiffness: float | int
        :return:
        """
        stiffness = float(stiffness)  # type: float
        if stiffness == self.__m_stiffness:
            return
        self.__m_stiffness = stiffness  # type: float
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
    chipColor = pyqtProperty(QColor, fget=getChipColor, fset=setChipColor)  # type: pyqtProperty
    activeColor = pyqtProperty(QColor, fget=getActiveColor, fset=setActiveColor)  # type: pyqtProperty
    textColor = pyqtProperty(QColor, fget=getTextColor, fset=setTextColor)  # type: pyqtProperty
    activeTextColor = pyqtProperty(QColor, fget=getActiveTextColor, fset=setActiveTextColor)  # type: pyqtProperty
    chipSize = pyqtProperty(Size, fget=getChipSize, fset=setChipSize)  # type: pyqtProperty
    gap = pyqtProperty(int, fget=getGap, fset=setGap)  # type: pyqtProperty
    radius = pyqtProperty(int, fget=getRadius, fset=setRadius)  # type: pyqtProperty
    swell = pyqtProperty(float, fget=getSwell, fset=setSwell)  # type: pyqtProperty
    barge = pyqtProperty(float, fget=getBarge, fset=setBarge)  # type: pyqtProperty
    shrink = pyqtProperty(float, fget=getShrink, fset=setShrink)  # type: pyqtProperty
    jelly = pyqtProperty(float, fget=getJelly, fset=setJelly)  # type: pyqtProperty
    bounce = pyqtProperty(float, fget=getBounce, fset=setBounce)  # type: pyqtProperty
    stagger = pyqtProperty(int, fget=getStagger, fset=setStagger)  # type: pyqtProperty
    stiffness = pyqtProperty(float, fget=getStiffness, fset=setStiffness)  # type: pyqtProperty
    disabled = pyqtProperty(bool, fget=isDisabled, fset=QWidget.setDisabled)  # type: pyqtProperty
    ariaLabel = pyqtProperty('QString', fget=getAriaLabel, fset=setAriaLabel)  # type: pyqtProperty
