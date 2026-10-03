# -*- coding: utf-8 -*-
"""
FlipCardWidget: a two-faced 3D card, ported from React Bits "FlipCard" (Micro).
- Click to flip (spring: stiffness / damping), or drag across it to turn it by hand and flick to throw
  it over; it always settles on a face (multiples of 180 degrees).
- Hover lifts it (hoverScale) and tilts it toward the pointer (spring 240 / 24 / 0.6) with a radial
  glare following the pointer; a blurred contact shadow narrows as the card turns edge-on.
- The CSS perspective transform is reproduced exactly: each face is rendered to an image and mapped onto
  its projected quad (QTransform.quadToQuad); the visible face is picked from the rotated normal.
- front / back: QWidget (rendered), QPixmap / QImage (cover-fit) or callable(painter, QRectF).
"""
from ManyQt.QtCore import Qt, QRectF, QPointF, QSize, QEvent, QPoint, pyqtSignal, pyqtSlot, pyqtProperty, Q_ENUMS, \
    QEasingCurve, QTimer, QElapsedTimer
from ManyQt.QtGui import QPainter, QColor, QPainterPath, QImage, QPixmap, QTransform, QPolygonF, QRadialGradient
from ManyQt.QtWidgets import QWidget
from math import cos, sin, pi, sqrt, exp
from enum import IntEnum
from os import environ

SLOP = 4.0  # type: float
TILT_SPRING = (240.0, 24.0, 0.6)  # type: tuple
LIFT_SPRING = (320.0, 26.0, 1.0)  # type: tuple
FLING = 0.16  # type: float
HISTORY_MS = 90.0  # type: float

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


def snapDeg(deg):
    """
    :param deg: float | int
    :return: float | int
    """
    return round(deg / 180.0) * 180.0


def isBack(deg):
    """
    :param deg: float | int
    :return: bool
    """
    return abs(int(round(deg / 180.0))) % 2 == 1


def rotY(v, deg):
    """
    CSS rotateY on (x, y, z).
    :param v: tuple
    :param deg: float | int
    :return: tuple
    """
    a = deg * pi / 180.0  # type: float
    c, s = cos(a), sin(a)
    return v[0] * c + v[2] * s, v[1], -v[0] * s + v[2] * c


def rotX(v, deg):
    """
    CSS rotateX on (x, y, z).
    :param v: tuple
    :param deg: float | int
    :return: tuple
    """
    a = deg * pi / 180.0  # type: float
    c, s = cos(a), sin(a)
    return v[0], v[1] * c - v[2] * s, v[1] * s + v[2] * c


def drawCover(p, rect, img):
    """
    object-fit: cover.
    :param p: QPainter
    :param rect: QRectF
    :param img: QImage | QPixmap
    :return:
    """
    iw, ih = float(img.width()), float(img.height())
    if iw <= 0 or ih <= 0:
        return
    k = max(rect.width() / iw, rect.height() / ih)  # type: float
    w, h = iw * k, ih * k
    target = QRectF(rect.center().x() - w / 2.0, rect.center().y() - h / 2.0, w, h)  # type: QRectF
    if isinstance(img, QPixmap):
        p.drawPixmap(target, img, QRectF(0, 0, iw, ih))
    else:
        p.drawImage(target, img, QRectF(0, 0, iw, ih))


