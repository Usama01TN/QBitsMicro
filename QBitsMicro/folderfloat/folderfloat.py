# -*- coding: utf-8 -*-
"""
FolderFloatWidget: a folder menu whose items float out as pills, ported from React Bits "FolderFloat".
- Hover (or click) opens the folder: the front flap tilts down in perspective, a sheet of paper rises
  and the items spring out of the pocket one by one (staggered, overshooting cubic-bezier).
- Once out, the pills live in a tiny zero-gravity physics world (a small built-in rigid-body solver
  replacing matter.js: air friction, restitution, walls, pill-pill collisions, gentle drift forces)
  and can be dragged around; a click selects one (pop) and, by default, closes the folder.
- Without physics they bob with the CSS drift keyframes instead.
"""
from ManyQt.QtCore import Qt, QRectF, QPointF, QSize, QEvent, QTimer, pyqtSignal, pyqtSlot, pyqtProperty, Q_ENUMS, \
    QEasingCurve, QElapsedTimer
from ManyQt.QtGui import QPainter, QColor, QPainterPath, QFont, QImage, QTransform, QPolygonF, QLinearGradient, \
    QFontMetricsF
from ManyQt.QtWidgets import QWidget
from math import sin, cos, pi, floor, hypot, sqrt, exp
from enum import IntEnum
from os import environ

DEFAULT_ITEMS = ['Try a warmer palette', 'Tighten the spacing', 'Logo feels small', 'Love the new hero']  # type: list
PAD = 28  # type: int
GAP = 12  # type: int
ROW = 52  # type: int
DRAG_MIN = 4.0  # type: float
ZONE_PAD = 8.0  # type: float
TAB = 14.0  # type: float
PILL_H = 34.0  # type: float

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


def jitter(i):
    """
    :param i: int
    :return: (float | int) 0..1 deterministic noise.
    """
    x = sin(i * 12.9898 + 4.1414) * 43758.5453  # type: float
    return x - floor(x)


def layoutPills(widths, spread, lift, tilt):
    """
    Rows of pills centred above the folder (same as the source layout()).
    :param widths: list[float | int]
    :param spread: float | int
    :param lift: float | int
    :param tilt: float | int
    :return: (list) [(x center, y top, rotation deg)]
    """
    rows, row, width = [], [], 0.0
    for i, pw in enumerate(widths):
        if row and width + GAP + pw > spread * 2:
            rows.append((row, width))
            row, width = [], 0.0
        row.append((i, pw))
        width += (GAP if len(row) > 1 else 0) + pw
    if row:
        rows.append((row, width))
    pos = [None] * len(widths)  # type: list
    for ri, (r, rw) in enumerate(rows):
        x = -rw / 2.0  # type: float
        shift = (1 if ri % 2 else -1) * min(16.0, spread * 0.1)  # type: float
        for i, pw in r:
            j = jitter(i)  # type: float
            pos[i] = (x + pw / 2.0 + shift + (j - 0.5) * 6, -lift - ri * ROW - j * 6, tilt * (j * 2 - 1))
            x += pw + GAP
    return pos


def projectX(rect, deg, d=600.0):
    """
    Corners of rect after CSS perspective(d) rotateX(deg) about its bottom edge.
    :param rect: QRectF
    :param deg: float | int
    :param d: float | int
    :return: QPolygonF
    """
    a = deg * pi / 180.0  # type: float
    cx, by = rect.center().x(), rect.bottom()
    poly = QPolygonF()  # type: QPolygonF
    for x, y in ((rect.left(), rect.top()), (rect.right(), rect.top()), (rect.right(), rect.bottom()),
                 (rect.left(), rect.bottom())):
        lx, ly = x - cx, y - by
        y2, z2 = ly * cos(a), ly * sin(a)
        k = d / max(1.0, d - z2)  # type: float
        poly.append(QPointF(cx + lx * k, by + y2 * k))
    return poly


class PillBody(object):
    """
    One axis-aligned rounded box of the zero-gravity world (matter.js body with inertia Infinity).
    """

    def __init__(self, x=0.0, y=0.0, w=10.0, h=10.0, phase=0.0):
        """
        :param x: (float | int) center x.
        :param y: (float | int) center y.
        :param w: float | int
        :param h: float | int
        :param phase: (float | int) drift phase.
        """
        self.x = float(x)  # type: float
        self.y = float(y)  # type: float
        self.w = float(w)  # type: float
        self.h = float(h)  # type: float
        self.vx = 0.0  # type: float
        self.vy = 0.0  # type: float
        self.phase = float(phase)  # type: float
        self.mass = w * h / 1000.0  # type: float


