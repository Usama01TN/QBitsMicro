# -*- coding: utf-8 -*-
"""
TimeWheelWidget: Time picker with inertial hour, minute and period wheels and spring settling.
Ported from React Bits "Micro" by David Haz.
"""
from ManyQt.QtCore import Qt, QRectF, QSize, QEvent, pyqtSignal, pyqtProperty, QTimer, \
    QElapsedTimer
from ManyQt.QtGui import QPainter, QColor, QPen, QFont, QFontMetricsF
from ManyQt.QtWidgets import QWidget
from math import sqrt, exp, floor
from os import environ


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


class TimeWheelWidget(QWidget):
    """
    Time picker with inertial hour, minute and period wheels and spring settling.
    """

    valueChanged = pyqtSignal(str)  # type: pyqtSignal

    def __init__(self, *args, **kwargs):
        """
        :param valueChanged: callable | None (alias: onChange)
        :param value: str
        :param format: str
        :param minuteStep: int
        :param rowHeight: int
        :param visibleRows: int
        :param fontSize: int
        :param inertia: float
        :param settle: float
        :param surfaceColor: QColor
        :param selectionColor: QColor
        :param inkColor: QColor
        :param ariaLabel: str
        :param disabled: bool
        :param args: any
        :param kwargs: any
        """
        value = kwargs.pop('value', kwargs.pop('defaultValue', '09:41'))  # type: str
        timeFormat = kwargs.pop('format', kwargs.pop('timeFormat', '12h'))  # type: str
        minuteStep = kwargs.pop('minuteStep', 1)  # type: int
        rowHeight = kwargs.pop('rowHeight', 40)  # type: int
        visibleRows = kwargs.pop('visibleRows', 5)  # type: int
        fontSize = kwargs.pop('fontSize', 22)  # type: int
        inertia = kwargs.pop('inertia', 0.15)  # type: float
        settle = kwargs.pop('settle', 0.32)  # type: float
        surfaceColor = kwargs.pop('surfaceColor', '#171719')  # type: QColor
        selectionColor = kwargs.pop('selectionColor', '#2b2b2e')  # type: QColor
        inkColor = kwargs.pop('inkColor', '#fafafa')  # type: QColor
        disabled = kwargs.pop('disabled', False)  # type: bool
        ariaLabel = kwargs.pop('ariaLabel', 'Time')  # type: str
        valueChanged = kwargs.pop('valueChanged', kwargs.pop('onChange', None))
        super(TimeWheelWidget, self).__init__(*args, **kwargs)
        self.__m_value = value  # type: str
        self.__m_timeFormat = timeFormat  # type: str
        self.__m_minuteStep = clamp(int(minuteStep), 1, 59)  # type: int
        self.__m_rowHeight = clamp(int(rowHeight), 28, 72)  # type: int
        self.__m_visibleRows = max(1, int(visibleRows))  # type: int
        self.__m_fontSize = max(1, int(fontSize))  # type: int
        self.__m_inertia = max(0, float(inertia))  # type: float
        self.__m_settle = max(0, float(settle))  # type: float
        self.__m_surfaceColor = QColor(surfaceColor)  # type: QColor
        self.__m_selectionColor = QColor(selectionColor)  # type: QColor
        self.__m_inkColor = QColor(inkColor)  # type: QColor
        self.__m_ariaLabel = ariaLabel  # type: str
        self.__m_reduced = prefersReducedMotionEnv()  # type: bool
        self.__m_clock = MotionClock(self)  # type: MotionClock
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMouseTracking(True)
        self.setAccessibleName(self.__m_ariaLabel or 'TimeWheel')
        self.__m_column = 0
        self.__m_wheels = [self.__m_clock.add(MotionValue()) for i in range(3)]
        self.__m_drag = None
        self.__m_delta = 0
        self.__m_wheelAt = 0.0
        self._changed('init')
        self.setCursor(Qt.OpenHandCursor)
        self.setDisabled(disabled)
        if callable(valueChanged):
            self.valueChanged.connect(valueChanged)

    def _changed(self, option):
        if option == 'ariaLabel':
            self.setAccessibleName(self.__m_ariaLabel)
        if option not in ('value', 'minuteStep', 'timeFormat', 'init'):
            return
        try:
            h, m = [int(i) for i in self.__m_value.split(':')]
        except (ValueError, AttributeError):
            h, m = 0, 0
        step = self.__m_minuteStep
        h = clamp(h, 0, 23)
        m = clamp(int(floor(m / float(step) + 0.5)), 0, 59 // step)
        self.__m_value = '%02d:%02d' % (h, m * step)
        twelve = self.__m_timeFormat == '12h'
        self.__m_counts = [12 if twelve else 24, 59 // step + 1] + ([2] if twelve else [])
        self.__m_indices = [h % self.__m_counts[0], m, h // 12]
        self.__m_column = min(self.__m_column, len(self.__m_counts) - 1)
        self.__m_drag = None
        for i, count in enumerate(self.__m_counts):
            wheel = self.__m_wheels[i]
            target = self.__m_indices[i]
            if option == 'init':
                wheel.jump(target)
                continue
            if i != 2:
                target += round((wheel.get() - target) / count) * count
            self._animate(wheel, target, self.__m_settle, 0.14)

    def sizeHint(self):
        return QSize(252 if len(self.__m_counts) == 3 else 188, self.__m_rowHeight * self.__m_visibleRows + 12)

    def changeEvent(self, e):
        if e.type() == QEvent.EnabledChange and not self.isEnabled():
            self.setCursor(Qt.OpenHandCursor)
            self._changed('value')
        super(TimeWheelWidget, self).changeEvent(e)

    def _column(self, x):
        count = len(self.__m_counts)
        return clamp(int((x - 12) * count / max(1, self.width() - 24)), 0, count - 1)

    def _choose(self, position):
        i = self.__m_column
        count = self.__m_counts[i]
        n = int(floor(position + 0.5))
        indices = self.__m_indices[:]
        indices[i] = clamp(n, 0, 1) if i == 2 else n % count
        h = indices[0] + (12 * indices[2] if len(self.__m_counts) == 3 else 0)
        old = self.__m_value
        self.setValue('%02d:%02d' % (h, indices[1] * self.__m_minuteStep))
        if self.__m_value != old:
            self.valueChanged.emit(self.__m_value)

    def keyPressEvent(self, e):
        i = self.__m_column
        n = self.__m_indices[i]
        steps = {Qt.Key_Up: n - 1, Qt.Key_Down: n + 1, Qt.Key_PageUp: n - 5,
                 Qt.Key_PageDown: n + 5, Qt.Key_Home: 0, Qt.Key_End: self.__m_counts[i] - 1}
        if e.key() in (Qt.Key_Right, Qt.Key_Left):
            self.__m_column = (i + (1 if e.key() == Qt.Key_Right else -1)) % len(self.__m_counts)
            self.update()
        elif e.key() in steps:
            self._choose(steps[e.key()])
        else:
            super(TimeWheelWidget, self).keyPressEvent(e)

    def wheelEvent(self, e):
        if self.__m_drag or e.modifiers() & Qt.ControlModifier:
            e.ignore()
            return
        column = self._column(e.pos().x())
        now = self.__m_clock.now()
        if now - self.__m_wheelAt > 0.13 or column != self.__m_column:
            self.__m_delta = 0
        self.__m_wheelAt = now
        self.__m_column = column
        self.__m_delta -= e.angleDelta().y()
        if abs(self.__m_delta) >= 80:
            self._choose(self.__m_indices[self.__m_column] + (1 if self.__m_delta > 0 else -1))
            self.__m_delta = 0
        e.accept()

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.__m_column = self._column(e.x())
            wheel = self.__m_wheels[self.__m_column]
            wheel.stop()
            self.__m_drag = [e.y(), wheel.get(), self.__m_clock.now(), 0.0]
            self.setCursor(Qt.ClosedHandCursor)
            self.update()

    def mouseMoveEvent(self, e):
        if not self.__m_drag:
            return
        d = self.__m_drag
        now = self.__m_clock.now()
        wheel = self.__m_wheels[self.__m_column]
        n = d[1] + (d[0] - e.y()) / float(self.__m_rowHeight)
        if self.__m_column == 2:
            n = clamp(n, -0.2, 1.2)
        d[3] = (n - wheel.get()) / max(0.01, now - d[2])
        d[2] = now
        wheel.jump(n)
        self.update()

    def mouseReleaseEvent(self, e):
        d = self.__m_drag
        if not d or e.button() != Qt.LeftButton:
            return
        self.setCursor(Qt.OpenHandCursor)
        if abs(e.y() - d[0]) < 4:
            self._choose(d[1] + (e.y() - self.height() * 0.5) / self.__m_rowHeight)
        else:
            limit = min(7, self.__m_counts[self.__m_column] * 0.5 - 0.1)
            carry = 0 if self.__m_reduced or self.__m_clock.now() - d[2] > 0.085 else d[3] * self.__m_inertia
            self._choose(self.__m_wheels[self.__m_column].get() + clamp(carry, -limit, limit))

    def _paint(self, p, w, h):
        box(p, QRectF(0, 0, w, h), self.__m_surfaceColor, 24)
        row = self.__m_rowHeight
        box(p, QRectF(8, (h - row) / 2.0, w - 16, row), self.__m_selectionColor, 12)
        col = (w - 24.0) / len(self.__m_counts)
        ink = self.__m_inkColor
        caption(p, self, QRectF(col + 6, 0, 12, h), ':', withAlpha(ink, 0.65), self.__m_fontSize)
        for i, count in enumerate(self.__m_counts):
            pos = self.__m_wheels[i].get()
            x = 12 + i * col
            if self.hasFocus() and i == self.__m_column:
                box(p, QRectF(x, 6, col, h - 12), Qt.NoBrush, 14, withAlpha(ink, 0.3))
            half = self.__m_visibleRows // 2 + 1
            for tick in range(int(round(pos)) - half, int(round(pos)) + half + 1):
                if i == 2 and tick not in (0, 1):
                    continue
                n = tick % count
                if i == 2:
                    text = ('AM', 'PM')[n]
                elif i == 1:
                    text = '%02d' % (n * self.__m_minuteStep)
                else:
                    text = '%02d' % (12 if n == 0 and count == 12 else n)
                dist = (tick - pos) * row
                fade = clamp01(abs(dist) / max(1, h * 0.5))
                p.save()
                p.translate(x, h * 0.5 + dist)
                p.scale(1, 1 - 0.57 * fade ** 2)
                caption(p, self, QRectF(0, -row * 0.5, col, row), text, withAlpha(ink, (1 - fade) ** 1.6),
                        self.__m_fontSize)
                p.restore()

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

    def getValue(self):
        """
        :return: str
        """
        return self.__m_value

    def setValue(self, value):
        """
        :param value: str
        :return:
        """
        self.__m_value = value
        self._changed('value')
        self.updateGeometry()
        self.update()

    def getTimeFormat(self):
        """
        :return: str
        """
        return self.__m_timeFormat

    def setTimeFormat(self, timeFormat):
        """
        :param timeFormat: str
        :return:
        """
        self.__m_timeFormat = timeFormat
        self._changed('timeFormat')
        self.updateGeometry()
        self.update()

    def getMinuteStep(self):
        """
        :return: int
        """
        return self.__m_minuteStep

    def setMinuteStep(self, minuteStep):
        """
        :param minuteStep: int
        :return:
        """
        self.__m_minuteStep = clamp(int(minuteStep), 1, 59)
        self._changed('minuteStep')
        self.updateGeometry()
        self.update()

    def getRowHeight(self):
        """
        :return: int
        """
        return self.__m_rowHeight

    def setRowHeight(self, rowHeight):
        """
        :param rowHeight: int
        :return:
        """
        self.__m_rowHeight = clamp(int(rowHeight), 28, 72)
        self._changed('rowHeight')
        self.updateGeometry()
        self.update()

    def getVisibleRows(self):
        """
        :return: int
        """
        return self.__m_visibleRows

    def setVisibleRows(self, visibleRows):
        """
        :param visibleRows: int
        :return:
        """
        self.__m_visibleRows = max(1, int(visibleRows))
        self._changed('visibleRows')
        self.updateGeometry()
        self.update()

    def getFontSize(self):
        """
        :return: int
        """
        return self.__m_fontSize

    def setFontSize(self, fontSize):
        """
        :param fontSize: int
        :return:
        """
        self.__m_fontSize = max(1, int(fontSize))
        self._changed('fontSize')
        self.updateGeometry()
        self.update()

    def getInertia(self):
        """
        :return: float
        """
        return self.__m_inertia

    def setInertia(self, inertia):
        """
        :param inertia: float
        :return:
        """
        self.__m_inertia = max(0, float(inertia))
        self._changed('inertia')
        self.updateGeometry()
        self.update()

    def getSettle(self):
        """
        :return: float
        """
        return self.__m_settle

    def setSettle(self, settle):
        """
        :param settle: float
        :return:
        """
        self.__m_settle = max(0, float(settle))
        self._changed('settle')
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

    def getSelectionColor(self):
        """
        :return: QColor
        """
        return QColor(self.__m_selectionColor)

    def setSelectionColor(self, selectionColor):
        """
        :param selectionColor: QColor
        :return:
        """
        self.__m_selectionColor = QColor(selectionColor)
        self._changed('selectionColor')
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
    value = pyqtProperty('QString', fget=getValue, fset=setValue)  # type: pyqtProperty
    timeFormat = pyqtProperty('QString', fget=getTimeFormat, fset=setTimeFormat)  # type: pyqtProperty
    minuteStep = pyqtProperty(int, fget=getMinuteStep, fset=setMinuteStep)  # type: pyqtProperty
    rowHeight = pyqtProperty(int, fget=getRowHeight, fset=setRowHeight)  # type: pyqtProperty
    visibleRows = pyqtProperty(int, fget=getVisibleRows, fset=setVisibleRows)  # type: pyqtProperty
    fontSize = pyqtProperty(int, fget=getFontSize, fset=setFontSize)  # type: pyqtProperty
    inertia = pyqtProperty(float, fget=getInertia, fset=setInertia)  # type: pyqtProperty
    settle = pyqtProperty(float, fget=getSettle, fset=setSettle)  # type: pyqtProperty
    surfaceColor = pyqtProperty(QColor, fget=getSurfaceColor, fset=setSurfaceColor)  # type: pyqtProperty
    selectionColor = pyqtProperty(QColor, fget=getSelectionColor, fset=setSelectionColor)  # type: pyqtProperty
    inkColor = pyqtProperty(QColor, fget=getInkColor, fset=setInkColor)  # type: pyqtProperty
    disabled = pyqtProperty(bool, fget=isDisabled, fset=QWidget.setDisabled)  # type: pyqtProperty
    ariaLabel = pyqtProperty('QString', fget=getAriaLabel, fset=setAriaLabel)  # type: pyqtProperty
