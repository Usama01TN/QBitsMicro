# -*- coding: utf-8 -*-
"""
VoicePillWidget: a dictation button, ported from React Bits "VoicePill" (Micro).
- Tap to start listening (tap again to stop) or hold to talk (release stops) - mode 'auto' decides by
  holdAfter. The button opens leftwards into a capsule with a scrolling level waveform and a clock; the
  mic morphs into a stop square.
- While holding, slide left to cancel (cancelDistance); Escape cancels too.
- Levels: 'simulated' (the source's syllable envelope), 'mic' (QtMultimedia QAudioInput RMS, falls back
  to simulated if unavailable) or 'external' (feed setInputLevel(0..1)); smoothed with attack / release.
"""
from ManyQt.QtCore import Qt, QRectF, QPointF, QSize, QEvent, pyqtSignal, pyqtSlot, pyqtProperty, Q_ENUMS, QTimer, \
    QEasingCurve, QElapsedTimer, QByteArray
from ManyQt.QtGui import QPainter, QColor, QPainterPath, QFont, QFontMetricsF
from ManyQt.QtSvg import QSvgRenderer
from ManyQt.QtWidgets import QWidget
from math import cos, sin, pi, exp, sqrt
from struct import unpack
from enum import IntEnum
from os import environ

LOOP = 4.8  # type: float
SYLLABLES = [(0.1, 0.16, 0.9), (0.3, 0.12, 0.7), (0.5, 0.2, 1), (0.95, 0.14, 0.8), (1.15, 0.1, 0.6), (1.3, 0.22, 0.95),
             (1.9, 0.16, 0.85), (2.12, 0.12, 0.7), (2.3, 0.18, 0.9), (2.55, 0.1, 0.5), (3.05, 0.24, 1),
             (3.4, 0.12, 0.75), (3.6, 0.16, 0.9)]  # type: list
MIC_GAIN = 2.2  # type: float
SLIDE_MIN = 4.0  # type: float
WAVE_EVERY = 4  # type: int
WAVE_MAX = 80  # type: int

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


def drawIcon(painter, rect, name, color, strokeWidth=None, fill=False):
    """
    Draw a Hugeicons icon (24x24 viewBox) into rect, recoloured (currentColor -> color).
    :param painter: QPainter
    :param rect: QRectF
    :param name: (str | unicode | QString) key of ICONS.
    :param color: QColor
    :param strokeWidth: (float | None) overrides the icon stroke width (viewBox units).
    :param fill: (bool) fill paths with the color too (HugeiconsIcon fill="currentColor").
    :return:
    """
    els = ICONS.get(name)  # type: list | None
    if not els:
        return
    key = (name, color.rgba(), strokeWidth, fill)  # type: tuple
    renderer = _ICON_CACHE.get(key)  # type: QSvgRenderer | None
    if renderer is None:
        hexc = color.name()  # type: str
        parts = []  # type: list[str]
        for tag, attrs in els:
            a = []  # type: list[str]
            for k, v in attrs.items():
                k2 = {'strokeLinecap': 'stroke-linecap', 'strokeLinejoin': 'stroke-linejoin',
                      'strokeWidth': 'stroke-width', 'fillRule': 'fill-rule', 'clipRule': 'clip-rule'}.get(k, k)
                if k == 'strokeWidth' and strokeWidth is not None:
                    v = '{}'.format(strokeWidth)
                if v == 'currentColor':
                    v = hexc
                a.append('{}="{}"'.format(k2, v))
            if tag == 'path' and 'fill' not in attrs:
                a.append('fill="{}"'.format(hexc if fill else 'none'))
            parts.append('<{} {}/>'.format(tag, ' '.join(a)))
        svg = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
               'stroke-opacity="{0}" fill-opacity="{0}">{1}</svg>').format(color.alphaF(), ''.join(parts))
        renderer = QSvgRenderer(QByteArray(svg.encode('utf-8')))  # type: QSvgRenderer
        if len(_ICON_CACHE) > 256:
            _ICON_CACHE.clear()
        _ICON_CACHE[key] = renderer
    renderer.render(painter, QRectF(rect))


ICONS = {
    "ArrowLeft01Icon": [["path", {"d": "M15 6C15 6 9.00001 10.4189 9 12C8.99999 13.5812 15 18 15 18", "stroke": "currentColor", "strokeLinecap": "round", "strokeLinejoin": "round", "strokeWidth": "1.5"}]], "Mic01Icon": [["path", {"d": "M7 6.5C7 4.01472 9.01472 2 11.5 2C13.9853 2 16 4.01472 16 6.5V11.5C16 13.9853 13.9853 16 11.5 16C9.01472 16 7 13.9853 7 11.5V6.5Z", "stroke": "currentColor", "strokeLinecap": "round", "strokeLinejoin": "round", "strokeWidth": "1.5"}],
    ["path", {"d": "M11.5 19H11.0828C7.57267 19 4.57706 16.4623 4 13M11.5 19H11.9172C15.4273 19 18.4229 16.4623 19 13M11.5 19V22", "stroke": "currentColor", "strokeLinecap": "round", "strokeLinejoin": "round", "strokeWidth": "1.5"}]]}  # type: dict
