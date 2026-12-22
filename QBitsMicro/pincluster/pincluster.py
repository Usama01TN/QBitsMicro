# -*- coding: utf-8 -*-
"""
PinClusterWidget: Map pins that spring out into a radial picker with a detail card.
Ported from React Bits "Micro" by David Haz.
"""
from ManyQt.QtCore import Qt, QRectF, QPointF, QSize, pyqtSignal, pyqtProperty, QTimer, \
    QElapsedTimer
from ManyQt.QtGui import QPainter, QColor, QPen, QPainterPath, QFont, QIcon, QFontMetricsF, QImage, QPixmap
from ManyQt.QtWidgets import QWidget
from math import sqrt, exp, cos, sin, pi, radians
from os import environ

SAMPLE = [
    {'id': 'cafe', 'title': 'Sunroom Coffee', 'detail': 'Café · 2 min walk', 'color': '#ff9c6a'},
    {'id': 'garden', 'title': 'Rose Garden', 'detail': 'Public garden · 4 min walk', 'color': '#77d5a5'},
    {'id': 'gallery', 'title': 'Northlight', 'detail': 'Photo gallery · 7 min walk', 'color': '#96c5ff'},
    {'id': 'dinner', 'title': 'Marlow', 'detail': 'Restaurant · 5 min walk', 'color': '#ff93ae'},
    {'id': 'books', 'title': 'Paper Street', 'detail': 'Bookshop · 3 min walk', 'color': '#ffcf69'},
]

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


def box(p, rect, color, radius=0, stroke=None, weight=1.0):
    p.setPen(QPen(stroke, weight) if stroke is not None else Qt.NoPen)
    p.setBrush(color)
    p.drawRoundedRect(rect, radius, radius)


