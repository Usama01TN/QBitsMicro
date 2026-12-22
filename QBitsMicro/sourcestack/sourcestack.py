# -*- coding: utf-8 -*-
"""
SourceStackWidget: Stacked source icons that expand into a browsable citation preview.
Ported from React Bits "Micro" by David Haz.
"""
from ManyQt.QtCore import Qt, QRectF, QPointF, QSize, pyqtSignal, pyqtSlot, pyqtProperty, QTimer, \
    QElapsedTimer
from ManyQt.QtGui import QPainter, QColor, QPen, QFont, QIcon, QFontMetricsF
from ManyQt.QtWidgets import QWidget
from math import sqrt, exp
from os import environ
from ManyQt.QtCore import QUrl
from ManyQt.QtGui import QDesktopServices
SAMPLE = [
    {'publisher': 'React', 'title': 'Synchronizing with Effects', 'href': 'https://react.dev/learn/synchronizing-with-effects', 'excerpt': 'Connect a component to an external system and clean up when its dependencies change.', 'color': '#193747'},
    {'publisher': 'MDN', 'title': 'Window.requestAnimationFrame()', 'href': 'https://developer.mozilla.org/en-US/docs/Web/API/Window/requestAnimationFrame', 'excerpt': 'Schedule a callback before the next repaint and use its timestamp to drive an animation.', 'color': '#326bf4'},
    {'publisher': 'Motion', 'title': 'Layout animations in React', 'href': 'https://motion.dev/docs/react-layout-animations', 'excerpt': 'Animate changes in size and position, including transitions between shared elements.', 'color': '#fff313'},
]

def clamp(x, a, b):
    """
    :param x: float | int
    :param a: float | int
    :param b: float | int
    :return: float | int
    """
    return a if x < a else b if x > b else x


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