def stepWorld(bodies, zone, dt, t, drift, dragged=-1):
    """
    Advance the pill world (velocities in px per 16.67 ms step, like matter.js).
    :param bodies: list[PillBody]
    :param zone: (tuple) left, top, right, bottom.
    :param dt: (float | int) ms.
    :param t: (float | int) s since start.
    :param drift: float | int
    :param dragged: (int) index of the dragged body.
    :return:
    """
    s = dt / 16.667  # type: float
    k = drift * 0.00005 * min(1.0, t / 2.0)  # type: float
    damp = pow(1.0 - 0.08, s)  # type: float
    for i, b in enumerate(bodies):
        if i == dragged:
            continue
        b.vx = b.vx * damp + sin(t * 0.9 + b.phase) * k * dt * dt
        b.vy = b.vy * damp + cos(t * 1.3 + b.phase * 1.7) * k * dt * dt
        b.x += b.vx * s
        b.y += b.vy * s
    e = 0.55  # type: float
    for _ in range(3):
        for i in range(len(bodies)):
            a = bodies[i]
            for j in range(i + 1, len(bodies)):
                b = bodies[j]
                ox = (a.w + b.w) / 2.0 - abs(a.x - b.x)  # type: float
                oy = (a.h + b.h) / 2.0 - abs(a.y - b.y)  # type: float
                if ox <= 0 or oy <= 0:
                    continue
                wa = 0.0 if i == dragged else (1.0 if j == dragged else b.mass / (a.mass + b.mass))
                wb = 1.0 - wa if dragged in (i, j) else a.mass / (a.mass + b.mass)
                if j == dragged:
                    wb = 0.0
                if ox < oy:
                    n = 1.0 if a.x > b.x else -1.0
                    a.x += n * ox * wa
                    b.x -= n * ox * wb
                    rv = (a.vx - b.vx) * n  # type: float
                    if rv < 0:
                        imp = -(1 + e) * rv
                        a.vx += n * imp * wa
                        b.vx -= n * imp * wb
                else:
                    n = 1.0 if a.y > b.y else -1.0
                    a.y += n * oy * wa
                    b.y -= n * oy * wb
                    rv = (a.vy - b.vy) * n  # type: float
                    if rv < 0:
                        imp = -(1 + e) * rv
                        a.vy += n * imp * wa
                        b.vy -= n * imp * wb
    left, top, right, bottom = zone
    for i, b in enumerate(bodies):
        if b.x - b.w / 2 < left:
            b.x, b.vx = left + b.w / 2, abs(b.vx) * e
        if b.x + b.w / 2 > right:
            b.x, b.vx = right - b.w / 2, -abs(b.vx) * e
        if b.y - b.h / 2 < top:
            b.y, b.vy = top + b.h / 2, abs(b.vy) * e
        if b.y + b.h / 2 > bottom:
            b.y, b.vy = bottom - b.h / 2, -abs(b.vy) * e


