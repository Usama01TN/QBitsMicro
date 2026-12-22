# -*- coding: utf-8 -*-
"""
FlyingButtonWidget: Jet-powered button that takes off, hovers and lands with a trail of smoke.
Ported from React Bits "Micro" by David Haz.
"""
from ManyQt.QtCore import Qt, QRectF, QPointF, QSize, QEvent, pyqtSignal, pyqtSlot, pyqtProperty, QTimer, \
    QElapsedTimer
from ManyQt.QtGui import QPainter, QColor, QPen, QPainterPath, QFont, QFontMetricsF, QRadialGradient, QPolygonF
from ManyQt.QtWidgets import QWidget
from math import sqrt, exp, cos, sin, pi
from os import environ
from random import Random

SIZES = {'small': (36, 16, 13), 'medium': (44, 22, 14), 'large': (52, 26, 16), 'extra-large': (60, 30, 18)}
DARK = ('#8ec5ff', '#eef1f6', '#27272a', '#f5f5f5', '#25222b')
LIGHT = ('#4f8cff', '#e9ebf0', '#18181b', '#fafafa', '#ececf0')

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


def box(p, rect, color, radius=0, stroke=None, weight=1.0):
    p.setPen(QPen(stroke, weight) if stroke is not None else Qt.NoPen)
    p.setBrush(color)
    p.drawRoundedRect(rect, radius, radius)


def caption(p, widget, rect, text, color, size=14, weight=57, align=Qt.AlignCenter):
    font = pxFont(widget, size, weight)
    p.setFont(font)
    p.setPen(color)
    if not align & Qt.TextWordWrap:
        text = QFontMetricsF(font).elidedText(text, Qt.ElideRight, max(0, int(rect.width())))
    p.drawText(rect, int(align), text)