class SourceStackWidget(QWidget):
    """
    Stacked source icons that expand into a browsable citation preview.
    """

    openChanged = pyqtSignal(bool)  # type: pyqtSignal
    sourceChanged = pyqtSignal(int, object)  # type: pyqtSignal
    linkActivated = pyqtSignal(str)  # type: pyqtSignal

    def __init__(self, *args, **kwargs):
        """
        :param openChanged: callable | None (alias: onOpenChange)
        :param sourceChanged: callable | None (alias: onSourceChange)
        :param sources: object
        :param open: bool
        :param index: int
        :param label: str
        :param showExcerpt: bool
        :param newTab: bool
        :param iconSize: int
        :param overlap: int
        :param width: int
        :param radius: int
        :param duration: int
        :param surfaceColor: QColor
        :param color: QColor
        :param disabled: bool
        :param args: any
        :param kwargs: any
        """
        sources = kwargs.pop('sources', SAMPLE)  # type: object
        open = kwargs.pop('open', kwargs.pop('defaultOpen', False))  # type: bool
        index = kwargs.pop('index', kwargs.pop('defaultIndex', 0))  # type: int
        label = kwargs.pop('label', 'Sources')  # type: str
        showExcerpt = kwargs.pop('showExcerpt', True)  # type: bool
        newTab = kwargs.pop('newTab', True)  # type: bool
        iconSize = kwargs.pop('iconSize', 30)  # type: int
        overlap = kwargs.pop('overlap', 9)  # type: int
        panelWidth = kwargs.pop('width', kwargs.pop('panelWidth', 332))  # type: int
        radius = kwargs.pop('radius', 22)  # type: int
        duration = kwargs.pop('duration', 340)  # type: int
        surfaceColor = kwargs.pop('surfaceColor', '#19191b')  # type: QColor
        color = kwargs.pop('color', '#fafafa')  # type: QColor
        disabled = kwargs.pop('disabled', False)  # type: bool
        openChanged = kwargs.pop('openChanged', kwargs.pop('onOpenChange', None))
        sourceChanged = kwargs.pop('sourceChanged', kwargs.pop('onSourceChange', None))
        super(SourceStackWidget, self).__init__(*args, **kwargs)
        self.__m_sources = list(sources)  # type: list
        self.__m_open = bool(open)  # type: bool
        self.__m_index = int(index)  # type: int
        self.__m_label = label  # type: str
        self.__m_showExcerpt = bool(showExcerpt)  # type: bool
        self.__m_newTab = bool(newTab)  # type: bool
        self.__m_iconSize = clamp(int(iconSize), 22, 40)  # type: int
        self.__m_overlap = max(0, int(overlap))  # type: int
        self.__m_panelWidth = max(1, int(panelWidth))  # type: int
        self.__m_radius = max(0, int(radius))  # type: int
        self.__m_duration = max(0, int(duration))  # type: int
        self.__m_surfaceColor = QColor(surfaceColor)  # type: QColor
        self.__m_color = QColor(color)  # type: QColor
        self.__m_reduced = prefersReducedMotionEnv()  # type: bool
        self.__m_clock = MotionClock(self, self._frame)  # type: MotionClock
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMouseTracking(True)
        self.setAccessibleName(self.__m_label or 'SourceStack')
        self.__m_expand = self.__m_clock.add(MotionValue(float(self.__m_open)))
        self.__m_slide = self.__m_clock.add(MotionValue())
        self._changed('sources')
        self.setCursor(Qt.PointingHandCursor)
        self.setDisabled(disabled)
        if callable(openChanged):
            self.openChanged.connect(openChanged)
        if callable(sourceChanged):
            self.sourceChanged.connect(sourceChanged)

    def _changed(self, option):
        self.setAccessibleName(self.__m_label)
        self.__m_index = clamp(self.__m_index, 0, max(0, len(self.__m_sources) - 1))
        if not self.__m_sources:
            self.__m_open = False
        if option in ('open', 'sources'):
            self._animate(self.__m_expand, float(self.__m_open), self.__m_duration / 1000.0)

    def _frame(self, now, dt):
        self.updateGeometry()
        return False

    def sizeHint(self):
        return QSize(self.__m_panelWidth, 64 + int(self.__m_expand.get() * (160 if self.__m_showExcerpt else 92)))

    @pyqtSlot()
    def toggle(self):
        if self.__m_sources and self.isEnabled():
            self.setOpen(not self.__m_open)
            self.openChanged.emit(self.__m_open)

    def select(self, index):
        if not self.__m_sources or not self.isEnabled():
            return
        nextIndex = index % len(self.__m_sources)
        if nextIndex != self.__m_index:
            self.__m_slide.jump(1 if index > self.__m_index else -1)
            self._animate(self.__m_slide, 0, self.__m_duration / 1000.0)
            self.setIndex(nextIndex)
            self.sourceChanged.emit(nextIndex, self.__m_sources[nextIndex])

    def _visit(self):
        href = self.__m_sources[self.__m_index].get('href', '')
        url = QUrl(href)
        if url.isValid() and url.scheme() in ('http', 'https'):
            self.linkActivated.emit(href)
            if self.__m_newTab:
                QDesktopServices.openUrl(url)

    def _icons(self):
        count = min(len(self.__m_sources), 3)
        first = clamp(self.__m_index - 1, 0, len(self.__m_sources) - count)
        size = self.__m_iconSize
        step = size - min(self.__m_overlap, size * 0.6) * (1 - self.__m_expand.get())
        return [(first + j, QRectF(16 + j * (step + 5 * self.__m_expand.get()), 32 - size / 2, size, size))
                for j in range(count)]

    def mousePressEvent(self, e):
        if e.button() != Qt.LeftButton:
            return
        if not self.__m_open:
            self.toggle()
        elif e.y() < 64:
            for i, r in self._icons():
                if r.contains(QPointF(e.pos())):
                    self.select(i)
                    return
            self.toggle()
        elif e.y() <= 100 and e.x() > self.width() - 92:
            self.select(self.__m_index + (-1 if e.x() < self.width() - 52 else 1))
        elif e.y() > 100:
            self._visit()

    def keyPressEvent(self, e):
        keys = {Qt.Key_Left: self.__m_index - 1, Qt.Key_Right: self.__m_index + 1,
                Qt.Key_Home: 0, Qt.Key_End: len(self.__m_sources) - 1}
        if self.__m_open and e.key() in keys:
            self.select(keys[e.key()])
        elif e.key() == Qt.Key_Escape and self.__m_open:
            self.toggle()
        elif e.key() in (Qt.Key_Enter, Qt.Key_Return) and self.__m_open:
            self._visit()
        elif e.key() in (Qt.Key_Space, Qt.Key_Enter, Qt.Key_Return):
            self.toggle()
        else:
            super(SourceStackWidget, self).keyPressEvent(e)

    def _paint(self, p, w, h):
        if not self.__m_sources:
            return
        ink, bg = self.__m_color, self.__m_surfaceColor
        left = Qt.AlignVCenter | Qt.AlignLeft
        box(p, QRectF(0, 0, w, h), bg, self.__m_radius)
        icons = self._icons()
        for i, r in icons:
            item = self.__m_sources[i]
            color = QColor(item.get('color') or '#464650')
            box(p, r, color, r.width() / 2, ink if i == self.__m_index and self.__m_open else bg, 2)
            if item.get('icon'):
                QIcon(item['icon']).paint(p, r.adjusted(4, 4, -4, -4).toRect())
            else:
                caption(p, self, r, item.get('publisher', '?')[:1], QColor('white' if color.lightness() < 175 else 'black'), 14, 75)
        x = icons[-1][1].right() + 12
        caption(p, self, QRectF(x, 0, w - x - 42, 64), '%s  %d' % (self.__m_label, len(self.__m_sources)), ink)
        caption(p, self, QRectF(w - 42, 0, 32, 64), u'⌃' if self.__m_open else u'⌄', ink, 18)
        if h <= 64:
            return
        item = self.__m_sources[self.__m_index]
        muted = withAlpha(ink, 0.65)
        for i, label in enumerate([u'‹', u'›']):
            rect = QRectF(w - 88 + i * 38, 65, 33, 32)
            box(p, rect, withAlpha(ink, 0.08), 10)
            caption(p, self, rect, label, ink, 22)
        p.translate(20 * self.__m_slide.get(), 0)
        caption(p, self, QRectF(18, 64, w - 112, 34), item.get('publisher', ''), muted, 13, 57, left)
        caption(p, self, QRectF(18, 101, w - 36, 40), item.get('title', '') + (u' ↗' if item.get('href') else ''),
                ink, 14, 63, left | Qt.TextWordWrap)
        if self.__m_showExcerpt:
            caption(p, self, QRectF(18, 144, w - 36, 68), item.get('excerpt', ''), muted,
                    13, 50, Qt.AlignLeft | Qt.AlignTop | Qt.TextWordWrap)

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

    def getSources(self):
        """
        :return: object
        """
        return list(self.__m_sources)

    def setSources(self, sources):
        """
        :param sources: object
        :return:
        """
        self.__m_sources = list(sources)
        self._changed('sources')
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

    def isShowExcerpt(self):
        """
        :return: bool
        """
        return self.__m_showExcerpt

    def setShowExcerpt(self, showExcerpt):
        """
        :param showExcerpt: bool
        :return:
        """
        self.__m_showExcerpt = bool(showExcerpt)
        self._changed('showExcerpt')
        self.updateGeometry()
        self.update()

    def isNewTab(self):
        """
        :return: bool
        """
        return self.__m_newTab

    def setNewTab(self, newTab):
        """
        :param newTab: bool
        :return:
        """
        self.__m_newTab = bool(newTab)
        self._changed('newTab')
        self.updateGeometry()
        self.update()

    def getIconSize(self):
        """
        :return: int
        """
        return self.__m_iconSize

    def setIconSize(self, iconSize):
        """
        :param iconSize: int
        :return:
        """
        self.__m_iconSize = clamp(int(iconSize), 22, 40)
        self._changed('iconSize')
        self.updateGeometry()
        self.update()

    def getOverlap(self):
        """
        :return: int
        """
        return self.__m_overlap

    def setOverlap(self, overlap):
        """
        :param overlap: int
        :return:
        """
        self.__m_overlap = max(0, int(overlap))
        self._changed('overlap')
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

    def getDuration(self):
        """
        :return: int
        """
        return self.__m_duration

    def setDuration(self, duration):
        """
        :param duration: int
        :return:
        """
        self.__m_duration = max(0, int(duration))
        self._changed('duration')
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

    def isDisabled(self):
        """
        :return: bool
        """
        return not self.isEnabled()

    # ---------- Properties ----------
    sources = pyqtProperty('QVariant', fget=getSources, fset=setSources)  # type: pyqtProperty
    open = pyqtProperty(bool, fget=isOpen, fset=setOpen)  # type: pyqtProperty
    index = pyqtProperty(int, fget=getIndex, fset=setIndex)  # type: pyqtProperty
    label = pyqtProperty('QString', fget=getLabel, fset=setLabel)  # type: pyqtProperty
    showExcerpt = pyqtProperty(bool, fget=isShowExcerpt, fset=setShowExcerpt)  # type: pyqtProperty
    newTab = pyqtProperty(bool, fget=isNewTab, fset=setNewTab)  # type: pyqtProperty
    iconSize = pyqtProperty(int, fget=getIconSize, fset=setIconSize)  # type: pyqtProperty
    overlap = pyqtProperty(int, fget=getOverlap, fset=setOverlap)  # type: pyqtProperty
    panelWidth = pyqtProperty(int, fget=getPanelWidth, fset=setPanelWidth)  # type: pyqtProperty
    radius = pyqtProperty(int, fget=getRadius, fset=setRadius)  # type: pyqtProperty
    duration = pyqtProperty(int, fget=getDuration, fset=setDuration)  # type: pyqtProperty
    surfaceColor = pyqtProperty(QColor, fget=getSurfaceColor, fset=setSurfaceColor)  # type: pyqtProperty
    color = pyqtProperty(QColor, fget=getColor, fset=setColor)  # type: pyqtProperty
    disabled = pyqtProperty(bool, fget=isDisabled, fset=QWidget.setDisabled)  # type: pyqtProperty
