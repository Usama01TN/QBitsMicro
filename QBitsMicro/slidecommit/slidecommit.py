# -*- coding: utf-8 -*-
"""
SlideCommitWidget: a slide-to-confirm control, ported from React Bits "SlideCommit" (Micro).
- Drag the grip to the end (or End / arrows) to commit; let go early and it springs home with returnBounce.
- On commit the grip becomes a full-width pill: with `pending` it shows a spinner until resolveCommit() /
  rejectCommit() (min 300 ms), then turns green with the done label (and a small landing dip), or turns
  red, shakes and slides back with the error label.
- The track label fades as the grip covers it; hovering swells the grip slightly.
Async confirm (a Promise from onConfirm in React) maps to: pending=True + confirmRequested() ->
resolveCommit() / rejectCommit(reason).
"""
from ManyQt.QtCore import Qt, QRectF, QPointF, QSize, QTimer, pyqtSignal, pyqtSlot, pyqtProperty, QEasingCurve, \
    QElapsedTimer, QByteArray
from ManyQt.QtGui import QPainter, QColor, QPen, QPainterPath, QFont, QFontMetricsF
from ManyQt.QtWidgets import QWidget
from ManyQt.QtSvg import QSvgRenderer
from math import sqrt, exp
from os import environ

PAD = 4.0  # type: float
SQUASH_MAX = 0.08  # type: float
SQUASH_DIV = 110.0  # type: float
SWELL = 1.03  # type: float
MIN_PENDING = 300  # type: int
SHAKE = [0, -5, 5, -3, 3, -1, 0]  # type: list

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
    "ArrowRight02Icon": [["path", {"d": "M18.5 12L4.99997 12", "stroke": "currentColor", "strokeLinecap": "round", "strokeLinejoin": "round", "strokeWidth": "1.5"}],
    ["path", {"d": "M13 18C13 18 19 13.5811 19 12C19 10.4188 13 6 13 6", "stroke": "currentColor", "strokeLinecap": "round", "strokeLinejoin": "round", "strokeWidth": "1.5"}]], "Tick02Icon": [["path", {"d": "M5 14L8.5 17.5L19 6.5", "stroke": "currentColor", "strokeLinecap": "round", "strokeLinejoin": "round", "strokeWidth": "1.5"}]]}  # type: dict
_ICON_CACHE = {}  # type: dict


def onColor(c):
    """
    :param c: QColor
    :return: QColor
    """
    yiq = (c.red() * 299 + c.green() * 587 + c.blue() * 114) / 1000.0  # type: float
    return QColor('#111111') if yiq >= 128 else QColor('#ffffff')


def velocityOf(hist):
    """
    :param hist: list
    :return: float | int
    """
    if len(hist) < 2:
        return 0.0
    (t0, x0), (t1, x1) = hist[0], hist[-1]
    return (x1 - x0) / max(1.0, t1 - t0) * 1000.0


