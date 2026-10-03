# -*- coding: utf-8 -*-
"""
SwipeToastWidget: a dismissible toast, ported from React Bits "SwipeToast" (Micro).
- Enters by rising from below while its slot opens (slideMs); a fuse line burns away over `duration` and
  closes it (paused while hovered, dragged or focused).
- Drag it down: past swipeDistance (or with a flick) it falls away and fades; otherwise it springs back
  (settleBounce); upward drags are rubber-banded.
- Optional inverted action button and close button; Escape dismisses instantly.
- inline=True collapses its own height when it leaves; inline=False floats over the bottom-right corner
  of its parent widget.
"""
from ManyQt.QtCore import Qt, QRectF, QPointF, QSize, QEvent, QTimer, pyqtSignal, pyqtSlot, pyqtProperty, Q_ENUMS, \
    QEasingCurve, QElapsedTimer, QByteArray
from ManyQt.QtGui import QPainter, QColor, QPainterPath, QFont, QLinearGradient, QIcon, QFontMetricsF
from ManyQt.QtWidgets import QSizePolicy, QWidget
from ManyQt.QtSvg import QSvgRenderer
from math import sqrt, exp
from enum import IntEnum
from os import environ

FLICK = 0.11  # type: float
DEAD_ZONE = 3.0  # type: float
RESIST_PX = 24.0  # type: float
COLLAPSE_MS = 200  # type: int
EXIT = 0.7  # type: float
GAP = 10.0  # type: float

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
    "Cancel01Icon": [["path", {"d": "M18 6L6.00081 17.9992M17.9992 18L6 6.00085", "stroke": "currentColor", "strokeLinecap": "round", "strokeLinejoin": "round", "strokeWidth": "1.5"}]]}  # type: dict
_ICON_CACHE = {}  # type: dict


def rubberband(over, dim, c=0.55):
    """
    :param over: float | int
    :param dim: float | int
    :param c: float | int
    :return: float | int
    """
    return over * dim * c / (dim + c * abs(over))


