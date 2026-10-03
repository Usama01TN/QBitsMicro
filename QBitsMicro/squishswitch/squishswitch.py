# -*- coding: utf-8 -*-
"""
SquishSwitchWidget: a toggle switch, ported from React Bits "SquishSwitch" (Micro).
- The thumb travels on a spring (speed); its velocity, smoothed by a second spring, stretches it along the
  track and thins it across (stretch, up to +40 %), so it squishes as it moves and settles round.
- Drag the thumb to switch (it flips at the middle), click / Space to toggle, Escape cancels a drag.
  Hovering swells the thumb slightly; track and thumb colors crossfade (colorDuration).
"""
from ManyQt.QtCore import Qt, QRectF, QPointF, QSize, pyqtSignal, pyqtSlot, pyqtProperty, QEasingCurve, QTimer, \
    QElapsedTimer
from ManyQt.QtGui import QPainter, QColor, QPainterPath, QFont, QFontMetricsF
from ManyQt.QtWidgets import QWidget
from math import sqrt, exp
from os import environ

FLOW_SPRING = (320.0, 40.0, 0.6)  # type: tuple
SWELL_SPRING = (520.0, 34.0, 0.6)  # type: tuple
MAX_STRETCH = 0.4  # type: float
STRETCH_SPEED = 600.0  # type: float
TAP_SLOP = 4.0  # type: float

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