class FlipCardWidget(QWidget):
    """
    FlipCardWidget class.
    """

    class Axis(IntEnum):
        """
        Axis enumeration class.
        """
        X = 0  # type: int
        Y = 1  # type: int

    X = Axis.X  # type: int
    Y = Axis.Y  # type: int

    flipChanged = pyqtSignal(bool)  # type: pyqtSignal

    def __init__(self, *args, **kwargs):
        """
        :param front: (any) QWidget | QPixmap | QImage | callable(painter, QRectF) | None.
        :param back: (any) QWidget | QPixmap | QImage | callable(painter, QRectF) | None.
        :param flipped: (bool) shows the back (defaultFlipped alias).
        :param axis: Axis | int | str
        :param flipOnClick: bool
        :param draggable: bool
        :param dragDistance: (float | int) px for a half turn, 0 = card size.
        :param tilt: bool
        :param tiltMax: (float | int) degrees.
        :param glare: bool
        :param glareOpacity: float | int
        :param hoverScale: float | int
        :param perspective: (float | int) px.
        :param stiffness: float | int
        :param damping: float | int
        :param width: int
        :param height: int
        :param radius: int
        :param background: QColor | Qt.GlobalColor | int | str | QString
        :param color: QColor | Qt.GlobalColor | int | str | QString
        :param shadow: bool
        :param shadowColor: QColor | Qt.GlobalColor | int | str | QString
        :param shadowOpacity: float | int
        :param disabled: bool
        :param ariaLabel: str | unicode | QString
        :param flipChanged: callable | None (alias: onFlipChange)
        :param args: any
        :param kwargs: any
        """
        front = kwargs.pop('front', None)  # type: any
        back = kwargs.pop('back', None)  # type: any
        flipped = kwargs.pop('flipped', kwargs.pop('defaultFlipped', False))  # type: bool
        axis = kwargs.pop('axis', 'y')  # type: Axis
        flipOnClick = kwargs.pop('flipOnClick', True)  # type: bool
        draggable = kwargs.pop('draggable', True)  # type: bool
        dragDistance = kwargs.pop('dragDistance', 0)  # type: float
        tilt = kwargs.pop('tilt', True)  # type: bool
        tiltMax = kwargs.pop('tiltMax', 12)  # type: float
        glare = kwargs.pop('glare', True)  # type: bool
        glareOpacity = kwargs.pop('glareOpacity', 0.22)  # type: float
        hoverScale = kwargs.pop('hoverScale', 1.03)  # type: float
        perspective = kwargs.pop('perspective', 1100)  # type: float
        stiffness = kwargs.pop('stiffness', 170)  # type: float
        damping = kwargs.pop('damping', 20)  # type: float
        width = kwargs.pop('width', 300)  # type: int
        height = kwargs.pop('height', 400)  # type: int
        radius = kwargs.pop('radius', 22)  # type: int
        background = kwargs.pop('background', '#27272a')  # type: QColor
        color = kwargs.pop('color', '#f5f5f5')  # type: QColor
        shadow = kwargs.pop('shadow', True)  # type: bool
        shadowColor = kwargs.pop('shadowColor', '#000000')  # type: QColor
        shadowOpacity = kwargs.pop('shadowOpacity', 0.45)  # type: float
        disabled = kwargs.pop('disabled', False)  # type: bool
        ariaLabel = kwargs.pop('ariaLabel', 'Flip card')  # type: str
        flipChanged = kwargs.pop('flipChanged', kwargs.pop('onFlipChange', None))  # type: callable | None
        super(FlipCardWidget, self).__init__(*args, **kwargs)
        # Options.
        self.__m_front = front  # type: any
        self.__m_back = back  # type: any
        self.__m_flipped = bool(flipped)  # type: bool
        self.__m_axis = self._toAxis(axis)  # type: Axis
        self.__m_flipOnClick = bool(flipOnClick)  # type: bool
        self.__m_draggable = bool(draggable)  # type: bool
        self.__m_dragDistance = float(dragDistance)  # type: float
        self.__m_tilt = bool(tilt)  # type: bool
        self.__m_tiltMax = float(tiltMax)  # type: float
        self.__m_glare = bool(glare)  # type: bool
        self.__m_glareOpacity = float(glareOpacity)  # type: float
        self.__m_hoverScale = float(hoverScale)  # type: float
        self.__m_perspective = max(50.0, float(perspective))  # type: float
        self.__m_stiffness = float(stiffness)  # type: float
        self.__m_damping = float(damping)  # type: float
        self.__m_width = max(20, int(width))  # type: int
        self.__m_height = max(20, int(height))  # type: int
        self.__m_radius = max(0, int(radius))  # type: int
        self.__m_background = background if isinstance(background, QColor) else QColor(background)  # type: QColor
        self.__m_color = color if isinstance(color, QColor) else QColor(color)  # type: QColor
        self.__m_shadow = bool(shadow)  # type: bool
        self.__m_shadowColor = shadowColor if isinstance(shadowColor, QColor) else QColor(shadowColor)  # type: QColor
        self.__m_shadowOpacity = float(shadowOpacity)  # type: float
        self.__m_ariaLabel = '' if ariaLabel is None else u'{}'.format(ariaLabel)  # type: str
        if callable(flipChanged):
            self.flipChanged.connect(flipChanged)
        self.__m_reduce = prefersReducedMotionEnv()  # type: bool
        self.__m_ease = bezierEasing(0.25, 0.1, 0.25, 1.0)  # type: QEasingCurve
        self.__m_motion = MotionClock(self)  # type: MotionClock
        self.__m_target = 180.0 if self.__m_flipped else 0.0  # type: float
        self.__m_turn = self.__m_motion.add(MotionValue(self.__m_target))  # type: MotionValue
        self.__m_tiltX = self.__m_motion.add(MotionValue(0.0))  # type: MotionValue
        self.__m_tiltY = self.__m_motion.add(MotionValue(0.0))  # type: MotionValue
        self.__m_lift = self.__m_motion.add(MotionValue(1.0))  # type: MotionValue
        self.__m_sheen = self.__m_motion.add(MotionValue(0.0))  # type: MotionValue
        self.__m_fade = self.__m_motion.add(MotionValue(1.0 if self.__m_flipped else 0.0))  # type: MotionValue
        self.__m_gx = 50.0  # type: float
        self.__m_gy = 50.0  # type: float
        self.__m_grip = None  # type: dict | None
        self.__m_shadowImg = None  # type: QImage | None
        self.__m_shadowKey = None  # type: tuple | None
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMouseTracking(True)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAccessibleName(self.__m_ariaLabel)
        self._syncCursor()
        self.setDisabled(bool(disabled))

    @staticmethod
    def _toAxis(value):
        """
        :param value: Axis | int | str
        :return: FlipCardWidget.Axis
        """
        if hasattr(value, 'encode'):
            return {'x': FlipCardWidget.Axis.X, 'y': FlipCardWidget.Axis.Y}.get(value.strip().lower(), FlipCardWidget.Axis.X)
        return FlipCardWidget.Axis(int(value))

    # ---------- Helpers ----------
    def _syncCursor(self):
        """
        :return:
        """
        if not self.isEnabled():
            self.setCursor(Qt.ArrowCursor)
        elif self.__m_grip is not None and self.__m_grip.get('moved'):
            self.setCursor(Qt.ClosedHandCursor)
        else:
            self.setCursor(Qt.OpenHandCursor if (self.__m_draggable and not self.__m_reduce) else Qt.PointingHandCursor)

    def _spring(self, mv, to, cfg):
        """
        useSpring(...).set(to)
        :param mv: MotionValue
        :param to: float | int
        :param cfg: (tuple) stiffness, damping, mass.
        :return:
        """
        if mv.target == to and mv.isAnimating():
            return
        mv.physicsTo(to, self.__m_motion.now(), cfg[0], cfg[1], cfg[2])
        self.__m_motion.kick()

    def _rest(self):
        """
        :return:
        """
        self._spring(self.__m_tiltX, 0.0, TILT_SPRING)
        self._spring(self.__m_tiltY, 0.0, TILT_SPRING)
        self._spring(self.__m_sheen, 0.0, LIFT_SPRING)
        self._spring(self.__m_lift, 1.0, LIFT_SPRING)

    def _cardRect(self):
        """
        :return: QRectF
        """
        w, h = float(self.__m_width), float(self.__m_height)
        return QRectF((self.width() - w) / 2.0, (self.height() - h) / 2.0, w, h)

    def _settle(self, to, velocity, instant):
        """
        :param to: (float | int) degrees, multiple of 180.
        :param velocity: (float | int) deg / s.
        :param instant: bool
        :return:
        """
        self.__m_target = to  # type: float
        if instant or self.__m_reduce:
            self.__m_turn.jump(to)
        else:
            self.__m_turn.physicsTo(to, self.__m_motion.now(), self.__m_stiffness, self.__m_damping, 1.0,
                                    velocity=velocity)
            self.__m_turn.restDelta = 0.05
        nxt = isBack(to)  # type: bool
        self.__m_fade.tweenTo(1.0 if nxt else 0.0, self.__m_motion.now(), 0.2, self.__m_ease)
        self.__m_motion.kick()
        if nxt != self.__m_flipped:
            self.__m_flipped = nxt  # type: bool
            self.flipChanged.emit(nxt)

    def _flip(self, instant):
        """
        :param instant: bool
        :return:
        """
        base = snapDeg(self.__m_turn.get())  # type: float
        self._settle(base - 180.0 if isBack(base) else base + 180.0, 0.0, instant)

    def _external(self):
        """
        setFlipped() from outside (controlled prop): animate a half turn if needed.
        :return:
        """
        if isBack(self.__m_target) == self.__m_flipped:
            return
        base = self.__m_target  # type: float
        self.__m_target = base - 180.0 if isBack(base) else base + 180.0  # type: float
        if self.__m_reduce:
            self.__m_turn.jump(self.__m_target)
        else:
            self.__m_turn.physicsTo(self.__m_target, self.__m_motion.now(), self.__m_stiffness, self.__m_damping, 1.0)
            self.__m_turn.restDelta = 0.05
        self.__m_fade.tweenTo(1.0 if self.__m_flipped else 0.0, self.__m_motion.now(), 0.2, self.__m_ease)
        self.__m_motion.kick()

    def _faceImage(self, content):
        """
        Render one face (background, content, glare) into an image.
        :param content: QWidget | QPixmap | QImage | callable | None
        :return: QImage
        """
        w, h = self.__m_width, self.__m_height
        dpr = self.devicePixelRatioF()  # type: float
        img = QImage(int(w * dpr), int(h * dpr), QImage.Format_ARGB32_Premultiplied)  # type: QImage
        img.setDevicePixelRatio(dpr)
        img.fill(Qt.transparent)
        p = QPainter(img)  # type: QPainter
        p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing | QPainter.SmoothPixmapTransform, True)
        rect = QRectF(0, 0, w, h)  # type: QRectF
        clip = QPainterPath()  # type: QPainterPath
        clip.addRoundedRect(rect, self.__m_radius, self.__m_radius)
        p.setClipPath(clip)
        p.fillPath(clip, self.__m_background)
        p.setPen(self.__m_color)
        if isinstance(content, QWidget):
            if content.size() != QSize(w, h):
                content.resize(w, h)
            content.render(p, QPoint(0, 0))
        elif isinstance(content, (QPixmap, QImage)):
            drawCover(p, rect, content)
        elif callable(content):
            p.save()
            content(p, rect)
            p.restore()
        sheen = clamp01(self.__m_sheen.get())  # type: float
        if self.__m_glare and sheen > 0.001:
            cx, cy = w * self.__m_gx / 100.0, h * self.__m_gy / 100.0
            far = max(cx, w - cx, cy, h - cy)  # type: float
            g = QRadialGradient(QPointF(cx, cy), far)  # type: QRadialGradient
            go = self.__m_glareOpacity  # type: float
            for stop, k in ((0.0, 1.0), (0.12, 0.76), (0.26, 0.5), (0.42, 0.28), (0.6, 0.12), (0.78, 0.04), (1.0, 0.0)):
                g.setColorAt(stop, QColor(255, 255, 255, int(255 * clamp01(go * k))))
            p.setOpacity(sheen)
            p.fillRect(rect, g)
        p.end()
        return img

    def _project(self, local, card):
        """
        Map card-local corners through scale / rotateX / rotateY / perspective.
        :param local: (list) [(x, y)] relative to the card center, in rotor space.
        :param card: QRectF
        :return: (tuple) (QPolygonF, facing z of the normal)
        """
        turn, tx, ty = self.__m_turn.get(), self.__m_tiltX.get(), self.__m_tiltY.get()
        lift = self.__m_lift.get()  # type: float
        d = self.__m_perspective  # type: float
        axisX = self.__m_axis == FlipCardWidget.X  # type: bool

        def rot(v):
            """
            :param v: tuple
            :return: tuple
            """
            if axisX:
                return rotY(rotX(v, turn + tx), ty)
            return rotX(rotY(v, turn + ty), tx)

        poly = QPolygonF()  # type: QPolygonF
        c = card.center()  # type: QPointF
        for x, y in local:
            v = rot((x, y, 0.0))
            k = d / max(1.0, d - v[2])  # type: float
            poly.append(QPointF(c.x() + v[0] * lift * k, c.y() + v[1] * lift * k))
        return poly, rot((0.0, 0.0, 1.0))[2]

    def _shadowImage(self, card):
        """
        Pre-blurred contact shadow (CSS filter: blur(22px)).
        :param card: QRectF
        :return: QImage
        """
        key = (self.__m_width, self.__m_height, self.__m_radius, self.__m_shadowColor.rgba())  # type: tuple
        if self.__m_shadowImg is None or key != self.__m_shadowKey:
            w, h = card.width() * 0.82, card.height() * 0.93
            pad = 44.0  # type: float
            small = QImage(int((w + 2 * pad) / 4), int((h + 2 * pad) / 4), QImage.Format_ARGB32_Premultiplied)
            small.fill(Qt.transparent)
            p = QPainter(small)  # type: QPainter
            p.setRenderHint(QPainter.Antialiasing, True)
            p.scale(0.25, 0.25)
            path = QPainterPath()  # type: QPainterPath
            path.addRoundedRect(QRectF(pad, pad, w, h), self.__m_radius, self.__m_radius)
            p.fillPath(path, self.__m_shadowColor)
            p.end()
            tiny = small.scaled(max(1, small.width() // 3), max(1, small.height() // 3), Qt.IgnoreAspectRatio,
                                Qt.SmoothTransformation)
            self.__m_shadowImg = tiny.scaled(int(w + 2 * pad), int(h + 2 * pad), Qt.IgnoreAspectRatio,
                                             Qt.SmoothTransformation)
            self.__m_shadowKey = key  # type: tuple
        return self.__m_shadowImg

    # ---------- Public API ----------
    @pyqtSlot()
    def flip(self):
        """
        Animated half turn.
        :return:
        """
        self._flip(False)

    # ---------- Qt overrides ----------
    def sizeHint(self):
        """
        :return: QSize (room for the hover lift, perspective overhang and shadow).
        """
        return QSize(int(self.__m_width * 1.25), int(self.__m_height * 1.2))

    def minimumSizeHint(self):
        """
        :return: QSize
        """
        return QSize(self.__m_width, self.__m_height)

    def changeEvent(self, event):
        """
        :param event: QEvent
        :return:
        """
        super(FlipCardWidget, self).changeEvent(event)
        if event.type() == QEvent.EnabledChange:
            if not self.isEnabled():
                self._rest()
            self._syncCursor()

    def enterEvent(self, e):
        """
        :param e: QEvent
        :return:
        """
        if not self.__m_reduce and self.isEnabled():
            self._spring(self.__m_lift, self.__m_hoverScale, LIFT_SPRING)
        super(FlipCardWidget, self).enterEvent(e)

    def leaveEvent(self, e):
        """
        :param e: QEvent
        :return:
        """
        if self.__m_grip is None:
            self._rest()
        super(FlipCardWidget, self).leaveEvent(e)

    def mousePressEvent(self, e):
        """
        :param e: QMouseEvent
        :return:
        """
        if e.button() != Qt.LeftButton or self.__m_grip is not None or not self._cardRect().contains(e.localPos()):
            super(FlipCardWidget, self).mousePressEvent(e)
            return
        self.setFocus(Qt.MouseFocusReason)
        self.__m_turn.stop()
        self.__m_grip = dict(x=e.localPos().x(), y=e.localPos().y(), base=self.__m_turn.get(), moved=False, hist=[])
        if not self.__m_reduce:
            self._spring(self.__m_lift, self.__m_hoverScale, LIFT_SPRING)
        e.accept()

    def mouseMoveEvent(self, e):
        """
        :param e: QMouseEvent
        :return:
        """
        g = self.__m_grip  # type: dict | None
        pos = e.localPos()  # type: QPointF
        axisX = self.__m_axis == FlipCardWidget.X  # type: bool
        if g is not None:
            d = pos.y() - g['y'] if axisX else pos.x() - g['x']  # type: float
            if not g['moved']:
                if abs(d) < SLOP or not self.__m_draggable or self.__m_reduce:
                    return
                g['moved'] = True
                self._syncCursor()
                self._spring(self.__m_tiltX, 0.0, TILT_SPRING)
                self._spring(self.__m_tiltY, 0.0, TILT_SPRING)
                self._spring(self.__m_sheen, 0.0, LIFT_SPRING)
            span = self.__m_dragDistance if self.__m_dragDistance > 0 else \
                float(self.__m_height if axisX else self.__m_width)  # type: float
            deg = g['base'] + (-1 if axisX else 1) * (d / span) * 180.0  # type: float
            self.__m_turn.jump(deg)
            now = self.__m_motion.now() * 1000.0  # type: float
            g['hist'].append((now, deg))
            while len(g['hist']) > 2 and now - g['hist'][0][0] > HISTORY_MS:
                g['hist'].pop(0)
            self.__m_motion.kick()
            return
        if not self.__m_tilt or self.__m_reduce or not self.isEnabled():
            return
        r = self._cardRect()  # type: QRectF
        if not r.contains(pos):
            self._rest()
            return
        px = clamp((pos.x() - r.left()) / r.width(), 0.0, 1.0)  # type: float
        py = clamp((pos.y() - r.top()) / r.height(), 0.0, 1.0)  # type: float
        self._spring(self.__m_tiltX, (0.5 - py) * 2 * self.__m_tiltMax, TILT_SPRING)
        self._spring(self.__m_tiltY, (px - 0.5) * 2 * self.__m_tiltMax, TILT_SPRING)
        self._spring(self.__m_lift, self.__m_hoverScale, LIFT_SPRING)
        self.__m_gx, self.__m_gy = px * 100.0, py * 100.0
        self._spring(self.__m_sheen, 1.0, LIFT_SPRING)

    def mouseReleaseEvent(self, e):
        """
        :param e: QMouseEvent
        :return:
        """
        g = self.__m_grip  # type: dict | None
        if g is None or e.button() != Qt.LeftButton:
            super(FlipCardWidget, self).mouseReleaseEvent(e)
            return
        self.__m_grip = None  # type: dict | None
        self._syncCursor()
        if not self._cardRect().contains(e.localPos()):
            self._rest()
        if not g['moved']:
            if self.__m_flipOnClick:
                self._flip(False)
            else:
                self._settle(self.__m_target, 0.0, False)
            return
        here = self.__m_turn.get()  # type: float
        velocity = 0.0  # type: float
        if g['hist']:
            a, b = g['hist'][0], g['hist'][-1]
            if b[0] > a[0] and self.__m_motion.now() * 1000.0 - b[0] < 60:
                velocity = (b[1] - a[1]) / (b[0] - a[0]) * 1000.0
        to = clamp(snapDeg(here + velocity * FLING), snapDeg(here) - 180.0, snapDeg(here) + 180.0)  # type: float
        self._settle(to, velocity, False)

    def keyPressEvent(self, e):
        """
        :param e: QKeyEvent
        :return:
        """
        if e.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
            if not e.isAutoRepeat():
                self._flip(True)
            e.accept()
            return
        super(FlipCardWidget, self).keyPressEvent(e)

    # ---------- Painting ----------
    def paintEvent(self, event):
        """
        :param event: QPaintEvent
        :return:
        """
        p = QPainter(self)  # type: QPainter
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform, True)
        if not self.isEnabled():
            p.setOpacity(0.6)
        card = self._cardRect()  # type: QRectF
        w, h = card.width(), card.height()
        if self.__m_reduce:
            f = clamp01(self.__m_fade.get())  # type: float
            base = p.opacity()  # type: float
            for content, o in ((self.__m_front, 1.0 - f), (self.__m_back, f)):
                if o > 0:
                    p.setOpacity(base * o)
                    p.drawImage(card, self._faceImage(content))
            p.end()
            return
        facing = abs(cos(self.__m_turn.get() * pi / 180.0))  # type: float
        if self.__m_shadow:
            img = self._shadowImage(card)  # type: QImage
            spread = 0.08 + 0.92 * facing  # type: float
            shade = 0.1 + 0.9 * facing * facing  # type: float
            sw, sh = float(img.width()), float(img.height())
            inner = QRectF(card.left() + w * 0.09, card.top() + h * 0.12, w * 0.82, h * 0.93)  # type: QRectF
            p.save()
            p.setOpacity(p.opacity() * shade * self.__m_shadowOpacity)
            c = inner.center()  # type: QPointF
            p.translate(c)
            if self.__m_axis == FlipCardWidget.X:
                p.scale(1.0, spread)
            else:
                p.scale(spread, 1.0)
            p.drawImage(QRectF(-sw / 2.0, -sh / 2.0, sw, sh), img)
            p.restore()
        hw, hh = w / 2.0, h / 2.0
        corners = [(-hw, -hh), (hw, -hh), (hw, hh), (-hw, hh)]  # type: list
        quad, nz = self._project(corners, card)
        if nz >= 0:
            content = self.__m_front
        else:
            content = self.__m_back
            if self.__m_axis == FlipCardWidget.X:
                quad, nz = self._project([(x, -y) for x, y in corners], card)
            else:
                quad, nz = self._project([(-x, y) for x, y in corners], card)
        src = QPolygonF([QPointF(0, 0), QPointF(w, 0), QPointF(w, h), QPointF(0, h)])  # type: QPolygonF
        t = QTransform()  # type: QTransform
        if QTransform.quadToQuad(src, quad, t):
            p.setTransform(t, True)
            p.drawImage(QRectF(0, 0, w, h), self._faceImage(content))
        p.end()

    # ---------- Options ----------
    def getFront(self):
        """
        :return: any
        """
        return self.__m_front

    @pyqtSlot('QVariant')
    @pyqtSlot('QString')
    def setFront(self, front):
        """
        :param front: any
        :return:
        """
        front = front  # type: any
        self.__m_front = front  # type: any
        self.update()

    def getBack(self):
        """
        :return: any
        """
        return self.__m_back

    @pyqtSlot('QVariant')
    @pyqtSlot('QString')
    def setBack(self, back):
        """
        :param back: any
        :return:
        """
        back = back  # type: any
        self.__m_back = back  # type: any
        self.update()

    def isFlipped(self):
        """
        :return: bool
        """
        return self.__m_flipped

    @pyqtSlot(bool)
    @pyqtSlot(int)
    def setFlipped(self, flipped):
        """
        :param flipped: bool
        :return:
        """
        flipped = bool(flipped)  # type: bool
        if flipped == self.__m_flipped:
            return
        self.__m_flipped = flipped  # type: bool
        self._external()

    def getAxis(self):
        """
        :return: FlipCardWidget.Axis
        """
        return self.__m_axis

    @pyqtSlot(Axis)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setAxis(self, axis):
        """
        :param axis: Axis | int | str
        :return:
        """
        axis = self._toAxis(axis)  # type: Axis
        if axis == self.__m_axis:
            return
        self.__m_axis = axis  # type: Axis
        self.update()

    def isFlipOnClick(self):
        """
        :return: bool
        """
        return self.__m_flipOnClick

    @pyqtSlot(bool)
    @pyqtSlot(int)
    def setFlipOnClick(self, flipOnClick):
        """
        :param flipOnClick: bool
        :return:
        """
        flipOnClick = bool(flipOnClick)  # type: bool
        if flipOnClick == self.__m_flipOnClick:
            return
        self.__m_flipOnClick = flipOnClick  # type: bool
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
        self._syncCursor()

    def getDragDistance(self):
        """
        :return: float | int
        """
        return self.__m_dragDistance

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setDragDistance(self, dragDistance):
        """
        :param dragDistance: float | int
        :return:
        """
        dragDistance = float(dragDistance)  # type: float
        if dragDistance == self.__m_dragDistance:
            return
        self.__m_dragDistance = dragDistance  # type: float
        self.update()

    def isTilt(self):
        """
        :return: bool
        """
        return self.__m_tilt

    @pyqtSlot(bool)
    @pyqtSlot(int)
    def setTilt(self, tilt):
        """
        :param tilt: bool
        :return:
        """
        tilt = bool(tilt)  # type: bool
        if tilt == self.__m_tilt:
            return
        self.__m_tilt = tilt  # type: bool
        self.update()

    def getTiltMax(self):
        """
        :return: float | int
        """
        return self.__m_tiltMax

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setTiltMax(self, tiltMax):
        """
        :param tiltMax: float | int
        :return:
        """
        tiltMax = float(tiltMax)  # type: float
        if tiltMax == self.__m_tiltMax:
            return
        self.__m_tiltMax = tiltMax  # type: float
        self.update()

    def isGlare(self):
        """
        :return: bool
        """
        return self.__m_glare

    @pyqtSlot(bool)
    @pyqtSlot(int)
    def setGlare(self, glare):
        """
        :param glare: bool
        :return:
        """
        glare = bool(glare)  # type: bool
        if glare == self.__m_glare:
            return
        self.__m_glare = glare  # type: bool
        self.update()

    def getGlareOpacity(self):
        """
        :return: float | int
        """
        return self.__m_glareOpacity

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setGlareOpacity(self, glareOpacity):
        """
        :param glareOpacity: float | int
        :return:
        """
        glareOpacity = float(glareOpacity)  # type: float
        if glareOpacity == self.__m_glareOpacity:
            return
        self.__m_glareOpacity = glareOpacity  # type: float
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

    def getPerspective(self):
        """
        :return: float | int
        """
        return self.__m_perspective

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setPerspective(self, perspective):
        """
        :param perspective: float | int
        :return:
        """
        perspective = max(50.0, float(perspective))  # type: float
        if perspective == self.__m_perspective:
            return
        self.__m_perspective = perspective  # type: float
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

    def getDamping(self):
        """
        :return: float | int
        """
        return self.__m_damping

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setDamping(self, damping):
        """
        :param damping: float | int
        :return:
        """
        damping = float(damping)  # type: float
        if damping == self.__m_damping:
            return
        self.__m_damping = damping  # type: float
        self.update()

    def getCardWidth(self):
        """
        :return: int
        """
        return self.__m_width

    @pyqtSlot(int)
    def setCardWidth(self, width):
        """
        :param width: int
        :return:
        """
        width = max(20, int(width))  # type: int
        if width == self.__m_width:
            return
        self.__m_width = width  # type: int
        self.updateGeometry()
        self.update()

    def getCardHeight(self):
        """
        :return: int
        """
        return self.__m_height

    @pyqtSlot(int)
    def setCardHeight(self, height):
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

    def isShadow(self):
        """
        :return: bool
        """
        return self.__m_shadow

    @pyqtSlot(bool)
    @pyqtSlot(int)
    def setShadow(self, shadow):
        """
        :param shadow: bool
        :return:
        """
        shadow = bool(shadow)  # type: bool
        if shadow == self.__m_shadow:
            return
        self.__m_shadow = shadow  # type: bool
        self.update()

    def getShadowColor(self):
        """
        :return: QColor
        """
        return self.__m_shadowColor

    @pyqtSlot(QColor)
    @pyqtSlot(Qt.GlobalColor)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setShadowColor(self, shadowColor):
        """
        :param shadowColor: QColor | Qt.GlobalColor | int | str | QString
        :return:
        """
        shadowColor = shadowColor if isinstance(shadowColor, QColor) else QColor(shadowColor)  # type: QColor
        if shadowColor == self.__m_shadowColor:
            return
        self.__m_shadowColor = shadowColor  # type: QColor
        self.__m_shadowImg = None
        self.update()

    def getShadowOpacity(self):
        """
        :return: float | int
        """
        return self.__m_shadowOpacity

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setShadowOpacity(self, shadowOpacity):
        """
        :param shadowOpacity: float | int
        :return:
        """
        shadowOpacity = float(shadowOpacity)  # type: float
        if shadowOpacity == self.__m_shadowOpacity:
            return
        self.__m_shadowOpacity = shadowOpacity  # type: float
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
    Q_ENUMS(Axis)
    front = pyqtProperty('QVariant', fget=getFront, fset=setFront)  # type: pyqtProperty
    back = pyqtProperty('QVariant', fget=getBack, fset=setBack)  # type: pyqtProperty
    flipped = pyqtProperty(bool, fget=isFlipped, fset=setFlipped)  # type: pyqtProperty
    axis = pyqtProperty(Axis, fget=getAxis, fset=setAxis)  # type: pyqtProperty
    flipOnClick = pyqtProperty(bool, fget=isFlipOnClick, fset=setFlipOnClick)  # type: pyqtProperty
    draggable = pyqtProperty(bool, fget=isDraggable, fset=setDraggable)  # type: pyqtProperty
    dragDistance = pyqtProperty(float, fget=getDragDistance, fset=setDragDistance)  # type: pyqtProperty
    tilt = pyqtProperty(bool, fget=isTilt, fset=setTilt)  # type: pyqtProperty
    tiltMax = pyqtProperty(float, fget=getTiltMax, fset=setTiltMax)  # type: pyqtProperty
    glare = pyqtProperty(bool, fget=isGlare, fset=setGlare)  # type: pyqtProperty
    glareOpacity = pyqtProperty(float, fget=getGlareOpacity, fset=setGlareOpacity)  # type: pyqtProperty
    hoverScale = pyqtProperty(float, fget=getHoverScale, fset=setHoverScale)  # type: pyqtProperty
    perspective = pyqtProperty(float, fget=getPerspective, fset=setPerspective)  # type: pyqtProperty
    stiffness = pyqtProperty(float, fget=getStiffness, fset=setStiffness)  # type: pyqtProperty
    damping = pyqtProperty(float, fget=getDamping, fset=setDamping)  # type: pyqtProperty
    cardWidth = pyqtProperty(int, fget=getCardWidth, fset=setCardWidth)  # type: pyqtProperty
    cardHeight = pyqtProperty(int, fget=getCardHeight, fset=setCardHeight)  # type: pyqtProperty
    radius = pyqtProperty(int, fget=getRadius, fset=setRadius)  # type: pyqtProperty
    background = pyqtProperty(QColor, fget=getBackground, fset=setBackground)  # type: pyqtProperty
    color = pyqtProperty(QColor, fget=getColor, fset=setColor)  # type: pyqtProperty
    shadow = pyqtProperty(bool, fget=isShadow, fset=setShadow)  # type: pyqtProperty
    shadowColor = pyqtProperty(QColor, fget=getShadowColor, fset=setShadowColor)  # type: pyqtProperty
    shadowOpacity = pyqtProperty(float, fget=getShadowOpacity, fset=setShadowOpacity)  # type: pyqtProperty
    disabled = pyqtProperty(bool, fget=isDisabled, fset=QWidget.setDisabled)  # type: pyqtProperty
    ariaLabel = pyqtProperty('QString', fget=getAriaLabel, fset=setAriaLabel)  # type: pyqtProperty