class FolderFloatWidget(QWidget):
    """
    FolderFloatWidget class.
    """

    class Trigger(IntEnum):
        """
        Trigger enumeration class.
        """
        Hover = 0  # type: int
        Click = 1  # type: int

    Hover = Trigger.Hover  # type: int
    Click = Trigger.Click  # type: int

    itemSelected = pyqtSignal('QString', int)  # type: pyqtSignal
    openChanged = pyqtSignal(bool)  # type: pyqtSignal

    def __init__(self, *args, **kwargs):
        """
        :param items: (list) str or {label, value} items.
        :param label: str | unicode | QString
        :param sublabel: (str | unicode | QString) '' = 'N notes'.
        :param trigger: Trigger | int | str
        :param closeOnSelect: bool
        :param physics: bool
        :param drift: float | int
        :param folderColor: QColor | Qt.GlobalColor | int | str | QString
        :param frontColor: QColor | Qt.GlobalColor | int | str | QString
        :param paperColor: QColor | Qt.GlobalColor | int | str | QString
        :param itemColor: QColor | Qt.GlobalColor | int | str | QString
        :param itemTextColor: QColor | Qt.GlobalColor | int | str | QString
        :param labelColor: QColor | Qt.GlobalColor | int | str | QString
        :param width: int
        :param height: int
        :param radius: int
        :param spread: float | int
        :param lift: float | int
        :param tilt: float | int
        :param flapAngle: float | int
        :param restAngle: float | int
        :param openDuration: (int) ms.
        :param stagger: (int) ms.
        :param bounce: float | int
        :param itemSelected: callable | None (alias: onSelect)
        :param openChanged: callable | None (alias: onOpenChange)
        :param defaultOpen: bool
        :param args: any
        :param kwargs: any
        """
        items = kwargs.pop('items', DEFAULT_ITEMS)  # type: list
        label = kwargs.pop('label', 'Design feedback')  # type: str
        sublabel = kwargs.pop('sublabel', '')  # type: str
        trigger = kwargs.pop('trigger', 'hover')  # type: Trigger
        closeOnSelect = kwargs.pop('closeOnSelect', True)  # type: bool
        physics = kwargs.pop('physics', True)  # type: bool
        drift = kwargs.pop('drift', 0.5)  # type: float
        folderColor = kwargs.pop('folderColor', '#3f3f46')  # type: QColor
        frontColor = kwargs.pop('frontColor', '#52525b')  # type: QColor
        paperColor = kwargs.pop('paperColor', '#f5f5f5')  # type: QColor
        itemColor = kwargs.pop('itemColor', '#f5f5f5')  # type: QColor
        itemTextColor = kwargs.pop('itemTextColor', '#18181b')  # type: QColor
        labelColor = kwargs.pop('labelColor', '#f5f5f5')  # type: QColor
        width = kwargs.pop('width', 200)  # type: int
        height = kwargs.pop('height', 148)  # type: int
        radius = kwargs.pop('radius', 14)  # type: int
        spread = kwargs.pop('spread', 180)  # type: float
        lift = kwargs.pop('lift', 26)  # type: float
        tilt = kwargs.pop('tilt', 8)  # type: float
        flapAngle = kwargs.pop('flapAngle', 34)  # type: float
        restAngle = kwargs.pop('restAngle', 16)  # type: float
        openDuration = kwargs.pop('openDuration', 520)  # type: int
        stagger = kwargs.pop('stagger', 45)  # type: int
        bounce = kwargs.pop('bounce', 0.3)  # type: float
        defaultOpen = kwargs.pop('defaultOpen', False)  # type: bool
        itemSelected = kwargs.pop('itemSelected', kwargs.pop('onSelect', None))  # type: callable | None
        openChanged = kwargs.pop('openChanged', kwargs.pop('onOpenChange', None))  # type: callable | None
        super(FolderFloatWidget, self).__init__(*args, **kwargs)
        # Options.
        self.__m_items = list(items) if items is not None else []  # type: list
        self.__m_label = '' if label is None else u'{}'.format(label)  # type: str
        self.__m_sublabel = '' if sublabel is None else u'{}'.format(sublabel)  # type: str
        self.__m_trigger = self._toTrigger(trigger)  # type: Trigger
        self.__m_closeOnSelect = bool(closeOnSelect)  # type: bool
        self.__m_physics = bool(physics)  # type: bool
        self.__m_drift = float(drift)  # type: float
        self.__m_folderColor = folderColor if isinstance(folderColor, QColor) else QColor(folderColor)  # type: QColor
        self.__m_frontColor = frontColor if isinstance(frontColor, QColor) else QColor(frontColor)  # type: QColor
        self.__m_paperColor = paperColor if isinstance(paperColor, QColor) else QColor(paperColor)  # type: QColor
        self.__m_itemColor = itemColor if isinstance(itemColor, QColor) else QColor(itemColor)  # type: QColor
        self.__m_itemTextColor = itemTextColor if isinstance(itemTextColor, QColor) else QColor(itemTextColor)  # type: QColor
        self.__m_labelColor = labelColor if isinstance(labelColor, QColor) else QColor(labelColor)  # type: QColor
        self.__m_width = max(60, int(width))  # type: int
        self.__m_height = max(40, int(height))  # type: int
        self.__m_radius = max(0, int(radius))  # type: int
        self.__m_spread = max(40.0, float(spread))  # type: float
        self.__m_lift = float(lift)  # type: float
        self.__m_tilt = float(tilt)  # type: float
        self.__m_flapAngle = float(flapAngle)  # type: float
        self.__m_restAngle = float(restAngle)  # type: float
        self.__m_openDuration = max(1, int(openDuration))  # type: int
        self.__m_stagger = max(0, int(stagger))  # type: int
        self.__m_bounce = float(bounce)  # type: float
        if callable(itemSelected):
            self.itemSelected.connect(itemSelected)
        if callable(openChanged):
            self.openChanged.connect(openChanged)
        self.__m_reduce = prefersReducedMotionEnv()  # type: bool
        self.__m_easeOut = bezierEasing(0.23, 1.0, 0.32, 1.0)  # type: QEasingCurve
        self.__m_ease = bezierEasing(0.25, 0.1, 0.25, 1.0)  # type: QEasingCurve
        self.__m_motion = MotionClock(self, self._frame)  # type: MotionClock
        self.__m_open = bool(defaultOpen)  # type: bool
        o = 1.0 if self.__m_open else 0.0  # type: float
        self.__m_flap = self.__m_motion.add(MotionValue(o))  # type: MotionValue
        self.__m_paperY = self.__m_motion.add(MotionValue(o))  # type: MotionValue
        self.__m_paperO = self.__m_motion.add(MotionValue(o))  # type: MotionValue
        self.__m_pills = []  # type: list
        self.__m_bodies = []  # type: list
        self.__m_zone = (0.0, 0.0, 0.0, 0.0)  # type: tuple
        self.__m_t0 = 0.0  # type: float
        self.__m_drag = None  # type: dict | None
        self.__m_hover = -1  # type: int
        self.__m_down = -1  # type: int
        self.__m_liveTimer = QTimer(self)  # type: QTimer
        self.__m_liveTimer.setSingleShot(True)
        self.__m_liveTimer.timeout.connect(self._startPhysics)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self._itemsChanged()
        if self.__m_open:
            self._scheduleLive()

    @staticmethod
    def _toTrigger(value):
        """
        :param value: Trigger | int | str
        :return: FolderFloatWidget.Trigger
        """
        if hasattr(value, 'encode'):
            return {'hover': FolderFloatWidget.Trigger.Hover, 'click': FolderFloatWidget.Trigger.Click}.get(value.strip().lower(), FolderFloatWidget.Trigger.Hover)
        return FolderFloatWidget.Trigger(int(value))

    # ---------- Helpers ----------
    def _list(self):
        """
        :return: (list) [(label, value)]
        """
        out = []  # type: list
        for it in self.__m_items:
            if isinstance(it, dict):
                out.append((u'{}'.format(it.get('label', '')), u'{}'.format(it.get('value', it.get('label', '')))))
            else:
                out.append((u'{}'.format(it), u'{}'.format(it)))
        return out

    def _font(self):
        """
        :return: QFont
        """
        return pxFont(self, 13, QFont.Weight(500))

    def _itemsChanged(self):
        """
        Re-measure the pills and rebuild their animation state.
        :return:
        """
        self._stopPhysics()
        for pill in self.__m_pills:
            self.__m_motion.remove(pill['open'], pill['opacity'], pill['scale'], pill['pop'])
        f = self._font()  # type: QFont
        lst = self._list()  # type: list
        widths = [textWidth(f, label) + PAD for label, value in lst]  # type: list
        pos = layoutPills(widths, self.__m_spread, self.__m_lift, self.__m_tilt)  # type: list
        o = 1.0 if self.__m_open else 0.0  # type: float
        self.__m_pills = []  # type: list
        for i, (label, value) in enumerate(lst):
            self.__m_pills.append(dict(label=label, value=value, w=widths[i], layout=pos[i], pose=list(pos[i]),
                                       open=self.__m_motion.add(MotionValue(o)),
                                       opacity=self.__m_motion.add(MotionValue(o)),
                                       scale=self.__m_motion.add(MotionValue(1.0)),
                                       pop=self.__m_motion.add(MotionValue(1.0))))
        self.updateGeometry()
        self.update()

    def _sub(self):
        """
        :return: str | unicode | QString
        """
        n = len(self.__m_pills)  # type: int
        return self.__m_sublabel or u'{} {}'.format(n, 'note' if n == 1 else 'notes')

    def _folderRect(self):
        """
        :return: QRectF
        """
        w, h = float(self.__m_width), float(self.__m_height)
        return QRectF((self.width() - w) / 2.0, self.height() - h - 4.0, w, h)

    def _anchor(self):
        """
        :return: (QPointF) origin of the items (center of the folder top).
        """
        r = self._folderRect()  # type: QRectF
        return QPointF(r.center().x(), r.top())

    def _spring(self):
        """
        :return: QEasingCurve
        """
        return bezierEasing(0.34, 1 + self.__m_bounce * 1.9, 0.64, 1.0)

    def _pillRect(self, i):
        """
        Current (animated) rect and rotation of pill i, in widget coordinates.
        :param i: int
        :return: (tuple) (QRectF, rotation, scale, opacity)
        """
        pill = self.__m_pills[i]  # type: dict
        a = self._anchor()  # type: QPointF
        t = self.__m_reduce and 1.0 or pill['open'].get()  # type: float
        x, y, r = pill['pose']
        if self.__m_reduce:
            t = 1.0 if self.__m_open else 0.0
        cx = lerp(0.0, x, t)  # type: float
        ty = lerp(44.0, y, t)  # type: float
        sc = lerp(0.6, 1.0, t) * pill['scale'].get() * pill['pop'].get()  # type: float
        if not self.__m_physics and not self.__m_reduce and self.__m_open:
            ph = (self.__m_motion.now() / 3.2 + i * 0.7 / 3.2) % 1.0  # type: float
            ty += -3.0 * (0.5 - 0.5 * cos(ph * 2 * pi))
        rect = QRectF(a.x() + cx - pill['w'] / 2.0, a.y() + ty, pill['w'], PILL_H)  # type: QRectF
        return rect, r * t, sc, clamp01(pill['opacity'].get())

    def _setOpen(self, nxt):
        """
        :param nxt: bool
        :return:
        """
        if not nxt:
            self._stopPhysics()
        if nxt == self.__m_open:
            return
        self.__m_open = nxt  # type: bool
        now = self.__m_motion.now()  # type: float
        od = self.__m_openDuration / 1000.0  # type: float
        cd = od * 0.6  # type: float
        n = len(self.__m_pills)  # type: int
        st = self.__m_stagger / 1000.0  # type: float
        if nxt:
            self.__m_flap.tweenTo(1.0, now, od, self.__m_easeOut)
            self.__m_paperY.tweenTo(1.0, now, od, self.__m_easeOut)
            self.__m_paperO.tweenTo(1.0, now, 0.2, self.__m_ease)
            spring = self._spring()  # type: QEasingCurve
            for i, pill in enumerate(self.__m_pills):
                pill['pose'] = list(pill['layout'])
                pill['open'].tweenTo(1.0, now, od, spring, i * st)
                pill['opacity'].tweenTo(1.0, now, 0.16 if not self.__m_reduce else 0.2, self.__m_ease, i * st)
            self._scheduleLive()
        else:
            self.__m_flap.tweenTo(0.0, now, od, self.__m_easeOut)
            self.__m_paperY.tweenTo(0.0, now, cd, self.__m_easeOut)
            self.__m_paperO.tweenTo(0.0, now, cd, self.__m_ease)
            for i, pill in enumerate(self.__m_pills):
                d = (n - 1 - i) * st * 0.5  # type: float
                pill['open'].tweenTo(0.0, now, cd, self.__m_easeOut, d)
                pill['opacity'].tweenTo(0.0, now, 0.16 if not self.__m_reduce else 0.2, self.__m_ease, d + cd * 0.45)
            self.__m_hover = -1  # type: int
        self.__m_motion.kick()
        self.openChanged.emit(nxt)

    def _scheduleLive(self):
        """
        :return:
        """
        self.__m_liveTimer.stop()
        if self.__m_open and self.__m_physics and not self.__m_reduce:
            n = len(self.__m_pills)  # type: int
            self.__m_liveTimer.start(self.__m_openDuration + max(0, n - 1) * self.__m_stagger + 80)

    def _physicsChanged(self):
        """
        :return:
        """
        if self.__m_physics:
            self._scheduleLive()
        else:
            self._stopPhysics()

    def _startPhysics(self):
        """
        :return:
        """
        if self.__m_bodies or not self.__m_open or not self.__m_pills:
            return
        self.__m_bodies = [PillBody(p['pose'][0], p['pose'][1] + PILL_H / 2.0, p['w'], PILL_H, jitter(i) * 2 * pi)
                           for i, p in enumerate(self.__m_pills)]
        ys = [p['pose'][1] for p in self.__m_pills]  # type: list
        self.__m_zone = (-self.__m_spread - ZONE_PAD, min(ys) - ZONE_PAD, self.__m_spread + ZONE_PAD,
                         -self.__m_lift + PILL_H)  # type: tuple
        self.__m_t0 = self.__m_motion.now()  # type: float
        self.__m_motion.kick()

    def _stopPhysics(self):
        """
        Freeze the pills where the bodies are.
        :return:
        """
        self.__m_liveTimer.stop()
        for i, b in enumerate(self.__m_bodies):
            if i < len(self.__m_pills):
                self.__m_pills[i]['pose'][0] = b.x
                self.__m_pills[i]['pose'][1] = b.y - b.h / 2.0
        self.__m_bodies = []  # type: list
        self.__m_drag = None  # type: dict | None

    def _frame(self, now, dt):
        """
        :param now: float | int
        :param dt: float | int
        :return: (bool) keep running while open (physics or drift).
        """
        if self.__m_bodies:
            stepWorld(self.__m_bodies, self.__m_zone, min(32.0, dt * 1000.0), now - self.__m_t0, self.__m_drift,
                      self.__m_drag['i'] if self.__m_drag and self.__m_drag.get('moved') else -1)
            for i, b in enumerate(self.__m_bodies):
                self.__m_pills[i]['pose'][0] = b.x
                self.__m_pills[i]['pose'][1] = b.y - b.h / 2.0
            return True
        return self.__m_open and not self.__m_physics and not self.__m_reduce

    def _pillAt(self, pos):
        """
        :param pos: QPointF
        :return: int
        """
        if not self.__m_open:
            return -1
        for i in reversed(range(len(self.__m_pills))):
            rect, rot, sc, o = self._pillRect(i)
            if o > 0.5 and rect.contains(pos):
                return i
        return -1

    def _setPillScale(self, i, value):
        """
        :param i: int
        :param value: float | int
        :return:
        """
        if 0 <= i < len(self.__m_pills):
            self.__m_pills[i]['scale'].tweenTo(value, self.__m_motion.now(), 0.16, self.__m_easeOut)
            self.__m_motion.kick()

    def _pick(self, i):
        """
        :param i: int
        :return:
        """
        pill = self.__m_pills[i]  # type: dict
        self.itemSelected.emit(pill['value'], i)
        pill['pop'].keyframesTo([1.0, 1.1, 1.0], self.__m_motion.now(), 0.32, self.__m_easeOut, times=[0.0, 0.3, 1.0])
        self.__m_motion.kick()
        if self.__m_closeOnSelect:
            self._setOpen(False)

    def _hoverZone(self, pos):
        """
        :param pos: QPointF
        :return: (bool) inside the folder, or inside the items area while open.
        """
        f = self._folderRect()  # type: QRectF
        if f.adjusted(0, -TAB, 0, 0).contains(pos):
            return True
        if self.__m_open:
            a = self._anchor()  # type: QPointF
            top = self.__m_lift + 120.0 + max(0, len(self.__m_pills) - 1) * ROW  # type: float
            return QRectF(a.x() - self.__m_spread - 100, a.y() - top, 2 * self.__m_spread + 200, top + TAB).contains(pos)
        return False

    # ---------- Public API ----------
    def isOpen(self):
        """
        :return: bool
        """
        return self.__m_open

    @pyqtSlot(bool)
    def setOpen(self, value):
        """
        :param value: bool
        :return:
        """
        self._setOpen(bool(value))

    # ---------- Qt overrides ----------
    def sizeHint(self):
        """
        :return: QSize
        """
        rows = 1 + max(0, len(self.__m_pills) - 1) // 2  # type: int
        above = self.__m_lift + rows * ROW + 60  # type: float
        return QSize(int(max(self.__m_width, 2 * self.__m_spread + 60)), int(above + TAB + self.__m_height + 8))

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
        super(FolderFloatWidget, self).changeEvent(event)
        if event.type() == QEvent.FontChange:
            self._itemsChanged()

    def mouseMoveEvent(self, e):
        """
        :param e: QMouseEvent
        :return:
        """
        pos = e.localPos()  # type: QPointF
        d = self.__m_drag  # type: dict | None
        if d is not None:
            if not d['moved'] and hypot(pos.x() - d['sx'], pos.y() - d['sy']) >= DRAG_MIN:
                d['moved'] = True
                self.setCursor(Qt.ClosedHandCursor)
            if d['moved'] and self.__m_bodies:
                b = self.__m_bodies[d['i']]  # type: PillBody
                a = self._anchor()  # type: QPointF
                left, top, right, bottom = self.__m_zone
                x = min(right - b.w / 2, max(left + b.w / 2, pos.x() - a.x() + d['dx']))  # type: float
                y = min(bottom - b.h / 2, max(top + b.h / 2, pos.y() - a.y() + d['dy']))  # type: float
                b.vx, b.vy = (x - b.x) * 0.6, (y - b.y) * 0.6
                b.x, b.y = x, y
            return
        if self.__m_trigger == FolderFloatWidget.Hover:
            inside = self._hoverZone(pos)  # type: bool
            if inside != self.__m_open:
                self._setOpen(inside)
        hit = self._pillAt(pos)  # type: int
        if hit != self.__m_hover:
            self._setPillScale(self.__m_hover, 1.0)
            self.__m_hover = hit  # type: int
            self._setPillScale(hit, 1.05)
        onFront = self._folderRect().adjusted(0, self.__m_height * 0.24, 0, 0).contains(pos)  # type: bool
        if hit >= 0:
            self.setCursor(Qt.OpenHandCursor if self.__m_bodies else Qt.PointingHandCursor)
        else:
            self.setCursor(Qt.PointingHandCursor if onFront else Qt.ArrowCursor)
        super(FolderFloatWidget, self).mouseMoveEvent(e)

    def leaveEvent(self, e):
        """
        :param e: QEvent
        :return:
        """
        if self.__m_trigger == FolderFloatWidget.Hover and self.__m_drag is None:
            self._setOpen(False)
        self._setPillScale(self.__m_hover, 1.0)
        self.__m_hover = -1  # type: int
        super(FolderFloatWidget, self).leaveEvent(e)

    def mousePressEvent(self, e):
        """
        :param e: QMouseEvent
        :return:
        """
        if e.button() != Qt.LeftButton:
            super(FolderFloatWidget, self).mousePressEvent(e)
            return
        pos = e.localPos()  # type: QPointF
        i = self._pillAt(pos)  # type: int
        if i >= 0:
            self.__m_down = i  # type: int
            self._setPillScale(i, 0.97)
            if self.__m_bodies:
                b = self.__m_bodies[i]  # type: PillBody
                a = self._anchor()  # type: QPointF
                self.__m_drag = dict(i=i, dx=b.x - (pos.x() - a.x()), dy=b.y - (pos.y() - a.y()), sx=pos.x(), sy=pos.y(),
                                     moved=False)
            e.accept()
            return
        if self._folderRect().adjusted(0, self.__m_height * 0.24, 0, 0).contains(pos):
            self.setFocus(Qt.MouseFocusReason)
            self._setOpen(not self.__m_open)
            e.accept()
            return
        super(FolderFloatWidget, self).mousePressEvent(e)

    def mouseReleaseEvent(self, e):
        """
        :param e: QMouseEvent
        :return:
        """
        if e.button() != Qt.LeftButton or self.__m_down < 0:
            super(FolderFloatWidget, self).mouseReleaseEvent(e)
            return
        i = self.__m_down  # type: int
        self.__m_down = -1  # type: int
        d = self.__m_drag  # type: dict | None
        self.__m_drag = None  # type: dict | None
        self._setPillScale(i, 1.05 if self._pillAt(e.localPos()) == i else 1.0)
        if d is None or not d['moved']:
            if self._pillAt(e.localPos()) == i:
                self._pick(i)
        elif self.__m_trigger == FolderFloatWidget.Hover and not self._hoverZone(e.localPos()):
            self._setOpen(False)
        e.accept()

    def keyPressEvent(self, e):
        """
        :param e: QKeyEvent
        :return:
        """
        if e.key() == Qt.Key_Escape and self.__m_open:
            self._setOpen(False)
            e.accept()
            return
        if e.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
            self._setOpen(not self.__m_open)
            e.accept()
            return
        super(FolderFloatWidget, self).keyPressEvent(e)

    # ---------- Painting ----------
    def _panelImage(self, w, h, paint):
        """
        :param w: float | int
        :param h: float | int
        :param paint: callable(painter)
        :return: QImage
        """
        dpr = self.devicePixelRatioF()  # type: float
        img = QImage(int(w * dpr) + 1, int(h * dpr) + 1, QImage.Format_ARGB32_Premultiplied)  # type: QImage
        img.setDevicePixelRatio(dpr)
        img.fill(Qt.transparent)
        p = QPainter(img)  # type: QPainter
        p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing, True)
        paint(p)
        p.end()
        return img

    def _drawProjected(self, p, img, rect, quad):
        """
        :param p: QPainter
        :param img: QImage
        :param rect: (QRectF) source rect in widget coordinates (image covers it).
        :param quad: QPolygonF
        :return:
        """
        src = QPolygonF([rect.topLeft(), rect.topRight(), rect.bottomRight(), rect.bottomLeft()])  # type: QPolygonF
        t = QTransform()  # type: QTransform
        if QTransform.quadToQuad(src, quad, t):
            p.save()
            p.setTransform(t, True)
            p.drawImage(QRectF(rect.left(), rect.top(), rect.width(), rect.height()), img)
            p.restore()

    def paintEvent(self, event):
        """
        :param event: QPaintEvent
        :return:
        """
        p = QPainter(self)  # type: QPainter
        p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing | QPainter.SmoothPixmapTransform, True)
        f = self._folderRect()  # type: QRectF
        w, h, r = f.width(), f.height(), float(self.__m_radius)
        # Back (with tab), tilted 8 deg away.
        full = QRectF(f.left(), f.top() - TAB, w, h + TAB)  # type: QRectF

        def back(pp):
            """
            :param pp: QPainter
            :return:
            """
            path = QPainterPath()  # type: QPainterPath
            path.addRoundedRect(QRectF(0, TAB, w, h), r, r)
            tab = QPainterPath()  # type: QPainterPath
            tab.addRoundedRect(QRectF(0, 0, w * 0.42, TAB + r * 2), r, r)
            pp.fillPath(path.united(tab), self.__m_folderColor)

        self._drawProjected(p, self._panelImage(w, h + TAB, back), full, projectX(full, 8.0))
        # Paper.
        po = clamp01(self.__m_paperO.get())  # type: float
        if po > 0.0:
            dy = 0.0 if self.__m_reduce else (1.0 - self.__m_paperY.get()) * 10.0  # type: float
            paper = QPainterPath()  # type: QPainterPath
            paper.addRoundedRect(QRectF(f.left() + w * 0.08, f.top() + h * 0.1 + dy, w * 0.84, h * 0.5), 6, 6)
            p.save()
            p.setOpacity(po)
            p.fillPath(paper, self.__m_paperColor)
            p.restore()
        # Items (between the paper and the front flap).
        font = self._font()  # type: QFont
        p.setFont(font)
        for i in range(len(self.__m_pills)):
            rect, rot, sc, o = self._pillRect(i)
            if o <= 0.0:
                continue
            p.save()
            p.setOpacity(o)
            c = rect.center()  # type: QPointF
            p.translate(c)
            p.rotate(rot)
            p.scale(sc, sc)
            p.translate(-c)
            for k, a in ((6.0, 0.05), (3.0, 0.05), (1.0, 0.06)):
                sh = QPainterPath()  # type: QPainterPath
                sh.addRoundedRect(rect.adjusted(-k * 0.5, 4 - k * 0.3, k * 0.5, 4 + k * 0.6), 17 + k, 17 + k)
                p.fillPath(sh, QColor(0, 0, 0, int(255 * a)))
            path = QPainterPath()  # type: QPainterPath
            path.addRoundedRect(rect, PILL_H / 2.0, PILL_H / 2.0)
            p.fillPath(path, self.__m_itemColor)
            p.setPen(self.__m_itemTextColor)
            p.drawText(rect, Qt.AlignCenter, self.__m_pills[i]['label'])
            p.restore()
        # Front flap (76 % high), hinged at the bottom.
        fr = QRectF(f.left(), f.bottom() - h * 0.76, w, h * 0.76)  # type: QRectF
        angle = self.__m_restAngle if self.__m_reduce else \
            lerp(self.__m_restAngle, self.__m_flapAngle, self.__m_flap.get())  # type: float
        sub = self._sub()  # type: str

        def front(pp):
            """
            :param pp: QPainter
            :return:
            """
            rr = QRectF(0, 0, fr.width(), fr.height())  # type: QRectF
            path = QPainterPath()  # type: QPainterPath
            path.addRoundedRect(rr, r, r)
            g = QLinearGradient(0, 0, 0, rr.height())  # type: QLinearGradient
            g.setColorAt(0.0, mixColor(self.__m_frontColor, QColor('#ffffff'), 0.92))
            g.setColorAt(0.6, self.__m_frontColor)
            g.setColorAt(1.0, self.__m_frontColor)
            pp.fillPath(path, g)
            pp.setPen(self.__m_labelColor)
            lf = pxFont(self, 13, QFont.Weight(500))  # type: QFont
            sf = pxFont(self, 11, QFont.Weight(500))  # type: QFont
            pp.setFont(sf)
            pp.setOpacity(0.55)
            pp.drawText(QRectF(16, 0, rr.width() - 32, rr.height() - 14), Qt.AlignLeft | Qt.AlignBottom, sub)
            pp.setOpacity(1.0)
            pp.setFont(lf)
            pp.drawText(QRectF(16, 0, rr.width() - 32, rr.height() - 14 - 11 - 5), Qt.AlignLeft | Qt.AlignBottom,
                        self.__m_label)

        quad = projectX(fr, -angle)  # type: QPolygonF
        shadow = QPainterPath()  # type: QPainterPath
        shadow.addPolygon(quad)
        for k in range(4):
            p.fillPath(shadow.translated(0, -4 - k * 2.5), QColor(0, 0, 0, 14))
        self._drawProjected(p, self._panelImage(fr.width(), fr.height(), front), fr, quad)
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
        items = list(items) if items is not None else []  # type: list
        self.__m_items = items  # type: list
        self._itemsChanged()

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

    def getSublabel(self):
        """
        :return: str | unicode | QString
        """
        return self.__m_sublabel

    @pyqtSlot('QString')
    @pyqtSlot(str)
    def setSublabel(self, sublabel):
        """
        :param sublabel: str | unicode | QString
        :return:
        """
        sublabel = '' if sublabel is None else u'{}'.format(sublabel)  # type: str
        if sublabel == self.__m_sublabel:
            return
        self.__m_sublabel = sublabel  # type: str
        self.update()

    def getTrigger(self):
        """
        :return: FolderFloatWidget.Trigger
        """
        return self.__m_trigger

    @pyqtSlot(Trigger)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setTrigger(self, trigger):
        """
        :param trigger: Trigger | int | str
        :return:
        """
        trigger = self._toTrigger(trigger)  # type: Trigger
        if trigger == self.__m_trigger:
            return
        self.__m_trigger = trigger  # type: Trigger
        self.update()

    def isCloseOnSelect(self):
        """
        :return: bool
        """
        return self.__m_closeOnSelect

    @pyqtSlot(bool)
    @pyqtSlot(int)
    def setCloseOnSelect(self, closeOnSelect):
        """
        :param closeOnSelect: bool
        :return:
        """
        closeOnSelect = bool(closeOnSelect)  # type: bool
        if closeOnSelect == self.__m_closeOnSelect:
            return
        self.__m_closeOnSelect = closeOnSelect  # type: bool
        self.update()

    def isPhysics(self):
        """
        :return: bool
        """
        return self.__m_physics

    @pyqtSlot(bool)
    @pyqtSlot(int)
    def setPhysics(self, physics):
        """
        :param physics: bool
        :return:
        """
        physics = bool(physics)  # type: bool
        if physics == self.__m_physics:
            return
        self.__m_physics = physics  # type: bool
        self._physicsChanged()

    def getDrift(self):
        """
        :return: float | int
        """
        return self.__m_drift

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setDrift(self, drift):
        """
        :param drift: float | int
        :return:
        """
        drift = float(drift)  # type: float
        if drift == self.__m_drift:
            return
        self.__m_drift = drift  # type: float
        self.update()

    def getFolderColor(self):
        """
        :return: QColor
        """
        return self.__m_folderColor

    @pyqtSlot(QColor)
    @pyqtSlot(Qt.GlobalColor)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setFolderColor(self, folderColor):
        """
        :param folderColor: QColor | Qt.GlobalColor | int | str | QString
        :return:
        """
        folderColor = folderColor if isinstance(folderColor, QColor) else QColor(folderColor)  # type: QColor
        if folderColor == self.__m_folderColor:
            return
        self.__m_folderColor = folderColor  # type: QColor
        self.update()

    def getFrontColor(self):
        """
        :return: QColor
        """
        return self.__m_frontColor

    @pyqtSlot(QColor)
    @pyqtSlot(Qt.GlobalColor)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setFrontColor(self, frontColor):
        """
        :param frontColor: QColor | Qt.GlobalColor | int | str | QString
        :return:
        """
        frontColor = frontColor if isinstance(frontColor, QColor) else QColor(frontColor)  # type: QColor
        if frontColor == self.__m_frontColor:
            return
        self.__m_frontColor = frontColor  # type: QColor
        self.update()

    def getPaperColor(self):
        """
        :return: QColor
        """
        return self.__m_paperColor

    @pyqtSlot(QColor)
    @pyqtSlot(Qt.GlobalColor)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setPaperColor(self, paperColor):
        """
        :param paperColor: QColor | Qt.GlobalColor | int | str | QString
        :return:
        """
        paperColor = paperColor if isinstance(paperColor, QColor) else QColor(paperColor)  # type: QColor
        if paperColor == self.__m_paperColor:
            return
        self.__m_paperColor = paperColor  # type: QColor
        self.update()

    def getItemColor(self):
        """
        :return: QColor
        """
        return self.__m_itemColor

    @pyqtSlot(QColor)
    @pyqtSlot(Qt.GlobalColor)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setItemColor(self, itemColor):
        """
        :param itemColor: QColor | Qt.GlobalColor | int | str | QString
        :return:
        """
        itemColor = itemColor if isinstance(itemColor, QColor) else QColor(itemColor)  # type: QColor
        if itemColor == self.__m_itemColor:
            return
        self.__m_itemColor = itemColor  # type: QColor
        self.update()

    def getItemTextColor(self):
        """
        :return: QColor
        """
        return self.__m_itemTextColor

    @pyqtSlot(QColor)
    @pyqtSlot(Qt.GlobalColor)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setItemTextColor(self, itemTextColor):
        """
        :param itemTextColor: QColor | Qt.GlobalColor | int | str | QString
        :return:
        """
        itemTextColor = itemTextColor if isinstance(itemTextColor, QColor) else QColor(itemTextColor)  # type: QColor
        if itemTextColor == self.__m_itemTextColor:
            return
        self.__m_itemTextColor = itemTextColor  # type: QColor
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

    def getFolderWidth(self):
        """
        :return: int
        """
        return self.__m_width

    @pyqtSlot(int)
    def setFolderWidth(self, width):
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

    def getFolderHeight(self):
        """
        :return: int
        """
        return self.__m_height

    @pyqtSlot(int)
    def setFolderHeight(self, height):
        """
        :param height: int
        :return:
        """
        height = max(40, int(height))  # type: int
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

    def getSpread(self):
        """
        :return: float | int
        """
        return self.__m_spread

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setSpread(self, spread):
        """
        :param spread: float | int
        :return:
        """
        spread = max(40.0, float(spread))  # type: float
        if spread == self.__m_spread:
            return
        self.__m_spread = spread  # type: float
        self._itemsChanged()

    def getLift(self):
        """
        :return: float | int
        """
        return self.__m_lift

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setLift(self, lift):
        """
        :param lift: float | int
        :return:
        """
        lift = float(lift)  # type: float
        if lift == self.__m_lift:
            return
        self.__m_lift = lift  # type: float
        self._itemsChanged()

    def getTilt(self):
        """
        :return: float | int
        """
        return self.__m_tilt

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setTilt(self, tilt):
        """
        :param tilt: float | int
        :return:
        """
        tilt = float(tilt)  # type: float
        if tilt == self.__m_tilt:
            return
        self.__m_tilt = tilt  # type: float
        self._itemsChanged()

    def getFlapAngle(self):
        """
        :return: float | int
        """
        return self.__m_flapAngle

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setFlapAngle(self, flapAngle):
        """
        :param flapAngle: float | int
        :return:
        """
        flapAngle = float(flapAngle)  # type: float
        if flapAngle == self.__m_flapAngle:
            return
        self.__m_flapAngle = flapAngle  # type: float
        self.update()

    def getRestAngle(self):
        """
        :return: float | int
        """
        return self.__m_restAngle

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setRestAngle(self, restAngle):
        """
        :param restAngle: float | int
        :return:
        """
        restAngle = float(restAngle)  # type: float
        if restAngle == self.__m_restAngle:
            return
        self.__m_restAngle = restAngle  # type: float
        self.update()

    def getOpenDuration(self):
        """
        :return: int
        """
        return self.__m_openDuration

    @pyqtSlot(int)
    def setOpenDuration(self, openDuration):
        """
        :param openDuration: int
        :return:
        """
        openDuration = max(1, int(openDuration))  # type: int
        if openDuration == self.__m_openDuration:
            return
        self.__m_openDuration = openDuration  # type: int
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

    # ---------- Properties ----------
    Q_ENUMS(Trigger)
    items = pyqtProperty('QVariant', fget=getItems, fset=setItems)  # type: pyqtProperty
    label = pyqtProperty('QString', fget=getLabel, fset=setLabel)  # type: pyqtProperty
    sublabel = pyqtProperty('QString', fget=getSublabel, fset=setSublabel)  # type: pyqtProperty
    trigger = pyqtProperty(Trigger, fget=getTrigger, fset=setTrigger)  # type: pyqtProperty
    closeOnSelect = pyqtProperty(bool, fget=isCloseOnSelect, fset=setCloseOnSelect)  # type: pyqtProperty
    physics = pyqtProperty(bool, fget=isPhysics, fset=setPhysics)  # type: pyqtProperty
    drift = pyqtProperty(float, fget=getDrift, fset=setDrift)  # type: pyqtProperty
    folderColor = pyqtProperty(QColor, fget=getFolderColor, fset=setFolderColor)  # type: pyqtProperty
    frontColor = pyqtProperty(QColor, fget=getFrontColor, fset=setFrontColor)  # type: pyqtProperty
    paperColor = pyqtProperty(QColor, fget=getPaperColor, fset=setPaperColor)  # type: pyqtProperty
    itemColor = pyqtProperty(QColor, fget=getItemColor, fset=setItemColor)  # type: pyqtProperty
    itemTextColor = pyqtProperty(QColor, fget=getItemTextColor, fset=setItemTextColor)  # type: pyqtProperty
    labelColor = pyqtProperty(QColor, fget=getLabelColor, fset=setLabelColor)  # type: pyqtProperty
    folderWidth = pyqtProperty(int, fget=getFolderWidth, fset=setFolderWidth)  # type: pyqtProperty
    folderHeight = pyqtProperty(int, fget=getFolderHeight, fset=setFolderHeight)  # type: pyqtProperty
    radius = pyqtProperty(int, fget=getRadius, fset=setRadius)  # type: pyqtProperty
    spread = pyqtProperty(float, fget=getSpread, fset=setSpread)  # type: pyqtProperty
    lift = pyqtProperty(float, fget=getLift, fset=setLift)  # type: pyqtProperty
    tilt = pyqtProperty(float, fget=getTilt, fset=setTilt)  # type: pyqtProperty
    flapAngle = pyqtProperty(float, fget=getFlapAngle, fset=setFlapAngle)  # type: pyqtProperty
    restAngle = pyqtProperty(float, fget=getRestAngle, fset=setRestAngle)  # type: pyqtProperty
    openDuration = pyqtProperty(int, fget=getOpenDuration, fset=setOpenDuration)  # type: pyqtProperty
    stagger = pyqtProperty(int, fget=getStagger, fset=setStagger)  # type: pyqtProperty
    bounce = pyqtProperty(float, fget=getBounce, fset=setBounce)  # type: pyqtProperty
    open = pyqtProperty(bool, fget=isOpen, fset=setOpen)  # type: pyqtProperty