class SquishSwitchWidget(QWidget):
    """
    SquishSwitchWidget class.
    """

    toggled = pyqtSignal(bool)  # type: pyqtSignal

    def __init__(self, *args, **kwargs):
        """
        :param checked: (bool) (defaultChecked alias).
        :param label: str | unicode | QString
        :param disabled: bool
        :param trackColor: QColor | Qt.GlobalColor | int | str | QString
        :param trackOnColor: QColor | Qt.GlobalColor | int | str | QString
        :param thumbColor: (QColor | Qt.GlobalColor | int | str | QString) '' = trackOnColor 19 % over trackColor.
        :param thumbOnColor: (QColor | Qt.GlobalColor | int | str | QString) '' = trackColor.
        :param labelColor: (QColor | Qt.GlobalColor | int | str | QString) '' = palette text.
        :param width: int
        :param height: int
        :param radius: int
        :param speed: float | int
        :param stretch: (float | int) % stretch gain.
        :param hoverScale: float | int
        :param colorDuration: (int) ms.
        :param ariaLabel: str | unicode | QString
        :param toggled: callable | None (alias: onChange)
        :param args: any
        :param kwargs: any
        """
        checked = kwargs.pop('checked', kwargs.pop('defaultChecked', False))  # type: bool
        label = kwargs.pop('label', '')  # type: str
        disabled = kwargs.pop('disabled', False)  # type: bool
        trackColor = kwargs.pop('trackColor', '#27272a')  # type: QColor
        trackOnColor = kwargs.pop('trackOnColor', '#f5f5f5')  # type: QColor
        thumbColor = kwargs.pop('thumbColor', '')  # type: QColor
        thumbOnColor = kwargs.pop('thumbOnColor', '')  # type: QColor
        labelColor = kwargs.pop('labelColor', '')  # type: QColor
        width = kwargs.pop('width', 76)  # type: int
        height = kwargs.pop('height', 38)  # type: int
        radius = kwargs.pop('radius', 19)  # type: int
        speed = kwargs.pop('speed', 50)  # type: float
        stretch = kwargs.pop('stretch', 36)  # type: float
        hoverScale = kwargs.pop('hoverScale', 1.035)  # type: float
        colorDuration = kwargs.pop('colorDuration', 320)  # type: int
        ariaLabel = kwargs.pop('ariaLabel', '')  # type: str
        toggled = kwargs.pop('toggled', kwargs.pop('onChange', None))  # type: callable | None
        super(SquishSwitchWidget, self).__init__(*args, **kwargs)
        # Options.
        self.__m_checked = bool(checked)  # type: bool
        self.__m_label = '' if label is None else u'{}'.format(label)  # type: str
        self.__m_trackColor = trackColor if isinstance(trackColor, QColor) else QColor(trackColor)  # type: QColor
        self.__m_trackOnColor = trackOnColor if isinstance(trackOnColor, QColor) else QColor(trackOnColor)  # type: QColor
        self.__m_thumbColor = thumbColor if isinstance(thumbColor, QColor) else QColor(thumbColor)  # type: QColor
        self.__m_thumbOnColor = thumbOnColor if isinstance(thumbOnColor, QColor) else QColor(thumbOnColor)  # type: QColor
        self.__m_labelColor = labelColor if isinstance(labelColor, QColor) else QColor(labelColor)  # type: QColor
        self.__m_width = max(20, int(width))  # type: int
        self.__m_height = max(12, int(height))  # type: int
        self.__m_radius = max(0, int(radius))  # type: int
        self.__m_speed = float(speed)  # type: float
        self.__m_stretch = float(stretch)  # type: float
        self.__m_hoverScale = float(hoverScale)  # type: float
        self.__m_colorDuration = max(0, int(colorDuration))  # type: int
        self.__m_ariaLabel = '' if ariaLabel is None else u'{}'.format(ariaLabel)  # type: str
        if callable(toggled):
            self.toggled.connect(toggled)
        self.__m_reduce = prefersReducedMotionEnv()  # type: bool
        self.__m_ease = bezierEasing(0.25, 0.1, 0.25, 1.0)  # type: QEasingCurve
        self.__m_motion = MotionClock(self, self._frame)  # type: MotionClock
        lo, hi, mid = self._range()
        self.__m_x = self.__m_motion.add(MotionValue(hi if self.__m_checked else lo))  # type: MotionValue
        self.__m_flow = self.__m_motion.add(MotionValue(0.0))  # type: MotionValue
        self.__m_swell = self.__m_motion.add(MotionValue(1.0))  # type: MotionValue
        self.__m_color = self.__m_motion.add(MotionValue(1.0 if self.__m_checked else 0.0))  # type: MotionValue
        self.__m_prevX = self.__m_x.get()  # type: float
        self.__m_grip = None  # type: dict | None
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMouseTracking(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAccessibleName(self.__m_ariaLabel or self.__m_label)
        self.setDisabled(bool(disabled))

    # ---------- Helpers ----------
    def _inset(self):
        """
        :return: float | int
        """
        return float(max(3, round(self.__m_height * 0.11)))

    def _range(self):
        """
        :return: (tuple) min x, max x, middle (track coordinates).
        """
        ins = self._inset()  # type: float
        thumb = self.__m_height - ins * 2  # type: float
        lo, hi = ins, self.__m_width - ins - thumb
        return lo, hi, (lo + hi) / 2.0

    def _track(self):
        """
        :return: QRectF
        """
        lw = (10 + textWidth(pxFont(self, 14), self.__m_label)) if self.__m_label else 0.0  # type: float
        w, h = float(self.__m_width), float(self.__m_height)
        return QRectF((self.width() - w - lw) / 2.0, (self.height() - h) / 2.0, w, h)

    def _goTo(self, instant=False):
        """
        Spring the thumb to the current state (React effect on [on]).
        :param instant: bool
        :return:
        """
        if not hasattr(self, '_SquishSwitchWidget__m_x') or self.__m_grip is not None:
            return
        lo, hi, mid = self._range()
        target = hi if self.__m_checked else lo  # type: float
        now = self.__m_motion.now()  # type: float
        self.__m_color.tweenTo(1.0 if self.__m_checked else 0.0, now, self.__m_colorDuration / 1000.0, self.__m_ease)
        if instant or self.__m_reduce:
            self.__m_x.jump(target)
        else:
            self.__m_x.physicsTo(target, now, 170 - (50 - clamp(self.__m_speed, 0, 100)) * 1.1, 21.5, 0.9)
            self.__m_x.restDelta, self.__m_x.restSpeed = 0.001, 0.01
        self.__m_motion.kick()

    def _commit(self, nxt):
        """
        :param nxt: bool
        :return:
        """
        if nxt == self.__m_checked:
            return
        self.__m_checked = nxt  # type: bool
        self.__m_color.tweenTo(1.0 if nxt else 0.0, self.__m_motion.now(), self.__m_colorDuration / 1000.0, self.__m_ease)
        self.toggled.emit(nxt)
        self.__m_motion.kick()

    def _frame(self, now, dt):
        """
        Measure the thumb velocity and let the flow spring chase it.
        :param now: float | int
        :param dt: float | int
        :return: bool
        """
        x = self.__m_x.get()  # type: float
        v = (x - self.__m_prevX) / dt if dt > 0 else 0.0  # type: float
        self.__m_prevX = x  # type: float
        f = self.__m_flow  # type: MotionValue
        k, c, m = FLOW_SPRING
        f.physicsTo(v, now, k, c, m)
        return abs(v) > 0.5 or abs(f.get()) > 0.5

    def _stretchOf(self, v):
        """
        :param v: float | int
        :return: float | int
        """
        gain = 0.0 if self.__m_reduce else clamp(self.__m_stretch, 0, 100) / 100.0  # type: float
        return 1.0 + min(MAX_STRETCH, abs(v) / STRETCH_SPEED) * gain

    def _setSwell(self, on):
        """
        :param on: bool
        :return:
        """
        k, c, m = SWELL_SPRING
        self.__m_swell.physicsTo(self.__m_hoverScale if on else 1.0, self.__m_motion.now(), k, c, m)
        self.__m_motion.kick()

    # ---------- Qt overrides ----------
    def sizeHint(self):
        """
        :return: QSize
        """
        lw = (10 + textWidth(pxFont(self, 14), self.__m_label)) if self.__m_label else 0.0  # type: float
        return QSize(int(self.__m_width + lw + 18), self.__m_height + 18)

    def minimumSizeHint(self):
        """
        :return: QSize
        """
        return self.sizeHint()

    def enterEvent(self, e):
        """
        :param e: QEvent
        :return:
        """
        if self.isEnabled():
            self._setSwell(True)
        super(SquishSwitchWidget, self).enterEvent(e)

    def leaveEvent(self, e):
        """
        :param e: QEvent
        :return:
        """
        self._setSwell(False)
        super(SquishSwitchWidget, self).leaveEvent(e)

    def mousePressEvent(self, e):
        """
        :param e: QMouseEvent
        :return:
        """
        if e.button() != Qt.LeftButton or self.__m_grip is not None:
            super(SquishSwitchWidget, self).mousePressEvent(e)
            return
        self.setFocus(Qt.MouseFocusReason)
        self.__m_grip = dict(grab=e.localPos().x() - self._track().left() - self.__m_x.get(), moved=False,
                             sx=e.localPos().x(), at=self.__m_checked)
        self.__m_x.stop()
        self.setCursor(Qt.ClosedHandCursor)
        e.accept()

    def mouseMoveEvent(self, e):
        """
        :param e: QMouseEvent
        :return:
        """
        g = self.__m_grip  # type: dict | None
        if g is None:
            super(SquishSwitchWidget, self).mouseMoveEvent(e)
            return
        if not g['moved'] and abs(e.localPos().x() - g['sx']) > TAP_SLOP:
            g['moved'] = True
        if not g['moved']:
            return
        lo, hi, mid = self._range()
        nx = clamp(e.localPos().x() - self._track().left() - g['grab'], lo, hi)  # type: float
        self.__m_x.jump(nx)
        self._commit(nx > mid)
        self.__m_motion.kick()

    def _up(self, cancelled):
        """
        :param cancelled: bool
        :return:
        """
        g = self.__m_grip  # type: dict | None
        if g is None:
            return
        self.__m_grip = None  # type: dict | None
        if cancelled:
            self._commit(g['at'])
        elif not g['moved']:
            self._commit(not self.__m_checked)
        self.setCursor(Qt.PointingHandCursor)
        self._goTo()

    def mouseReleaseEvent(self, e):
        """
        :param e: QMouseEvent
        :return:
        """
        if e.button() == Qt.LeftButton and self.__m_grip is not None:
            self._up(False)
            e.accept()
            return
        super(SquishSwitchWidget, self).mouseReleaseEvent(e)

    def keyPressEvent(self, e):
        """
        :param e: QKeyEvent
        :return:
        """
        if e.key() == Qt.Key_Escape and self.__m_grip is not None:
            self._up(True)
        elif e.key() in (Qt.Key_Space, Qt.Key_Return, Qt.Key_Enter) and not e.isAutoRepeat():
            self._commit(not self.__m_checked)
            self._goTo()
        else:
            super(SquishSwitchWidget, self).keyPressEvent(e)
            return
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
        h = t.height()  # type: float
        tr = min(float(self.__m_radius), h / 2.0)  # type: float
        ins = self._inset()  # type: float
        thumb = h - ins * 2  # type: float
        trr = max(2.0, tr - ins)  # type: float
        c = clamp01(self.__m_color.get())  # type: float
        tp = QPainterPath()  # type: QPainterPath
        tp.addRoundedRect(t, tr, tr)
        p.fillPath(tp, mixColor(self.__m_trackOnColor, self.__m_trackColor, c))
        off = self.__m_thumbColor if self.__m_thumbColor.isValid() else \
            mixColor(self.__m_trackOnColor, self.__m_trackColor, 0.19)  # type: QColor
        onc = self.__m_thumbOnColor if self.__m_thumbOnColor.isValid() else self.__m_trackColor  # type: QColor
        s = self._stretchOf(self.__m_flow.get())  # type: float
        hv = self.__m_swell.get()  # type: float
        rect = QRectF(t.left() + self.__m_x.get(), t.top() + ins, thumb, thumb)  # type: QRectF
        p.save()
        p.translate(rect.center())
        p.scale(s * hv, hv / s)
        p.translate(-rect.center())
        th = QPainterPath()  # type: QPainterPath
        th.addRoundedRect(rect, trr, trr)
        p.fillPath(th, mixColor(onc, off, c))
        p.restore()
        if self.__m_label:
            ink = self.__m_labelColor if self.__m_labelColor.isValid() else self.palette().windowText().color()
            p.setFont(pxFont(self, 14))
            p.setPen(ink)
            p.drawText(QRectF(t.right() + 10, t.top(), self.width(), h), Qt.AlignLeft | Qt.AlignVCenter, self.__m_label)
        p.end()

    # ---------- Options ----------
    def isChecked(self):
        """
        :return: bool
        """
        return self.__m_checked

    @pyqtSlot(bool)
    @pyqtSlot(int)
    def setChecked(self, checked):
        """
        :param checked: bool
        :return:
        """
        checked = bool(checked)  # type: bool
        if checked == self.__m_checked:
            return
        self.__m_checked = checked  # type: bool
        self._goTo()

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

    def isDisabled(self):
        """
        :return: bool
        """
        return not self.isEnabled()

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

    def getTrackOnColor(self):
        """
        :return: QColor
        """
        return self.__m_trackOnColor

    @pyqtSlot(QColor)
    @pyqtSlot(Qt.GlobalColor)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setTrackOnColor(self, trackOnColor):
        """
        :param trackOnColor: QColor | Qt.GlobalColor | int | str | QString
        :return:
        """
        trackOnColor = trackOnColor if isinstance(trackOnColor, QColor) else QColor(trackOnColor)  # type: QColor
        if trackOnColor == self.__m_trackOnColor:
            return
        self.__m_trackOnColor = trackOnColor  # type: QColor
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

    def getThumbOnColor(self):
        """
        :return: QColor
        """
        return self.__m_thumbOnColor

    @pyqtSlot(QColor)
    @pyqtSlot(Qt.GlobalColor)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setThumbOnColor(self, thumbOnColor):
        """
        :param thumbOnColor: QColor | Qt.GlobalColor | int | str | QString
        :return:
        """
        thumbOnColor = thumbOnColor if isinstance(thumbOnColor, QColor) else QColor(thumbOnColor)  # type: QColor
        if thumbOnColor == self.__m_thumbOnColor:
            return
        self.__m_thumbOnColor = thumbOnColor  # type: QColor
        self.update()

    def getLabelColor(self):
        """
        :return: QColor
        """
        return self.__m_labelColor

    @pyqtSlot(QColor)
    @pyqtSlot(Qt.GlobalColor)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setLabelColor(self, labelColor):
        """
        :param labelColor: QColor | Qt.GlobalColor | int | str | QString
        :return:
        """
        labelColor = labelColor if isinstance(labelColor, QColor) else QColor(labelColor)  # type: QColor
        if labelColor == self.__m_labelColor:
            return
        self.__m_labelColor = labelColor  # type: QColor
        self.update()

    def getSwitchWidth(self):
        """
        :return: int
        """
        return self.__m_width

    @pyqtSlot(int)
    def setSwitchWidth(self, width):
        """
        :param width: int
        :return:
        """
        width = max(20, int(width))  # type: int
        if width == self.__m_width:
            return
        self.__m_width = width  # type: int
        self._goTo(True)

    def getSwitchHeight(self):
        """
        :return: int
        """
        return self.__m_height

    @pyqtSlot(int)
    def setSwitchHeight(self, height):
        """
        :param height: int
        :return:
        """
        height = max(12, int(height))  # type: int
        if height == self.__m_height:
            return
        self.__m_height = height  # type: int
        self._goTo(True)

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

    def getHoverScale(self):
        """
        :return: float | int
        """
        return self.__m_hoverScale

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setHoverScale(self, hoverScale):
        """
        :param hoverScale: float | int
        :return:
        """
        hoverScale = float(hoverScale)  # type: float
        if hoverScale == self.__m_hoverScale:
            return
        self.__m_hoverScale = hoverScale  # type: float
        self.update()

    def getColorDuration(self):
        """
        :return: int
        """
        return self.__m_colorDuration

    @pyqtSlot(int)
    def setColorDuration(self, colorDuration):
        """
        :param colorDuration: int
        :return:
        """
        colorDuration = max(0, int(colorDuration))  # type: int
        if colorDuration == self.__m_colorDuration:
            return
        self.__m_colorDuration = colorDuration  # type: int
        self.update()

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
        self.setAccessibleName(self.__m_ariaLabel or self.__m_label)

    # ---------- Properties ----------
    checked = pyqtProperty(bool, fget=isChecked, fset=setChecked)  # type: pyqtProperty
    label = pyqtProperty('QString', fget=getLabel, fset=setLabel)  # type: pyqtProperty
    disabled = pyqtProperty(bool, fget=isDisabled, fset=QWidget.setDisabled)  # type: pyqtProperty
    trackColor = pyqtProperty(QColor, fget=getTrackColor, fset=setTrackColor)  # type: pyqtProperty
    trackOnColor = pyqtProperty(QColor, fget=getTrackOnColor, fset=setTrackOnColor)  # type: pyqtProperty
    thumbColor = pyqtProperty(QColor, fget=getThumbColor, fset=setThumbColor)  # type: pyqtProperty
    thumbOnColor = pyqtProperty(QColor, fget=getThumbOnColor, fset=setThumbOnColor)  # type: pyqtProperty
    labelColor = pyqtProperty(QColor, fget=getLabelColor, fset=setLabelColor)  # type: pyqtProperty
    switchWidth = pyqtProperty(int, fget=getSwitchWidth, fset=setSwitchWidth)  # type: pyqtProperty
    switchHeight = pyqtProperty(int, fget=getSwitchHeight, fset=setSwitchHeight)  # type: pyqtProperty
    radius = pyqtProperty(int, fget=getRadius, fset=setRadius)  # type: pyqtProperty
    speed = pyqtProperty(float, fget=getSpeed, fset=setSpeed)  # type: pyqtProperty
    stretch = pyqtProperty(float, fget=getStretch, fset=setStretch)  # type: pyqtProperty
    hoverScale = pyqtProperty(float, fget=getHoverScale, fset=setHoverScale)  # type: pyqtProperty
    colorDuration = pyqtProperty(int, fget=getColorDuration, fset=setColorDuration)  # type: pyqtProperty
    ariaLabel = pyqtProperty('QString', fget=getAriaLabel, fset=setAriaLabel)  # type: pyqtProperty
