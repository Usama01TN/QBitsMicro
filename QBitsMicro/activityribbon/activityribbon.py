# -*- coding: utf-8 -*-
"""
ActivityRibbonWidget: Scrubbable activity chart with a rolling readout, delta and time marker.
Ported from React Bits "Micro" by David Haz.
"""
from ManyQt.QtCore import Qt, QRectF, QPointF, QSize, pyqtSignal, pyqtProperty, QTimer, \
    QElapsedTimer
from ManyQt.QtGui import QPainter, QColor, QPen, QPainterPath, QFont, QFontMetricsF, QLinearGradient
from ManyQt.QtWidgets import QWidget
from math import sqrt, exp
from os import environ

SAMPLE = [dict(label='%02d:%02d' % (i // 2, (i % 2) * 30), value=n) for i, n in enumerate([
  1840, 2120, 2590, 2110, 2160, 1370, 1720, 3310, 3940, 3580, 3020, 3120, 2840, 3430, 4860, 4570, 5440, 6170, 5820,
  6530, 5860, 4720, 3910, 4370, 4140, 3810, 4990, 5560, 6120, 5880, 7130, 7590, 8240, 7530, 7660, 6630, 5260, 5050,
  4720, 4860, 5490, 5300, 6530, 6670, 6220, 5170, 5580, 5910
])]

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


