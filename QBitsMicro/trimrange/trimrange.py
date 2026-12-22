# -*- coding: utf-8 -*-
"""
TrimRangeWidget: Waveform editor with draggable trim handles, a movable range and audio preview.
Ported from React Bits "Micro" by David Haz.
"""
from ManyQt.QtCore import Qt, QRectF, QPointF, QSize, QEvent, pyqtSignal, pyqtSlot, pyqtProperty, QTimer, \
    QElapsedTimer
from ManyQt.QtGui import QPainter, QColor, QPen, QFont, QFontMetricsF
from ManyQt.QtWidgets import QWidget
from math import exp, cos, sin, floor, pi
from os import environ
from ManyQt.QtCore import QBuffer, QIODevice
from array import array

NOTES = [196, 293.66, 392, 493.88, 440, 392, 329.63, 293.66, 164.81, 246.94, 329.63, 392, 493.88, 392, 329.63, 246.94]


def envelope(t):
    beat = int(t / 0.375)
    elapsed = t - beat * 0.375
    strength = 0.15 + 0.7 * abs(sin(beat * 0.185 + 0.15) * cos(beat * 0.352 - 1.6)) + 0.15 * sin(beat * 2.71) ** 2
    return strength * min(1, elapsed * 90, (0.375 - elapsed) * 60) * exp(-elapsed * 6)