_ICON_CACHE = {}  # type: dict


def simulatedLevel(t):
    """
    :param t: (float | int) s since start.
    :return: float | int
    """
    u = t % LOOP  # type: float
    a = 0.06  # type: float
    for s, d, p in SYLLABLES:
        x = (u - s) / d  # type: float
        if 0 <= x <= 1:
            a = max(a, p * 0.5 * (1 - cos(2 * pi * x)))
    return a * (0.7 + 0.3 * abs(sin(2 * pi * 7.1 * u)))


def clockText(ms):
    """
    :param ms: float | int
    :return: str | unicode | QString
    """
    s = int(ms // 1000)  # type: int
    return '{}:{:02d}'.format(s // 60, s % 60)


class MicMeter(object):
    """
    Optional microphone level meter (QtMultimedia), RMS of 16-bit mono samples.
    """

    def __init__(self, parent=None):
        """
        :param parent: QObject | None
        """
        self.level = 0.0  # type: float
        self.ok = False  # type: bool
        self.__m_input = None
        self.__m_dev = None
        try:
            from ManyQt.QtMultimedia import QAudioInput, QAudioFormat, QAudioDeviceInfo
            fmt = QAudioFormat()
            fmt.setSampleRate(16000)
            fmt.setChannelCount(1)
            fmt.setSampleSize(16)
            fmt.setCodec('audio/pcm')
            fmt.setByteOrder(QAudioFormat.LittleEndian)
            fmt.setSampleType(QAudioFormat.SignedInt)
            info = QAudioDeviceInfo.defaultInputDevice()
            if info.isNull():
                return
            self.__m_input = QAudioInput(info, fmt, parent)
            self.ok = True
        except Exception:
            self.ok = False

    def start(self):
        """
        :return: bool
        """
        if not self.ok:
            return False
        try:
            self.__m_dev = self.__m_input.start()
            self.__m_dev.readyRead.connect(self._read)
            return True
        except Exception:
            self.ok = False
            return False

    def stop(self):
        """
        :return:
        """
        if self.__m_input is not None:
            try:
                self.__m_input.stop()
            except Exception:
                pass
        self.__m_dev = None
        self.level = 0.0

    def _read(self):
        """
        :return:
        """
        data = bytes(self.__m_dev.readAll())  # type: bytes
        n = len(data) // 2  # type: int
        if n:
            vals = unpack('<{}h'.format(n), data[:n * 2])
            self.level = min(1.0, sqrt(sum(v * v for v in vals) / float(n)) / 32768.0 * MIC_GAIN * 3)


class VoicePillWidget(QWidget):
    """
    VoicePillWidget class.
    """

    class Shape(IntEnum):
        """
        Shape enumeration class.
        """
        Pill = 0  # type: int
        Rounded = 1  # type: int

    Pill = Shape.Pill  # type: int
    Rounded = Shape.Rounded  # type: int

    class Mode(IntEnum):
        """
        Mode enumeration class.
        """
        Auto = 0  # type: int
        Toggle = 1  # type: int
        Hold = 2  # type: int

    Auto = Mode.Auto  # type: int
    Toggle = Mode.Toggle  # type: int
    Hold = Mode.Hold  # type: int

    class Reactive(IntEnum):
        """
        Reactive enumeration class.
        """
        Simulated = 0  # type: int
        Mic = 1  # type: int
        External = 2  # type: int

    Simulated = Reactive.Simulated  # type: int
    Mic = Reactive.Mic  # type: int
    External = Reactive.External  # type: int

    started = pyqtSignal('QString')  # type: pyqtSignal
    stopped = pyqtSignal('QString', int)  # type: pyqtSignal

    def __init__(self, *args, **kwargs):
        """
        :param accentColor: QColor | Qt.GlobalColor | int | str | QString
        :param iconColor: QColor | Qt.GlobalColor | int | str | QString
        :param background: QColor | Qt.GlobalColor | int | str | QString
        :param size: int
        :param shape: Shape | int | str
        :param reach: float | int
        :param showTime: bool
        :param waveform: bool
        :param slideToCancel: bool
        :param cancelDistance: float | int
        :param attack: (float | int) ms.
        :param release: (float | int) ms.
        :param sensitivity: float | int
        :param floor: float | int
        :param openDuration: (int) ms.
        :param pressScale: float | int
        :param mode: Mode | int | str
        :param holdAfter: (int) ms.
        :param reactive: Reactive | int | str
        :param disabled: bool
        :param ariaLabel: str | unicode | QString
        :param started: callable | None (alias: onStart)
        :param stopped: callable | None (alias: onStop)
        :param args: any
        :param kwargs: any
        """
        accentColor = kwargs.pop('accentColor', '#f5f5f5')  # type: QColor
        iconColor = kwargs.pop('iconColor', '#a1a1aa')  # type: QColor
        background = kwargs.pop('background', '#27272a')  # type: QColor
        size = kwargs.pop('size', 28)  # type: int
        shape = kwargs.pop('shape', 'pill')  # type: Shape
        reach = kwargs.pop('reach', 8)  # type: float
        showTime = kwargs.pop('showTime', True)  # type: bool
        waveform = kwargs.pop('waveform', True)  # type: bool
        slideToCancel = kwargs.pop('slideToCancel', True)  # type: bool
        cancelDistance = kwargs.pop('cancelDistance', 64)  # type: float
        attack = kwargs.pop('attack', 40)  # type: float
        release = kwargs.pop('release', 240)  # type: float
        sensitivity = kwargs.pop('sensitivity', 1)  # type: float
        floor = kwargs.pop('floor', 0.1)  # type: float
        openDuration = kwargs.pop('openDuration', 200)  # type: int
        pressScale = kwargs.pop('pressScale', 0.95)  # type: float
        mode = kwargs.pop('mode', 'auto')  # type: Mode
        holdAfter = kwargs.pop('holdAfter', 300)  # type: int
        reactive = kwargs.pop('reactive', 'simulated')  # type: Reactive
        disabled = kwargs.pop('disabled', False)  # type: bool
        ariaLabel = kwargs.pop('ariaLabel', 'Dictate')  # type: str
        started = kwargs.pop('started', kwargs.pop('onStart', None))  # type: callable | None
        stopped = kwargs.pop('stopped', kwargs.pop('onStop', None))  # type: callable | None
        super(VoicePillWidget, self).__init__(*args, **kwargs)
        # Options.
        self.__m_accentColor = accentColor if isinstance(accentColor, QColor) else QColor(accentColor)  # type: QColor
        self.__m_iconColor = iconColor if isinstance(iconColor, QColor) else QColor(iconColor)  # type: QColor
        self.__m_background = background if isinstance(background, QColor) else QColor(background)  # type: QColor
        self.__m_size = max(16, int(size))  # type: int
        self.__m_shape = self._toShape(shape)  # type: Shape
        self.__m_reach = float(reach)  # type: float
        self.__m_showTime = bool(showTime)  # type: bool
        self.__m_waveform = bool(waveform)  # type: bool
        self.__m_slideToCancel = bool(slideToCancel)  # type: bool
        self.__m_cancelDistance = max(8.0, float(cancelDistance))  # type: float
        self.__m_attack = float(attack)  # type: float
        self.__m_release = float(release)  # type: float
        self.__m_sensitivity = float(sensitivity)  # type: float
        self.__m_floor = float(floor)  # type: float
        self.__m_openDuration = max(0, int(openDuration))  # type: int
        self.__m_pressScale = float(pressScale)  # type: float
        self.__m_mode = self._toMode(mode)  # type: Mode
        self.__m_holdAfter = max(0, int(holdAfter))  # type: int
        self.__m_reactive = self._toReactive(reactive)  # type: Reactive
        self.__m_ariaLabel = '' if ariaLabel is None else u'{}'.format(ariaLabel)  # type: str
        if callable(started):
            self.started.connect(started)
        if callable(stopped):
            self.stopped.connect(stopped)
        self.__m_reduce = prefersReducedMotionEnv()  # type: bool
        self.__m_easeOut = bezierEasing(0.23, 1.0, 0.32, 1.0)  # type: QEasingCurve
        self.__m_ease = bezierEasing(0.25, 0.1, 0.25, 1.0)  # type: QEasingCurve
        self.__m_motion = MotionClock(self, self._frame)  # type: MotionClock
        self.__m_open = self.__m_motion.add(MotionValue(0.0))  # type: MotionValue
        self.__m_state = self.__m_motion.add(MotionValue(0.0))  # type: MotionValue
        self.__m_press = self.__m_motion.add(MotionValue(1.0))  # type: MotionValue
        self.__m_slide = self.__m_motion.add(MotionValue(0.0))  # type: MotionValue
        self.__m_hover = self.__m_motion.add(MotionValue(0.0))  # type: MotionValue
        self.__m_listening = False  # type: bool
        self.__m_down = False  # type: bool
        self.__m_ownPress = False  # type: bool
        self.__m_downX = 0.0  # type: float
        self.__m_downAt = 0.0  # type: float
        self.__m_sliding = False  # type: bool
        self.__m_cancel = 0.0  # type: float
        self.__m_hist = []  # type: list
        self.__m_tick = 0  # type: int
        self.__m_acc = 0.0  # type: float
        self.__m_env = 0.0  # type: float
        self.__m_startedAt = 0.0  # type: float
        self.__m_external = 0.0  # type: float
        self.__m_viaKey = False  # type: bool
        self.__m_mic = None  # type: MicMeter | None
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMouseTracking(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAccessibleName(self.__m_ariaLabel)
        self.setDisabled(bool(disabled))

    @staticmethod
    def _toShape(value):
        """
        :param value: Shape | int | str
        :return: VoicePillWidget.Shape
        """
        if hasattr(value, 'encode'):
            return {'pill': VoicePillWidget.Shape.Pill, 'rounded': VoicePillWidget.Shape.Rounded}.get(value.strip().lower(), VoicePillWidget.Shape.Pill)
        return VoicePillWidget.Shape(int(value))

    @staticmethod
    def _toMode(value):
        """
        :param value: Mode | int | str
        :return: VoicePillWidget.Mode
        """
        if hasattr(value, 'encode'):
            return {'auto': VoicePillWidget.Mode.Auto, 'toggle': VoicePillWidget.Mode.Toggle, 'hold': VoicePillWidget.Mode.Hold}.get(value.strip().lower(), VoicePillWidget.Mode.Auto)
        return VoicePillWidget.Mode(int(value))

    @staticmethod
    def _toReactive(value):
        """
        :param value: Reactive | int | str
        :return: VoicePillWidget.Reactive
        """
        if hasattr(value, 'encode'):
            return {'simulated': VoicePillWidget.Reactive.Simulated, 'mic': VoicePillWidget.Reactive.Mic, 'external': VoicePillWidget.Reactive.External}.get(value.strip().lower(), VoicePillWidget.Reactive.Simulated)
        return VoicePillWidget.Reactive(int(value))

    # ---------- Helpers ----------
    def _dims(self):
        """
        :return: dict
        """
        s = float(self.__m_size)  # type: float
        ts = max(10, round(s * 0.36))  # type: float
        clockW = (round(ts * 2.5) + 4) if self.__m_showTime else 0.0  # type: float
        waveW = round(s * 1.9) if self.__m_waveform else 0.0  # type: float
        return dict(s=s, ts=ts, clockW=clockW, waveW=waveW, extra=clockW + waveW,
                    radius=round(s * 0.29) if self.__m_shape == VoicePillWidget.Rounded else s / 2.0)

    def _button(self):
        """
        :return: QRectF
        """
        d = self._dims()  # type: dict
        return QRectF(self.width() - d['s'] - 10, (self.height() - d['s']) / 2.0, d['s'], d['s'])

    def _transition(self, instant):
        """
        :param instant: (bool) keyboard: no transitions.
        :return:
        """
        now = self.__m_motion.now()  # type: float
        on = 1.0 if self.__m_listening else 0.0  # type: float
        self.__m_open.tweenTo(on, now, 0.0 if (instant or self.__m_reduce) else self.__m_openDuration / 1000.0,
                              self.__m_easeOut)
        self.__m_state.tweenTo(on, now, 0.0 if instant else 0.2, self.__m_easeOut)
        self.__m_motion.kick()

    def _begin(self, kind):
        """
        :param kind: (str | unicode | QString) 'pointer' | 'key'.
        :return:
        """
        if self.__m_listening or not self.isEnabled():
            return
        self.__m_listening = True  # type: bool
        self.__m_hist = []  # type: list
        self.__m_tick = 0  # type: int
        self.__m_acc = 0.0  # type: float
        self.__m_env = 0.0  # type: float
        self.__m_startedAt = self.__m_motion.now()  # type: float
        self._transition(kind == 'key')
        source = ['simulated', 'mic', 'external'][int(self.__m_reactive)]  # type: str
        if self.__m_reactive == VoicePillWidget.Mic:
            if self.__m_mic is None:
                self.__m_mic = MicMeter(self)  # type: MicMeter | None
            if not self.__m_mic.start():
                source = 'simulated'
        self.started.emit(source)

    def _end(self, reason):
        """
        :param reason: str | unicode | QString
        :return: None
        """
        if not self.__m_listening:
            return
        self.__m_listening = False  # type: bool
        if self.__m_mic is not None:
            self.__m_mic.stop()
        self._transition(reason in ('key', 'escape'))
        self.stopped.emit(reason, int(round((self.__m_motion.now() - self.__m_startedAt) * 1000)))

    def _settleSlide(self):
        """
        :return:
        """
        self.__m_sliding = False  # type: bool
        self.__m_cancel = 0.0  # type: float
        self.__m_slide.tweenTo(0.0, self.__m_motion.now(), 0.24, self.__m_easeOut)
        self.__m_motion.kick()

    def _frame(self, now, dt):
        """
        Envelope follower, clock and waveform history.
        :param now: float | int
        :param dt: float | int
        :return: bool
        """
        dt = min(dt, 0.05)  # type: float
        target = 0.0  # type: float
        if self.__m_listening:
            if self.__m_reactive == VoicePillWidget.External:
                target = self.__m_external
            elif self.__m_reactive == VoicePillWidget.Mic and self.__m_mic is not None and self.__m_mic.ok:
                target = self.__m_mic.level
            else:
                target = simulatedLevel(now - self.__m_startedAt)
        target = min(1.0, target * self.__m_sensitivity)
        tau = max(1.0, self.__m_attack if target > self.__m_env else self.__m_release) / 1000.0  # type: float
        self.__m_env += (target - self.__m_env) * (1 - exp(-dt / tau))
        if self.__m_listening and self.__m_waveform:
            self.__m_acc = max(self.__m_acc, self.__m_env)
            self.__m_tick = (self.__m_tick + 1) % WAVE_EVERY
            if self.__m_tick == 0:
                self.__m_hist.append(self.__m_acc)
                self.__m_acc = 0.0
                if len(self.__m_hist) > WAVE_MAX:
                    self.__m_hist.pop(0)
        return self.__m_listening

    # ---------- Public API ----------
    def isListening(self):
        """
        :return: bool
        """
        return self.__m_listening

    @pyqtSlot(float)
    def setInputLevel(self, level):
        """
        Feed a level (0..1) for reactive='external'.
        :param level: float | int
        :return:
        """
        self.__m_external = clamp01(level)  # type: float

    @pyqtSlot()
    def stop(self):
        """
        :return:
        """
        self._end('programmatic')

    # ---------- Qt overrides ----------
    def sizeHint(self):
        """
        :return: QSize
        """
        d = self._dims()  # type: dict
        return QSize(int(d['s'] + self.__m_reach + d['extra'] + 20), int(d['s']) + 20)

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
        super(VoicePillWidget, self).changeEvent(event)
        if event.type() == QEvent.EnabledChange and not self.isEnabled():
            self._end('disabled')
        elif event.type() == QEvent.ActivationChange and not self.window().isActiveWindow() and self.__m_down:
            self._end('blur')

    def mouseMoveEvent(self, e):
        """
        :param e: QMouseEvent
        :return:
        """
        if not self.__m_down:
            on = self._button().adjusted(-8, -8, 8, 8).contains(e.localPos())  # type: bool
            self.__m_hover.tweenTo(1.0 if on else 0.0, self.__m_motion.now(), 0.15, self.__m_ease)
            self.__m_motion.kick()
            super(VoicePillWidget, self).mouseMoveEvent(e)
            return
        if not self.__m_slideToCancel or not self.__m_listening or not self.__m_ownPress:
            return
        dx = e.localPos().x() - self.__m_downX  # type: float
        if not self.__m_sliding and dx > -SLIDE_MIN:
            return
        self.__m_sliding = True  # type: bool
        pull = min(self.__m_cancelDistance + 24, max(0.0, -dx))  # type: float
        self.__m_slide.jump(-pull)
        self.__m_cancel = min(1.0, pull / self.__m_cancelDistance)  # type: float
        if self.__m_cancel >= 1:
            self._settleSlide()
            self._end('cancel')
        self.update()

    def leaveEvent(self, e):
        """
        :param e: QEvent
        :return:
        """
        self.__m_hover.tweenTo(0.0, self.__m_motion.now(), 0.15, self.__m_ease)
        self.__m_motion.kick()
        super(VoicePillWidget, self).leaveEvent(e)

    def mousePressEvent(self, e):
        """
        :param e: QMouseEvent
        :return:
        """
        if e.button() != Qt.LeftButton or self.__m_down or not self._button().adjusted(-8, -8, 8, 8).contains(e.localPos()):
            super(VoicePillWidget, self).mousePressEvent(e)
            return
        self.setFocus(Qt.MouseFocusReason)
        self.__m_down = True  # type: bool
        self.__m_downX = e.localPos().x()  # type: float
        self.__m_downAt = self.__m_motion.now()  # type: float
        if not self.__m_reduce:
            self.__m_press.tweenTo(self.__m_pressScale, self.__m_motion.now(), 0.16, self.__m_easeOut)
        self.__m_ownPress = not self.__m_listening  # type: bool
        if not self.__m_listening:
            self._begin('pointer')
        self.__m_motion.kick()
        e.accept()

    def mouseReleaseEvent(self, e):
        """
        :param e: QMouseEvent
        :return:
        """
        if e.button() != Qt.LeftButton or not self.__m_down:
            super(VoicePillWidget, self).mouseReleaseEvent(e)
            return
        self.__m_down = False  # type: bool
        self.__m_press.tweenTo(1.0, self.__m_motion.now(), 0.16, self.__m_easeOut)
        if self.__m_sliding:
            self._settleSlide()
        if not self.__m_listening:
            return
        held = (self.__m_motion.now() - self.__m_downAt) * 1000.0  # type: float
        isHold = self.__m_mode == VoicePillWidget.Hold or (self.__m_mode == VoicePillWidget.Auto and
                                                          held >= self.__m_holdAfter)  # type: bool
        if self.__m_ownPress:
            if isHold:
                self._end('release')
        else:
            self._end('tap' if held < self.__m_holdAfter else 'release')

    def keyPressEvent(self, e):
        """
        :param e: QKeyEvent
        :return:
        """
        if e.key() == Qt.Key_Escape:
            self._end('escape')
        elif e.key() in (Qt.Key_Space, Qt.Key_Return, Qt.Key_Enter) and not e.isAutoRepeat():
            if self.__m_listening:
                self._end('key')
            else:
                self._begin('key')
        else:
            super(VoicePillWidget, self).keyPressEvent(e)
            return
        e.accept()

    # ---------- Painting ----------
    def paintEvent(self, event):
        """
        :param event: QPaintEvent
        :return:
        """
        d = self._dims()  # type: dict
        p = QPainter(self)  # type: QPainter
        p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing, True)
        if not self.isEnabled():
            p.setOpacity(0.55)
        b = self._button()  # type: QRectF
        sc = self.__m_press.get()  # type: float
        p.translate(b.center())
        p.scale(sc, sc)
        p.translate(-b.center())
        r = d['radius']  # type: float
        span = self.__m_reach + d['extra']  # type: float
        o = clamp01(self.__m_open.get())  # type: float
        cap = QRectF(b.left() - span * o, b.top(), b.width() + span * o, b.height())  # type: QRectF
        cp = QPainterPath()  # type: QPainterPath
        cp.addRoundedRect(cap, r, r)
        hv = clamp01(self.__m_hover.get()) * (1 - o)  # type: float
        p.fillPath(cp, mixColor(self.__m_iconColor, self.__m_background, 0.1 * hv))
        st = clamp01(self.__m_state.get())  # type: float
        ink = mixColor(self.__m_accentColor, self.__m_iconColor, st)  # type: QColor
        slide = self.__m_slide.get()  # type: float
        fade = st * (1.0 - self.__m_cancel)  # type: float
        p.save()
        p.setClipPath(cp)
        # Clock.
        if self.__m_showTime and fade > 0:
            tf = pxFont(self, d['ts'], QFont.Weight(500))  # type: QFont
            p.setFont(tf)
            p.setOpacity(p.opacity() * fade)
            p.setPen(self.__m_accentColor)
            txt = clockText((self.__m_motion.now() - self.__m_startedAt) * 1000.0) if self.__m_listening else '0:00'
            p.drawText(QRectF(b.left() - d['clockW'] + slide, b.top(), d['clockW'], b.height()), Qt.AlignCenter, txt)
            p.setOpacity(1.0 if self.isEnabled() else 0.55)
        # Waveform.
        if self.__m_waveform and fade > 0 and self.__m_hist:
            wr = QRectF(b.left() - d['clockW'] - d['waveW'] + slide, b.top() + b.height() * 0.18, d['waveW'],
                        b.height() * 0.64)  # type: QRectF
            bw, stp = 2.0, 3.0
            shift = self.__m_tick / float(WAVE_EVERY) * stp  # type: float
            p.setPen(Qt.NoPen)
            base = p.opacity()  # type: float
            for i in range(len(self.__m_hist)):
                v = self.__m_hist[len(self.__m_hist) - 1 - i]  # type: float
                x = wr.width() - (i + 1) * stp - shift  # type: float
                if x + bw < 0:
                    break
                h = max(bw, (self.__m_floor + (1 - self.__m_floor) * v) * wr.height())  # type: float
                t = clamp01((x + bw / 2.0) / (wr.width() * 0.55))  # type: float
                f = t * t * (3 - 2 * t)  # type: float
                p.setOpacity(base * fade * (0.35 + 0.65 * v) * f)
                bp = QPainterPath()  # type: QPainterPath
                bp.addRoundedRect(QRectF(wr.left() + x, wr.center().y() - h / 2.0, bw, h), bw / 2.0, bw / 2.0)
                p.fillPath(bp, self.__m_accentColor)
            p.setOpacity(base)
        # Slide-to-cancel hint.
        if self.__m_slideToCancel and self.__m_cancel > 0:
            cf = pxFont(self, d['ts'], QFont.Weight(500))  # type: QFont
            p.setOpacity(self.__m_cancel)
            p.setFont(cf)
            p.setPen(self.__m_accentColor)
            cw = 12 + 3 + textWidth(cf, 'Cancel')  # type: float
            area = QRectF(b.left() - d['extra'], b.top(), d['extra'], b.height())  # type: QRectF
            x0 = area.center().x() - cw / 2.0  # type: float
            drawIcon(p, QRectF(x0, area.center().y() - 6, 12, 12), 'ArrowLeft01Icon', self.__m_accentColor, 2.2)
            p.drawText(QRectF(x0 + 15, area.top(), cw, area.height()), Qt.AlignLeft | Qt.AlignVCenter, 'Cancel')
            p.setOpacity(1.0)
        p.restore()
        # Glyph: mic -> stop square.
        g = b.translated(slide, 0)  # type: QRectF
        ic = round(d['s'] * 0.54)  # type: float
        if st < 1:
            p.save()
            p.setOpacity(p.opacity() * (1 - st))
            s2 = 1.0 if self.__m_reduce else 1.0 - 0.3 * st  # type: float
            p.translate(g.center())
            p.scale(s2, s2)
            p.translate(-g.center())
            drawIcon(p, QRectF(g.center().x() - ic / 2.0, g.center().y() - ic / 2.0, ic, ic), 'Mic01Icon', ink, 2)
            p.restore()
        if st > 0:
            sq = round(d['s'] * 0.32) * (1.0 if self.__m_reduce else 0.6 + 0.4 * st)  # type: float
            p.save()
            p.setOpacity(p.opacity() * st)
            sp = QPainterPath()  # type: QPainterPath
            sp.addRoundedRect(QRectF(g.center().x() - sq / 2.0, g.center().y() - sq / 2.0, sq, sq), sq * 0.22, sq * 0.22)
            p.fillPath(sp, ink)
            p.restore()
        p.end()

    # ---------- Options ----------
    def getAccentColor(self):
        """
        :return: QColor
        """
        return self.__m_accentColor

    @pyqtSlot(QColor)
    @pyqtSlot(Qt.GlobalColor)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setAccentColor(self, accentColor):
        """
        :param accentColor: QColor | Qt.GlobalColor | int | str | QString
        :return:
        """
        accentColor = accentColor if isinstance(accentColor, QColor) else QColor(accentColor)  # type: QColor
        if accentColor == self.__m_accentColor:
            return
        self.__m_accentColor = accentColor  # type: QColor
        self.update()

    def getIconColor(self):
        """
        :return: QColor
        """
        return self.__m_iconColor

    @pyqtSlot(QColor)
    @pyqtSlot(Qt.GlobalColor)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setIconColor(self, iconColor):
        """
        :param iconColor: QColor | Qt.GlobalColor | int | str | QString
        :return:
        """
        iconColor = iconColor if isinstance(iconColor, QColor) else QColor(iconColor)  # type: QColor
        if iconColor == self.__m_iconColor:
            return
        self.__m_iconColor = iconColor  # type: QColor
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

    def getPillSize(self):
        """
        :return: int
        """
        return self.__m_size

    @pyqtSlot(int)
    def setPillSize(self, size):
        """
        :param size: int
        :return:
        """
        size = max(16, int(size))  # type: int
        if size == self.__m_size:
            return
        self.__m_size = size  # type: int
        self.updateGeometry()
        self.update()

    def getShape(self):
        """
        :return: VoicePillWidget.Shape
        """
        return self.__m_shape

    @pyqtSlot(Shape)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setShape(self, shape):
        """
        :param shape: Shape | int | str
        :return:
        """
        shape = self._toShape(shape)  # type: Shape
        if shape == self.__m_shape:
            return
        self.__m_shape = shape  # type: Shape
        self.update()

    def getReach(self):
        """
        :return: float | int
        """
        return self.__m_reach

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setReach(self, reach):
        """
        :param reach: float | int
        :return:
        """
        reach = float(reach)  # type: float
        if reach == self.__m_reach:
            return
        self.__m_reach = reach  # type: float
        self.updateGeometry()
        self.update()

    def isShowTime(self):
        """
        :return: bool
        """
        return self.__m_showTime

    @pyqtSlot(bool)
    @pyqtSlot(int)
    def setShowTime(self, showTime):
        """
        :param showTime: bool
        :return:
        """
        showTime = bool(showTime)  # type: bool
        if showTime == self.__m_showTime:
            return
        self.__m_showTime = showTime  # type: bool
        self.updateGeometry()
        self.update()

    def isWaveform(self):
        """
        :return: bool
        """
        return self.__m_waveform

    @pyqtSlot(bool)
    @pyqtSlot(int)
    def setWaveform(self, waveform):
        """
        :param waveform: bool
        :return:
        """
        waveform = bool(waveform)  # type: bool
        if waveform == self.__m_waveform:
            return
        self.__m_waveform = waveform  # type: bool
        self.updateGeometry()
        self.update()

    def isSlideToCancel(self):
        """
        :return: bool
        """
        return self.__m_slideToCancel

    @pyqtSlot(bool)
    @pyqtSlot(int)
    def setSlideToCancel(self, slideToCancel):
        """
        :param slideToCancel: bool
        :return:
        """
        slideToCancel = bool(slideToCancel)  # type: bool
        if slideToCancel == self.__m_slideToCancel:
            return
        self.__m_slideToCancel = slideToCancel  # type: bool
        self.update()

    def getCancelDistance(self):
        """
        :return: float | int
        """
        return self.__m_cancelDistance

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setCancelDistance(self, cancelDistance):
        """
        :param cancelDistance: float | int
        :return:
        """
        cancelDistance = max(8.0, float(cancelDistance))  # type: float
        if cancelDistance == self.__m_cancelDistance:
            return
        self.__m_cancelDistance = cancelDistance  # type: float
        self.update()

    def getAttack(self):
        """
        :return: float | int
        """
        return self.__m_attack

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setAttack(self, attack):
        """
        :param attack: float | int
        :return:
        """
        attack = float(attack)  # type: float
        if attack == self.__m_attack:
            return
        self.__m_attack = attack  # type: float
        self.update()

    def getRelease(self):
        """
        :return: float | int
        """
        return self.__m_release

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setRelease(self, release):
        """
        :param release: float | int
        :return:
        """
        release = float(release)  # type: float
        if release == self.__m_release:
            return
        self.__m_release = release  # type: float
        self.update()

    def getSensitivity(self):
        """
        :return: float | int
        """
        return self.__m_sensitivity

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setSensitivity(self, sensitivity):
        """
        :param sensitivity: float | int
        :return:
        """
        sensitivity = float(sensitivity)  # type: float
        if sensitivity == self.__m_sensitivity:
            return
        self.__m_sensitivity = sensitivity  # type: float
        self.update()

    def getFloor(self):
        """
        :return: float | int
        """
        return self.__m_floor

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setFloor(self, floor):
        """
        :param floor: float | int
        :return:
        """
        floor = float(floor)  # type: float
        if floor == self.__m_floor:
            return
        self.__m_floor = floor  # type: float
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
        openDuration = max(0, int(openDuration))  # type: int
        if openDuration == self.__m_openDuration:
            return
        self.__m_openDuration = openDuration  # type: int
        self.update()

    def getPressScale(self):
        """
        :return: float | int
        """
        return self.__m_pressScale

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setPressScale(self, pressScale):
        """
        :param pressScale: float | int
        :return:
        """
        pressScale = float(pressScale)  # type: float
        if pressScale == self.__m_pressScale:
            return
        self.__m_pressScale = pressScale  # type: float
        self.update()

    def getMode(self):
        """
        :return: VoicePillWidget.Mode
        """
        return self.__m_mode

    @pyqtSlot(Mode)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setMode(self, mode):
        """
        :param mode: Mode | int | str
        :return:
        """
        mode = self._toMode(mode)  # type: Mode
        if mode == self.__m_mode:
            return
        self.__m_mode = mode  # type: Mode
        self.update()

    def getHoldAfter(self):
        """
        :return: int
        """
        return self.__m_holdAfter

    @pyqtSlot(int)
    def setHoldAfter(self, holdAfter):
        """
        :param holdAfter: int
        :return:
        """
        holdAfter = max(0, int(holdAfter))  # type: int
        if holdAfter == self.__m_holdAfter:
            return
        self.__m_holdAfter = holdAfter  # type: int
        self.update()

    def getReactive(self):
        """
        :return: VoicePillWidget.Reactive
        """
        return self.__m_reactive

    @pyqtSlot(Reactive)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setReactive(self, reactive):
        """
        :param reactive: Reactive | int | str
        :return:
        """
        reactive = self._toReactive(reactive)  # type: Reactive
        if reactive == self.__m_reactive:
            return
        self.__m_reactive = reactive  # type: Reactive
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
    Q_ENUMS(Shape)
    Q_ENUMS(Mode)
    Q_ENUMS(Reactive)
    accentColor = pyqtProperty(QColor, fget=getAccentColor, fset=setAccentColor)  # type: pyqtProperty
    iconColor = pyqtProperty(QColor, fget=getIconColor, fset=setIconColor)  # type: pyqtProperty
    background = pyqtProperty(QColor, fget=getBackground, fset=setBackground)  # type: pyqtProperty
    pillSize = pyqtProperty(int, fget=getPillSize, fset=setPillSize)  # type: pyqtProperty
    shape = pyqtProperty(Shape, fget=getShape, fset=setShape)  # type: pyqtProperty
    reach = pyqtProperty(float, fget=getReach, fset=setReach)  # type: pyqtProperty
    showTime = pyqtProperty(bool, fget=isShowTime, fset=setShowTime)  # type: pyqtProperty
    waveform = pyqtProperty(bool, fget=isWaveform, fset=setWaveform)  # type: pyqtProperty
    slideToCancel = pyqtProperty(bool, fget=isSlideToCancel, fset=setSlideToCancel)  # type: pyqtProperty
    cancelDistance = pyqtProperty(float, fget=getCancelDistance, fset=setCancelDistance)  # type: pyqtProperty
    attack = pyqtProperty(float, fget=getAttack, fset=setAttack)  # type: pyqtProperty
    release = pyqtProperty(float, fget=getRelease, fset=setRelease)  # type: pyqtProperty
    sensitivity = pyqtProperty(float, fget=getSensitivity, fset=setSensitivity)  # type: pyqtProperty
    floor = pyqtProperty(float, fget=getFloor, fset=setFloor)  # type: pyqtProperty
    openDuration = pyqtProperty(int, fget=getOpenDuration, fset=setOpenDuration)  # type: pyqtProperty
    pressScale = pyqtProperty(float, fget=getPressScale, fset=setPressScale)  # type: pyqtProperty
    mode = pyqtProperty(Mode, fget=getMode, fset=setMode)  # type: pyqtProperty
    holdAfter = pyqtProperty(int, fget=getHoldAfter, fset=setHoldAfter)  # type: pyqtProperty
    reactive = pyqtProperty(Reactive, fget=getReactive, fset=setReactive)  # type: pyqtProperty
    disabled = pyqtProperty(bool, fget=isDisabled, fset=QWidget.setDisabled)  # type: pyqtProperty
    ariaLabel = pyqtProperty('QString', fget=getAriaLabel, fset=setAriaLabel)  # type: pyqtProperty