class FlyingButtonWidget(QWidget):
    """
    Jet-powered button that takes off, hovers and lands with a trail of smoke.
    """

    clicked = pyqtSignal()  # type: pyqtSignal

    def __init__(self, *args, **kwargs):
        """
        :param clicked: callable | None (alias: onClick)
        :param children: str
        :param theme: str
        :param size: str
        :param radius: int
        :param altitude: int
        :param hoverTime: float
        :param jets: int
        :param thrusters: bool
        :param trigger: str
        :param carryCursor: bool
        :param ramp: bool
        :param rampColor: QColor
        :param smoke: float
        :param turbulence: float
        :param wobble: float
        :param thrustColor: QColor
        :param smokeColor: QColor
        :param buttonColor: QColor
        :param textColor: QColor
        :param disabled: bool
        :param args: any
        :param kwargs: any
        """
        label = kwargs.pop('children', kwargs.pop('label', 'Take off'))  # type: str
        theme = kwargs.pop('theme', 'dark')  # type: str
        buttonSize = kwargs.pop('size', kwargs.pop('buttonSize', 'medium'))  # type: str
        radius = kwargs.pop('radius', -1)  # type: int
        altitude = kwargs.pop('altitude', 170)  # type: int
        hoverTime = kwargs.pop('hoverTime', 2.4)  # type: float
        jets = kwargs.pop('jets', 2)  # type: int
        thrusters = kwargs.pop('thrusters', True)  # type: bool
        trigger = kwargs.pop('trigger', 'hover')  # type: str
        carryCursor = kwargs.pop('carryCursor', True)  # type: bool
        ramp = kwargs.pop('ramp', False)  # type: bool
        rampColor = kwargs.pop('rampColor', None)  # type: QColor
        smoke = kwargs.pop('smoke', 1)  # type: float
        turbulence = kwargs.pop('turbulence', 1)  # type: float
        wobble = kwargs.pop('wobble', 1)  # type: float
        thrustColor = kwargs.pop('thrustColor', None)  # type: QColor
        smokeColor = kwargs.pop('smokeColor', None)  # type: QColor
        buttonColor = kwargs.pop('buttonColor', None)  # type: QColor
        textColor = kwargs.pop('textColor', None)  # type: QColor
        disabled = kwargs.pop('disabled', False)  # type: bool
        clicked = kwargs.pop('clicked', kwargs.pop('onClick', None))
        super(FlyingButtonWidget, self).__init__(*args, **kwargs)
        self.__m_label = label  # type: str
        self.__m_theme = theme  # type: str
        self.__m_buttonSize = buttonSize  # type: str
        self.__m_radius = max(-1, int(radius))  # type: int
        self.__m_altitude = max(0, int(altitude))  # type: int
        self.__m_hoverTime = max(0, float(hoverTime))  # type: float
        self.__m_jets = clamp(int(jets), 1, 4)  # type: int
        self.__m_thrusters = bool(thrusters)  # type: bool
        self.__m_trigger = trigger  # type: str
        self.__m_carryCursor = bool(carryCursor)  # type: bool
        self.__m_ramp = bool(ramp)  # type: bool
        self.__m_rampColor = QColor(rampColor) if rampColor is not None else QColor()  # type: QColor
        self.__m_smoke = max(0, float(smoke))  # type: float
        self.__m_turbulence = max(0, float(turbulence))  # type: float
        self.__m_wobble = max(0, float(wobble))  # type: float
        self.__m_thrustColor = QColor(thrustColor) if thrustColor is not None else QColor()  # type: QColor
        self.__m_smokeColor = QColor(smokeColor) if smokeColor is not None else QColor()  # type: QColor
        self.__m_buttonColor = QColor(buttonColor) if buttonColor is not None else QColor()  # type: QColor
        self.__m_textColor = QColor(textColor) if textColor is not None else QColor()  # type: QColor
        self.__m_reduced = prefersReducedMotionEnv()  # type: bool
        self.__m_clock = MotionClock(self, self._frame)  # type: MotionClock
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMouseTracking(True)
        self.setAccessibleName('FlyingButton' or 'FlyingButton')
        self.__m_x = self.__m_y = self.__m_tilt = 0.0
        self.__m_time = 0.0
        self.__m_phase = 'rest'
        self.__m_press = None
        self.__m_armed = True
        self.__m_carrying = False
        self.__m_particles = []
        self.__m_random = Random()
        self.__m_land = self.__m_clock.add(MotionValue())
        self._changed('label')
        self.setDisabled(disabled)
        if callable(clicked):
            self.clicked.connect(clicked)

    def _changed(self, option):
        self.setAccessibleName(self.__m_label)
        if option == 'ramp':
            self._reset()

    def _dims(self):
        h, pad, font = SIZES.get(self.__m_buttonSize, SIZES['medium'])
        return textWidth(pxFont(self, font, 57), self.__m_label) + pad * 2, h, font

    def sizeHint(self):
        return QSize(max(410, int(self._dims()[0]) + 80), max(240, self.__m_altitude + 126))

    def _home(self):
        return QPointF(self.width() * (0.25 if self.__m_ramp else 0.5), self.height() - 55)

    def _center(self):
        return self._home() + QPointF(self.__m_x, -self.__m_y + self.__m_land.get())

    def _over(self, pos):
        w, h, font = self._dims()
        d = QPointF(pos) - self._center()
        return abs(d.x()) <= w / 2 + 3 and abs(d.y()) <= h / 2 + 6

    def _reset(self):
        self.__m_phase = 'rest'
        self.__m_x = self.__m_y = self.__m_tilt = 0
        self.__m_press = None
        self.__m_carrying = False
        self.__m_particles = []
        self.__m_land.jump(0)
        self.__m_clock.stop()
        self.unsetCursor()
        self.update()

    def hideEvent(self, e):
        self._reset()

    def changeEvent(self, e):
        if e.type() == QEvent.EnabledChange and not self.isEnabled():
            self._reset()
        super(FlyingButtonWidget, self).changeEvent(e)

    @pyqtSlot()
    def launch(self):
        if not self.isEnabled() or self.__m_phase != 'rest' or self.__m_reduced:
            return
        self.__m_phase = 'ride' if self.__m_ramp else 'flight'
        self.__m_time = 0.0
        self.__m_armed = False
        self.__m_land.jump(0)
        self.__m_clock.kick()

    def _click(self):
        if self.__m_trigger == 'click' or self.__m_ramp:
            self.launch()
        self.clicked.emit()

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space) and not e.isAutoRepeat():
            self.launch()
            self.clicked.emit()
        elif e.key() == Qt.Key_Escape:
            self._reset()
        else:
            super(FlyingButtonWidget, self).keyPressEvent(e)

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton and (self._over(e.pos()) or self.__m_carrying):
            self.__m_press = QPointF(e.pos())

    def mouseMoveEvent(self, e):
        if self.__m_press is not None and (QPointF(e.pos()) - self.__m_press).manhattanLength() > 5:
            self.__m_phase = 'drag'
            self.__m_carrying = False
            self.setCursor(Qt.ClosedHandCursor)
            d = QPointF(e.pos()) - self._home()
            half = self._dims()[0] / 2
            self.__m_x = clamp(e.x(), half, self.width() - half) - self._home().x()
            self.__m_y = clamp(-d.y(), 0, self.height() - 90)
            self.__m_tilt = clamp(d.x() * 0.08, -20, 20)
            self.update()
        elif self.__m_phase == 'rest':
            over = self._over(e.pos())
            if not over:
                self.__m_armed = True
            self.setCursor(Qt.PointingHandCursor if over else Qt.ArrowCursor)
            if over and self.__m_armed and self.__m_trigger == 'hover' and not self.__m_ramp:
                self.launch()
                self._carry()
        elif self.__m_carrying and (QPointF(e.pos()) - self._home()).manhattanLength() > 75:
            self.leaveEvent(e)

    def _carry(self):
        if self.__m_carryCursor and self.__m_phase in ('ride', 'flight'):
            self.__m_carrying = True
            self.setCursor(Qt.BlankCursor)

    def leaveEvent(self, e):
        self.__m_carrying = False
        self.__m_armed = True
        self.unsetCursor()
        self.update()

    def mouseReleaseEvent(self, e):
        if e.button() != Qt.LeftButton or self.__m_press is None:
            return
        self.__m_press = None
        if self.__m_phase == 'drag':
            self.__m_phase = 'return'
            self.__m_time = 0
            self.__m_origin = self.__m_x, self.__m_y, self.__m_tilt
            self.__m_clock.kick()
            self.unsetCursor()
        elif self._over(e.pos()) or self.__m_carrying:
            self._click()
            self._carry()

    def _jets(self):
        w, h, font = self._dims()
        count = self.__m_jets
        for i in range(count):
            yield (i / float(max(1, count - 1)) - 0.5) * (0 if count == 1 else w * 0.62)

    def _frame(self, now, dt):
        dt = min(0.05, dt)
        self.__m_time += dt
        t = self.__m_time
        phase = self.__m_phase
        high = min(self.__m_altitude, self.height() - 95)
        if phase == 'flight':
            progress = clamp01(min(t / 0.62, (1.24 + self.__m_hoverTime - t) / 0.62))
            lift = progress ** 3 * (10 - 15 * progress + 6 * progress ** 2)
            self.__m_y = lift * (high + self.__m_wobble * 5 * sin(6 * t))
            self.__m_x = lift * self.__m_turbulence * (9 * sin(4 * t) + 4 * sin(9 * t))
            self.__m_tilt = lift * self.__m_wobble * 5 * cos(4 * t)
            done = t >= 1.24 + self.__m_hoverTime
        elif phase == 'ride':
            u = clamp01(t / 2.2)
            self.__m_x = self.width() * 0.48 * sin(pi * u) ** 2
            air = clamp01((u - 0.25) / 0.75)
            self.__m_y = 35 * min(1, 4 * u) * (1 - air) + (high - 20) * sin(pi * air)
            self.__m_tilt = -25 * sin(pi * min(1, 2 * u)) - 360 * clamp01((air - 0.1) / 0.65)
            done = u >= 1
        elif phase == 'return':
            u = clamp01(t / 0.52)
            self.__m_x, self.__m_y, self.__m_tilt = [v * (1 - u * u * (3 - 2 * u)) for v in self.__m_origin]
            done = u >= 1
        else:
            done = False
        if done:
            self.__m_phase = 'rest'
            self.__m_x = self.__m_y = self.__m_tilt = 0
            self.__m_carrying = False
            self.unsetCursor()
            self.__m_land.jump(6)
            self._animate(self.__m_land, 0, 0.52, 0.46)
        if self.__m_phase in ('ride', 'flight', 'return') and self.__m_smoke > 0 and not self.__m_reduced:
            center = self._center()
            for x in self._jets():
                dx = self.__m_random.uniform(-25, 25) * self.__m_turbulence
                self.__m_particles.append((center.x() + x, center.y() + self._dims()[1] / 2, dx, now))
        self.__m_particles = [s for s in self.__m_particles if now - s[3] < 0.72]
        return bool(self.__m_particles) or self.__m_phase in ('ride', 'flight', 'return')

    def _paint(self, p, w, h):
        colors = [self.__m_thrustColor, self.__m_smokeColor, self.__m_buttonColor, self.__m_textColor, self.__m_rampColor]
        defaults = LIGHT if self.__m_theme == 'light' else DARK
        thrust, smoke, body, ink, deck = [c if c.isValid() else QColor(d) for c, d in zip(colors, defaults)]
        bw, bh, font = self._dims()
        if self.__m_ramp:
            ramp = QPainterPath(QPointF(0, h - 50 + bh * 0.5))
            ramp.cubicTo(w * 0.3, h - 50 + bh * 0.5, w * 0.42, h - 50, w * 0.55, h - 85)
            ramp.lineTo(w * 0.55, h - 10)
            ramp.lineTo(0, h - 10)
            p.fillPath(ramp, deck)
        now = self.__m_clock.now()
        for x, y, dx, born in self.__m_particles:
            age = (now - born) / 0.72
            pos = QPointF(x + dx * age + 7 * sin(10 * age + born * 12), min(h - 12, y + age * 113))
            r = 6 + 32 * age
            mist = QRadialGradient(pos, r)
            mist.setColorAt(0, withAlpha(smoke, 0.12 * (1 - age) * self.__m_smoke))
            mist.setColorAt(1, withAlpha(smoke, 0))
            p.setPen(Qt.NoPen)
            p.setBrush(mist)
            p.drawEllipse(pos, r, r)
        p.translate(self._center())
        p.rotate(self.__m_tilt)
        for x in self._jets():
            y = bh * 0.5
            if self.__m_phase in ('ride', 'flight', 'return') and not self.__m_reduced:
                flame = QRadialGradient(x, y, 13)
                flame.setColorAt(0, QColor('white'))
                flame.setColorAt(0.35, thrust)
                flame.setColorAt(1, withAlpha(thrust, 0))
                p.save()
                p.translate(x, y)
                p.scale(1, 2.5 + sin(53 * now) * 0.5)
                p.translate(-x, -y)
                p.setBrush(flame)
                p.setPen(Qt.NoPen)
                p.drawEllipse(QPointF(x, y), 13, 13)
                p.restore()
            if self.__m_thrusters:
                box(p, QRectF(x - 7, y - 3, 14, 8), body.darker(145), 3)
                box(p, QRectF(x - 4, y + 3, 8, 2), thrust if self.__m_y else body.lighter(165), 1)
        r = QRectF(-bw * 0.5, -bh * 0.5, bw, bh)
        box(p, r, body, self.__m_radius if self.__m_radius >= 0 else bh * 0.5,
            withAlpha(ink, 0.45 if self.hasFocus() else 0.1))
        caption(p, self, r, self.__m_label, ink, font)
        if self.__m_carrying:
            p.translate(bw * 0.3, bh * 0.12)
            p.setBrush(QColor('white'))
            p.setPen(QPen(QColor('black'), 1))
            p.drawPolygon(QPolygonF([QPointF(0, 0), QPointF(3, 18), QPointF(7, 12), QPointF(15, 11)]))

    def _animate(self, value, target, duration, bounce=0.0, delay=0.0):
        if self.__m_reduced or duration <= 0:
            value.jump(target)
            self.update()
        else:
            value.springTo(target, self.__m_clock.now(), duration, bounce, delay=delay)
            self.__m_clock.kick()

    def paintEvent(self, event):
        p = QPainter(self)  # type: QPainter
        try:
            p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
            if not self.isEnabled():
                p.setOpacity(0.48)
            self._paint(p, self.width(), self.height())
        finally:
            p.end()

    def getLabel(self):
        """
        :return: str
        """
        return self.__m_label

    def setLabel(self, label):
        """
        :param label: str
        :return:
        """
        self.__m_label = label
        self._changed('label')
        self.updateGeometry()
        self.update()

    def getTheme(self):
        """
        :return: str
        """
        return self.__m_theme

    def setTheme(self, theme):
        """
        :param theme: str
        :return:
        """
        self.__m_theme = theme
        self._changed('theme')
        self.updateGeometry()
        self.update()

    def getButtonSize(self):
        """
        :return: str
        """
        return self.__m_buttonSize

    def setButtonSize(self, buttonSize):
        """
        :param buttonSize: str
        :return:
        """
        self.__m_buttonSize = buttonSize
        self._changed('buttonSize')
        self.updateGeometry()
        self.update()

    def getRadius(self):
        """
        :return: int
        """
        return self.__m_radius

    def setRadius(self, radius):
        """
        :param radius: int
        :return:
        """
        self.__m_radius = max(-1, int(radius))
        self._changed('radius')
        self.updateGeometry()
        self.update()

    def getAltitude(self):
        """
        :return: int
        """
        return self.__m_altitude

    def setAltitude(self, altitude):
        """
        :param altitude: int
        :return:
        """
        self.__m_altitude = max(0, int(altitude))
        self._changed('altitude')
        self.updateGeometry()
        self.update()

    def getHoverTime(self):
        """
        :return: float
        """
        return self.__m_hoverTime

    def setHoverTime(self, hoverTime):
        """
        :param hoverTime: float
        :return:
        """
        self.__m_hoverTime = max(0, float(hoverTime))
        self._changed('hoverTime')
        self.updateGeometry()
        self.update()

    def getJets(self):
        """
        :return: int
        """
        return self.__m_jets

    def setJets(self, jets):
        """
        :param jets: int
        :return:
        """
        self.__m_jets = clamp(int(jets), 1, 4)
        self._changed('jets')
        self.updateGeometry()
        self.update()

    def isThrusters(self):
        """
        :return: bool
        """
        return self.__m_thrusters

    def setThrusters(self, thrusters):
        """
        :param thrusters: bool
        :return:
        """
        self.__m_thrusters = bool(thrusters)
        self._changed('thrusters')
        self.updateGeometry()
        self.update()

    def getTrigger(self):
        """
        :return: str
        """
        return self.__m_trigger

    def setTrigger(self, trigger):
        """
        :param trigger: str
        :return:
        """
        self.__m_trigger = trigger
        self._changed('trigger')
        self.updateGeometry()
        self.update()

    def isCarryCursor(self):
        """
        :return: bool
        """
        return self.__m_carryCursor

    def setCarryCursor(self, carryCursor):
        """
        :param carryCursor: bool
        :return:
        """
        self.__m_carryCursor = bool(carryCursor)
        self._changed('carryCursor')
        self.updateGeometry()
        self.update()

    def isRamp(self):
        """
        :return: bool
        """
        return self.__m_ramp

    def setRamp(self, ramp):
        """
        :param ramp: bool
        :return:
        """
        self.__m_ramp = bool(ramp)
        self._changed('ramp')
        self.updateGeometry()
        self.update()

    def getRampColor(self):
        """
        :return: QColor
        """
        return QColor(self.__m_rampColor)

    def setRampColor(self, rampColor):
        """
        :param rampColor: QColor
        :return:
        """
        self.__m_rampColor = QColor(rampColor) if rampColor is not None else QColor()
        self._changed('rampColor')
        self.updateGeometry()
        self.update()

    def getSmoke(self):
        """
        :return: float
        """
        return self.__m_smoke

    def setSmoke(self, smoke):
        """
        :param smoke: float
        :return:
        """
        self.__m_smoke = max(0, float(smoke))
        self._changed('smoke')
        self.updateGeometry()
        self.update()

    def getTurbulence(self):
        """
        :return: float
        """
        return self.__m_turbulence

    def setTurbulence(self, turbulence):
        """
        :param turbulence: float
        :return:
        """
        self.__m_turbulence = max(0, float(turbulence))
        self._changed('turbulence')
        self.updateGeometry()
        self.update()

    def getWobble(self):
        """
        :return: float
        """
        return self.__m_wobble

    def setWobble(self, wobble):
        """
        :param wobble: float
        :return:
        """
        self.__m_wobble = max(0, float(wobble))
        self._changed('wobble')
        self.updateGeometry()
        self.update()

    def getThrustColor(self):
        """
        :return: QColor
        """
        return QColor(self.__m_thrustColor)

    def setThrustColor(self, thrustColor):
        """
        :param thrustColor: QColor
        :return:
        """
        self.__m_thrustColor = QColor(thrustColor) if thrustColor is not None else QColor()
        self._changed('thrustColor')
        self.updateGeometry()
        self.update()

    def getSmokeColor(self):
        """
        :return: QColor
        """
        return QColor(self.__m_smokeColor)

    def setSmokeColor(self, smokeColor):
        """
        :param smokeColor: QColor
        :return:
        """
        self.__m_smokeColor = QColor(smokeColor) if smokeColor is not None else QColor()
        self._changed('smokeColor')
        self.updateGeometry()
        self.update()

    def getButtonColor(self):
        """
        :return: QColor
        """
        return QColor(self.__m_buttonColor)

    def setButtonColor(self, buttonColor):
        """
        :param buttonColor: QColor
        :return:
        """
        self.__m_buttonColor = QColor(buttonColor) if buttonColor is not None else QColor()
        self._changed('buttonColor')
        self.updateGeometry()
        self.update()

    def getTextColor(self):
        """
        :return: QColor
        """
        return QColor(self.__m_textColor)

    def setTextColor(self, textColor):
        """
        :param textColor: QColor
        :return:
        """
        self.__m_textColor = QColor(textColor) if textColor is not None else QColor()
        self._changed('textColor')
        self.updateGeometry()
        self.update()

    def isDisabled(self):
        """
        :return: bool
        """
        return not self.isEnabled()

    # ---------- Properties ----------
    label = pyqtProperty('QString', fget=getLabel, fset=setLabel)  # type: pyqtProperty
    theme = pyqtProperty('QString', fget=getTheme, fset=setTheme)  # type: pyqtProperty
    buttonSize = pyqtProperty('QString', fget=getButtonSize, fset=setButtonSize)  # type: pyqtProperty
    radius = pyqtProperty(int, fget=getRadius, fset=setRadius)  # type: pyqtProperty
    altitude = pyqtProperty(int, fget=getAltitude, fset=setAltitude)  # type: pyqtProperty
    hoverTime = pyqtProperty(float, fget=getHoverTime, fset=setHoverTime)  # type: pyqtProperty
    jets = pyqtProperty(int, fget=getJets, fset=setJets)  # type: pyqtProperty
    thrusters = pyqtProperty(bool, fget=isThrusters, fset=setThrusters)  # type: pyqtProperty
    trigger = pyqtProperty('QString', fget=getTrigger, fset=setTrigger)  # type: pyqtProperty
    carryCursor = pyqtProperty(bool, fget=isCarryCursor, fset=setCarryCursor)  # type: pyqtProperty
    ramp = pyqtProperty(bool, fget=isRamp, fset=setRamp)  # type: pyqtProperty
    rampColor = pyqtProperty(QColor, fget=getRampColor, fset=setRampColor)  # type: pyqtProperty
    smoke = pyqtProperty(float, fget=getSmoke, fset=setSmoke)  # type: pyqtProperty
    turbulence = pyqtProperty(float, fget=getTurbulence, fset=setTurbulence)  # type: pyqtProperty
    wobble = pyqtProperty(float, fget=getWobble, fset=setWobble)  # type: pyqtProperty
    thrustColor = pyqtProperty(QColor, fget=getThrustColor, fset=setThrustColor)  # type: pyqtProperty
    smokeColor = pyqtProperty(QColor, fget=getSmokeColor, fset=setSmokeColor)  # type: pyqtProperty
    buttonColor = pyqtProperty(QColor, fget=getButtonColor, fset=setButtonColor)  # type: pyqtProperty
    textColor = pyqtProperty(QColor, fget=getTextColor, fset=setTextColor)  # type: pyqtProperty
    disabled = pyqtProperty(bool, fget=isDisabled, fset=QWidget.setDisabled)  # type: pyqtProperty