def line(p, x1, y1, x2, y2, color, width=1.5):
    p.setPen(QPen(color, width, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.drawLine(QPointF(x1, y1), QPointF(x2, y2))


def caption(p, widget, rect, text, color, size=14, weight=57, align=Qt.AlignCenter):
    font = pxFont(widget, size, weight)
    p.setFont(font)
    p.setPen(color)
    if not align & Qt.TextWordWrap:
        text = QFontMetricsF(font).elidedText(text, Qt.ElideRight, max(0, int(rect.width())))
    p.drawText(rect, int(align), text)


class PinClusterWidget(QWidget):
    """
    Map pins that spring out into a radial picker with a detail card.
    """

    valueChanged = pyqtSignal(object)  # type: pyqtSignal
    openChanged = pyqtSignal(bool)  # type: pyqtSignal

    def __init__(self, *args, **kwargs):
        """
        :param valueChanged: callable | None (alias: onChange)
        :param openChanged: callable | None (alias: onOpenChange)
        :param pins: object
        :param children: object
        :param value: object
        :param open: bool
        :param radius: int
        :param pinSize: int
        :param rotation: int
        :param stagger: float
        :param bounce: float
        :param surfaceColor: QColor
        :param inkColor: QColor
        :param showLines: bool
        :param showDetails: bool
        :param ariaLabel: str
        :param disabled: bool
        :param args: any
        :param kwargs: any
        """
        pins = kwargs.pop('pins', SAMPLE)  # type: object
        content = kwargs.pop('children', kwargs.pop('content', None))  # type: object
        value = kwargs.pop('value', kwargs.pop('defaultValue', None))  # type: object
        open = kwargs.pop('open', kwargs.pop('defaultOpen', False))  # type: bool
        radius = kwargs.pop('radius', 74)  # type: int
        pinSize = kwargs.pop('pinSize', 38)  # type: int
        rotation = kwargs.pop('rotation', 0)  # type: int
        stagger = kwargs.pop('stagger', 0.024)  # type: float
        bounce = kwargs.pop('bounce', 0.2)  # type: float
        surfaceColor = kwargs.pop('surfaceColor', '#19191b')  # type: QColor
        inkColor = kwargs.pop('inkColor', '#fafafa')  # type: QColor
        showLines = kwargs.pop('showLines', True)  # type: bool
        showDetails = kwargs.pop('showDetails', True)  # type: bool
        disabled = kwargs.pop('disabled', False)  # type: bool
        ariaLabel = kwargs.pop('ariaLabel', 'Nearby places')  # type: str
        valueChanged = kwargs.pop('valueChanged', kwargs.pop('onChange', None))
        openChanged = kwargs.pop('openChanged', kwargs.pop('onOpenChange', None))
        super(PinClusterWidget, self).__init__(*args, **kwargs)
        self.__m_pins = list(pins)  # type: list
        self.__m_content = content  # type: object
        self.__m_value = value  # type: object
        self.__m_open = bool(open)  # type: bool
        self.__m_radius = max(0, int(radius))  # type: int
        self.__m_pinSize = max(1, int(pinSize))  # type: int
        self.__m_rotation = int(rotation)  # type: int
        self.__m_stagger = max(0, float(stagger))  # type: float
        self.__m_bounce = max(0, float(bounce))  # type: float
        self.__m_surfaceColor = QColor(surfaceColor)  # type: QColor
        self.__m_inkColor = QColor(inkColor)  # type: QColor
        self.__m_showLines = bool(showLines)  # type: bool
        self.__m_showDetails = bool(showDetails)  # type: bool
        self.__m_ariaLabel = ariaLabel  # type: str
        self.__m_reduced = prefersReducedMotionEnv()  # type: bool
        self.__m_clock = MotionClock(self)  # type: MotionClock
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMouseTracking(True)
        self.setAccessibleName(self.__m_ariaLabel or 'PinCluster')
        self.__m_page = 0
        self.__m_hover = -1
        self.__m_motion = [self.__m_clock.add(MotionValue(float(self.__m_open))) for i in range(7)]
        self.setCursor(Qt.PointingHandCursor)
        self.setDisabled(disabled)
        if callable(valueChanged):
            self.valueChanged.connect(valueChanged)
        if callable(openChanged):
            self.openChanged.connect(openChanged)

    def sizeHint(self):
        return QSize(354, 282)

    def _visible(self):
        start = self.__m_page * 7
        return self.__m_pins[start:start + 7]

    def _changed(self, option):
        self.setAccessibleName(self.__m_ariaLabel)
        if option == 'pins':
            self.__m_page = 0
        if option in ('pins', 'open', 'page'):
            self.__m_hover = -1
            for i, motion in enumerate(self.__m_motion):
                if option == 'page':
                    motion.jump(0)
                self._animate(motion, float(self.__m_open), 0.42, self.__m_bounce,
                              self.__m_stagger * i if self.__m_open else 0)

    def _shift(self, opened):
        if opened != self.__m_open and self.__m_pins:
            self.setOpen(opened)
            self.openChanged.emit(opened)

    def _turn(self, delta):
        if len(self.__m_pins) > 7:
            self.__m_page = (self.__m_page + delta) % ((len(self.__m_pins) + 6) // 7)
            self._changed('page')

    def _pick(self, i):
        self.setValue(self._visible()[i]['id'])
        self.__m_hover = i
        self.valueChanged.emit(self.__m_value)

    def _center(self):
        return QPointF(self.width() * 0.5, self.height() * 0.4)

    def _point(self, i):
        angle = radians(self.__m_rotation - 90) + i * pi * 2 / len(self._visible())
        radius = self.__m_radius * self.__m_motion[i].get()
        return self._center() + QPointF(cos(angle) * radius, sin(angle) * radius)

    def _hit(self, pos):
        if self.__m_open:
            for i in range(len(self._visible())):
                d = self._point(i) - QPointF(pos)
                if d.x() ** 2 + d.y() ** 2 <= (self.__m_pinSize * 0.55) ** 2:
                    return i
        return -1

    def mouseMoveEvent(self, e):
        self.__m_hover = self._hit(e.pos())
        self.update()

    def leaveEvent(self, e):
        self.__m_hover = -1
        self.update()

    def mousePressEvent(self, e):
        if e.button() != Qt.LeftButton:
            return
        i = self._hit(e.pos())
        d = QPointF(e.pos()) - self._center()
        if self.__m_open and len(self.__m_pins) > 7 and e.y() > self.height() - 54 and abs(d.x()) > 104:
            self._turn(1 if d.x() > 0 else -1)
        elif abs(d.x()) <= (23 if self.__m_open else 62) and abs(d.y()) <= 23:
            self._shift(not self.__m_open)
        elif i >= 0:
            self._pick(i)
        else:
            self._shift(False)

    def keyPressEvent(self, e):
        n = len(self._visible())
        i = self.__m_hover
        keys = {Qt.Key_Up: max(0, i) - 1, Qt.Key_Left: max(0, i) - 1, Qt.Key_Down: i + 1,
                Qt.Key_Right: i + 1, Qt.Key_Home: 0, Qt.Key_End: -1}
        if e.key() == Qt.Key_Escape:
            self._shift(False)
        elif e.key() in (Qt.Key_Space, Qt.Key_Return, Qt.Key_Enter):
            if self.__m_open and i >= 0:
                self._pick(i)
            else:
                self._shift(not self.__m_open)
        elif self.__m_open and n and e.key() in keys:
            self.__m_hover = keys[e.key()] % n
            self.update()
        elif self.__m_open and e.key() in (Qt.Key_PageDown, Qt.Key_PageUp):
            self._turn(1 if e.key() == Qt.Key_PageDown else -1)
        else:
            super(PinClusterWidget, self).keyPressEvent(e)

    def _map(self, p, w, h):
        r = QRectF(5, 5, w - 10, h - 10)
        path = QPainterPath()
        path.addRoundedRect(r, 19, 19)
        p.setClipPath(path)
        if callable(self.__m_content):
            self.__m_content(p, r)
        elif self.__m_content is not None:
            pix = QPixmap.fromImage(self.__m_content) if isinstance(self.__m_content, QImage) else QPixmap(self.__m_content)
            p.drawPixmap(r, pix, QRectF(pix.rect()))
        else:
            p.fillRect(r, QColor('#303139'))
            p.translate(w * 0.5, h * 0.5)
            p.rotate(-24)
            for x, y in [(-116, -60), (58, 60), (-58, 120)]:
                box(p, QRectF(x + 2, y + 2, 54, 55), QColor('#304a42'), 8)
            for i in range(-6, 7):
                line(p, i * 58, -300, i * 58, 300, QColor('#41414b'), 8 if i % 3 == 0 else 4)
                line(p, -300, i * 60, 300, i * 60, QColor('#41414b'), 6)
            line(p, -260, -195, 260, 85, QColor('#374e68'), 25)
            line(p, -245, 90, 260, -30, QColor('#585460'), 9)

    def _badge(self, p, pin, center, size):
        r = QRectF(0, 0, size, size)
        r.moveCenter(center)
        box(p, r, QColor(pin.get('color') or '#96c5ff'), size / 2, self.__m_surfaceColor, 2)
        if pin.get('icon'):
            QIcon(pin['icon']).paint(p, r.adjusted(7, 7, -7, -7).toRect())
        else:
            caption(p, self, r, pin['title'][:1], QColor('#171719'), size * 0.45, 75)

    def _paint(self, p, w, h):
        bg, ink = self.__m_surfaceColor, self.__m_inkColor
        box(p, QRectF(0, 0, w, h), bg, 24)
        p.save()
        self._map(p, w, h)
        p.restore()
        if not self.__m_pins:
            return
        center = self._center()
        x, y = center.x(), center.y()
        pins = self._visible()
        selected = next((i for i, pin in enumerate(pins) if pin['id'] == self.__m_value), -1)
        hot = self.__m_hover if self.__m_hover >= 0 else selected
        for i, pin in enumerate(pins):
            point = self._point(i)
            t = clamp01(self.__m_motion[i].get())
            if t <= 0:
                continue
            p.save()
            p.setOpacity(p.opacity() * t)
            if self.__m_showLines:
                line(p, x, y, point.x(), point.y(), bg, 2)
            self._badge(p, pin, point, self.__m_pinSize * (1.13 if hot == i else 1))
            if i == selected:
                r = QRectF(point.x() + 6, point.y() + 6, 17, 17)
                box(p, r, bg, 9)
                caption(p, self, r, u'✓', ink, 11)
            p.restore()
        if not self.__m_open:
            stack = sorted(self.__m_pins, key=lambda pin: pin['id'] != self.__m_value)[:3]
            half = 32 + len(stack) * 10
            box(p, QRectF(x - half, y - 23, half * 2, 46), bg, 23)
            for i, pin in enumerate(stack):
                self._badge(p, pin, QPointF(x - half + 24 + i * 21, y), 30)
            caption(p, self, QRectF(x + half - 38, y - 22, 32, 44), str(len(self.__m_pins)), ink)
            return
        r = QRectF(x - 22, y - 22, 44, 44)
        box(p, r, bg, 22)
        caption(p, self, r, u'×', ink, 24)
        if len(self.__m_pins) > 7:
            for dx, label in [(-136, u'‹'), (136, u'›')]:
                r = QRectF(x + dx - 18, h - 52, 36, 36)
                box(p, r, bg, 18)
                caption(p, self, r, label, ink, 22)
        if self.__m_showDetails and hot >= 0:
            box(p, QRectF(x - 105, h - 62, 210, 52), bg, 16)
            caption(p, self, QRectF(x - 100, h - 58, 200, 22), pins[hot]['title'], ink, 14, 63)
            caption(p, self, QRectF(x - 100, h - 36, 200, 20), pins[hot].get('detail', ''), withAlpha(ink, 0.64), 12)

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

    def getPins(self):
        """
        :return: object
        """
        return list(self.__m_pins)

    def setPins(self, pins):
        """
        :param pins: object
        :return:
        """
        self.__m_pins = list(pins)
        self._changed('pins')
        self.updateGeometry()
        self.update()

    def getContent(self):
        """
        :return: object
        """
        return self.__m_content

    def setContent(self, content):
        """
        :param content: object
        :return:
        """
        self.__m_content = content
        self._changed('content')
        self.updateGeometry()
        self.update()

    def getValue(self):
        """
        :return: object
        """
        return self.__m_value

    def setValue(self, value):
        """
        :param value: object
        :return:
        """
        self.__m_value = value
        self._changed('value')
        self.updateGeometry()
        self.update()

    def isOpen(self):
        """
        :return: bool
        """
        return self.__m_open

    def setOpen(self, open):
        """
        :param open: bool
        :return:
        """
        self.__m_open = bool(open)
        self._changed('open')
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
        self.__m_radius = max(0, int(radius))
        self._changed('radius')
        self.updateGeometry()
        self.update()

    def getPinSize(self):
        """
        :return: int
        """
        return self.__m_pinSize

    def setPinSize(self, pinSize):
        """
        :param pinSize: int
        :return:
        """
        self.__m_pinSize = max(1, int(pinSize))
        self._changed('pinSize')
        self.updateGeometry()
        self.update()

    def getRotation(self):
        """
        :return: int
        """
        return self.__m_rotation

    def setRotation(self, rotation):
        """
        :param rotation: int
        :return:
        """
        self.__m_rotation = int(rotation)
        self._changed('rotation')
        self.updateGeometry()
        self.update()

    def getStagger(self):
        """
        :return: float
        """
        return self.__m_stagger

    def setStagger(self, stagger):
        """
        :param stagger: float
        :return:
        """
        self.__m_stagger = max(0, float(stagger))
        self._changed('stagger')
        self.updateGeometry()
        self.update()

    def getBounce(self):
        """
        :return: float
        """
        return self.__m_bounce

    def setBounce(self, bounce):
        """
        :param bounce: float
        :return:
        """
        self.__m_bounce = max(0, float(bounce))
        self._changed('bounce')
        self.updateGeometry()
        self.update()

    def getSurfaceColor(self):
        """
        :return: QColor
        """
        return QColor(self.__m_surfaceColor)

    def setSurfaceColor(self, surfaceColor):
        """
        :param surfaceColor: QColor
        :return:
        """
        self.__m_surfaceColor = QColor(surfaceColor)
        self._changed('surfaceColor')
        self.updateGeometry()
        self.update()

    def getInkColor(self):
        """
        :return: QColor
        """
        return QColor(self.__m_inkColor)

    def setInkColor(self, inkColor):
        """
        :param inkColor: QColor
        :return:
        """
        self.__m_inkColor = QColor(inkColor)
        self._changed('inkColor')
        self.updateGeometry()
        self.update()

    def isShowLines(self):
        """
        :return: bool
        """
        return self.__m_showLines

    def setShowLines(self, showLines):
        """
        :param showLines: bool
        :return:
        """
        self.__m_showLines = bool(showLines)
        self._changed('showLines')
        self.updateGeometry()
        self.update()

    def isShowDetails(self):
        """
        :return: bool
        """
        return self.__m_showDetails

    def setShowDetails(self, showDetails):
        """
        :param showDetails: bool
        :return:
        """
        self.__m_showDetails = bool(showDetails)
        self._changed('showDetails')
        self.updateGeometry()
        self.update()

    def getAriaLabel(self):
        """
        :return: str
        """
        return self.__m_ariaLabel

    def setAriaLabel(self, ariaLabel):
        """
        :param ariaLabel: str
        :return:
        """
        self.__m_ariaLabel = ariaLabel
        self._changed('ariaLabel')
        self.updateGeometry()
        self.update()

    def isDisabled(self):
        """
        :return: bool
        """
        return not self.isEnabled()

    # ---------- Properties ----------
    pins = pyqtProperty('QVariant', fget=getPins, fset=setPins)  # type: pyqtProperty
    content = pyqtProperty('QVariant', fget=getContent, fset=setContent)  # type: pyqtProperty
    value = pyqtProperty('QVariant', fget=getValue, fset=setValue)  # type: pyqtProperty
    open = pyqtProperty(bool, fget=isOpen, fset=setOpen)  # type: pyqtProperty
    radius = pyqtProperty(int, fget=getRadius, fset=setRadius)  # type: pyqtProperty
    pinSize = pyqtProperty(int, fget=getPinSize, fset=setPinSize)  # type: pyqtProperty
    rotation = pyqtProperty(int, fget=getRotation, fset=setRotation)  # type: pyqtProperty
    stagger = pyqtProperty(float, fget=getStagger, fset=setStagger)  # type: pyqtProperty
    bounce = pyqtProperty(float, fget=getBounce, fset=setBounce)  # type: pyqtProperty
    surfaceColor = pyqtProperty(QColor, fget=getSurfaceColor, fset=setSurfaceColor)  # type: pyqtProperty
    inkColor = pyqtProperty(QColor, fget=getInkColor, fset=setInkColor)  # type: pyqtProperty
    showLines = pyqtProperty(bool, fget=isShowLines, fset=setShowLines)  # type: pyqtProperty
    showDetails = pyqtProperty(bool, fget=isShowDetails, fset=setShowDetails)  # type: pyqtProperty
    disabled = pyqtProperty(bool, fget=isDisabled, fset=QWidget.setDisabled)  # type: pyqtProperty
    ariaLabel = pyqtProperty('QString', fget=getAriaLabel, fset=setAriaLabel)  # type: pyqtProperty
