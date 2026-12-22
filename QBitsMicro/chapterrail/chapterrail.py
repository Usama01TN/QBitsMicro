# -*- coding: utf-8 -*-
"""
ChapterRailWidget: Segmented playback rail with chapter snapping and a floating preview.
Ported from React Bits "Micro" by David Haz.
"""
from ManyQt.QtCore import Qt, QRectF, QSize, QEvent, pyqtSignal, pyqtProperty, QTimer, \
    QElapsedTimer
from ManyQt.QtGui import QPainter, QColor, QPen, QFont, QFontMetricsF, QImage, QPixmap
from ManyQt.QtWidgets import QWidget
from math import sqrt, exp
from os import environ
def clockText(seconds):
    return '%d:%02d' % (seconds // 60, seconds % 60)

SAMPLE = [
    {'title': 'First light', 'start': 0},
    {'title': 'In bloom', 'start': 30},
    {'title': 'Along the coast', 'start': 82},
    {'title': 'Blue hour', 'start': 128},
    {'title': 'After dark', 'start': 184},
    {'title': 'Moonrise', 'start': 212},
]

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


class ChapterRailWidget(QWidget):
    """
    Segmented playback rail with chapter snapping and a floating preview.
    """

    valueChanged = pyqtSignal(float)  # type: pyqtSignal
    committed = pyqtSignal(float)  # type: pyqtSignal

    def __init__(self, *args, **kwargs):
        """
        :param valueChanged: callable | None (alias: onChange)
        :param committed: callable | None (alias: onCommit)
        :param chapters: object
        :param duration: float
        :param value: float
        :param accentColor: QColor
        :param surfaceColor: QColor
        :param inkColor: QColor
        :param height: int
        :param gap: int
        :param thumbSize: int
        :param previewWidth: int
        :param showPreview: bool
        :param showTime: bool
        :param snap: bool
        :param step: float
        :param ariaLabel: str
        :param disabled: bool
        :param args: any
        :param kwargs: any
        """
        chapters = kwargs.pop('chapters', SAMPLE)  # type: object
        duration = kwargs.pop('duration', 240)  # type: float
        value = kwargs.pop('value', kwargs.pop('defaultValue', 53))  # type: float
        accentColor = kwargs.pop('accentColor', '#91caff')  # type: QColor
        surfaceColor = kwargs.pop('surfaceColor', '#19191b')  # type: QColor
        inkColor = kwargs.pop('inkColor', '#fafafa')  # type: QColor
        trackHeight = kwargs.pop('height', kwargs.pop('trackHeight', 7))  # type: int
        gap = kwargs.pop('gap', 4)  # type: int
        thumbSize = kwargs.pop('thumbSize', 14)  # type: int
        previewWidth = kwargs.pop('previewWidth', 148)  # type: int
        showPreview = kwargs.pop('showPreview', True)  # type: bool
        showTime = kwargs.pop('showTime', True)  # type: bool
        snap = kwargs.pop('snap', True)  # type: bool
        step = kwargs.pop('step', 1)  # type: float
        ariaLabel = kwargs.pop('ariaLabel', 'Playback position')  # type: str
        disabled = kwargs.pop('disabled', False)  # type: bool
        valueChanged = kwargs.pop('valueChanged', kwargs.pop('onChange', None))
        committed = kwargs.pop('committed', kwargs.pop('onCommit', None))
        super(ChapterRailWidget, self).__init__(*args, **kwargs)
        self.__m_chapters = list(chapters)  # type: list
        self.__m_duration = max(0.001, float(duration))  # type: float
        self.__m_value = float(value)  # type: float
        self.__m_accentColor = QColor(accentColor)  # type: QColor
        self.__m_surfaceColor = QColor(surfaceColor)  # type: QColor
        self.__m_inkColor = QColor(inkColor)  # type: QColor
        self.__m_trackHeight = max(1, int(trackHeight))  # type: int
        self.__m_gap = max(0, int(gap))  # type: int
        self.__m_thumbSize = max(0, int(thumbSize))  # type: int
        self.__m_previewWidth = max(1, int(previewWidth))  # type: int
        self.__m_showPreview = bool(showPreview)  # type: bool
        self.__m_showTime = bool(showTime)  # type: bool
        self.__m_snap = bool(snap)  # type: bool
        self.__m_step = max(0.001, float(step))  # type: float
        self.__m_ariaLabel = ariaLabel  # type: str
        self.__m_reduced = prefersReducedMotionEnv()  # type: bool
        self.__m_clock = MotionClock(self)  # type: MotionClock
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMouseTracking(True)
        self.setAccessibleName(self.__m_ariaLabel or 'ChapterRail')
        self.__m_hover = None
        self.__m_follow = self.__m_clock.add(MotionValue())
        self.__m_drag = False
        self._changed('chapters')
        self.setCursor(Qt.PointingHandCursor)
        self.setDisabled(disabled)
        if callable(valueChanged):
            self.valueChanged.connect(valueChanged)
        if callable(committed):
            self.committed.connect(committed)

    def _changed(self, option):
        self.setAccessibleName(self.__m_ariaLabel)
        if option in ('chapters', 'duration'):
            seen = set()
            self.__m_parts = []
            for c in sorted(self.__m_chapters, key=lambda part: part['start']):
                start = c['start']
                if 0 <= start < self.__m_duration and start not in seen:
                    self.__m_parts.append(c)
                    seen.add(start)
            if 0 not in seen:
                self.__m_parts.insert(0, dict(title='Intro', start=0))
            self.__m_hover = None
        self.__m_value = clamp(self.__m_value, 0, self.__m_duration)

    def sizeHint(self):
        thumb = any(c.get('thumbnail') for c in self.__m_parts)
        preview = 54 + (int(self.__m_previewWidth * 0.56) if thumb else 0) if self.__m_showPreview else 0
        return QSize(366, preview + 64 + max(self.__m_trackHeight, self.__m_thumbSize))

    def _at(self, seconds):
        return max(i for i, c in enumerate(self.__m_parts) if c['start'] <= seconds)

    def _seek(self, value, commit):
        value = clamp(round(value, 5), 0, self.__m_duration)
        if value != self.__m_value:
            self.setValue(value)
            self.valueChanged.emit(value)
        if commit:
            self.committed.emit(value)

    def changeEvent(self, e):
        if e.type() == QEvent.EnabledChange and not self.isEnabled():
            self.__m_hover = None
            self.__m_drag = False
        super(ChapterRailWidget, self).changeEvent(e)

    def _locate(self, x):
        width = max(1, self.width() - 36)
        value = self.__m_duration * clamp01((x - 18.0) / width)
        if value in (0, self.__m_duration):
            return value
        if self.__m_snap:
            for c in self.__m_parts:
                if abs(value - c['start']) * width < self.__m_duration * 5:
                    return c['start']
        return clamp(round(value / self.__m_step) * self.__m_step, 0, self.__m_duration)

    def mouseMoveEvent(self, e):
        value = self._locate(e.x())
        if self.__m_hover is None:
            self.__m_follow.jump(value)
        self._animate(self.__m_follow, value, 0.22)
        self.__m_hover = value
        if self.__m_drag:
            self._seek(value, False)
        self.update()

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton and e.y() >= self.height() - 49:
            self.__m_drag = True
            self.mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        if self.__m_drag and e.button() == Qt.LeftButton:
            self.__m_drag = False
            self._seek(self._locate(e.x()), True)

    def leaveEvent(self, e):
        if not self.__m_drag:
            self.__m_hover = None
            self.update()

    def keyPressEvent(self, e):
        t, step = self.__m_value, self.__m_step
        i = self._at(t)
        parts = self.__m_parts
        keys = {Qt.Key_Left: t - step, Qt.Key_Right: t + step, Qt.Key_Down: t - step, Qt.Key_Up: t + step,
                Qt.Key_Home: 0, Qt.Key_End: self.__m_duration, Qt.Key_PageDown: parts[max(0, i - 1)]['start'],
                Qt.Key_PageUp: parts[min(len(parts) - 1, i + 1)]['start']}
        if e.key() in keys:
            self._seek(keys[e.key()], True)
            self.__m_hover = self.__m_value
            self.__m_follow.jump(self.__m_value)
            self.update()
        elif e.key() == Qt.Key_Escape:
            self.leaveEvent(e)
        else:
            super(ChapterRailWidget, self).keyPressEvent(e)

    def _paint(self, p, w, h):
        ink, bg, accent = self.__m_inkColor, self.__m_surfaceColor, self.__m_accentColor
        t, total = self.__m_value, self.__m_duration
        parts = self.__m_parts
        chapter = parts[self._at(t)]
        top = h - 64 - max(self.__m_trackHeight, self.__m_thumbSize)
        box(p, QRectF(0, top, w, h - top), bg, 21)
        left = Qt.AlignLeft | Qt.AlignVCenter
        caption(p, self, QRectF(18, top + 10, w - (128 if self.__m_showTime else 36), 25),
                chapter['title'], ink, 14, 63, left)
        if self.__m_showTime:
            caption(p, self, QRectF(w - 120, top + 10, 104, 25), clockText(t) + ' / ' + clockText(total),
                    withAlpha(ink, 0.68), 12, 50, Qt.AlignRight | Qt.AlignVCenter)
        track = w - 36
        y = top + 45 + max(self.__m_trackHeight, self.__m_thumbSize) / 2
        x = 18 + track * t / total
        for i, part in enumerate(parts):
            start = 18 + track * part['start'] / total
            end = 18 + track * parts[i + 1]['start'] / total - self.__m_gap if i + 1 < len(parts) else w - 18
            r = QRectF(start, y - self.__m_trackHeight / 2.0, max(1, end - start), self.__m_trackHeight)
            box(p, r, withAlpha(ink, 0.22), 4)
            if x > start:
                r.setWidth(min(r.width(), x - start))
                box(p, r, accent, 4)
        d = self.__m_thumbSize
        box(p, QRectF(x - d / 2, y - d / 2, d, d), accent, d / 2)
        if self.__m_showPreview and self.__m_hover is not None:
            preview = parts[self._at(self.__m_hover)]
            width = min(w, self.__m_previewWidth)
            x = clamp(18 + track * self.__m_follow.get() / total - width / 2, 0, w - width)
            image = preview.get('thumbnail')
            high = 40 + (width * 0.56 if image else 0)
            box(p, QRectF(x, top - high - 8, width, high), bg, 15)
            if image:
                pix = QPixmap.fromImage(image) if isinstance(image, QImage) else QPixmap(image)
                p.drawPixmap(QRectF(x + 5, top - high - 3, width - 10, high - 40), pix, QRectF(pix.rect()))
            caption(p, self, QRectF(x + 10, top - 48, width - 58, 40), preview['title'], ink, 12, 57, left)
            caption(p, self, QRectF(x + width - 48, top - 48, 42, 40), clockText(self.__m_hover), ink, 11)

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

    def getChapters(self):
        """
        :return: object
        """
        return list(self.__m_chapters)

    def setChapters(self, chapters):
        """
        :param chapters: object
        :return:
        """
        self.__m_chapters = list(chapters)
        self._changed('chapters')
        self.updateGeometry()
        self.update()

    def getDuration(self):
        """
        :return: float
        """
        return self.__m_duration

    def setDuration(self, duration):
        """
        :param duration: float
        :return:
        """
        self.__m_duration = max(0.001, float(duration))
        self._changed('duration')
        self.updateGeometry()
        self.update()

    def getValue(self):
        """
        :return: float
        """
        return self.__m_value

    def setValue(self, value):
        """
        :param value: float
        :return:
        """
        self.__m_value = float(value)
        self._changed('value')
        self.updateGeometry()
        self.update()

    def getAccentColor(self):
        """
        :return: QColor
        """
        return QColor(self.__m_accentColor)

    def setAccentColor(self, accentColor):
        """
        :param accentColor: QColor
        :return:
        """
        self.__m_accentColor = QColor(accentColor)
        self._changed('accentColor')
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

    def getGap(self):
        """
        :return: int
        """
        return self.__m_gap

    def setGap(self, gap):
        """
        :param gap: int
        :return:
        """
        self.__m_gap = max(0, int(gap))
        self._changed('gap')
        self.updateGeometry()
        self.update()

    def getThumbSize(self):
        """
        :return: int
        """
        return self.__m_thumbSize

    def setThumbSize(self, thumbSize):
        """
        :param thumbSize: int
        :return:
        """
        self.__m_thumbSize = max(0, int(thumbSize))
        self._changed('thumbSize')
        self.updateGeometry()
        self.update()

    def getPreviewWidth(self):
        """
        :return: int
        """
        return self.__m_previewWidth

    def setPreviewWidth(self, previewWidth):
        """
        :param previewWidth: int
        :return:
        """
        self.__m_previewWidth = max(1, int(previewWidth))
        self._changed('previewWidth')
        self.updateGeometry()
        self.update()

    def isShowPreview(self):
        """
        :return: bool
        """
        return self.__m_showPreview

    def setShowPreview(self, showPreview):
        """
        :param showPreview: bool
        :return:
        """
        self.__m_showPreview = bool(showPreview)
        self._changed('showPreview')
        self.updateGeometry()
        self.update()

    def isShowTime(self):
        """
        :return: bool
        """
        return self.__m_showTime

    def setShowTime(self, showTime):
        """
        :param showTime: bool
        :return:
        """
        self.__m_showTime = bool(showTime)
        self._changed('showTime')
        self.updateGeometry()
        self.update()

    def isSnap(self):
        """
        :return: bool
        """
        return self.__m_snap

    def setSnap(self, snap):
        """
        :param snap: bool
        :return:
        """
        self.__m_snap = bool(snap)
        self._changed('snap')
        self.updateGeometry()
        self.update()

    def getStep(self):
        """
        :return: float
        """
        return self.__m_step

    def setStep(self, step):
        """
        :param step: float
        :return:
        """
        self.__m_step = max(0.001, float(step))
        self._changed('step')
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
    chapters = pyqtProperty('QVariant', fget=getChapters, fset=setChapters)  # type: pyqtProperty
    duration = pyqtProperty(float, fget=getDuration, fset=setDuration)  # type: pyqtProperty
    value = pyqtProperty(float, fget=getValue, fset=setValue)  # type: pyqtProperty
    accentColor = pyqtProperty(QColor, fget=getAccentColor, fset=setAccentColor)  # type: pyqtProperty
    surfaceColor = pyqtProperty(QColor, fget=getSurfaceColor, fset=setSurfaceColor)  # type: pyqtProperty
    inkColor = pyqtProperty(QColor, fget=getInkColor, fset=setInkColor)  # type: pyqtProperty
    trackHeight = pyqtProperty(int, fget=getTrackHeight, fset=setTrackHeight)  # type: pyqtProperty
    gap = pyqtProperty(int, fget=getGap, fset=setGap)  # type: pyqtProperty
    thumbSize = pyqtProperty(int, fget=getThumbSize, fset=setThumbSize)  # type: pyqtProperty
    previewWidth = pyqtProperty(int, fget=getPreviewWidth, fset=setPreviewWidth)  # type: pyqtProperty
    showPreview = pyqtProperty(bool, fget=isShowPreview, fset=setShowPreview)  # type: pyqtProperty
    showTime = pyqtProperty(bool, fget=isShowTime, fset=setShowTime)  # type: pyqtProperty
    snap = pyqtProperty(bool, fget=isSnap, fset=setSnap)  # type: pyqtProperty
    step = pyqtProperty(float, fget=getStep, fset=setStep)  # type: pyqtProperty
    ariaLabel = pyqtProperty('QString', fget=getAriaLabel, fset=setAriaLabel)  # type: pyqtProperty
    disabled = pyqtProperty(bool, fget=isDisabled, fset=QWidget.setDisabled)  # type: pyqtProperty