def clockText(t, precision):
    t = round(t, precision)
    return '%d:%0*.*f' % (t // 60, precision + 3 if precision else 2, precision, t % 60)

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


class TrimRangeWidget(QWidget):
    """
    Waveform editor with draggable trim handles, a movable range and audio preview.
    """

    valueChanged = pyqtSignal(object)  # type: pyqtSignal
    committed = pyqtSignal(object)  # type: pyqtSignal

    def __init__(self, *args, **kwargs):
        """
        :param valueChanged: callable | None (alias: onChange)
        :param committed: callable | None (alias: onCommit)
        :param audioBuffer: object
        :param samples: object
        :param value: object
        :param duration: float
        :param minLength: float
        :param step: float
        :param accentColor: QColor
        :param mutedColor: QColor
        :param inkColor: QColor
        :param surfaceColor: QColor
        :param trackColor: QColor
        :param bars: int
        :param height: int
        :param barRadius: int
        :param handleWidth: int
        :param moveSelection: bool
        :param showTimes: bool
        :param showRuler: bool
        :param showPreview: bool
        :param ariaLabel: str
        :param disabled: bool
        :param args: any
        :param kwargs: any
        """
        audioBuffer = kwargs.pop('audioBuffer', None)  # type: object
        samples = kwargs.pop('samples', None)  # type: object
        value = kwargs.pop('value', kwargs.pop('defaultValue', None))  # type: object
        duration = kwargs.pop('duration', 30)  # type: float
        minLength = kwargs.pop('minLength', 1)  # type: float
        step = kwargs.pop('step', 0.1)  # type: float
        accentColor = kwargs.pop('accentColor', '#9acbff')  # type: QColor
        mutedColor = kwargs.pop('mutedColor', '#525259')  # type: QColor
        inkColor = kwargs.pop('inkColor', '#f7f7f8')  # type: QColor
        surfaceColor = kwargs.pop('surfaceColor', '#1b1b1e')  # type: QColor
        trackColor = kwargs.pop('trackColor', '#0e0e10')  # type: QColor
        bars = kwargs.pop('bars', 128)  # type: int
        trackHeight = kwargs.pop('height', kwargs.pop('trackHeight', 78))  # type: int
        barRadius = kwargs.pop('barRadius', 2)  # type: int
        handleWidth = kwargs.pop('handleWidth', 14)  # type: int
        moveSelection = kwargs.pop('moveSelection', True)  # type: bool
        showTimes = kwargs.pop('showTimes', True)  # type: bool
        showRuler = kwargs.pop('showRuler', True)  # type: bool
        showPreview = kwargs.pop('showPreview', True)  # type: bool
        disabled = kwargs.pop('disabled', False)  # type: bool
        ariaLabel = kwargs.pop('ariaLabel', 'Trim audio')  # type: str
        valueChanged = kwargs.pop('valueChanged', kwargs.pop('onChange', None))
        committed = kwargs.pop('committed', kwargs.pop('onCommit', None))
        super(TrimRangeWidget, self).__init__(*args, **kwargs)
        self.__m_audioBuffer = audioBuffer  # type: object
        self.__m_samples = samples  # type: object
        self.__m_value = value  # type: object
        self.__m_duration = max(0.001, float(duration))  # type: float
        self.__m_minLength = max(0, float(minLength))  # type: float
        self.__m_step = max(0.001, float(step))  # type: float
        self.__m_accentColor = QColor(accentColor)  # type: QColor
        self.__m_mutedColor = QColor(mutedColor)  # type: QColor
        self.__m_inkColor = QColor(inkColor)  # type: QColor
        self.__m_surfaceColor = QColor(surfaceColor)  # type: QColor
        self.__m_trackColor = QColor(trackColor)  # type: QColor
        self.__m_bars = max(1, int(bars))  # type: int
        self.__m_trackHeight = max(1, int(trackHeight))  # type: int
        self.__m_barRadius = max(0, int(barRadius))  # type: int
        self.__m_handleWidth = clamp(int(handleWidth), 10, 28)  # type: int
        self.__m_moveSelection = bool(moveSelection)  # type: bool
        self.__m_showTimes = bool(showTimes)  # type: bool
        self.__m_showRuler = bool(showRuler)  # type: bool
        self.__m_showPreview = bool(showPreview)  # type: bool
        self.__m_ariaLabel = ariaLabel  # type: str
        self.__m_reduced = prefersReducedMotionEnv()  # type: bool
        self.__m_clock = MotionClock(self, self._frame)  # type: MotionClock
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMouseTracking(True)
        self.setAccessibleName(self.__m_ariaLabel or 'TrimRange')
        self.__m_handle = 0
        self.__m_drag = None
        self.__m_player = self.__m_buffer = None
        self.__m_unavailable = False
        self.__m_cursor = None
        self._changed('audioBuffer')
        self.setDisabled(disabled)
        if callable(valueChanged):
            self.valueChanged.connect(valueChanged)
        if callable(committed):
            self.committed.connect(committed)

    def _changed(self, option):
        if option in ('audioBuffer', 'duration', 'minLength', 'value', 'samples', 'showPreview'):
            self.stop()
            self.__m_unavailable = False
            self.__m_cursor = None
        self.setAccessibleName(self.__m_ariaLabel)
        audio = self.__m_audioBuffer
        if audio:
            self.__m_duration = max(0.001, len(audio['samples']) / float(max(1, audio['sampleRate'])))
        total = self.__m_duration
        if self.__m_value is None:
            self.__m_value = [total * 0.2, total * 0.75]
        lo, hi = self.__m_value
        minimum = min(self.__m_minLength, total)
        start = clamp(float(lo), 0, total - minimum)
        self.__m_value = [start, clamp(float(hi), start + minimum, total)]
        if option in ('audioBuffer', 'samples', 'bars'):
            data = self.__m_samples
            if data is None:
                data = audio['samples'] if audio else [envelope(i * 0.01) for i in range(3000)]
            count = clamp(self.__m_bars, 8, 300)
            peaks = []
            for i in range(count):
                a = i * len(data) // count
                b = max(a + 1, (i + 1) * len(data) // count)
                peaks.append(max([abs(v) for v in data[a:b]] or [0]))
            peak = max(0.001, max(peaks))
            self.__m_peaks = [clamp(v / peak, 0.035, 1.0) for v in peaks]

    def _playable(self):
        return self.__m_showPreview and (self.__m_audioBuffer is not None or
                                         (self.__m_samples is None and self.__m_duration == 30))

    def sizeHint(self):
        return QSize(406, self.__m_trackHeight + 32 + 34 * self.__m_showRuler + 38 * (self.__m_showTimes or self._playable()))

    def _track(self):
        offset = 16 + 34 * self.__m_showRuler
        return QRectF(21, offset, max(1, self.width() - 42), self.__m_trackHeight)

    def _shift(self, points, part, delta):
        lo, hi = points
        step = self.__m_step
        minimum = min(self.__m_minLength, self.__m_duration)

        def snap(x):
            return round(floor(x / step + 0.5) * step, 6)

        if part == 0:
            lo = clamp(snap(lo + delta), 0, hi - minimum)
        elif part == 1:
            hi = clamp(snap(hi + delta), lo + minimum, self.__m_duration)
        else:
            shift = clamp(snap(delta), -lo, self.__m_duration - hi)
            lo, hi = lo + shift, hi + shift
        result = [round(lo, 6), round(hi, 6)]
        if result != self.__m_value:
            self.setValue(result)
            self.valueChanged.emit(self.getValue())

    def focusNextPrevChild(self, forward):
        if self.hasFocus() and self.__m_handle == (0 if forward else 1):
            self.__m_handle = 1 - self.__m_handle
            self.update()
            return True
        return super(TrimRangeWidget, self).focusNextPrevChild(forward)

    def keyPressEvent(self, e):
        step = self.__m_step
        keys = {Qt.Key_Left: -step, Qt.Key_Right: step, Qt.Key_Up: step, Qt.Key_Down: -step,
                Qt.Key_PageDown: -10 * step, Qt.Key_PageUp: 10 * step,
                Qt.Key_Home: -self.__m_duration - step, Qt.Key_End: self.__m_duration + step}
        if e.key() == Qt.Key_Space:
            self.togglePreview()
        elif e.key() in keys:
            part = 2 if self.__m_moveSelection and e.modifiers() & Qt.ShiftModifier else self.__m_handle
            self._shift(self.__m_value, part, keys[e.key()])
            self.committed.emit(self.getValue())
        else:
            super(TrimRangeWidget, self).keyPressEvent(e)

    def mousePressEvent(self, e):
        if e.button() != Qt.LeftButton:
            return
        r = self._track()
        if not r.adjusted(-14, -4, 14, 4).contains(QPointF(e.pos())):
            if e.y() > r.bottom() and e.x() < 64:
                self.togglePreview()
            return
        t = (e.x() - r.x()) * self.__m_duration / r.width()
        lo, hi = self.__m_value
        part = 0 if t < (lo + hi) * 0.5 else 1
        if abs(t - self.__m_value[part]) * r.width() > self.__m_duration * self.__m_handleWidth * 0.5:
            if self.__m_moveSelection and lo < t < hi:
                part = 2
            else:
                self._shift(self.__m_value, part, t - self.__m_value[part])
        if part != 2:
            self.__m_handle = part
        self.__m_drag = (e.x(), part, self.getValue())
        self.update()

    def mouseMoveEvent(self, e):
        if self.__m_drag:
            x, part, points = self.__m_drag
            self._shift(points, part, (e.x() - x) * self.__m_duration / self._track().width())

    def mouseReleaseEvent(self, e):
        if self.__m_drag and e.button() == Qt.LeftButton:
            x, part, points = self.__m_drag
            self.__m_drag = None
            if self._playable() and part == 2 and abs(e.x() - x) < 3 and points == self.__m_value:
                self.stop()
                r = self._track()
                self.__m_cursor = clamp((x - r.x()) * self.__m_duration / r.width(), *points)
            else:
                self.committed.emit(self.getValue())
            self.update()

    def hideEvent(self, e):
        self.stop()
        self.__m_drag = None

    def changeEvent(self, e):
        if e.type() == QEvent.EnabledChange and not self.isEnabled():
            self.stop()
            self.__m_drag = None
        super(TrimRangeWidget, self).changeEvent(e)

    @pyqtSlot()
    def stop(self):
        if self.__m_player is not None:
            self.__m_player.stop()
            self.__m_player.deleteLater()
            self.__m_player = None
        if self.__m_buffer is not None:
            self.__m_buffer.close()
            self.__m_buffer.deleteLater()
            self.__m_buffer = None
        self.update()

    @pyqtSlot()
    def togglePreview(self):
        """Preview mono PCM. audioBuffer is a dict with normalized samples and sampleRate in Hz."""
        if not self._playable() or not self.isEnabled():
            return
        if self.__m_player is not None:
            self.stop()
            return
        lo, hi = self.__m_value
        if hi <= lo:
            return
        self.__m_from = self.__m_cursor if self.__m_cursor is not None and self.__m_cursor < hi else lo
        try:
            from ManyQt.QtMultimedia import QAudioDeviceInfo, QAudioFormat, QAudioOutput
            audio = self.__m_audioBuffer
            rate = int(audio['sampleRate']) if audio else 12000
            fmt = QAudioFormat()
            fmt.setChannelCount(1)
            fmt.setSampleRate(rate)
            fmt.setSampleSize(16)
            fmt.setCodec('audio/pcm')
            fmt.setByteOrder(QAudioFormat.LittleEndian)
            fmt.setSampleType(QAudioFormat.SignedInt)
            device = QAudioDeviceInfo.defaultOutputDevice()
            if device.isNull() or not device.isFormatSupported(fmt):
                raise RuntimeError('No compatible audio output')
            pcm = array('h')
            first, last = int(self.__m_from * rate), int(hi * rate)
            for i in range(first, last):
                if audio:
                    sample = audio['samples'][i]
                else:
                    t = i / float(rate)
                    phase = t * 2 * pi * NOTES[int(t / 0.375) % len(NOTES)]
                    sample = 0.22 * envelope(t) * (sin(phase) + 0.2 * sin(2 * phase))
                fade = min(1.0, min(i - first, last - i) / (0.008 * rate))
                pcm.append(int(32767 * clamp(sample, -1, 1) * fade))
            from sys import byteorder
            if byteorder == 'big':
                pcm.byteswap()
            self.__m_buffer = QBuffer(self)
            self.__m_buffer.setData(pcm.tobytes() if hasattr(pcm, 'tobytes') else pcm.tostring())
            self.__m_buffer.open(QIODevice.ReadOnly)
            self.__m_player = QAudioOutput(device, fmt, self)
            self.__m_player.start(self.__m_buffer)
            self.__m_unavailable = False
            self.__m_clock.kick()
        except (ImportError, RuntimeError, AttributeError):
            self.stop()
            self.__m_unavailable = True
            self.update()

    def _frame(self, now, dt):
        if self.__m_player is None:
            return False
        from ManyQt.QtMultimedia import QAudio
        self.__m_cursor = self.__m_from + self.__m_player.processedUSecs() / 1000000.0
        if self.__m_player.state() in (QAudio.IdleState, QAudio.StoppedState) or self.__m_cursor >= self.__m_value[1]:
            self.__m_unavailable = self.__m_player.error() != QAudio.NoError
            self.stop()
            self.__m_cursor = None
            return False
        return True

    def _paint(self, p, w, h):
        r = self._track()
        ink, accent = self.__m_inkColor, self.__m_accentColor
        box(p, QRectF(0, 0, w, h), self.__m_surfaceColor, 20)
        box(p, r, self.__m_trackColor, 8)
        lo, hi = self.__m_value
        scale = r.width() / self.__m_duration
        start, end = r.x() + lo * scale, r.x() + hi * scale
        if self.__m_showRuler:
            for i in range(26):
                x = r.x() + r.width() * i / 25
                line(p, x, r.y() - 5, x, r.y() - (9 if i % 5 else 14), withAlpha(ink, 0.4), 1)
                if not i % 5:
                    caption(p, self, QRectF(x - 22, 13, 44, 20), clockText(self.__m_duration * i / 25, 0),
                            withAlpha(ink, 0.68), 11)
        box(p, QRectF(start, r.y(), end - start, r.height()), withAlpha(accent, 0.10), 0, accent, 1.5)
        dx = r.width() / len(self.__m_peaks)
        for i, peak in enumerate(self.__m_peaks):
            x = r.x() + dx * i
            bar = max(2, (r.height() - 12) * peak)
            rect = QRectF(x, r.center().y() - bar / 2, max(0.5, dx - min(1.3, dx * 0.38)), bar)
            box(p, rect, accent if start <= x <= end else self.__m_mutedColor, self.__m_barRadius)
        for i, x in enumerate([start, end]):
            d = self.__m_handleWidth
            grip = QRectF(x - d * 0.5, r.y() - 1, d, r.height() + 2)
            box(p, grip, accent, 5, ink if self.hasFocus() and i == self.__m_handle else None)
            line(p, x, r.center().y() - 7, x, r.center().y() + 7, self.__m_trackColor, 2)
        if self.__m_cursor is not None:
            x = r.x() + self.__m_cursor * scale
            line(p, x, r.y(), x, r.bottom(), ink, 2)
        if self._playable():
            button = QRectF(16, h - 43, 36, 31)
            box(p, button, withAlpha(ink, 0.1), 10)
            glyph = u'Ⅱ' if self.__m_player else u'▶'
            caption(p, self, button, '!' if self.__m_unavailable else glyph, ink)
        if self.__m_showTimes:
            precision = min(3, len(str(self.__m_step).rstrip('0').partition('.')[2]))
            text = u'%s   →   %s' % (clockText(lo, precision), clockText(hi, precision))
            caption(p, self, QRectF(58, h - 44, w - 160, 34), text, ink, 13)
            caption(p, self, QRectF(w - 100, h - 44, 84, 34), clockText(hi - lo, precision), accent, 13)

    def paintEvent(self, event):
        p = QPainter(self)  # type: QPainter
        try:
            p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
            if not self.isEnabled():
                p.setOpacity(0.48)
            self._paint(p, self.width(), self.height())
        finally:
            p.end()

    def getAudioBuffer(self):
        """
        :return: object
        """
        return self.__m_audioBuffer

    def setAudioBuffer(self, audioBuffer):
        """
        :param audioBuffer: object
        :return:
        """
        self.__m_audioBuffer = audioBuffer
        self._changed('audioBuffer')
        self.updateGeometry()
        self.update()

    def getSamples(self):
        """
        :return: object
        """
        return self.__m_samples

    def setSamples(self, samples):
        """
        :param samples: object
        :return:
        """
        self.__m_samples = samples
        self._changed('samples')
        self.updateGeometry()
        self.update()

    def getValue(self):
        """
        :return: object
        """
        return list(self.__m_value)

    def setValue(self, value):
        """
        :param value: object
        :return:
        """
        self.__m_value = value
        self._changed('value')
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

    def getMinLength(self):
        """
        :return: float
        """
        return self.__m_minLength

    def setMinLength(self, minLength):
        """
        :param minLength: float
        :return:
        """
        self.__m_minLength = max(0, float(minLength))
        self._changed('minLength')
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

    def getMutedColor(self):
        """
        :return: QColor
        """
        return QColor(self.__m_mutedColor)

    def setMutedColor(self, mutedColor):
        """
        :param mutedColor: QColor
        :return:
        """
        self.__m_mutedColor = QColor(mutedColor)
        self._changed('mutedColor')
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

    def getTrackColor(self):
        """
        :return: QColor
        """
        return QColor(self.__m_trackColor)

    def setTrackColor(self, trackColor):
        """
        :param trackColor: QColor
        :return:
        """
        self.__m_trackColor = QColor(trackColor)
        self._changed('trackColor')
        self.updateGeometry()
        self.update()

    def getBars(self):
        """
        :return: int
        """
        return self.__m_bars

    def setBars(self, bars):
        """
        :param bars: int
        :return:
        """
        self.__m_bars = max(1, int(bars))
        self._changed('bars')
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

    def getBarRadius(self):
        """
        :return: int
        """
        return self.__m_barRadius

    def setBarRadius(self, barRadius):
        """
        :param barRadius: int
        :return:
        """
        self.__m_barRadius = max(0, int(barRadius))
        self._changed('barRadius')
        self.updateGeometry()
        self.update()

    def getHandleWidth(self):
        """
        :return: int
        """
        return self.__m_handleWidth

    def setHandleWidth(self, handleWidth):
        """
        :param handleWidth: int
        :return:
        """
        self.__m_handleWidth = clamp(int(handleWidth), 10, 28)
        self._changed('handleWidth')
        self.updateGeometry()
        self.update()

    def isMoveSelection(self):
        """
        :return: bool
        """
        return self.__m_moveSelection

    def setMoveSelection(self, moveSelection):
        """
        :param moveSelection: bool
        :return:
        """
        self.__m_moveSelection = bool(moveSelection)
        self._changed('moveSelection')
        self.updateGeometry()
        self.update()

    def isShowTimes(self):
        """
        :return: bool
        """
        return self.__m_showTimes

    def setShowTimes(self, showTimes):
        """
        :param showTimes: bool
        :return:
        """
        self.__m_showTimes = bool(showTimes)
        self._changed('showTimes')
        self.updateGeometry()
        self.update()

    def isShowRuler(self):
        """
        :return: bool
        """
        return self.__m_showRuler

    def setShowRuler(self, showRuler):
        """
        :param showRuler: bool
        :return:
        """
        self.__m_showRuler = bool(showRuler)
        self._changed('showRuler')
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
    audioBuffer = pyqtProperty('QVariant', fget=getAudioBuffer, fset=setAudioBuffer)  # type: pyqtProperty
    samples = pyqtProperty('QVariant', fget=getSamples, fset=setSamples)  # type: pyqtProperty
    value = pyqtProperty('QVariant', fget=getValue, fset=setValue)  # type: pyqtProperty
    duration = pyqtProperty(float, fget=getDuration, fset=setDuration)  # type: pyqtProperty
    minLength = pyqtProperty(float, fget=getMinLength, fset=setMinLength)  # type: pyqtProperty
    step = pyqtProperty(float, fget=getStep, fset=setStep)  # type: pyqtProperty
    accentColor = pyqtProperty(QColor, fget=getAccentColor, fset=setAccentColor)  # type: pyqtProperty
    mutedColor = pyqtProperty(QColor, fget=getMutedColor, fset=setMutedColor)  # type: pyqtProperty
    inkColor = pyqtProperty(QColor, fget=getInkColor, fset=setInkColor)  # type: pyqtProperty
    surfaceColor = pyqtProperty(QColor, fget=getSurfaceColor, fset=setSurfaceColor)  # type: pyqtProperty
    trackColor = pyqtProperty(QColor, fget=getTrackColor, fset=setTrackColor)  # type: pyqtProperty
    bars = pyqtProperty(int, fget=getBars, fset=setBars)  # type: pyqtProperty
    trackHeight = pyqtProperty(int, fget=getTrackHeight, fset=setTrackHeight)  # type: pyqtProperty
    barRadius = pyqtProperty(int, fget=getBarRadius, fset=setBarRadius)  # type: pyqtProperty
    handleWidth = pyqtProperty(int, fget=getHandleWidth, fset=setHandleWidth)  # type: pyqtProperty
    moveSelection = pyqtProperty(bool, fget=isMoveSelection, fset=setMoveSelection)  # type: pyqtProperty
    showTimes = pyqtProperty(bool, fget=isShowTimes, fset=setShowTimes)  # type: pyqtProperty
    showRuler = pyqtProperty(bool, fget=isShowRuler, fset=setShowRuler)  # type: pyqtProperty
    showPreview = pyqtProperty(bool, fget=isShowPreview, fset=setShowPreview)  # type: pyqtProperty
    disabled = pyqtProperty(bool, fget=isDisabled, fset=QWidget.setDisabled)  # type: pyqtProperty
    ariaLabel = pyqtProperty('QString', fget=getAriaLabel, fset=setAriaLabel)  # type: pyqtProperty