class SwipeToastWidget(QWidget):
    """
    SwipeToastWidget class.
    """

    class Fuse(IntEnum):
        """
        Fuse enumeration class.
        """
        Bottom = 0  # type: int
        Top = 1  # type: int

    Bottom = Fuse.Bottom  # type: int
    Top = Fuse.Top  # type: int

    closed = pyqtSignal('QString')  # type: pyqtSignal
    actionTriggered = pyqtSignal()  # type: pyqtSignal

    def __init__(self, *args, **kwargs):
        """
        :param title: str | unicode | QString
        :param description: str | unicode | QString
        :param icon: (any) QIcon | bundled icon name | None (18 px).
        :param actionLabel: str | unicode | QString
        :param open: bool
        :param background: QColor | Qt.GlobalColor | int | str | QString
        :param color: QColor | Qt.GlobalColor | int | str | QString
        :param fuseColor: QColor | Qt.GlobalColor | int | str | QString
        :param width: int
        :param radius: int
        :param slideMs: int
        :param settleBounce: float | int
        :param swipeDistance: (float | int) px.
        :param duration: (int) ms until it closes itself, 0 = never.
        :param fuse: Fuse | int | str
        :param pauseOnHover: bool
        :param closeButton: bool
        :param inline: bool
        :param dismissible: bool
        :param closed: callable | None (alias: onClose)
        :param actionTriggered: callable | None (alias: onAction)
        :param args: any
        :param kwargs: any
        """
        title = kwargs.pop('title', 'File archived')  # type: str
        description = kwargs.pop('description', '')  # type: str
        icon = kwargs.pop('icon', None)  # type: any
        actionLabel = kwargs.pop('actionLabel', '')  # type: str
        open_ = kwargs.pop('open', True)  # type: bool
        background = kwargs.pop('background', '#27272a')  # type: QColor
        color = kwargs.pop('color', '#f5f5f5')  # type: QColor
        fuseColor = kwargs.pop('fuseColor', '#f5a524')  # type: QColor
        width = kwargs.pop('width', 356)  # type: int
        radius = kwargs.pop('radius', 12)  # type: int
        slideMs = kwargs.pop('slideMs', 400)  # type: int
        settleBounce = kwargs.pop('settleBounce', 0.2)  # type: float
        swipeDistance = kwargs.pop('swipeDistance', 40)  # type: float
        duration = kwargs.pop('duration', 4000)  # type: int
        fuse = kwargs.pop('fuse', 'bottom')  # type: Fuse
        pauseOnHover = kwargs.pop('pauseOnHover', True)  # type: bool
        closeButton = kwargs.pop('closeButton', False)  # type: bool
        inline = kwargs.pop('inline', False)  # type: bool
        dismissible = kwargs.pop('dismissible', True)  # type: bool
        closed = kwargs.pop('closed', kwargs.pop('onClose', None))  # type: callable | None
        actionTriggered = kwargs.pop('actionTriggered', kwargs.pop('onAction', None))  # type: callable | None
        super(SwipeToastWidget, self).__init__(*args, **kwargs)
        # Options.
        self.__m_title = '' if title is None else u'{}'.format(title)  # type: str
        self.__m_description = '' if description is None else u'{}'.format(description)  # type: str
        self.__m_icon = icon  # type: any
        self.__m_actionLabel = '' if actionLabel is None else u'{}'.format(actionLabel)  # type: str
        self.__m_open = bool(open_)  # type: bool
        self.__m_background = background if isinstance(background, QColor) else QColor(background)  # type: QColor
        self.__m_color = color if isinstance(color, QColor) else QColor(color)  # type: QColor
        self.__m_fuseColor = fuseColor if isinstance(fuseColor, QColor) else QColor(fuseColor)  # type: QColor
        self.__m_width = max(120, int(width))  # type: int
        self.__m_radius = max(0, int(radius))  # type: int
        self.__m_slideMs = max(0, int(slideMs))  # type: int
        self.__m_settleBounce = float(settleBounce)  # type: float
        self.__m_swipeDistance = float(swipeDistance)  # type: float
        self.__m_duration = max(0, int(duration))  # type: int
        self.__m_fuse = self._toFuse(fuse)  # type: Fuse
        self.__m_pauseOnHover = bool(pauseOnHover)  # type: bool
        self.__m_closeButton = bool(closeButton)  # type: bool
        self.__m_inline = bool(inline)  # type: bool
        self.__m_dismissible = bool(dismissible)  # type: bool
        if callable(closed):
            self.closed.connect(closed)
        if callable(actionTriggered):
            self.actionTriggered.connect(actionTriggered)
        self.__m_reduce = prefersReducedMotionEnv()  # type: bool
        self.__m_easeOut = bezierEasing(0.23, 1.0, 0.32, 1.0)  # type: QEasingCurve
        self.__m_ease = bezierEasing(0.25, 0.1, 0.25, 1.0)  # type: QEasingCurve
        self.__m_motion = MotionClock(self, self._frame)  # type: MotionClock
        self.__m_phase = 'open'  # type: str
        self.__m_y = self.__m_motion.add(MotionValue(0.0))  # type: MotionValue
        self.__m_fade = self.__m_motion.add(MotionValue(1.0))  # type: MotionValue
        self.__m_rows = self.__m_motion.add(MotionValue(0.0))  # type: MotionValue
        self.__m_lift = self.__m_motion.add(MotionValue(1.0))  # type: MotionValue
        self.__m_liftO = self.__m_motion.add(MotionValue(0.0))  # type: MotionValue
        self.__m_burn = 0.0  # type: float
        self.__m_burning = False  # type: bool
        self.__m_hover = False  # type: bool
        self.__m_drag = None  # type: dict | None
        self.__m_pending = None  # type: str | None
        self.__m_leaving = False  # type: bool
        self.__m_hoverBtn = None  # type: str | None
        self.__m_finishTimer = QTimer(self)  # type: QTimer
        self.__m_finishTimer.setSingleShot(True)
        self.__m_finishTimer.timeout.connect(lambda: self._finish(self.__m_reason))
        self.__m_reason = 'timeout'  # type: str
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMouseTracking(True)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        if self.__m_open:
            self._enter()

    @staticmethod
    def _toFuse(value):
        """
        :param value: Fuse | int | str
        :return: SwipeToastWidget.Fuse
        """
        if hasattr(value, 'encode'):
            return {'bottom': SwipeToastWidget.Fuse.Bottom, 'top': SwipeToastWidget.Fuse.Top}.get(value.strip().lower(), SwipeToastWidget.Fuse.Bottom)
        return SwipeToastWidget.Fuse(int(value))

    # ---------- Helpers ----------
    def _cardH(self):
        """
        :return: float | int
        """
        lines = 13 * 1.5 + ((1 + 13 * 1.4) if self.__m_description else 0.0)  # type: float
        return 32.0 + max(lines, 24.0)

    def _cardW(self):
        """
        :return: float | int
        """
        return float(min(self.__m_width, max(120, self.width())))

    def _card(self):
        """
        :return: QRectF (current, animated)
        """
        w, h = self._cardW(), self._cardH()
        top = (GAP if self.__m_inline else 0.0)  # type: float
        lift = 0.0 if self.__m_reduce else (1.0 - self.__m_lift.get()) * h  # type: float
        return QRectF((self.width() - w) / 2.0, top + lift + self.__m_y.get(), w, h)

    def _enter(self):
        """
        Mount: the slot opens and the card rises in.
        :return:
        """
        now = self.__m_motion.now()  # type: float
        sl = self.__m_slideMs / 1000.0  # type: float
        self.__m_phase = 'open'  # type: str
        self.__m_y.jump(0.0)
        self.__m_fade.jump(1.0)
        self.__m_rows.jump(0.0 if self.__m_inline else 1.0)
        self.__m_rows.tweenTo(1.0, now, sl, self.__m_easeOut)
        self.__m_lift.jump(0.0)
        self.__m_lift.tweenTo(1.0, now, sl, self.__m_easeOut)
        self.__m_liftO.jump(0.0)
        self.__m_liftO.tweenTo(1.0, now, sl * 0.6 if not self.__m_reduce else 0.2, self.__m_ease)
        self.__m_leaving = False  # type: bool
        self.setVisible(True)
        self._arm()
        self.__m_motion.kick()

    def _arm(self):
        """
        (Re)start the fuse.
        :return:
        """
        self.__m_burn = 0.0  # type: float
        self.__m_burning = self.__m_phase == 'open' and self.__m_duration > 0  # type: bool
        self.__m_motion.kick()

    def _paused(self):
        """
        :return: bool
        """
        return ((self.__m_pauseOnHover and self.__m_hover) or self.__m_drag is not None or self.hasFocus() or
                not self.isVisible())

    def _frame(self, now, dt):
        """
        :param now: float | int
        :param dt: float | int
        :return: bool
        """
        self.updateGeometry()
        if self.__m_inline:
            self.setFixedHeight(int(round((self._cardH() + GAP) * clamp01(self.__m_rows.get()))) + 8)
        if self.__m_burning and self.__m_phase == 'open':
            if not self._paused():
                self.__m_burn = min(1.0, self.__m_burn + dt * 1000.0 / self.__m_duration)  # type: float
                if self.__m_burn >= 1.0:
                    self.__m_burning = False  # type: bool
                    self._close('timeout')
            return True
        return False

    def _close(self, why):
        """
        :param why: (str | unicode | QString) timeout / swipe / action / close / escape / programmatic.
        :return:
        """
        if self.__m_phase != 'open' or self.__m_leaving:
            return
        if self.__m_drag is not None:
            self.__m_pending = why  # type: str | None
            return
        self.__m_burning = False  # type: bool
        self.__m_reason = why  # type: str
        instant = why == 'escape'  # type: bool
        self.__m_phase = 'closing'  # type: str
        now = self.__m_motion.now()  # type: float
        sl = 0.0 if instant else self.__m_slideMs / 1000.0  # type: float
        self.__m_lift.tweenTo(0.0, now, sl * EXIT, self.__m_easeOut)
        self.__m_liftO.tweenTo(0.0, now, sl * 0.5 if not self.__m_reduce else 0.2 * (0 if instant else 1), self.__m_ease)
        if self.__m_inline:
            self.__m_rows.tweenTo(0.0, now, sl * EXIT, self.__m_easeOut)
        self.__m_finishTimer.start(0 if instant else int(self.__m_slideMs * EXIT + 60))
        self.__m_motion.kick()

    def _finish(self, why):
        """
        :param why: str | unicode | QString
        :return:
        """
        self.__m_phase = 'gone'  # type: str
        self.__m_leaving = False  # type: bool
        self.__m_open = False  # type: bool
        if self.__m_inline:
            self.__m_rows.tweenTo(0.0, self.__m_motion.now(), COLLAPSE_MS / 1000.0, self.__m_easeOut)
            QTimer.singleShot(COLLAPSE_MS, lambda: self.closed.emit(why))
        else:
            self.closed.emit(why)
        self.__m_motion.kick()

    def _rescue(self):
        """
        Grabbed while closing: come back.
        :return:
        """
        self.__m_finishTimer.stop()
        self.__m_y.jump(0.0)
        self.__m_fade.jump(1.0)
        self.__m_lift.jump(1.0)
        self.__m_liftO.jump(1.0)
        self.__m_rows.jump(1.0)
        self.__m_phase = 'open'  # type: str

    def _openChanged(self):
        """
        :return:
        """
        if not hasattr(self, '_SwipeToastWidget__m_phase'):
            return
        if not self.__m_open:
            self._close('programmatic')
        elif self.__m_phase != 'open':
            self._enter()

    def _buttons(self):
        """
        :return: dict name -> QRectF
        """
        c = self._card()  # type: QRectF
        out = {}  # type: dict
        x = c.right() - 16  # type: float
        if self.__m_closeButton:
            out['close'] = QRectF(x - 24, c.center().y() - 12, 24, 24)
            x -= 24 + 8
        if self.__m_actionLabel:
            w = textWidth(pxFont(self, 12, QFont.Weight(500)), self.__m_actionLabel) + 16  # type: float
            out['action'] = QRectF(x - w, c.center().y() - 12, w, 24)
        return out

    def _placeOverlay(self):
        """
        inline=False: float over the parent's bottom-right corner.
        :return:
        """
        par = self.parentWidget()
        if self.__m_inline or par is None:
            return
        w, h = int(self._cardW()) + 4, int(self._cardH()) + 4
        off = 16 if par.width() <= 600 else 32  # type: int
        self.setGeometry(par.width() - w - off, par.height() - h - off, w, h)
        self.raise_()

    # ---------- Public API ----------
    @pyqtSlot()
    def replay(self):
        """
        Show it again (re-enter and re-arm the fuse).
        :return:
        """
        self.__m_finishTimer.stop()
        self.__m_open = True  # type: bool
        self._enter()

    @pyqtSlot()
    def dismiss(self):
        """
        :return:
        """
        self._close('programmatic')

    # ---------- Qt overrides ----------
    def sizeHint(self):
        """
        :return: QSize
        """
        return QSize(self.__m_width + 4, int(self._cardH() + (GAP if self.__m_inline else 0)) + 8)

    def minimumSizeHint(self):
        """
        :return: QSize
        """
        return QSize(120, 0 if self.__m_inline else int(self._cardH()))

    def showEvent(self, event):
        """
        :param event: QShowEvent
        :return:
        """
        super(SwipeToastWidget, self).showEvent(event)
        par = self.parentWidget()
        if par is not None and not getattr(self, '_filtered', False):
            par.installEventFilter(self)
            self._filtered = True  # type: bool
        self._placeOverlay()

    def eventFilter(self, obj, event):
        """
        :param obj: QObject
        :param event: QEvent
        :return: bool
        """
        if obj is self.parentWidget() and event.type() == QEvent.Resize:
            self._placeOverlay()
        return super(SwipeToastWidget, self).eventFilter(obj, event)

    def mouseMoveEvent(self, e):
        """
        :param e: QMouseEvent
        :return:
        """
        pos = e.localPos()  # type: QPointF
        d = self.__m_drag  # type: dict | None
        if d is None:
            on = self._card().contains(pos)  # type: bool
            if on != self.__m_hover:
                self.__m_hover = on  # type: bool
            btn = None  # type: str | None
            for k, r in self._buttons().items():
                if r.contains(pos):
                    btn = k
            if btn != self.__m_hoverBtn:
                self.__m_hoverBtn = btn  # type: str | None
                self.update()
            self.setCursor(Qt.PointingHandCursor if btn else (Qt.OpenHandCursor if on and self.__m_dismissible
                                                               else Qt.ArrowCursor))
            super(SwipeToastWidget, self).mouseMoveEvent(e)
            return
        if d['grab'] is None:
            if abs(pos.y() - d['startY']) < DEAD_ZONE:
                return
            d['grab'] = pos.y() - self.__m_y.get()
            self.setCursor(Qt.ClosedHandCursor)
        raw = pos.y() - d['grab']  # type: float
        nxt = raw if raw >= 0 else rubberband(raw, RESIST_PX)  # type: float
        self.__m_y.jump(nxt)
        d['moved'] = True
        d['hist'].append((self.__m_motion.now() * 1000.0, nxt))
        if len(d['hist']) > 4:
            d['hist'].pop(0)
        self.__m_motion.kick()

    def leaveEvent(self, e):
        """
        :param e: QEvent
        :return:
        """
        self.__m_hover = False  # type: bool
        self.__m_hoverBtn = None  # type: str | None
        self.update()
        super(SwipeToastWidget, self).leaveEvent(e)

    def mousePressEvent(self, e):
        """
        :param e: QMouseEvent
        :return:
        """
        pos = e.localPos()  # type: QPointF
        if e.button() != Qt.LeftButton or not self._card().contains(pos):
            super(SwipeToastWidget, self).mousePressEvent(e)
            return
        for k, r in self._buttons().items():
            if r.contains(pos):
                self.__m_btnDown = k  # type: str
                e.accept()
                return
        self.__m_btnDown = None  # type: str | None
        if not self.__m_dismissible or self.__m_leaving:
            return
        if self.__m_phase == 'closing':
            self._rescue()
        self.__m_y.stop()
        self.__m_drag = dict(startY=pos.y(), grab=None, moved=False, hist=[(self.__m_motion.now() * 1000.0, self.__m_y.get())])
        e.accept()

    def mouseReleaseEvent(self, e):
        """
        :param e: QMouseEvent
        :return:
        """
        if e.button() != Qt.LeftButton:
            super(SwipeToastWidget, self).mouseReleaseEvent(e)
            return
        btn = getattr(self, '_SwipeToastWidget__m_btnDown', None)  # type: str | None
        if btn:
            self.__m_btnDown = None  # type: str | None
            if self._buttons().get(btn, QRectF()).contains(e.localPos()):
                if btn == 'action':
                    self.actionTriggered.emit()
                    self._close('action')
                else:
                    self._close('close')
            return
        d = self.__m_drag  # type: dict | None
        if d is None:
            return
        self.__m_drag = None  # type: dict | None
        self.setCursor(Qt.OpenHandCursor)
        dy = self.__m_y.get()  # type: float
        v = 0.0  # type: float
        if len(d['hist']) >= 2:
            (t0, y0), (t1, y1) = d['hist'][0], d['hist'][-1]
            v = 0.0 if self.__m_motion.now() * 1000.0 - t1 > 100 else (y1 - y0) / max(1.0, t1 - t0)
        now = self.__m_motion.now()  # type: float
        if dy > 0 and (v > FLICK or (dy >= self.__m_swipeDistance and v >= 0)):
            self.__m_burning = False  # type: bool
            self.__m_leaving = True  # type: bool
            self.__m_pending = None  # type: str | None
            if not self.__m_reduce:
                self.__m_y.springTo(dy + self._cardH(), now, 0.3, 0.0, velocity=v * 1000.0)
            self.__m_fade.tweenTo(0.0, now, 0.2, self.__m_easeOut, onDone=lambda: self._finish('swipe'))
            self.__m_motion.kick()
            return
        if d['moved']:
            if self.__m_reduce:
                self.__m_y.tweenTo(0.0, now, 0.2, self.__m_easeOut)
            else:
                self.__m_y.springTo(0.0, now, 0.5, self.__m_settleBounce, velocity=v * 1000.0)
        q = self.__m_pending  # type: str | None
        self.__m_pending = None  # type: str | None
        if q:
            self._close(q)
        self.__m_motion.kick()

    def keyPressEvent(self, e):
        """
        :param e: QKeyEvent
        :return:
        """
        if e.key() == Qt.Key_Escape and self.__m_dismissible:
            self._close('escape')
            e.accept()
            return
        if e.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space) and self.__m_actionLabel:
            self.actionTriggered.emit()
            self._close('escape')
            e.accept()
            return
        super(SwipeToastWidget, self).keyPressEvent(e)

    # ---------- Painting ----------
    def paintEvent(self, event):
        """
        :param event: QPaintEvent
        :return:
        """
        if self.__m_phase == 'gone' and self.__m_rows.get() <= 0.001 and not self.__m_inline:
            return
        p = QPainter(self)  # type: QPainter
        p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing, True)
        if self.__m_inline:
            p.setClipRect(QRectF(0, 0, self.width(), self.height()))
        c = self._card()  # type: QRectF
        op = clamp01(self.__m_fade.get()) * clamp01(self.__m_liftO.get())  # type: float
        if op <= 0:
            p.end()
            return
        p.setOpacity(op)
        r = float(self.__m_radius)  # type: float
        for k, a in ((1.0, 0.05), (4.0, 0.035), (8.0, 0.025)):
            sh = QPainterPath()  # type: QPainterPath
            sh.addRoundedRect(c.adjusted(-k * 0.5, k * 0.3, k * 0.5, k * 0.9), r + k * 0.5, r + k * 0.5)
            p.fillPath(sh, QColor(0, 0, 0, int(255 * a)))
        card = QPainterPath()  # type: QPainterPath
        card.addRoundedRect(c, r, r)
        p.fillPath(card, self.__m_background)
        p.save()
        p.setClipPath(card)
        ink = self.__m_color  # type: QColor
        x = c.left() + 16  # type: float
        icon = self.__m_icon
        if icon:
            box = QRectF(x, c.center().y() - 9, 18, 18)  # type: QRectF
            if isinstance(icon, QIcon):
                p.drawPixmap(box.toRect(), icon.pixmap(18, 18))
            else:
                drawIcon(p, box, icon, ink, 1.8)
            x += 18 + 8
        btns = self._buttons()  # type: dict
        right = min([b.left() for b in btns.values()] + [c.right() - 16]) - 8  # type: float
        tf = pxFont(self, 13, QFont.Weight(500))  # type: QFont
        df = pxFont(self, 13)  # type: QFont
        th = 13 * 1.5  # type: float
        total = th + ((1 + 13 * 1.4) if self.__m_description else 0.0)  # type: float
        y = c.center().y() - total / 2.0  # type: float
        p.setPen(ink)
        p.setFont(tf)
        p.drawText(QRectF(x, y, right - x, th), Qt.AlignLeft | Qt.AlignVCenter,
                   QFontMetricsF(tf).elidedText(self.__m_title, Qt.ElideRight, max(0.0, right - x)))
        if self.__m_description:
            p.setFont(df)
            p.setPen(withAlpha(ink, 0.66))
            p.drawText(QRectF(x, y + th + 1, right - x, 13 * 1.4), Qt.AlignLeft | Qt.AlignVCenter,
                       QFontMetricsF(df).elidedText(self.__m_description, Qt.ElideRight, max(0.0, right - x)))
        if 'action' in btns:
            b = btns['action']  # type: QRectF
            bp = QPainterPath()  # type: QPainterPath
            bp.addRoundedRect(b, 5, 5)
            p.save()
            p.setOpacity(p.opacity() * (0.88 if self.__m_hoverBtn == 'action' else 1.0))
            p.fillPath(bp, ink)
            p.setFont(pxFont(self, 12, QFont.Weight(500)))
            p.setPen(self.__m_background)
            p.drawText(b, Qt.AlignCenter, self.__m_actionLabel)
            p.restore()
        if 'close' in btns:
            b = btns['close']  # type: QRectF
            if self.__m_hoverBtn == 'close':
                bp = QPainterPath()  # type: QPainterPath
                bp.addRoundedRect(b, 5, 5)
                p.fillPath(bp, withAlpha(ink, 0.1))
            drawIcon(p, QRectF(b.center().x() - 6, b.center().y() - 6, 12, 12), 'Cancel01Icon', ink, 2.5)
        if self.__m_duration > 0:
            left = 1.0 - self.__m_burn  # type: float
            if self.__m_phase != 'open':
                left = 1.0 - self.__m_burn
            fy = c.bottom() - 2 if self.__m_fuse == SwipeToastWidget.Bottom else c.top()  # type: float
            g = QLinearGradient(c.left(), 0, c.left() + c.width() * left, 0)  # type: QLinearGradient
            fc = self.__m_fuseColor  # type: QColor
            for at, a in ((0, 0), (0.09, 0.18), (0.18, 0.5), (0.28, 0.84), (0.38, 1), (0.62, 1), (0.72, 0.84), (0.82, 0.5),
                          (0.91, 0.18), (1, 0)):
                g.setColorAt(at, withAlpha(fc, a))
            p.fillRect(QRectF(c.left(), fy, c.width() * left, 2), g)
        p.restore()
        p.end()

    # ---------- Options ----------
    def getTitle(self):
        """
        :return: str | unicode | QString
        """
        return self.__m_title

    @pyqtSlot('QString')
    @pyqtSlot(str)
    def setTitle(self, title):
        """
        :param title: str | unicode | QString
        :return:
        """
        title = '' if title is None else u'{}'.format(title)  # type: str
        if title == self.__m_title:
            return
        self.__m_title = title  # type: str
        self.updateGeometry()
        self.update()

    def getDescription(self):
        """
        :return: str | unicode | QString
        """
        return self.__m_description

    @pyqtSlot('QString')
    @pyqtSlot(str)
    def setDescription(self, description):
        """
        :param description: str | unicode | QString
        :return:
        """
        description = '' if description is None else u'{}'.format(description)  # type: str
        if description == self.__m_description:
            return
        self.__m_description = description  # type: str
        self.updateGeometry()
        self.update()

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

    def getActionLabel(self):
        """
        :return: str | unicode | QString
        """
        return self.__m_actionLabel

    @pyqtSlot('QString')
    @pyqtSlot(str)
    def setActionLabel(self, actionLabel):
        """
        :param actionLabel: str | unicode | QString
        :return:
        """
        actionLabel = '' if actionLabel is None else u'{}'.format(actionLabel)  # type: str
        if actionLabel == self.__m_actionLabel:
            return
        self.__m_actionLabel = actionLabel  # type: str
        self.update()

    def isOpened(self):
        """
        :return: bool
        """
        return self.__m_open

    @pyqtSlot(bool)
    @pyqtSlot(int)
    def setOpened(self, open_):
        """
        :param open_: bool
        :return:
        """
        open_ = bool(open_)  # type: bool
        if open_ == self.__m_open:
            return
        self.__m_open = open_  # type: bool
        self._openChanged()

    def getBackground(self):
        """
        :return: QColor
        """
        return self.__m_background

    @pyqtSlot(QColor)
    @pyqtSlot(Qt.GlobalColor)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setBackground(self, background):
        """
        :param background: QColor | Qt.GlobalColor | int | str | QString
        :return:
        """
        background = background if isinstance(background, QColor) else QColor(background)  # type: QColor
        if background == self.__m_background:
            return
        self.__m_background = background  # type: QColor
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

    def getFuseColor(self):
        """
        :return: QColor
        """
        return self.__m_fuseColor

    @pyqtSlot(QColor)
    @pyqtSlot(Qt.GlobalColor)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setFuseColor(self, fuseColor):
        """
        :param fuseColor: QColor | Qt.GlobalColor | int | str | QString
        :return:
        """
        fuseColor = fuseColor if isinstance(fuseColor, QColor) else QColor(fuseColor)  # type: QColor
        if fuseColor == self.__m_fuseColor:
            return
        self.__m_fuseColor = fuseColor  # type: QColor
        self.update()

    def getToastWidth(self):
        """
        :return: int
        """
        return self.__m_width

    @pyqtSlot(int)
    def setToastWidth(self, width):
        """
        :param width: int
        :return:
        """
        width = max(120, int(width))  # type: int
        if width == self.__m_width:
            return
        self.__m_width = width  # type: int
        self.updateGeometry()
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

    def getSlideMs(self):
        """
        :return: int
        """
        return self.__m_slideMs

    @pyqtSlot(int)
    def setSlideMs(self, slideMs):
        """
        :param slideMs: int
        :return:
        """
        slideMs = max(0, int(slideMs))  # type: int
        if slideMs == self.__m_slideMs:
            return
        self.__m_slideMs = slideMs  # type: int
        self.update()

    def getSettleBounce(self):
        """
        :return: float | int
        """
        return self.__m_settleBounce

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setSettleBounce(self, settleBounce):
        """
        :param settleBounce: float | int
        :return:
        """
        settleBounce = float(settleBounce)  # type: float
        if settleBounce == self.__m_settleBounce:
            return
        self.__m_settleBounce = settleBounce  # type: float
        self.update()

    def getSwipeDistance(self):
        """
        :return: float | int
        """
        return self.__m_swipeDistance

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setSwipeDistance(self, swipeDistance):
        """
        :param swipeDistance: float | int
        :return:
        """
        swipeDistance = float(swipeDistance)  # type: float
        if swipeDistance == self.__m_swipeDistance:
            return
        self.__m_swipeDistance = swipeDistance  # type: float
        self.update()

    def getDuration(self):
        """
        :return: int
        """
        return self.__m_duration

    @pyqtSlot(int)
    def setDuration(self, duration):
        """
        :param duration: int
        :return:
        """
        duration = max(0, int(duration))  # type: int
        if duration == self.__m_duration:
            return
        self.__m_duration = duration  # type: int
        self._arm()

    def getFuse(self):
        """
        :return: SwipeToastWidget.Fuse
        """
        return self.__m_fuse

    @pyqtSlot(Fuse)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setFuse(self, fuse):
        """
        :param fuse: Fuse | int | str
        :return:
        """
        fuse = self._toFuse(fuse)  # type: Fuse
        if fuse == self.__m_fuse:
            return
        self.__m_fuse = fuse  # type: Fuse
        self.update()

    def isPauseOnHover(self):
        """
        :return: bool
        """
        return self.__m_pauseOnHover

    @pyqtSlot(bool)
    @pyqtSlot(int)
    def setPauseOnHover(self, pauseOnHover):
        """
        :param pauseOnHover: bool
        :return:
        """
        pauseOnHover = bool(pauseOnHover)  # type: bool
        if pauseOnHover == self.__m_pauseOnHover:
            return
        self.__m_pauseOnHover = pauseOnHover  # type: bool
        self.update()

    def isCloseButton(self):
        """
        :return: bool
        """
        return self.__m_closeButton

    @pyqtSlot(bool)
    @pyqtSlot(int)
    def setCloseButton(self, closeButton):
        """
        :param closeButton: bool
        :return:
        """
        closeButton = bool(closeButton)  # type: bool
        if closeButton == self.__m_closeButton:
            return
        self.__m_closeButton = closeButton  # type: bool
        self.update()

    def isInline(self):
        """
        :return: bool
        """
        return self.__m_inline

    @pyqtSlot(bool)
    @pyqtSlot(int)
    def setInline(self, inline):
        """
        :param inline: bool
        :return:
        """
        inline = bool(inline)  # type: bool
        if inline == self.__m_inline:
            return
        self.__m_inline = inline  # type: bool
        self._placeOverlay()
        self.updateGeometry()

    def isDismissible(self):
        """
        :return: bool
        """
        return self.__m_dismissible

    @pyqtSlot(bool)
    @pyqtSlot(int)
    def setDismissible(self, dismissible):
        """
        :param dismissible: bool
        :return:
        """
        dismissible = bool(dismissible)  # type: bool
        if dismissible == self.__m_dismissible:
            return
        self.__m_dismissible = dismissible  # type: bool
        self.update()

    # ---------- Properties ----------
    Q_ENUMS(Fuse)
    title = pyqtProperty('QString', fget=getTitle, fset=setTitle)  # type: pyqtProperty
    description = pyqtProperty('QString', fget=getDescription, fset=setDescription)  # type: pyqtProperty
    icon = pyqtProperty('QVariant', fget=getIcon, fset=setIcon)  # type: pyqtProperty
    actionLabel = pyqtProperty('QString', fget=getActionLabel, fset=setActionLabel)  # type: pyqtProperty
    opened = pyqtProperty(bool, fget=isOpened, fset=setOpened)  # type: pyqtProperty
    background = pyqtProperty(QColor, fget=getBackground, fset=setBackground)  # type: pyqtProperty
    color = pyqtProperty(QColor, fget=getColor, fset=setColor)  # type: pyqtProperty
    fuseColor = pyqtProperty(QColor, fget=getFuseColor, fset=setFuseColor)  # type: pyqtProperty
    toastWidth = pyqtProperty(int, fget=getToastWidth, fset=setToastWidth)  # type: pyqtProperty
    radius = pyqtProperty(int, fget=getRadius, fset=setRadius)  # type: pyqtProperty
    slideMs = pyqtProperty(int, fget=getSlideMs, fset=setSlideMs)  # type: pyqtProperty
    settleBounce = pyqtProperty(float, fget=getSettleBounce, fset=setSettleBounce)  # type: pyqtProperty
    swipeDistance = pyqtProperty(float, fget=getSwipeDistance, fset=setSwipeDistance)  # type: pyqtProperty
    duration = pyqtProperty(int, fget=getDuration, fset=setDuration)  # type: pyqtProperty
    fuse = pyqtProperty(Fuse, fget=getFuse, fset=setFuse)  # type: pyqtProperty
    pauseOnHover = pyqtProperty(bool, fget=isPauseOnHover, fset=setPauseOnHover)  # type: pyqtProperty
    closeButton = pyqtProperty(bool, fget=isCloseButton, fset=setCloseButton)  # type: pyqtProperty
    inline = pyqtProperty(bool, fget=isInline, fset=setInline)  # type: pyqtProperty
    dismissible = pyqtProperty(bool, fget=isDismissible, fset=setDismissible)  # type: pyqtProperty