class SlideCommitWidget(QWidget):
    """
    SlideCommitWidget class.
    """

    confirmRequested = pyqtSignal()  # type: pyqtSignal
    done = pyqtSignal()  # type: pyqtSignal
    failed = pyqtSignal('QString')  # type: pyqtSignal

    def __init__(self, *args, **kwargs):
        """
        :param label: str | unicode | QString
        :param doneLabel: str | unicode | QString
        :param errorLabel: str | unicode | QString
        :param pending: (bool) wait for resolveCommit() / rejectCommit().
        :param trackColor: QColor | Qt.GlobalColor | int | str | QString
        :param handleColor: QColor | Qt.GlobalColor | int | str | QString
        :param successColor: QColor | Qt.GlobalColor | int | str | QString
        :param dangerColor: QColor | Qt.GlobalColor | int | str | QString
        :param width: int
        :param height: int
        :param radius: int
        :param speed: (float | int) 0..100 spring stiffness.
        :param returnBounce: float | int
        :param landingDip: float | int
        :param holdMs: (int) ms the done state holds, 0 = stay.
        :param disabled: bool
        :param confirmRequested: callable | None (alias: onConfirm)
        :param done: callable | None (alias: onDone)
        :param failed: callable | None (alias: onError)
        :param args: any
        :param kwargs: any
        """
        label = kwargs.pop('label', 'Slide to pay')  # type: str
        doneLabel = kwargs.pop('doneLabel', 'Paid')  # type: str
        errorLabel = kwargs.pop('errorLabel', 'Payment failed')  # type: str
        pending = kwargs.pop('pending', False)  # type: bool
        trackColor = kwargs.pop('trackColor', '#262626')  # type: QColor
        handleColor = kwargs.pop('handleColor', '#f5f5f5')  # type: QColor
        successColor = kwargs.pop('successColor', '#22c55e')  # type: QColor
        dangerColor = kwargs.pop('dangerColor', '#e5484d')  # type: QColor
        width = kwargs.pop('width', 280)  # type: int
        height = kwargs.pop('height', 56)  # type: int
        radius = kwargs.pop('radius', 28)  # type: int
        speed = kwargs.pop('speed', 50)  # type: float
        returnBounce = kwargs.pop('returnBounce', 0.38)  # type: float
        landingDip = kwargs.pop('landingDip', 0.026)  # type: float
        holdMs = kwargs.pop('holdMs', 1500)  # type: int
        disabled = kwargs.pop('disabled', False)  # type: bool
        confirmRequested = kwargs.pop('confirmRequested', kwargs.pop('onConfirm', None))  # type: callable | None
        done = kwargs.pop('done', kwargs.pop('onDone', None))  # type: callable | None
        failed = kwargs.pop('failed', kwargs.pop('onError', None))  # type: callable | None
        super(SlideCommitWidget, self).__init__(*args, **kwargs)
        # Options.
        self.__m_label = '' if label is None else u'{}'.format(label)  # type: str
        self.__m_doneLabel = '' if doneLabel is None else u'{}'.format(doneLabel)  # type: str
        self.__m_errorLabel = '' if errorLabel is None else u'{}'.format(errorLabel)  # type: str
        self.__m_pending = bool(pending)  # type: bool
        self.__m_trackColor = trackColor if isinstance(trackColor, QColor) else QColor(trackColor)  # type: QColor
        self.__m_handleColor = handleColor if isinstance(handleColor, QColor) else QColor(handleColor)  # type: QColor
        self.__m_successColor = successColor if isinstance(successColor, QColor) else QColor(successColor)  # type: QColor
        self.__m_dangerColor = dangerColor if isinstance(dangerColor, QColor) else QColor(dangerColor)  # type: QColor
        self.__m_width = max(60, int(width))  # type: int
        self.__m_height = max(20, int(height))  # type: int
        self.__m_radius = max(0, int(radius))  # type: int
        self.__m_speed = float(speed)  # type: float
        self.__m_returnBounce = float(returnBounce)  # type: float
        self.__m_landingDip = float(landingDip)  # type: float
        self.__m_holdMs = max(0, int(holdMs))  # type: int
        if callable(confirmRequested):
            self.confirmRequested.connect(confirmRequested)
        if callable(done):
            self.done.connect(done)
        if callable(failed):
            self.failed.connect(failed)
        self.__m_reduce = prefersReducedMotionEnv()  # type: bool
        self.__m_easeOut = bezierEasing(0.23, 1.0, 0.32, 1.0)  # type: QEasingCurve
        self.__m_ease = bezierEasing(0.25, 0.1, 0.25, 1.0)  # type: QEasingCurve
        self.__m_motion = MotionClock(self)  # type: MotionClock
        self.__m_x = self.__m_motion.add(MotionValue(0.0))  # type: MotionValue
        self.__m_anchor = self.__m_motion.add(MotionValue(0.0))  # type: MotionValue
        self.__m_shown = self.__m_motion.add(MotionValue(1.0))  # type: MotionValue
        self.__m_spin = self.__m_motion.add(MotionValue(0.0))  # type: MotionValue
        self.__m_pulse = self.__m_motion.add(MotionValue(1.0))  # type: MotionValue
        self.__m_shake = self.__m_motion.add(MotionValue(0.0))  # type: MotionValue
        self.__m_doneMv = self.__m_motion.add(MotionValue(0.0))  # type: MotionValue
        self.__m_tint = self.__m_motion.add(MotionValue(0.0))  # type: MotionValue
        self.__m_errMv = self.__m_motion.add(MotionValue(0.0))  # type: MotionValue
        self.__m_phase = 'idle'  # type: str
        self.__m_held = False  # type: bool
        self.__m_hot = False  # type: bool
        self.__m_grip = None  # type: dict | None
        self.__m_run = 0  # type: int
        self.__m_pendingAt = 0.0  # type: float
        self.__m_viaKey = False  # type: bool
        self.__m_timer = QTimer(self)  # type: QTimer
        self.__m_timer.setSingleShot(True)
        self.__m_timer.timeout.connect(self._timeout)
        self.__m_timerJob = None  # type: str | None
        self.__m_homeTimer = QTimer(self)  # type: QTimer
        self.__m_homeTimer.setSingleShot(True)
        self.__m_homeTimer.timeout.connect(lambda: self._goHome(0.0) if self.__m_grip is None else None)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMouseTracking(True)
        self.setCursor(Qt.OpenHandCursor)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setDisabled(bool(disabled))

    # ---------- Helpers ----------
    def _dims(self):
        """
        :return: (tuple) GRIP, INNER, TRAVEL, r, gripR
        """
        w, h = float(self.__m_width), float(self.__m_height)
        grip = h - PAD * 2  # type: float
        inner = w - PAD * 2  # type: float
        r = clamp(float(self.__m_radius), 0.0, h / 2.0)  # type: float
        return grip, inner, max(1.0, inner - grip), r, max(0.0, r - PAD)

    def _springs(self):
        """
        :return: (tuple) commit (k, c, m), home (k, c, m)
        """
        k = 260.0 + clamp(self.__m_speed, 0, 100) / 100.0 * 640.0  # type: float
        m = 0.9  # type: float
        crit = 2.0 * sqrt(k * m)  # type: float
        return (k, crit, m), (k, crit * (1.0 - clamp(self.__m_returnBounce, 0.0, 0.5)), m)

    def _track(self):
        """
        :return: QRectF
        """
        w, h = float(self.__m_width), float(self.__m_height)
        return QRectF((self.width() - w) / 2.0, (self.height() - h) / 2.0, w, h)

    def _setTint(self, which):
        """
        :param which: (int) 0 handle, 1 success, 2 danger.
        :return:
        """
        self.__m_tintTarget = which  # type: int
        now = self.__m_motion.now()  # type: float
        self.__m_tint.tweenTo(1.0 if which == 1 else 0.0, now, 0.2, self.__m_ease)
        self.__m_errMv.tweenTo(1.0 if which == 2 else 0.0, now, 0.2, self.__m_ease)

    def _goHome(self, velocity):
        """
        :param velocity: float | int
        :return:
        """
        now = self.__m_motion.now()  # type: float
        if self.__m_reduce:
            self.__m_x.tweenTo(0.0, now, 0.2, self.__m_easeOut)
        else:
            k, c, m = self._springs()[1]
            self.__m_x.physicsTo(0.0, now, k, c, m, velocity=min(0.0, velocity))
        self.__m_motion.kick()

    def _settle(self):
        """
        :return:
        """
        self.__m_phase = 'idle'  # type: str
        now = self.__m_motion.now()  # type: float
        self.__m_shown.tweenTo(1.0, now, 0.2, None, 0.12)
        self.__m_doneMv.tweenTo(0.0, now, 0.2, self.__m_easeOut)
        self._setTint(0)
        if self.__m_reduce:
            self.__m_anchor.jump(0.0)
        else:
            self.__m_anchor.springTo(0.0, now, 0.3, 0.0)
        self.setCursor(Qt.OpenHandCursor)
        self.__m_motion.kick()

    def _resolve(self):
        """
        :return:
        """
        self.__m_phase = 'done'  # type: str
        now = self.__m_motion.now()  # type: float
        self.__m_anchor.jump(self.__m_x.get())
        self.__m_spin.tweenTo(0.0, now, 0.12)
        self.__m_doneMv.tweenTo(1.0, now, 0.2, self.__m_easeOut)
        self._setTint(1)
        if self.__m_reduce:
            self.__m_x.jump(0.0)
        else:
            k, c, m = self._springs()[0]
            self.__m_x.physicsTo(0.0, now, k, c, m)
            if not self.__m_viaKey and self.__m_landingDip > 0:
                self.__m_pulse.keyframesTo([1.0, 1.0 - self.__m_landingDip, 1.0], now, 0.46, self.__m_easeOut, 0.1,
                                           times=[0.0, 0.62, 1.0])
        self.setCursor(Qt.ArrowCursor)
        self.done.emit()
        if self.__m_holdMs > 0:
            self.__m_timerJob = 'settle'  # type: str | None
            self.__m_timer.start(self.__m_holdMs)
        self.__m_motion.kick()

    def _reject(self, reason):
        """
        :param reason: str | unicode | QString
        :return:
        """
        self.__m_phase = 'error'  # type: str
        self.failed.emit(u'{}'.format(reason))
        now = self.__m_motion.now()  # type: float
        self.__m_spin.tweenTo(0.0, now, 0.12)
        self.__m_shown.tweenTo(1.0, now, 0.2, None, 0.12)
        self._setTint(2)
        if self.__m_reduce:
            self._goHome(0.0)
        else:
            self.__m_shake.keyframesTo(SHAKE, now, 0.45, self.__m_easeOut)
            self.__m_homeTimer.start(300)
        self.__m_timerJob = 'idle'  # type: str | None
        self.__m_timer.start(max(self.__m_holdMs, 1500))
        self.setCursor(Qt.OpenHandCursor)
        self.__m_motion.kick()

    def _timeout(self):
        """
        :return:
        """
        if self.__m_timerJob == 'settle':
            self._settle()
        elif self.__m_timerJob == 'idle':
            self.__m_phase = 'idle'  # type: str
            self._setTint(0)
            self.__m_motion.kick()

    def _commit(self, viaKey):
        """
        :param viaKey: bool
        :return:
        """
        self.__m_timer.stop()
        self.__m_run += 1
        self.__m_viaKey = viaKey  # type: bool
        grip, inner, travel, r, gr = self._dims()
        self.__m_x.jump(travel)
        now = self.__m_motion.now()  # type: float
        self.confirmRequested.emit()
        if not self.__m_pending:
            self.__m_shown.tweenTo(0.0, now, 0.12)
            self._resolve()
            return
        self.__m_phase = 'pending'  # type: str
        self.__m_pendingAt = now  # type: float
        self.__m_shown.tweenTo(0.0, now, 0.2)
        self.__m_spin.tweenTo(1.0, now, 0.2)
        self.setCursor(Qt.ArrowCursor)
        self.__m_motion.kick()

    def _finishPending(self, fn):
        """
        Respect MIN_PENDING before resolving / rejecting.
        :param fn: callable
        :return:
        """
        if self.__m_phase != 'pending':
            return
        run = self.__m_run  # type: int
        wait = max(0, int(MIN_PENDING - (self.__m_motion.now() - self.__m_pendingAt) * 1000))  # type: int
        QTimer.singleShot(wait, lambda: fn() if (run == self.__m_run and self.__m_phase == 'pending') else None)

    def _localX(self, pos):
        """
        :param pos: QPointF
        :return: float | int
        """
        return pos.x() - self._track().left()

    # ---------- Public API ----------
    def getPhase(self):
        """
        :return: (str | unicode | QString) idle | pending | done | error.
        """
        return self.__m_phase

    @pyqtSlot()
    def resolveCommit(self):
        """
        Finish a pending commit successfully.
        :return:
        """
        self._finishPending(self._resolve)

    @pyqtSlot()
    @pyqtSlot('QString')
    @pyqtSlot(str)
    def rejectCommit(self, reason=''):
        """
        Fail a pending commit.
        :param reason: str | unicode | QString
        :return:
        """
        self._finishPending(lambda: self._reject(reason))

    @pyqtSlot()
    def reset(self):
        """
        :return:
        """
        self.__m_timer.stop()
        self.__m_run += 1
        self._settle()
        self.__m_x.jump(0.0)
        self.__m_anchor.jump(0.0)

    # ---------- Qt overrides ----------
    def sizeHint(self):
        """
        :return: QSize
        """
        return QSize(self.__m_width + 24, self.__m_height + 12)

    def minimumSizeHint(self):
        """
        :return: QSize
        """
        return self.sizeHint()

    def mouseMoveEvent(self, e):
        """
        :param e: QMouseEvent
        :return:
        """
        g = self.__m_grip  # type: dict | None
        if g is None:
            grip, inner, travel, r, gr = self._dims()
            t = self._track()  # type: QRectF
            seen = clamp(self.__m_x.get(), 0.0, travel)  # type: float
            hot = QRectF(t.left() + PAD, t.top() + PAD, seen + grip, grip).contains(e.localPos())  # type: bool
            if hot != self.__m_hot:
                self.__m_hot = hot  # type: bool
                self.update()
            super(SlideCommitWidget, self).mouseMoveEvent(e)
            return
        at = self._localX(e.localPos())  # type: float
        if g['grab'] is None:
            g['grab'] = at - self.__m_x.get()
            return
        travel = self._dims()[2]  # type: float
        nxt = clamp(at - g['grab'], 0.0, travel)  # type: float
        if abs(nxt - self.__m_x.get()) > 0.5:
            g['moved'] = True
        g['hist'].append((self.__m_motion.now() * 1000.0, nxt))
        if len(g['hist']) > 4:
            g['hist'].pop(0)
        self.__m_x.jump(nxt)
        self.__m_motion.kick()

    def leaveEvent(self, e):
        """
        :param e: QEvent
        :return:
        """
        self.__m_hot = False  # type: bool
        self.update()
        super(SlideCommitWidget, self).leaveEvent(e)

    def mousePressEvent(self, e):
        """
        :param e: QMouseEvent
        :return:
        """
        if (e.button() != Qt.LeftButton or self.__m_grip is not None or self.__m_phase in ('pending', 'done') or
                not self._track().contains(e.localPos())):
            super(SlideCommitWidget, self).mousePressEvent(e)
            return
        self.setFocus(Qt.MouseFocusReason)
        self.__m_x.stop()
        self.__m_grip = dict(grab=self._localX(e.localPos()) - self.__m_x.get(), moved=False, hist=[])
        self.__m_held = True  # type: bool
        self.setCursor(Qt.ClosedHandCursor)
        self.update()
        e.accept()

    def mouseReleaseEvent(self, e):
        """
        :param e: QMouseEvent
        :return:
        """
        g = self.__m_grip  # type: dict | None
        if g is None or e.button() != Qt.LeftButton:
            super(SlideCommitWidget, self).mouseReleaseEvent(e)
            return
        self.__m_grip = None  # type: dict | None
        self.__m_held = False  # type: bool
        self.setCursor(Qt.OpenHandCursor)
        if self.__m_x.get() >= self._dims()[2]:
            self._commit(False)
        elif g['moved']:
            self._goHome(velocityOf(g['hist']))
        self.update()

    def keyPressEvent(self, e):
        """
        :param e: QKeyEvent
        :return:
        """
        if self.__m_phase in ('pending', 'done'):
            super(SlideCommitWidget, self).keyPressEvent(e)
            return
        travel = self._dims()[2]  # type: float
        st = travel / 10.0  # type: float
        k = e.key()  # type: int
        if k == Qt.Key_End:
            self._commit(True)
        elif k in (Qt.Key_Right, Qt.Key_Up):
            nxt = min(travel, self.__m_x.get() + st)  # type: float
            self.__m_x.jump(nxt)
            if nxt >= travel:
                self._commit(True)
        elif k in (Qt.Key_Left, Qt.Key_Down):
            self.__m_x.jump(max(0.0, self.__m_x.get() - st))
        elif k in (Qt.Key_Home, Qt.Key_Escape):
            self.__m_x.jump(0.0)
        else:
            super(SlideCommitWidget, self).keyPressEvent(e)
            return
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
        grip, inner, travel, r, gr = self._dims()
        t = self._track()  # type: QRectF
        pulse = self.__m_pulse.get()  # type: float
        p.translate(t.center().x() + self.__m_shake.get(), t.center().y())
        p.scale(pulse, pulse)
        p.translate(-t.center())
        tp = QPainterPath()  # type: QPainterPath
        tp.addRoundedRect(t, r, r)
        p.fillPath(tp, self.__m_trackColor)
        xv = self.__m_x.get()  # type: float
        seen = clamp(xv, 0.0, travel)  # type: float
        fs = clamp(round(self.__m_height * 0.25), 13, 17)  # type: float
        lf = pxFont(self, fs, QFont.Weight(500), -0.006)  # type: QFont
        say = clamp01(1.0 - seen / (travel * 0.55))  # type: float
        err = clamp01(self.__m_errMv.get())  # type: float
        if say > 0:
            p.setFont(lf)
            base = p.opacity()  # type: float
            if 1 - err > 0:
                p.setOpacity(base * say * (1 - err))
                p.setPen(withAlpha(self.__m_handleColor, 0.45))
                p.drawText(t, Qt.AlignCenter, self.__m_label)
            if err > 0:
                p.setOpacity(base * say * err)
                p.setPen(self.__m_dangerColor)
                p.drawText(t, Qt.AlignCenter, self.__m_errorLabel)
            p.setOpacity(base)
        # Capsule.
        edge = seen + grip + clamp(self.__m_anchor.get() - seen, 0.0, travel)  # type: float
        ox, oy = t.left() + PAD, t.top() + PAD
        swell = SWELL if (self.__m_hot and not self.__m_held and self.__m_phase == 'idle' and not self.__m_reduce) else 1.0
        q = 1.0 - min(SQUASH_MAX, max(0.0, -xv) / SQUASH_DIV)  # type: float
        tint = clamp01(self.__m_tint.get())  # type: float
        cap = mixColor(self.__m_successColor, mixColor(self.__m_dangerColor, self.__m_handleColor, err), tint)  # type: QColor
        ink = mixColor(onColor(self.__m_successColor), mixColor(onColor(self.__m_dangerColor),
                                                                onColor(self.__m_handleColor), err), tint)  # type: QColor
        p.save()
        p.translate(ox + seen, oy + grip / 2.0)
        p.scale(q * swell, swell / q)
        p.translate(-(ox + seen), -(oy + grip / 2.0))
        cp = QPainterPath()  # type: QPainterPath
        cp.addRoundedRect(QRectF(ox, oy, edge, grip), gr, gr)
        p.setClipPath(cp)
        p.fillPath(cp, cap)
        cx = ox + (seen + edge) / 2.0  # type: float
        cy = oy + grip / 2.0  # type: float
        ic = round(grip * 0.42)  # type: float
        arrow = clamp01(self.__m_shown.get()) * clamp01(1.0 - (seen - travel * 0.55) / (travel * 0.4))  # type: float
        if arrow > 0:
            p.setOpacity(p.opacity() * arrow)
            drawIcon(p, QRectF(cx - ic / 2.0, cy - ic / 2.0, ic, ic), 'ArrowRight02Icon', ink, 2)
            p.setOpacity(1.0 if self.isEnabled() else 0.55)
        sp = clamp01(self.__m_spin.get())  # type: float
        if sp > 0:
            p.save()
            p.setOpacity(p.opacity() * sp)
            p.translate(cx, cy)
            now = self.__m_motion.now()  # type: float
            k = ic / 24.0  # type: float
            if not self.__m_reduce:
                p.rotate((now % 1.0) * 360.0)
            else:
                p.setOpacity(p.opacity() * (0.7 + 0.3 * abs(((now % 1.4) / 0.7) - 1)))
            p.scale(k, k)
            pen = QPen(withAlpha(ink, 0.25), 2.4)  # type: QPen
            p.setPen(pen)
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(QPointF(0, 0), 9, 9)
            pen.setColor(ink)
            pen.setCapStyle(Qt.RoundCap)
            p.setPen(pen)
            p.drawArc(QRectF(-9, -9, 18, 18), 90 * 16, -90 * 16)
            p.restore()
            if self.__m_phase == 'pending':
                self.__m_motion.kick()
        dn = clamp01(self.__m_doneMv.get())  # type: float
        if dn > 0:
            df = pxFont(self, fs, QFont.DemiBold, -0.006)  # type: QFont
            ts = round(grip * 0.38)  # type: float
            tw = textWidth(df, self.__m_doneLabel)  # type: float
            total = ts + 8 + tw  # type: float
            p.save()
            p.setOpacity(p.opacity() * dn)
            s = 1.0 if self.__m_reduce else 0.95 + 0.05 * dn  # type: float
            p.translate(cx, cy)
            p.scale(s, s)
            p.translate(-cx, -cy)
            drawIcon(p, QRectF(cx - total / 2.0, cy - ts / 2.0, ts, ts), 'Tick02Icon', ink, 2.5)
            p.setFont(df)
            p.setPen(ink)
            p.drawText(QRectF(cx - total / 2.0 + ts + 8, oy, tw + 2, grip), Qt.AlignLeft | Qt.AlignVCenter,
                       self.__m_doneLabel)
            p.restore()
        p.restore()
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
        self.update()

    def isAsyncConfirm(self):
        """
        :return: bool
        """
        return self.__m_pending

    @pyqtSlot(bool)
    @pyqtSlot(int)
    def setAsyncConfirm(self, pending):
        """
        :param pending: bool
        :return:
        """
        pending = bool(pending)  # type: bool
        if pending == self.__m_pending:
            return
        self.__m_pending = pending  # type: bool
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

    def getHandleColor(self):
        """
        :return: QColor
        """
        return self.__m_handleColor

    @pyqtSlot(QColor)
    @pyqtSlot(Qt.GlobalColor)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setHandleColor(self, handleColor):
        """
        :param handleColor: QColor | Qt.GlobalColor | int | str | QString
        :return:
        """
        handleColor = handleColor if isinstance(handleColor, QColor) else QColor(handleColor)  # type: QColor
        if handleColor == self.__m_handleColor:
            return
        self.__m_handleColor = handleColor  # type: QColor
        self.update()

    def getSuccessColor(self):
        """
        :return: QColor
        """
        return self.__m_successColor

    @pyqtSlot(QColor)
    @pyqtSlot(Qt.GlobalColor)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setSuccessColor(self, successColor):
        """
        :param successColor: QColor | Qt.GlobalColor | int | str | QString
        :return:
        """
        successColor = successColor if isinstance(successColor, QColor) else QColor(successColor)  # type: QColor
        if successColor == self.__m_successColor:
            return
        self.__m_successColor = successColor  # type: QColor
        self.update()

    def getDangerColor(self):
        """
        :return: QColor
        """
        return self.__m_dangerColor

    @pyqtSlot(QColor)
    @pyqtSlot(Qt.GlobalColor)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setDangerColor(self, dangerColor):
        """
        :param dangerColor: QColor | Qt.GlobalColor | int | str | QString
        :return:
        """
        dangerColor = dangerColor if isinstance(dangerColor, QColor) else QColor(dangerColor)  # type: QColor
        if dangerColor == self.__m_dangerColor:
            return
        self.__m_dangerColor = dangerColor  # type: QColor
        self.update()

    def getTrackWidth(self):
        """
        :return: int
        """
        return self.__m_width

    @pyqtSlot(int)
    def setTrackWidth(self, width):
        """
        :param width: int
        :return:
        """
        width = max(60, int(width))  # type: int
        if width == self.__m_width:
            return
        self.__m_width = width  # type: int
        self.updateGeometry()
        self.update()

    def getTrackHeight(self):
        """
        :return: int
        """
        return self.__m_height

    @pyqtSlot(int)
    def setTrackHeight(self, height):
        """
        :param height: int
        :return:
        """
        height = max(20, int(height))  # type: int
        if height == self.__m_height:
            return
        self.__m_height = height  # type: int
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
        speed = float(speed)  # type: float
        if speed == self.__m_speed:
            return
        self.__m_speed = speed  # type: float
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

    def getLandingDip(self):
        """
        :return: float | int
        """
        return self.__m_landingDip

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setLandingDip(self, landingDip):
        """
        :param landingDip: float | int
        :return:
        """
        landingDip = float(landingDip)  # type: float
        if landingDip == self.__m_landingDip:
            return
        self.__m_landingDip = landingDip  # type: float
        self.update()

    def getHoldMs(self):
        """
        :return: int
        """
        return self.__m_holdMs

    @pyqtSlot(int)
    def setHoldMs(self, holdMs):
        """
        :param holdMs: int
        :return:
        """
        holdMs = max(0, int(holdMs))  # type: int
        if holdMs == self.__m_holdMs:
            return
        self.__m_holdMs = holdMs  # type: int
        self.update()

    def isDisabled(self):
        """
        :return: bool
        """
        return not self.isEnabled()

    # ---------- Properties ----------
    label = pyqtProperty('QString', fget=getLabel, fset=setLabel)  # type: pyqtProperty
    doneLabel = pyqtProperty('QString', fget=getDoneLabel, fset=setDoneLabel)  # type: pyqtProperty
    errorLabel = pyqtProperty('QString', fget=getErrorLabel, fset=setErrorLabel)  # type: pyqtProperty
    asyncConfirm = pyqtProperty(bool, fget=isAsyncConfirm, fset=setAsyncConfirm)  # type: pyqtProperty
    trackColor = pyqtProperty(QColor, fget=getTrackColor, fset=setTrackColor)  # type: pyqtProperty
    handleColor = pyqtProperty(QColor, fget=getHandleColor, fset=setHandleColor)  # type: pyqtProperty
    successColor = pyqtProperty(QColor, fget=getSuccessColor, fset=setSuccessColor)  # type: pyqtProperty
    dangerColor = pyqtProperty(QColor, fget=getDangerColor, fset=setDangerColor)  # type: pyqtProperty
    trackWidth = pyqtProperty(int, fget=getTrackWidth, fset=setTrackWidth)  # type: pyqtProperty
    trackHeight = pyqtProperty(int, fget=getTrackHeight, fset=setTrackHeight)  # type: pyqtProperty
    radius = pyqtProperty(int, fget=getRadius, fset=setRadius)  # type: pyqtProperty
    speed = pyqtProperty(float, fget=getSpeed, fset=setSpeed)  # type: pyqtProperty
    returnBounce = pyqtProperty(float, fget=getReturnBounce, fset=setReturnBounce)  # type: pyqtProperty
    landingDip = pyqtProperty(float, fget=getLandingDip, fset=setLandingDip)  # type: pyqtProperty
    holdMs = pyqtProperty(int, fget=getHoldMs, fset=setHoldMs)  # type: pyqtProperty
    disabled = pyqtProperty(bool, fget=isDisabled, fset=QWidget.setDisabled)  # type: pyqtProperty