class ActivityRibbonWidget(QWidget):
    """
    Scrubbable activity chart with a rolling readout, delta and time marker.
    """

    indexChanged = pyqtSignal(int, object)  # type: pyqtSignal

    def __init__(self, *args, **kwargs):
        """
        :param indexChanged: callable | None (alias: onIndexChange)
        :param data: object
        :param label: str
        :param unit: str
        :param index: int
        :param formatValue: object
        :param color: QColor
        :param width: int
        :param height: int
        :param strokeWidth: float
        :param rounded: bool
        :param showGrid: bool
        :param showDelta: bool
        :param showRange: bool
        :param disabled: bool
        :param args: any
        :param kwargs: any
        """
        data = kwargs.pop('data', SAMPLE)  # type: object
        label = kwargs.pop('label', 'Token usage')  # type: str
        unit = kwargs.pop('unit', 'tokens')  # type: str
        index = kwargs.pop('index', kwargs.pop('defaultIndex', len(data) - 1))  # type: int
        formatValue = kwargs.pop('formatValue', None)  # type: object
        color = kwargs.pop('color', '#9280ff')  # type: QColor
        panelWidth = kwargs.pop('width', kwargs.pop('panelWidth', 388))  # type: int
        trackHeight = kwargs.pop('height', kwargs.pop('trackHeight', 115))  # type: int
        strokeWidth = kwargs.pop('strokeWidth', 2.25)  # type: float
        rounded = kwargs.pop('rounded', True)  # type: bool
        showGrid = kwargs.pop('showGrid', True)  # type: bool
        showDelta = kwargs.pop('showDelta', True)  # type: bool
        showRange = kwargs.pop('showRange', True)  # type: bool
        disabled = kwargs.pop('disabled', False)  # type: bool
        indexChanged = kwargs.pop('indexChanged', kwargs.pop('onIndexChange', None))
        super(ActivityRibbonWidget, self).__init__(*args, **kwargs)
        self.__m_data = list(data)  # type: list
        self.__m_label = label  # type: str
        self.__m_unit = unit  # type: str
        self.__m_index = int(index)  # type: int
        self.__m_formatValue = formatValue  # type: object
        self.__m_color = QColor(color)  # type: QColor
        self.__m_panelWidth = max(1, int(panelWidth))  # type: int
        self.__m_trackHeight = max(1, int(trackHeight))  # type: int
        self.__m_strokeWidth = max(0, float(strokeWidth))  # type: float
        self.__m_rounded = bool(rounded)  # type: bool
        self.__m_showGrid = bool(showGrid)  # type: bool
        self.__m_showDelta = bool(showDelta)  # type: bool
        self.__m_showRange = bool(showRange)  # type: bool
        self.__m_reduced = prefersReducedMotionEnv()  # type: bool
        self.__m_clock = MotionClock(self)  # type: MotionClock
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMouseTracking(True)
        self.setAccessibleName(self.__m_label or 'ActivityRibbon')
        self.__m_cursor = self.__m_clock.add(MotionValue())
        self.__m_roll = self.__m_clock.add(MotionValue(1))
        self.__m_previous = 0
        self._changed('data')
        self.setCursor(Qt.CrossCursor)
        self.setDisabled(disabled)
        if callable(indexChanged):
            self.indexChanged.connect(indexChanged)

    def sizeHint(self):
        return QSize(self.__m_panelWidth, self.__m_trackHeight + (145 if self.__m_showRange else 117))

    def _changed(self, option):
        self.setAccessibleName(self.__m_label)
        if option in ('data', 'index'):
            self.__m_index = clamp(self.__m_index, 0, max(0, len(self.__m_data) - 1))
            if option == 'data':
                self.__m_cursor.jump(self.__m_index)
                self.__m_roll.jump(1)
            else:
                self._animate(self.__m_cursor, self.__m_index, 0.19)

    def _choose(self, index):
        if not self.__m_data:
            return
        index = clamp(index, 0, len(self.__m_data) - 1)
        if index != self.__m_index:
            self.__m_previous = self.__m_index
            self.__m_roll.jump(0)
            self._animate(self.__m_roll, 1, 0.25)
            self.setIndex(index)
            self.indexChanged.emit(index, self.__m_data[index])

    def mouseMoveEvent(self, e):
        if e.y() >= 88 or e.buttons() & Qt.LeftButton:
            self._choose(int(round((e.x() - 22.0) / max(1, self.width() - 44) * (len(self.__m_data) - 1))))

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.mouseMoveEvent(e)

    def keyPressEvent(self, e):
        i, n = self.__m_index, len(self.__m_data)
        page = max(1, n // 10)
        keys = {Qt.Key_Left: i - 1, Qt.Key_Right: i + 1, Qt.Key_Down: i - 1, Qt.Key_Up: i + 1,
                Qt.Key_Home: 0, Qt.Key_End: n - 1, Qt.Key_PageUp: i + page, Qt.Key_PageDown: i - page}
        if e.key() in keys:
            self._choose(keys[e.key()])
        else:
            super(ActivityRibbonWidget, self).keyPressEvent(e)

    def _format(self, value):
        return self.__m_formatValue(value) if callable(self.__m_formatValue) else '{:,}'.format(value)

    def _paint(self, p, w, h):
        data = self.__m_data
        if not data:
            return
        ink, muted, tint = QColor('#fafafa'), QColor('#a5a5af'), self.__m_color
        box(p, QRectF(0, 0, w, h), QColor('#19191b'), 24)
        i = self.__m_index
        left = Qt.AlignLeft | Qt.AlignVCenter
        caption(p, self, QRectF(22, 15, w - 44, 22), self.__m_label, muted, 13, 57, left)
        value = self._format(data[i]['value'])
        roll = self.__m_roll.get()
        travel = 38 if i > self.__m_previous else -38
        p.save()
        p.setClipRect(QRectF(22, 41, w - 44, 38))
        if roll < 1:
            old = self._format(data[self.__m_previous]['value'])
            caption(p, self, QRectF(22, 41 - roll * travel, w - 44, 38), old, ink, 29, 63, left)
        caption(p, self, QRectF(22, 41 + (1 - roll) * travel, w - 44, 38), value, ink, 29, 63, left)
        p.restore()
        x = 30 + textWidth(pxFont(self, 29, 63), value)
        caption(p, self, QRectF(x, 51, w - x - 90, 24), self.__m_unit, muted, 13, 50, left)
        if self.__m_showDelta and i and data[i - 1]['value'] > 0:
            delta = 100.0 * (data[i]['value'] / float(data[i - 1]['value']) - 1)
            c = QColor('#78dfbb' if delta >= 0 else '#fa979e')
            r = QRectF(w - 98, 46, 76, 28)
            box(p, r, withAlpha(c, 0.13), 14)
            caption(p, self, r, '%+.1f%%' % delta, c, 13)
        top = max(1, max(row['value'] for row in data)) * 1.08
        bottom = h - (44 if self.__m_showRange else 18)
        if self.__m_showGrid:
            for k in range(3):
                y = bottom - self.__m_trackHeight * k / 2.0
                line(p, 22, y, w - 22, y, withAlpha(ink, 0.10), 1)
        step = (w - 44.0) / max(1, len(data) - 1)
        pts = [QPointF(22 + j * step if len(data) > 1 else w * 0.5,
                       bottom - clamp01(d['value'] / top) * self.__m_trackHeight) for j, d in enumerate(data)]
        path = QPainterPath(pts[0])
        for a, b in zip(pts, pts[1:]):
            if self.__m_rounded:
                path.cubicTo(a.x() + step * 0.45, a.y(), b.x() - step * 0.45, b.y(), b.x(), b.y())
            else:
                path.lineTo(b)
        cursor = clamp(self.__m_cursor.get(), 0, len(pts) - 1)
        j = int(cursor)
        k = cursor - j
        pos = pts[j] * (1 - k) + pts[min(j + 1, len(pts) - 1)] * k
        fill = QPainterPath(path)
        fill.lineTo(w - 22, bottom)
        fill.lineTo(22, bottom)
        gradient = QLinearGradient(0, bottom - self.__m_trackHeight, 0, bottom)
        gradient.setColorAt(0, withAlpha(tint, 0.36))
        gradient.setColorAt(1, withAlpha(tint, 0))
        p.fillPath(fill, gradient)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(tint, self.__m_strokeWidth, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.drawPath(path)
        line(p, pos.x(), bottom - self.__m_trackHeight, pos.x(), bottom, withAlpha(ink, 0.5), 1)
        box(p, QRectF(pos.x() - 5, pos.y() - 5, 10, 10), tint, 5, ink, 2)
        if self.__m_showRange:
            x = clamp(pos.x(), 39, w - 39)
            for j in sorted(set([0, len(data) // 2, len(data) - 1])):
                tx = clamp(pts[j].x(), 39, w - 39)
                if abs(x - tx) > 62:
                    caption(p, self, QRectF(tx - 33, bottom + 7, 66, 24), data[j]['label'], muted, 12)
            r = QRectF(x - 31, bottom + 7, 62, 24)
            box(p, r, withAlpha(tint, 0.21), 9)
            caption(p, self, r, data[i]['label'], ink, 12)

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

    def getData(self):
        """
        :return: object
        """
        return list(self.__m_data)

    def setData(self, data):
        """
        :param data: object
        :return:
        """
        self.__m_data = list(data)
        self._changed('data')
        self.updateGeometry()
        self.update()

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

    def getUnit(self):
        """
        :return: str
        """
        return self.__m_unit

    def setUnit(self, unit):
        """
        :param unit: str
        :return:
        """
        self.__m_unit = unit
        self._changed('unit')
        self.updateGeometry()
        self.update()

    def getIndex(self):
        """
        :return: int
        """
        return self.__m_index

    def setIndex(self, index):
        """
        :param index: int
        :return:
        """
        self.__m_index = int(index)
        self._changed('index')
        self.updateGeometry()
        self.update()

    def getFormatValue(self):
        """
        :return: object
        """
        return self.__m_formatValue

    def setFormatValue(self, formatValue):
        """
        :param formatValue: object
        :return:
        """
        self.__m_formatValue = formatValue
        self._changed('formatValue')
        self.updateGeometry()
        self.update()

    def getColor(self):
        """
        :return: QColor
        """
        return QColor(self.__m_color)

    def setColor(self, color):
        """
        :param color: QColor
        :return:
        """
        self.__m_color = QColor(color)
        self._changed('color')
        self.updateGeometry()
        self.update()

    def getPanelWidth(self):
        """
        :return: int
        """
        return self.__m_panelWidth

    def setPanelWidth(self, panelWidth):
        """
        :param panelWidth: int
        :return:
        """
        self.__m_panelWidth = max(1, int(panelWidth))
        self._changed('panelWidth')
        self.updateGeometry()
        self.update()

    def getTrackHeight(self):
        """
        :return: int
        """
        return self.__m_trackHeight

    def setTrackHeight(self, trackHeight):
        """
        :param trackHeight: int
        :return:
        """
        self.__m_trackHeight = max(1, int(trackHeight))
        self._changed('trackHeight')
        self.updateGeometry()
        self.update()

    def getStrokeWidth(self):
        """
        :return: float
        """
        return self.__m_strokeWidth

    def setStrokeWidth(self, strokeWidth):
        """
        :param strokeWidth: float
        :return:
        """
        self.__m_strokeWidth = max(0, float(strokeWidth))
        self._changed('strokeWidth')
        self.updateGeometry()
        self.update()

    def isRounded(self):
        """
        :return: bool
        """
        return self.__m_rounded

    def setRounded(self, rounded):
        """
        :param rounded: bool
        :return:
        """
        self.__m_rounded = bool(rounded)
        self._changed('rounded')
        self.updateGeometry()
        self.update()

    def isShowGrid(self):
        """
        :return: bool
        """
        return self.__m_showGrid

    def setShowGrid(self, showGrid):
        """
        :param showGrid: bool
        :return:
        """
        self.__m_showGrid = bool(showGrid)
        self._changed('showGrid')
        self.updateGeometry()
        self.update()

    def isShowDelta(self):
        """
        :return: bool
        """
        return self.__m_showDelta

    def setShowDelta(self, showDelta):
        """
        :param showDelta: bool
        :return:
        """
        self.__m_showDelta = bool(showDelta)
        self._changed('showDelta')
        self.updateGeometry()
        self.update()

    def isShowRange(self):
        """
        :return: bool
        """
        return self.__m_showRange

    def setShowRange(self, showRange):
        """
        :param showRange: bool
        :return:
        """
        self.__m_showRange = bool(showRange)
        self._changed('showRange')
        self.updateGeometry()
        self.update()

    def isDisabled(self):
        """
        :return: bool
        """
        return not self.isEnabled()

    # ---------- Properties ----------
    data = pyqtProperty('QVariant', fget=getData, fset=setData)  # type: pyqtProperty
    label = pyqtProperty('QString', fget=getLabel, fset=setLabel)  # type: pyqtProperty
    unit = pyqtProperty('QString', fget=getUnit, fset=setUnit)  # type: pyqtProperty
    index = pyqtProperty(int, fget=getIndex, fset=setIndex)  # type: pyqtProperty
    formatValue = pyqtProperty('QVariant', fget=getFormatValue, fset=setFormatValue)  # type: pyqtProperty
    color = pyqtProperty(QColor, fget=getColor, fset=setColor)  # type: pyqtProperty
    panelWidth = pyqtProperty(int, fget=getPanelWidth, fset=setPanelWidth)  # type: pyqtProperty
    trackHeight = pyqtProperty(int, fget=getTrackHeight, fset=setTrackHeight)  # type: pyqtProperty
    strokeWidth = pyqtProperty(float, fget=getStrokeWidth, fset=setStrokeWidth)  # type: pyqtProperty
    rounded = pyqtProperty(bool, fget=isRounded, fset=setRounded)  # type: pyqtProperty
    showGrid = pyqtProperty(bool, fget=isShowGrid, fset=setShowGrid)  # type: pyqtProperty
    showDelta = pyqtProperty(bool, fget=isShowDelta, fset=setShowDelta)  # type: pyqtProperty
    showRange = pyqtProperty(bool, fget=isShowRange, fset=setShowRange)  # type: pyqtProperty
    disabled = pyqtProperty(bool, fget=isDisabled, fset=QWidget.setDisabled)  # type: pyqtProperty
