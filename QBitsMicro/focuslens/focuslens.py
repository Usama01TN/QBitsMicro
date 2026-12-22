# -*- coding: utf-8 -*-
"""
FocusLensWidget: A moving magnifier with a refractive rim that pins to a point in an image.
Ported from React Bits "Micro" by David Haz.
"""
from ManyQt.QtCore import Qt, QRectF, QPointF, QSize, pyqtSignal, pyqtSlot, pyqtProperty, QTimer, \
    QElapsedTimer
from ManyQt.QtGui import QPainter, QColor, QPen, QPainterPath, QFont, QFontMetricsF, QLinearGradient, \
    QRadialGradient, QImage, QPixmap
from ManyQt.QtWidgets import QWidget
from math import sqrt, exp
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


class FocusLensWidget(QWidget):
    """
    A moving magnifier with a refractive rim that pins to a point in an image.
    """

    pinChanged = pyqtSignal(object)  # type: pyqtSignal

    def __init__(self, *args, **kwargs):
        """
        :param pinChanged: callable | None (alias: onPinChange)
        :param src: object
        :param alt: str
        :param zoom: float
        :param diameter: int
        :param refraction: float
        :param dispersion: float
        :param softness: float
        :param width: int
        :param aspectRatio: str
        :param radius: int
        :param showBadge: bool
        :param disabled: bool
        :param args: any
        :param kwargs: any
        """
        src = kwargs.pop('src', None)  # type: object
        alt = kwargs.pop('alt', 'Image')  # type: str
        zoom = kwargs.pop('zoom', 2.4)  # type: float
        diameter = kwargs.pop('diameter', 140)  # type: int
        refraction = kwargs.pop('refraction', 0.8)  # type: float
        dispersion = kwargs.pop('dispersion', 0.42)  # type: float
        softness = kwargs.pop('softness', 0.18)  # type: float
        panelWidth = kwargs.pop('width', kwargs.pop('panelWidth', 384))  # type: int
        aspectRatio = kwargs.pop('aspectRatio', '4 / 3')  # type: str
        radius = kwargs.pop('radius', 19)  # type: int
        showBadge = kwargs.pop('showBadge', True)  # type: bool
        disabled = kwargs.pop('disabled', False)  # type: bool
        pinChanged = kwargs.pop('pinChanged', kwargs.pop('onPinChange', None))
        super(FocusLensWidget, self).__init__(*args, **kwargs)
        self.__m_src = src  # type: object
        self.__m_alt = alt  # type: str
        self.__m_zoom = max(1.0, float(zoom))  # type: float
        self.__m_diameter = max(1, int(diameter))  # type: int
        self.__m_refraction = max(0, float(refraction))  # type: float
        self.__m_dispersion = max(0, float(dispersion))  # type: float
        self.__m_softness = max(0, float(softness))  # type: float
        self.__m_panelWidth = max(1, int(panelWidth))  # type: int
        self.__m_aspectRatio = aspectRatio  # type: str
        self.__m_radius = max(0, int(radius))  # type: int
        self.__m_showBadge = bool(showBadge)  # type: bool
        self.__m_reduced = prefersReducedMotionEnv()  # type: bool
        self.__m_clock = MotionClock(self)  # type: MotionClock
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMouseTracking(True)
        self.setAccessibleName(self.__m_alt or 'FocusLens')
        self.__m_pinned = False
        self.__m_point = QPointF(0.5, 0.5)
        self.__m_x = self.__m_clock.add(MotionValue(0.5))
        self.__m_y = self.__m_clock.add(MotionValue(0.5))
        self.__m_show = self.__m_clock.add(MotionValue(0))
        self._changed('src')
        self.setCursor(Qt.CrossCursor)
        self.setDisabled(disabled)
        if callable(pinChanged):
            self.pinChanged.connect(pinChanged)

    def _changed(self, option):
        self.setAccessibleName(self.__m_alt)
        if option == 'src':
            src = self.__m_src
            if isinstance(src, QPixmap):
                self.__m_image = src.toImage()
            elif isinstance(src, QImage):
                self.__m_image = src
            else:
                self.__m_image = QImage(src) if src else QImage()

    def sizeHint(self):
        try:
            ratio = [float(x) for x in str(self.__m_aspectRatio).split('/')]
            aspect = ratio[0] / ratio[1] if len(ratio) == 2 else ratio[0]
            if aspect <= 0:
                aspect = 4.0 / 3.0
        except (ValueError, ZeroDivisionError):
            aspect = 4.0 / 3.0
        return QSize(self.__m_panelWidth, int(self.__m_panelWidth / aspect))

    def isPinned(self):
        return self.__m_pinned

    def getPoint(self):
        return dict(x=self.__m_point.x(), y=self.__m_point.y())

    @pyqtSlot(bool)
    def setPinned(self, pinned):
        self.__m_pinned = bool(pinned)
        self._animate(self.__m_show, float(pinned), 0.24)
        self.setCursor(Qt.PointingHandCursor if pinned else Qt.CrossCursor)

    def _pin(self, pinned):
        if pinned != self.__m_pinned:
            self.setPinned(pinned)
            self.pinChanged.emit(self.getPoint() if pinned else None)

    def _track(self, x, y):
        self.__m_point = QPointF(clamp01(x), clamp01(y))
        self._animate(self.__m_x, self.__m_point.x(), 0.12)
        self._animate(self.__m_y, self.__m_point.y(), 0.12)
        self._animate(self.__m_show, 1, 0.24)
        if self.__m_pinned:
            self.pinChanged.emit(self.getPoint())

    def mouseMoveEvent(self, e):
        if not self.__m_pinned:
            self._track(float(e.x()) / max(1, self.width()), float(e.y()) / max(1, self.height()))

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.mouseMoveEvent(e)
            self._pin(not self.__m_pinned)

    def leaveEvent(self, e):
        if not self.__m_pinned:
            self._animate(self.__m_show, 0, 0.16)

    def focusOutEvent(self, e):
        self.leaveEvent(e)

    def keyPressEvent(self, e):
        step = 0.15 if e.modifiers() & Qt.ShiftModifier else 0.04
        keys = {Qt.Key_Left: (-step, 0), Qt.Key_Right: (step, 0), Qt.Key_Up: (0, -step), Qt.Key_Down: (0, step)}
        if e.key() == Qt.Key_Escape:
            self._pin(False)
            self.leaveEvent(e)
        elif e.key() in (Qt.Key_Space, Qt.Key_Return, Qt.Key_Enter):
            self._pin(not self.__m_pinned)
        elif e.key() in keys:
            dx, dy = keys[e.key()]
            self._track(self.__m_point.x() + dx, self.__m_point.y() + dy)
        else:
            super(FocusLensWidget, self).keyPressEvent(e)

    def _paint(self, p, w, h):
        clip = QPainterPath()
        clip.addRoundedRect(QRectF(0, 0, w, h), self.__m_radius, self.__m_radius)
        p.setClipPath(clip)
        image = self.__m_image
        if image.isNull():
            p.fillPath(clip, QColor('#19191b'))
            caption(p, self, QRectF(0, 0, w, h), self.__m_alt, QColor('#aaaab1'))
            return
        scale = max(float(w) / image.width(), float(h) / image.height())
        target = QRectF(0, 0, image.width() * scale, image.height() * scale)
        target.moveCenter(QPointF(w / 2.0, h / 2.0))
        p.drawImage(target, image)
        visible = clamp01(self.__m_show.get())
        if visible > 0:
            p.save()
            center = QPointF(w * self.__m_x.get(), h * self.__m_y.get())
            radius = self.__m_diameter * (0.36 + visible * 0.14)
            p.setOpacity(p.opacity() * visible)
            # Concentric samples bend the outer half of the glass without a GPU.
            for i in range(12, -1, -1):
                r = 0.52 + 0.04 * i
                fringe = (r - 0.52) / 0.48
                lip = max(0.0, (r - 0.86) / 0.14)
                zoom = self.__m_zoom / (1 + self.__m_refraction * (0.14 * fringe + 0.38 * lip ** 2))
                circle = QPainterPath()
                circle.addEllipse(center, radius * r, radius * r)
                p.setClipPath(circle, Qt.IntersectClip)
                magnified = QRectF(center + (target.topLeft() - center) * zoom, target.size() * zoom)
                p.drawImage(magnified, image)
                if i > 8:
                    split = QLinearGradient(center.x() - radius, 0, center.x() + radius, 0)
                    split.setColorAt(0, withAlpha(QColor('#70ccff'), self.__m_dispersion * lip))
                    split.setColorAt(1, withAlpha(QColor('#ffa495'), self.__m_dispersion * lip))
                    p.fillPath(circle, split)
            p.restore()
            gloss = QRadialGradient(center, radius)
            gloss.setColorAt(0, Qt.transparent)
            gloss.setColorAt(clamp(1 - self.__m_softness, 0, 0.97), Qt.transparent)
            gloss.setColorAt(0.98, withAlpha(QColor('white'), 0.32 * visible))
            gloss.setColorAt(1, withAlpha(QColor('black'), 0.32 * visible))
            p.setBrush(gloss)
            p.setPen(QPen(withAlpha(QColor('white'), 0.6 * visible), 1))
            p.drawEllipse(center, radius, radius)
        if self.__m_showBadge:
            r = QRectF(w - 72, h - 38, 62, 28)
            box(p, r, QColor(18, 18, 20, 185), 10)
            caption(p, self, r, u'%g×' % self.__m_zoom, QColor('white'), 13)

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

    def getSrc(self):
        """
        :return: object
        """
        return self.__m_src

    def setSrc(self, src):
        """
        :param src: object
        :return:
        """
        self.__m_src = src
        self._changed('src')
        self.updateGeometry()
        self.update()

    def getAlt(self):
        """
        :return: str
        """
        return self.__m_alt

    def setAlt(self, alt):
        """
        :param alt: str
        :return:
        """
        self.__m_alt = alt
        self._changed('alt')
        self.updateGeometry()
        self.update()

    def getZoom(self):
        """
        :return: float
        """
        return self.__m_zoom

    def setZoom(self, zoom):
        """
        :param zoom: float
        :return:
        """
        self.__m_zoom = max(1.0, float(zoom))
        self._changed('zoom')
        self.updateGeometry()
        self.update()

    def getDiameter(self):
        """
        :return: int
        """
        return self.__m_diameter

    def setDiameter(self, diameter):
        """
        :param diameter: int
        :return:
        """
        self.__m_diameter = max(1, int(diameter))
        self._changed('diameter')
        self.updateGeometry()
        self.update()

    def getRefraction(self):
        """
        :return: float
        """
        return self.__m_refraction

    def setRefraction(self, refraction):
        """
        :param refraction: float
        :return:
        """
        self.__m_refraction = max(0, float(refraction))
        self._changed('refraction')
        self.updateGeometry()
        self.update()

    def getDispersion(self):
        """
        :return: float
        """
        return self.__m_dispersion

    def setDispersion(self, dispersion):
        """
        :param dispersion: float
        :return:
        """
        self.__m_dispersion = max(0, float(dispersion))
        self._changed('dispersion')
        self.updateGeometry()
        self.update()

    def getSoftness(self):
        """
        :return: float
        """
        return self.__m_softness

    def setSoftness(self, softness):
        """
        :param softness: float
        :return:
        """
        self.__m_softness = max(0, float(softness))
        self._changed('softness')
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

    def getAspectRatio(self):
        """
        :return: str
        """
        return self.__m_aspectRatio

    def setAspectRatio(self, aspectRatio):
        """
        :param aspectRatio: str
        :return:
        """
        self.__m_aspectRatio = aspectRatio
        self._changed('aspectRatio')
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

    def isShowBadge(self):
        """
        :return: bool
        """
        return self.__m_showBadge

    def setShowBadge(self, showBadge):
        """
        :param showBadge: bool
        :return:
        """
        self.__m_showBadge = bool(showBadge)
        self._changed('showBadge')
        self.updateGeometry()
        self.update()

    def isDisabled(self):
        """
        :return: bool
        """
        return not self.isEnabled()

    # ---------- Properties ----------
    src = pyqtProperty('QVariant', fget=getSrc, fset=setSrc)  # type: pyqtProperty
    alt = pyqtProperty('QString', fget=getAlt, fset=setAlt)  # type: pyqtProperty
    zoom = pyqtProperty(float, fget=getZoom, fset=setZoom)  # type: pyqtProperty
    diameter = pyqtProperty(int, fget=getDiameter, fset=setDiameter)  # type: pyqtProperty
    refraction = pyqtProperty(float, fget=getRefraction, fset=setRefraction)  # type: pyqtProperty
    dispersion = pyqtProperty(float, fget=getDispersion, fset=setDispersion)  # type: pyqtProperty
    softness = pyqtProperty(float, fget=getSoftness, fset=setSoftness)  # type: pyqtProperty
    panelWidth = pyqtProperty(int, fget=getPanelWidth, fset=setPanelWidth)  # type: pyqtProperty
    aspectRatio = pyqtProperty('QString', fget=getAspectRatio, fset=setAspectRatio)  # type: pyqtProperty
    radius = pyqtProperty(int, fget=getRadius, fset=setRadius)  # type: pyqtProperty
    showBadge = pyqtProperty(bool, fget=isShowBadge, fset=setShowBadge)  # type: pyqtProperty
    disabled = pyqtProperty(bool, fget=isDisabled, fset=QWidget.setDisabled)  # type: pyqtProperty
