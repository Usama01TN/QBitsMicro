# -*- coding: utf-8 -*-
"""
CodeSlotsWidget: an animated one-time-code (OTP) input, ported from the React Bits "CodeSlots"
component (React + Motion + CSS).
Features:
    - N painted digit slots with a spring "pop" fill when a digit lands and a cascade on paste.
    - A gliding caret that follows the fills, blinking at 1 s.
    - status Idle / Success / Error:
        Success: an accent wash opens from the center, digits sink and fade, a tick rises in.
        Error: slots turn red, digits drain right-to-left, then the code is cleared.
    - Keyboard: digits, Backspace, Delete, Left/Right, Home/End, paste (Ctrl+V / Cmd+V).
    - Optional masking, reduced motion (PREFER_REDUCED_MOTION=1 env var or option).
Port notes:
    - Framer Motion springs (duration + bounce) are integrated in a single 60 fps QTimer tick by the
      small MotionValue helper; tweens use the source cubic-bezier(0.23, 1, 0.32, 1) curve.
    - The Hugeicons Tick02 icon is drawn as a QPainterPath (same 24x24 geometry).
    - CSS color-mix(in srgb, a p%, b) is the mixColor() helper.
"""
from ManyQt.QtCore import Qt, QTimer, QElapsedTimer, QSize, QRectF, QPointF, pyqtSignal, pyqtSlot, pyqtProperty, \
    Q_ENUMS, QEvent, QEasingCurve
from ManyQt.QtGui import QPainter, QColor, QPen, QBrush, QPainterPath, QFont, QKeySequence, QGuiApplication
from ManyQt.QtWidgets import QWidget
from enum import IntEnum
from math import floor
from os import environ

EASE_OUT = (0.23, 1.0, 0.32, 1.0)  # type: tuple
WASH_IN = 0.3  # type: float
WASH_OUT = 0.2  # type: float
SINK_DELAY = 0.06  # type: float
SINK_STEP = 0.03  # type: float
CHECK_DELAY = 0.28  # type: float
CHECK_RISE = 8.0  # type: float
SINK_FADE = 0.6  # type: float
BLINK_PERIOD = 1.0  # type: float


# ---------- Helpers ----------
def clamp01(v):
    """
    :param v: float | int
    :return: float | int
    """
    return min(1.0, max(0.0, float(v)))


def digitsOf(raw):
    """
    Keep only the decimal digits of a value.
    :param raw: any
    :return: str | unicode | QString
    """
    return ''.join(c for c in ('' if raw is None else '{}'.format(raw)) if c in '0123456789')


def toSlots(raw, n):
    """
    :param raw: any
    :param n: int
    :return: list[str]
    """
    d = digitsOf(raw)[:n]  # type: str
    return [d[i] if i < len(d) else '' for i in range(n)]


def firstEmptyOf(slots):
    """
    :param slots: list[str]
    :return: int
    """
    for i, c in enumerate(slots):
        if not c:
            return i
    return len(slots) - 1


def isFull(slots):
    """
    :param slots: list[str]
    :return: bool
    """
    return len(slots) > 0 and all(slots)


def mixColor(a, b, p):
    """
    CSS color-mix(in srgb, a p, b).
    :param a: QColor
    :param b: QColor
    :param p: (float | int) weight of a, 0..1.
    :return: QColor
    """
    q = 1.0 - p  # type: float
    return QColor(int(round(a.red() * p + b.red() * q)), int(round(a.green() * p + b.green() * q)),
                  int(round(a.blue() * p + b.blue() * q)), int(round(a.alpha() * p + b.alpha() * q)))


def prefersReducedMotionEnv():
    """
    Equivalent of the prefers-reduced-motion media query: PREFER_REDUCED_MOTION=1 env var.
    :return: bool
    """
    return environ.get('PREFER_REDUCED_MOTION', '0').strip().lower() in ('1', 'true', 'yes', 'on')


def bezierEasing(x1, y1, x2, y2):
    """
    :param x1: float | int
    :param y1: float | int
    :param x2: float | int
    :param y2: float | int
    :return: QEasingCurve
    """
    curve = QEasingCurve(QEasingCurve.BezierSpline)  # type: QEasingCurve
    curve.addCubicBezierSegment(QPointF(x1, y1), QPointF(x2, y2), QPointF(1.0, 1.0))
    return curve


def tickPath(size):
    """
    Hugeicons Tick02 geometry (24x24 viewBox) scaled to size, centred on (0, 0).
    :param size: float | int
    :return: QPainterPath
    """
    s = size / 24.0  # type: float
    path = QPainterPath()  # type: QPainterPath
    path.moveTo((5.0 - 12.0) * s, (14.0 - 12.0) * s)
    path.lineTo((8.5 - 12.0) * s, (17.5 - 12.0) * s)
    path.lineTo((19.0 - 12.0) * s, (6.5 - 12.0) * s)
    return path


class MotionValue(object):
    """
    Minimal Framer Motion motionValue: holds a value animated by a spring (duration + bounce) or a
    tween (duration + easing), both with an optional delay. Driven by step(now, dt).
    """

    def __init__(self, value=0.0):
        """
        :param value: float | int
        """
        self.value = float(value)  # type: float
        self.velocity = 0.0  # type: float
        self.mode = None  # type: str | None
        self.target = float(value)  # type: float
        self.start = 0.0  # type: float
        self.origin = float(value)  # type: float
        self.duration = 0.3  # type: float
        self.omega = 0.0  # type: float
        self.zeta = 1.0  # type: float
        self.easing = None  # type: QEasingCurve | None
        self.onDone = None  # type: callable | None

    def get(self):
        """
        :return: float | int
        """
        return self.value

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

    def isAnimating(self):
        """
        :return: bool
        """
        return self.mode is not None

    def springTo(self, to, now, duration=0.3, bounce=0.2, delay=0.0):
        """
        :param to: float | int
        :param now: (float | int) current clock, s.
        :param duration: (float | int) settle time, s.
        :param bounce: (float | int) 0 = no overshoot, 1 = very bouncy.
        :param delay: (float | int) s.
        :return:
        """
        self.mode = 'spring'  # type: str
        self.target = float(to)  # type: float
        self.start = now + max(0.0, float(delay))  # type: float
        self.zeta = min(1.0, max(0.05, 1.0 - float(bounce)))  # type: float
        self.omega = 4.0 / (self.zeta * max(0.01, float(duration)))  # type: float
        self.onDone = None  # type: callable | None

    def tweenTo(self, to, now, duration=0.3, easing=None, delay=0.0, onDone=None):
        """
        :param to: float | int
        :param now: (float | int) current clock, s.
        :param duration: (float | int) s.
        :param easing: QEasingCurve | None
        :param delay: (float | int) s.
        :param onDone: callable | None
        :return:
        """
        self.mode = 'tweenWait'  # type: str
        self.target = float(to)  # type: float
        self.start = now + max(0.0, float(delay))  # type: float
        self.duration = max(0.001, float(duration))  # type: float
        self.easing = easing  # type: QEasingCurve | None
        self.onDone = onDone  # type: callable | None

    def step(self, now, dt):
        """
        :param now: (float | int) clock, s.
        :param dt: (float | int) elapsed since last step, s.
        :return: (bool) True while still animating.
        """
        if self.mode is None or now < self.start:
            return self.mode is not None
        if self.mode == 'tweenWait':
            self.origin = self.value  # type: float
            self.mode = 'tween'  # type: str
        if self.mode == 'tween':
            t = clamp01((now - self.start) / self.duration)  # type: float
            e = self.easing.valueForProgress(t) if self.easing is not None else t  # type: float
            self.value = self.origin + (self.target - self.origin) * e  # type: float
            if t >= 1.0:
                self.value = self.target  # type: float
                self.velocity = 0.0  # type: float
                self.mode = None  # type: str | None
                cb = self.onDone  # type: callable | None
                self.onDone = None  # type: callable | None
                if callable(cb):
                    cb()
                return False
            return True
        # Spring: semi-implicit Euler with sub-steps.
        k = self.omega * self.omega  # type: float
        c = 2.0 * self.zeta * self.omega  # type: float
        sub = 4  # type: int
        h = min(0.05, max(0.0, dt)) / sub  # type: float
        for _ in range(sub):
            a = -k * (self.value - self.target) - c * self.velocity  # type: float
            self.velocity += a * h
            self.value += self.velocity * h
        if abs(self.value - self.target) < 0.001 and abs(self.velocity) < 0.01:
            self.value = self.target  # type: float
            self.velocity = 0.0  # type: float
            self.mode = None  # type: str | None
            return False
        return True


class CodeSlotsWidget(QWidget):
    """
    Animated one-time-code input with springy slots, a gliding caret and success / error states.
    """

    class Status(IntEnum):
        """
        Status enumeration class.
        """
        Idle = 0  # type: int
        Success = 1  # type: int
        Error = 2  # type: int

    Idle = Status.Idle  # type: int
    Success = Status.Success  # type: int
    Error = Status.Error  # type: int

    codeChanged = pyqtSignal(str)  # type: pyqtSignal
    codeCompleted = pyqtSignal(str)  # type: pyqtSignal
    statusChanged = pyqtSignal(int)  # type: pyqtSignal

    def __init__(self, *args, **kwargs):
        """
        :param length: (int) number of slots.
        :param value: (str | None) initial / controlled code.
        :param defaultValue: (str | unicode | QString) initial code when value is None.
        :param status: (Status | int | str) 'idle' | 'success' | 'error'.
        :param mask: (bool) show bullets instead of digits.
        :param caret: (bool) show the blinking caret.
        :param disabled: bool
        :param autoFocus: (bool) take keyboard focus when first shown.
        :param accentColor: QColor | Qt.GlobalColor | int | str | QString
        :param inkColor: QColor | Qt.GlobalColor | int | str | QString
        :param slotColor: QColor | Qt.GlobalColor | int | str | QString
        :param digitColor: QColor | Qt.GlobalColor | int | str | QString
        :param dangerColor: QColor | Qt.GlobalColor | int | str | QString
        :param slotSize: (int) slot width in px (height = slotSize * 1.18).
        :param gap: (int) px between slots.
        :param radius: (int) corner radius in px.
        :param bounce: (float | int) spring bounce 0..1.
        :param settle: (float | int) spring duration, s.
        :param rise: (int) px a digit rises while landing.
        :param cascade: (int) ms between slots when several digits land at once.
        :param ariaLabel: (str | unicode | QString) accessible name.
        :param reducedMotion: (bool) jump instead of animating (default from PREFER_REDUCED_MOTION).
        :param codeChanged: callable | None (alias: onChange)
        :param codeCompleted: callable | None (alias: onComplete)
        :param args: any
        :param kwargs: any
        """
        length = kwargs.pop('length', 6)  # type: int
        value = kwargs.pop('value', None)  # type: str | None
        defaultValue = kwargs.pop('defaultValue', '')  # type: str
        status = kwargs.pop('status', 'idle')  # type: str
        mask = kwargs.pop('mask', False)  # type: bool
        caret = kwargs.pop('caret', True)  # type: bool
        disabled = kwargs.pop('disabled', False)  # type: bool
        autoFocus = kwargs.pop('autoFocus', False)  # type: bool
        accentColor = kwargs.pop('accentColor', '#f5f5f5')  # type: QColor
        inkColor = kwargs.pop('inkColor', '#f5f5f5')  # type: QColor
        slotColor = kwargs.pop('slotColor', '#27272a')  # type: QColor
        digitColor = kwargs.pop('digitColor', '#18181b')  # type: QColor
        dangerColor = kwargs.pop('dangerColor', '#ff3b30')  # type: QColor
        slotSize = kwargs.pop('slotSize', 44)  # type: int
        gap = kwargs.pop('gap', 8)  # type: int
        radius = kwargs.pop('radius', 12)  # type: int
        bounce = kwargs.pop('bounce', 0.2)  # type: float
        settle = kwargs.pop('settle', 0.3)  # type: float
        rise = kwargs.pop('rise', 8)  # type: int
        cascade = kwargs.pop('cascade', 20)  # type: int
        ariaLabel = kwargs.pop('ariaLabel', 'One-time code')  # type: str
        reducedMotion = kwargs.pop('reducedMotion', prefersReducedMotionEnv())  # type: bool
        codeChanged = kwargs.pop('codeChanged', kwargs.pop('onChange', None))  # type: callable | None
        codeCompleted = kwargs.pop('codeCompleted', kwargs.pop('onComplete', None))  # type: callable | None
        super(CodeSlotsWidget, self).__init__(*args, **kwargs)
        # Options.
        self.__m_length = max(1, int(length))  # type: int
        self.__m_defaultValue = digitsOf(defaultValue)  # type: str
        self.__m_status = self._toStatus(status)  # type: CodeSlotsWidget.Status
        self.__m_mask = bool(mask)  # type: bool
        self.__m_caret = bool(caret)  # type: bool
        self.__m_autoFocus = bool(autoFocus)  # type: bool
        self.__m_accentColor = QColor(accentColor)  # type: QColor
        self.__m_inkColor = QColor(inkColor)  # type: QColor
        self.__m_slotColor = QColor(slotColor)  # type: QColor
        self.__m_digitColor = QColor(digitColor)  # type: QColor
        self.__m_dangerColor = QColor(dangerColor)  # type: QColor
        self.__m_slotSize = max(8, int(slotSize))  # type: int
        self.__m_gap = max(0, int(gap))  # type: int
        self.__m_radius = max(0, int(radius))  # type: int
        self.__m_bounce = clamp01(bounce)  # type: float
        self.__m_settle = max(0.01, float(settle))  # type: float
        self.__m_rise = int(rise)  # type: int
        self.__m_cascade = max(0, int(cascade))  # type: int
        self.__m_ariaLabel = '{}'.format(ariaLabel)  # type: str
        self.__m_reduce = bool(reducedMotion)  # type: bool
        if callable(codeChanged):
            self.codeChanged.connect(codeChanged)
        if callable(codeCompleted):
            self.codeCompleted.connect(codeCompleted)
        # Widget flags.
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMouseTracking(True)
        self.setCursor(Qt.IBeamCursor)
        self.setAccessibleName(self.__m_ariaLabel)
        self.setDisabled(bool(disabled))
        # State.
        start = value if value is not None else defaultValue  # type: str
        self.__m_slots = toSlots(start, self.__m_length)  # type: list[str]
        self.__m_shown = list(self.__m_slots)  # type: list[str]
        self.__m_emitted = ''.join(self.__m_slots)  # type: str
        self.__m_active = firstEmptyOf(self.__m_slots)  # type: int
        self.__m_veiled = self.__m_status == CodeSlotsWidget.Success  # type: bool
        self.__m_draining = False  # type: bool
        self.__m_hovered = False  # type: bool
        self.__m_started = False  # type: bool
        self.__m_glide = set()  # type: set
        self.__m_target = {}  # type: dict
        success = 1.0 if self.__m_veiled else 0.0  # type: float
        self.__m_mvs = [MotionValue(1.0 if c else 0.0) for c in self.__m_slots]  # type: list[MotionValue]
        self.__m_drops = [MotionValue(success) for _ in self.__m_slots]  # type: list[MotionValue]
        self.__m_openMv = MotionValue(success)  # type: MotionValue
        self.__m_checkMv = MotionValue(success)  # type: MotionValue
        self.__m_ease = bezierEasing(*EASE_OUT)  # type: QEasingCurve
        # Timing.
        self.__m_clock = QElapsedTimer()  # type: QElapsedTimer
        self.__m_clock.start()
        self.__m_last = 0.0  # type: float
        self.__m_blinkStart = 0.0  # type: float
        self.__m_timer = QTimer(self)  # type: QTimer
        self.__m_timer.timeout.connect(self._tick)
        self.__m_drainTimer = QTimer(self)  # type: QTimer
        self.__m_drainTimer.setSingleShot(True)
        self.__m_drainTimer.timeout.connect(self._finishDrain)
        self._updateDescription()

    # ---------- Helpers ----------
    @staticmethod
    def _toStatus(status):
        """
        :param status: Status | int | str
        :return: CodeSlotsWidget.Status
        """
        if isinstance(status, str):
            return {'idle': CodeSlotsWidget.Idle, 'success': CodeSlotsWidget.Success,
                    'error': CodeSlotsWidget.Error}.get(status.strip().lower(), CodeSlotsWidget.Idle)
        return CodeSlotsWidget.Status(int(status))

    def _now(self):
        """
        :return: (float | int) clock in s.
        """
        return self.__m_clock.elapsed() / 1000.0

    def _pitch(self):
        """
        :return: int
        """
        return self.__m_slotSize + self.__m_gap

    def _slotHeight(self):
        """
        :return: int
        """
        return int(round(self.__m_slotSize * 1.18))

    def _cornerRadius(self):
        """
        :return: float | int
        """
        return min(float(self.__m_radius), self.__m_slotSize / 2.0)

    def _rowRect(self):
        """
        Row geometry, centred in the widget.
        :return: QRectF
        """
        n = self.__m_length  # type: int
        w = float(n * self.__m_slotSize + (n - 1) * self.__m_gap)  # type: float
        h = float(self._slotHeight())  # type: float
        return QRectF((self.width() - w) / 2.0, (self.height() - h) / 2.0, w, h)

    def _isBusy(self):
        """
        :return: bool
        """
        return (not self.isEnabled()) or self.__m_draining or self.__m_status == CodeSlotsWidget.Success

    def _ensureTicking(self):
        """
        :return:
        """
        if not self.__m_timer.isActive():
            self.__m_last = self._now()  # type: float
            self.__m_timer.start(16)
        self.update()

    def _showCaret(self):
        """
        :return: bool
        """
        st = self.__m_status  # type: CodeSlotsWidget.Status
        return (self.__m_caret and self.hasFocus() and self.isEnabled() and not self.__m_veiled
                and st != CodeSlotsWidget.Success
                and (st == CodeSlotsWidget.Error or not self.__m_slots[self.__m_active]))

    def _updateDescription(self):
        """
        :return:
        """
        if self.__m_status == CodeSlotsWidget.Success:
            text = 'Code accepted'  # type: str
        else:
            text = '{} of {} digits entered'.format(sum(1 for c in self.__m_slots if c), self.__m_length)
        self.setAccessibleDescription(text)

    def _drive(self, i, to, delayMs=0.0):
        """
        :param i: int
        :param to: float | int
        :param delayMs: float | int
        :return:
        """
        if i < 0 or i >= len(self.__m_mvs):
            return
        mv = self.__m_mvs[i]  # type: MotionValue
        self.__m_target[i] = float(to)
        if self.__m_reduce:
            mv.jump(to)
        else:
            mv.springTo(to, self._now(), self.__m_settle, self.__m_bounce, delayMs / 1000.0)
        self._ensureTicking()

    def _land(self, i, delayMs=0.0):
        """
        :param i: int
        :param delayMs: float | int
        :return:
        """
        if self.__m_mvs[i].get() > 0:
            self.__m_mvs[i].jump(0)
        self._drive(i, 1.0, delayMs)

    def _setActive(self, nxt):
        """
        :param nxt: int
        :return:
        """
        if nxt != self.__m_active:
            self.__m_blinkStart = self._now()  # type: float
        self.__m_active = int(nxt)  # type: int
        self.update()

    def _moveActive(self, nxt, crossed):
        """
        :param nxt: int
        :param crossed: list[int]
        :return:
        """
        self.__m_glide.update(crossed)
        self._setActive(nxt)

    def _jumpActive(self, nxt):
        """
        :param nxt: int
        :return:
        """
        self.__m_glide.clear()
        self._setActive(nxt)

    def _commit(self, nxt):
        """
        :param nxt: list[str]
        :return:
        """
        prev = self.__m_slots  # type: list[str]
        self.__m_slots = nxt  # type: list[str]
        for i, c in enumerate(nxt):
            if c:
                self.__m_shown[i] = c
        code = ''.join(nxt)  # type: str
        self.__m_emitted = code  # type: str
        self._updateDescription()
        self.update()
        self.codeChanged.emit(code)
        if not isFull(prev) and isFull(nxt):
            self.codeCompleted.emit(code)

    def _insert(self, raw, start=None):
        """
        :param raw: (str | unicode | QString) text; only its digits are used.
        :param start: (int | None) first slot, default: active slot.
        :return:
        """
        digits = digitsOf(raw)  # type: str
        if not digits:
            return
        start = self.__m_active if start is None else start  # type: int
        nxt = list(self.__m_slots)  # type: list[str]
        crossed = []  # type: list[int]
        step = 0 if self.__m_reduce else self.__m_cascade  # type: int
        i = start  # type: int
        for ch in digits:
            if i >= self.__m_length:
                break
            nxt[i] = ch
            self._land(i, (i - start) * step)
            crossed.append(i)
            i += 1
        if not crossed:
            return
        self._commit(nxt)
        self._moveActive(min(i, self.__m_length - 1), crossed)

    def _clearSlot(self, i, stepBack=False):
        """
        :param i: int
        :param stepBack: bool
        :return:
        """
        if not self.__m_slots[i]:
            if stepBack:
                self._jumpActive(i)
            return
        nxt = list(self.__m_slots)  # type: list[str]
        nxt[i] = ''
        self._drive(i, 0.0)
        self._commit(nxt)
        if stepBack:
            self._moveActive(i, [i])

    def _rebuildMotion(self):
        """
        Recreate the per-slot motion values (React useMemo on [length]).
        :return:
        """
        success = 1.0 if self.__m_status == CodeSlotsWidget.Success else 0.0  # type: float
        self.__m_mvs = [MotionValue(1.0 if c else 0.0) for c in self.__m_slots]  # type: list[MotionValue]
        self.__m_drops = [MotionValue(success) for _ in self.__m_slots]  # type: list[MotionValue]

    def _finishDrain(self):
        """
        :return:
        """
        self.__m_draining = False  # type: bool
        self._commit(['' for _ in range(self.__m_length)])

    def _caretX(self):
        """
        Caret offset in px, gliding with the fills of the slots it crossed.
        :return: float | int
        """
        pitch = float(self._pitch())  # type: float
        a = self.__m_active  # type: int
        x = a * pitch  # type: float
        mvs = self.__m_mvs  # type: list[MotionValue]
        for j in list(self.__m_glide):
            if j >= len(mvs):
                self.__m_glide.discard(j)
                continue
            h = clamp01(mvs[j].get())  # type: float
            to = self.__m_target.get(j)  # type: float | None
            if to is None or h == clamp01(to):
                self.__m_glide.discard(j)
                continue
            x += -(1.0 - h) * pitch if j < a else h * pitch
        return min(max(x, 0.0), (len(mvs) - 1) * pitch)

    # ---------- Public API ----------
    @pyqtSlot()
    def clear(self):
        """
        Clear every slot (animated).
        :return:
        """
        self.setValue('')

    def getLength(self):
        """
        :return: int
        """
        return self.__m_length

    @pyqtSlot(int)
    def setLength(self, length):
        """
        :param length: int
        :return:
        """
        length = max(1, int(length))  # type: int
        if length == self.__m_length:
            return
        self.__m_length = length  # type: int
        self.__m_glide.clear()
        self.__m_target = {}  # type: dict
        nxt = [self.__m_slots[i] if i < len(self.__m_slots) else '' for i in range(length)]  # type: list[str]
        self.__m_slots = nxt  # type: list[str]
        self.__m_shown = [self.__m_shown[i] if i < len(self.__m_shown) else '' for i in range(length)]
        self._rebuildMotion()
        self._jumpActive(firstEmptyOf(nxt))
        code = ''.join(nxt)  # type: str
        self._updateDescription()
        self.updateGeometry()
        self.update()
        if code != self.__m_emitted:
            self.__m_emitted = code  # type: str
            self.codeChanged.emit(code)

    def getValue(self):
        """
        :return: (str | unicode | QString) current code.
        """
        return ''.join(self.__m_slots)

    @pyqtSlot('QString')
    @pyqtSlot(str)
    def setValue(self, value):
        """
        Set the code from outside (controlled value): changed slots land / leave with a cascade.
        Emits codeCompleted when the code becomes full, but not codeChanged (like the source).
        :param value: str | unicode | QString
        :return:
        """
        clean = digitsOf(value)[:self.__m_length]  # type: str
        if clean == self.__m_emitted:
            return
        self.__m_emitted = clean  # type: str
        prev = self.__m_slots  # type: list[str]
        nxt = toSlots(clean, self.__m_length)  # type: list[str]
        hidden = self.__m_status == CodeSlotsWidget.Success  # type: bool
        landing = [i for i, ch in enumerate(nxt) if ch != prev[i] and ch]  # type: list[int]
        leaving = [i for i, ch in enumerate(nxt) if ch != prev[i] and not ch]  # type: list[int]
        step = 0 if (self.__m_reduce or hidden) else self.__m_cascade  # type: int
        for k, i in enumerate(landing):
            self._land(i, k * step)
        for k, i in enumerate(reversed(leaving)):
            if hidden:
                self.__m_target[i] = 0.0
                self.__m_mvs[i].jump(0)
                self.__m_drops[i].jump(0)
            else:
                self._drive(i, 0.0, k * step)
        self.__m_slots = nxt  # type: list[str]
        for i, c in enumerate(nxt):
            if c:
                self.__m_shown[i] = c
        self._moveActive(firstEmptyOf(nxt), landing + leaving)
        self._updateDescription()
        self.update()
        if not isFull(prev) and isFull(nxt):
            self.codeCompleted.emit(clean)

    def getDefaultValue(self):
        """
        :return: str | unicode | QString
        """
        return self.__m_defaultValue

    @pyqtSlot('QString')
    @pyqtSlot(str)
    def setDefaultValue(self, defaultValue):
        """
        Only used at construction time (kept for API parity).
        :param defaultValue: str | unicode | QString
        :return:
        """
        self.__m_defaultValue = digitsOf(defaultValue)  # type: str

    def getStatus(self):
        """
        :return: CodeSlotsWidget.Status
        """
        return self.__m_status

    @pyqtSlot(Status)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setStatus(self, status):
        """
        :param status: (Status | int | str) 'idle' | 'success' | 'error'.
        :return: None
        """
        status = self._toStatus(status)  # type: CodeSlotsWidget.Status
        was = self.__m_status  # type: CodeSlotsWidget.Status
        if status == was:
            return
        self.__m_status = status  # type: CodeSlotsWidget.Status
        now = self._now()  # type: float
        reduce = self.__m_reduce  # type: bool
        if status == CodeSlotsWidget.Success:
            self.__m_veiled = True  # type: bool
            if reduce:
                self.__m_openMv.jump(1)
                for d in self.__m_drops:
                    d.jump(1)
                self.__m_checkMv.jump(1)
            else:
                self.__m_openMv.tweenTo(1.0, now, WASH_IN, self.__m_ease)
                for k, d in enumerate(self.__m_drops):
                    d.springTo(1.0, now, 0.3, 0.0, SINK_DELAY + k * SINK_STEP)
                self.__m_checkMv.springTo(1.0, now, 0.35, self.__m_bounce, CHECK_DELAY)
        elif was == CodeSlotsWidget.Success:
            if reduce:
                self.__m_openMv.jump(0)
                self.__m_checkMv.jump(0)
                for d in self.__m_drops:
                    d.jump(0)
                self.__m_veiled = False  # type: bool
            else:
                self.__m_checkMv.tweenTo(0.0, now, 0.15, self.__m_ease)
                self.__m_openMv.tweenTo(0.0, now, WASH_OUT, self.__m_ease, 0.06, self._unveil)
                for d in self.__m_drops:
                    d.springTo(0.0, now, 0.3, 0.0, 0.1)
        if status == CodeSlotsWidget.Error:
            filled = [i for i, c in enumerate(self.__m_slots) if c]  # type: list[int]
            if filled:
                filled.reverse()
                self.__m_draining = True  # type: bool
                step = 0 if reduce else self.__m_cascade  # type: int
                for k, i in enumerate(filled):
                    self._drive(i, 0.0, k * step)
                self._moveActive(0, list(range(self.__m_length)))
                self.__m_drainTimer.stop()
                self.__m_drainTimer.start(300 if reduce else int((len(filled) - 1) * step + self.__m_settle * 1000))
        self._updateDescription()
        self._ensureTicking()
        self.statusChanged.emit(int(status))

    def _unveil(self):
        """
        :return:
        """
        if self.__m_openMv.get() == 0:
            self.__m_veiled = False  # type: bool
            self.update()

    def isMaskDigits(self):
        """
        :return: bool
        """
        return self.__m_mask

    @pyqtSlot(bool)
    @pyqtSlot(int)
    def setMaskDigits(self, mask):
        """
        :param mask: bool
        :return:
        """
        self.__m_mask = bool(mask)  # type: bool
        self.update()

    def isCaret(self):
        """
        :return: bool
        """
        return self.__m_caret

    @pyqtSlot(bool)
    @pyqtSlot(int)
    def setCaret(self, caret):
        """
        :param caret: bool
        :return:
        """
        self.__m_caret = bool(caret)  # type: bool
        self._ensureTicking()

    def isDisabled(self):
        """
        :return: bool
        """
        return not self.isEnabled()

    def isAutoFocus(self):
        """
        :return: bool
        """
        return self.__m_autoFocus

    @pyqtSlot(bool)
    @pyqtSlot(int)
    def setAutoFocus(self, autoFocus):
        """
        :param autoFocus: bool
        :return:
        """
        self.__m_autoFocus = bool(autoFocus)  # type: bool
        if self.__m_autoFocus and self.isVisible():
            self.setFocus(Qt.OtherFocusReason)

    def isReducedMotion(self):
        """
        :return: bool
        """
        return self.__m_reduce

    @pyqtSlot(bool)
    @pyqtSlot(int)
    def setReducedMotion(self, reducedMotion):
        """
        :param reducedMotion: bool
        :return:
        """
        self.__m_reduce = bool(reducedMotion)  # type: bool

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
    def setAccentColor(self, color):
        """
        :param color: QColor | Qt.GlobalColor | int | str | QString
        :return:
        """
        if not isinstance(color, QColor):
            color = QColor(color)  # type: QColor
        if self.__m_accentColor != color:
            self.__m_accentColor = color  # type: QColor
            self.update()

    def getInkColor(self):
        """
        :return: QColor
        """
        return self.__m_inkColor

    @pyqtSlot(QColor)
    @pyqtSlot(Qt.GlobalColor)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setInkColor(self, color):
        """
        :param color: QColor | Qt.GlobalColor | int | str | QString
        :return:
        """
        if not isinstance(color, QColor):
            color = QColor(color)  # type: QColor
        if self.__m_inkColor != color:
            self.__m_inkColor = color  # type: QColor
            self.update()

    def getSlotColor(self):
        """
        :return: QColor
        """
        return self.__m_slotColor

    @pyqtSlot(QColor)
    @pyqtSlot(Qt.GlobalColor)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setSlotColor(self, color):
        """
        :param color: QColor | Qt.GlobalColor | int | str | QString
        :return:
        """
        if not isinstance(color, QColor):
            color = QColor(color)  # type: QColor
        if self.__m_slotColor != color:
            self.__m_slotColor = color  # type: QColor
            self.update()

    def getDigitColor(self):
        """
        :return: QColor
        """
        return self.__m_digitColor

    @pyqtSlot(QColor)
    @pyqtSlot(Qt.GlobalColor)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setDigitColor(self, color):
        """
        :param color: QColor | Qt.GlobalColor | int | str | QString
        :return:
        """
        if not isinstance(color, QColor):
            color = QColor(color)  # type: QColor
        if self.__m_digitColor != color:
            self.__m_digitColor = color  # type: QColor
            self.update()

    def getDangerColor(self):
        """
        :return: QColor
        """
        return self.__m_dangerColor

    @pyqtSlot(QColor)
    @pyqtSlot(Qt.GlobalColor)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setDangerColor(self, color):
        """
        :param color: QColor | Qt.GlobalColor | int | str | QString
        :return:
        """
        if not isinstance(color, QColor):
            color = QColor(color)  # type: QColor
        if self.__m_dangerColor != color:
            self.__m_dangerColor = color  # type: QColor
            self.update()

    def getSlotSize(self):
        """
        :return: int
        """
        return self.__m_slotSize

    @pyqtSlot(int)
    def setSlotSize(self, slotSize):
        """
        :param slotSize: (int) px.
        :return:
        """
        self.__m_slotSize = max(8, int(slotSize))  # type: int
        self.updateGeometry()
        self.update()

    def getGap(self):
        """
        :return: int
        """
        return self.__m_gap

    @pyqtSlot(int)
    def setGap(self, gap):
        """
        :param gap: (int) px.
        :return:
        """
        self.__m_gap = max(0, int(gap))  # type: int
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
        :param radius: (int) px.
        :return:
        """
        self.__m_radius = max(0, int(radius))  # type: int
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
        :param bounce: (float | int) 0..1.
        :return:
        """
        self.__m_bounce = clamp01(bounce)  # type: float
        self.update()

    def getSettle(self):
        """
        :return: float | int
        """
        return self.__m_settle

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setSettle(self, settle):
        """
        :param settle: (float | int) spring duration, s.
        :return:
        """
        self.__m_settle = max(0.01, float(settle))  # type: float
        self.update()

    def getRise(self):
        """
        :return: int
        """
        return self.__m_rise

    @pyqtSlot(int)
    def setRise(self, rise):
        """
        :param rise: (int) px.
        :return:
        """
        self.__m_rise = int(rise)  # type: int
        self.update()

    def getCascade(self):
        """
        :return: int
        """
        return self.__m_cascade

    @pyqtSlot(int)
    def setCascade(self, cascade):
        """
        :param cascade: (int) ms.
        :return:
        """
        self.__m_cascade = max(0, int(cascade))  # type: int
        self.update()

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
        self.__m_ariaLabel = '{}'.format(ariaLabel)  # type: str
        self.setAccessibleName(self.__m_ariaLabel)

    # ---------- Qt overrides ----------
    def sizeHint(self):
        """
        :return: QSize
        """
        r = self._rowRect()  # type: QRectF
        return QSize(int(r.width()) + 2, int(r.height()) + 2)

    def minimumSizeHint(self):
        """
        :return: QSize
        """
        return self.sizeHint()

    def showEvent(self, event):
        """
        :param event: QShowEvent
        :return:
        """
        super(CodeSlotsWidget, self).showEvent(event)
        if not self.__m_started:
            self.__m_started = True  # type: bool
            if self.__m_autoFocus:
                self.setFocus(Qt.OtherFocusReason)

    def hideEvent(self, event):
        """
        :param event: QHideEvent
        :return:
        """
        super(CodeSlotsWidget, self).hideEvent(event)
        self.__m_timer.stop()

    def changeEvent(self, event):
        """
        :param event: QEvent
        :return:
        """
        super(CodeSlotsWidget, self).changeEvent(event)
        if event.type() == QEvent.EnabledChange:
            self.setCursor(Qt.IBeamCursor if self.isEnabled() else Qt.ForbiddenCursor)
            self.update()

    def focusInEvent(self, event):
        """
        :param event: QFocusEvent
        :return:
        """
        super(CodeSlotsWidget, self).focusInEvent(event)
        self.__m_blinkStart = self._now()  # type: float
        self._ensureTicking()

    def focusOutEvent(self, event):
        """
        :param event: QFocusEvent
        :return:
        """
        super(CodeSlotsWidget, self).focusOutEvent(event)
        self.update()

    def mouseMoveEvent(self, e):
        """
        :param e: QMouseEvent
        :return:
        """
        hovered = self._rowRect().contains(e.localPos())  # type: bool
        if hovered != self.__m_hovered:
            self.__m_hovered = hovered  # type: bool
            self.update()
        super(CodeSlotsWidget, self).mouseMoveEvent(e)

    def leaveEvent(self, e):
        """
        :param e: QEvent
        :return:
        """
        self.__m_hovered = False  # type: bool
        self.update()
        super(CodeSlotsWidget, self).leaveEvent(e)

    def mousePressEvent(self, e):
        """
        :param e: QMouseEvent
        :return:
        """
        if self.isEnabled() and e.button() == Qt.LeftButton:
            if not self.__m_draining and self.__m_status != CodeSlotsWidget.Success:
                row = self._rowRect()  # type: QRectF
                i = int(floor((e.localPos().x() - row.left()) / float(self._pitch())))  # type: int
                self._jumpActive(max(0, min(i, firstEmptyOf(self.__m_slots))))
            self.setFocus(Qt.MouseFocusReason)
            e.accept()
            return
        super(CodeSlotsWidget, self).mousePressEvent(e)

    def keyPressEvent(self, e):
        """
        :param e: QKeyEvent
        :return:
        """
        if e.matches(QKeySequence.Paste):
            if not self._isBusy():
                self._insert(QGuiApplication.clipboard().text())
            e.accept()
            return
        if self._isBusy() or (e.modifiers() & (Qt.ControlModifier | Qt.AltModifier | Qt.MetaModifier)):
            super(CodeSlotsWidget, self).keyPressEvent(e)
            return
        k = e.key()  # type: int
        a = self.__m_active  # type: int
        text = e.text()  # type: str
        if len(text) == 1 and text in '0123456789':
            self._insert(text)
        elif k == Qt.Key_Backspace:
            if self.__m_slots[a]:
                self._clearSlot(a)
            elif a > 0:
                self._clearSlot(a - 1, True)
        elif k == Qt.Key_Delete:
            self._clearSlot(a)
        elif k == Qt.Key_Left:
            self._jumpActive(max(a - 1, 0))
        elif k == Qt.Key_Right:
            self._jumpActive(min(a + 1, self.__m_length - 1))
        elif k == Qt.Key_Home:
            self._jumpActive(0)
        elif k == Qt.Key_End:
            self._jumpActive(self.__m_length - 1)
        else:
            super(CodeSlotsWidget, self).keyPressEvent(e)
            return
        e.accept()

    # ---------- Animation tick ----------
    def _tick(self):
        """
        :return:
        """
        now = self._now()  # type: float
        dt = now - self.__m_last  # type: float
        self.__m_last = now  # type: float
        busy = False  # type: bool
        for mv in self.__m_mvs:
            busy = mv.step(now, dt) or busy
        for mv in self.__m_drops:
            busy = mv.step(now, dt) or busy
        busy = self.__m_openMv.step(now, dt) or busy
        busy = self.__m_checkMv.step(now, dt) or busy
        if not busy and not (self._showCaret() and not self.__m_reduce):
            self.__m_timer.stop()
        self.update()

    # ---------- Painting ----------
    def paintEvent(self, event):
        """
        :param event: QPaintEvent
        :return:
        """
        p = QPainter(self)  # type: QPainter
        p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing, True)
        p.setPen(Qt.NoPen)
        if not self.isEnabled():
            p.setOpacity(0.5)
        row = self._rowRect()  # type: QRectF
        size = float(self.__m_slotSize)  # type: float
        h = row.height()  # type: float
        pitch = float(self._pitch())  # type: float
        r = self._cornerRadius()  # type: float
        status = self.__m_status  # type: CodeSlotsWidget.Status
        isError = status == CodeSlotsWidget.Error  # type: bool
        focused = self.hasFocus()  # type: bool
        accent = self.__m_accentColor  # type: QColor
        ink = self.__m_inkColor  # type: QColor
        slotColor = self.__m_slotColor  # type: QColor
        fillColor = self.__m_dangerColor if isError else accent  # type: QColor
        errorBg = mixColor(self.__m_dangerColor, slotColor, 0.2)  # type: QColor
        activeBg = mixColor(ink, slotColor, 0.08)  # type: QColor
        hoverBg = mixColor(ink, slotColor, 0.04)  # type: QColor
        hoverOn = (self.__m_hovered and status == CodeSlotsWidget.Idle and self.isEnabled())  # type: bool
        slotPaths = []  # type: list[QPainterPath]
        # Slots: background + spring fill.
        for i in range(self.__m_length):
            rect = QRectF(row.left() + i * pitch, row.top(), size, h)  # type: QRectF
            path = QPainterPath()  # type: QPainterPath
            path.addRoundedRect(rect, r, r)
            slotPaths.append(path)
            active = focused and i == self.__m_active  # type: bool
            if isError:
                bg = errorBg  # type: QColor
            elif active:
                bg = activeBg  # type: QColor
            elif hoverOn:
                bg = hoverBg  # type: QColor
            else:
                bg = slotColor  # type: QColor
            p.fillPath(path, QBrush(bg))
            t = max(self.__m_mvs[i].get(), 0.0)  # type: float
            if t > 0.0:
                p.save()
                p.setClipPath(path)
                c = rect.center()  # type: QPointF
                p.translate(c)
                p.scale(t, t)
                p.translate(-c)
                p.fillPath(path, QBrush(fillColor))
                p.restore()
        # Success wash, opening from the center, with the tick.
        o = clamp01(self.__m_openMv.get())  # type: float
        if o > 0.0:
            ww = row.width() * o  # type: float
            washRect = QRectF(row.center().x() - ww / 2.0, row.top(), ww, h)  # type: QRectF
            wash = QPainterPath()  # type: QPainterPath
            wash.addRoundedRect(washRect, r, r)
            p.fillPath(wash, QBrush(accent))
            cv = self.__m_checkMv.get()  # type: float
            alpha = clamp01(cv)  # type: float
            if alpha > 0.0:
                p.save()
                p.setClipPath(wash)
                p.setOpacity(p.opacity() * alpha)
                p.translate(row.center())
                if not self.__m_reduce:
                    p.translate(0.0, (1.0 - cv) * CHECK_RISE)
                    sc = 0.85 + 0.15 * max(cv, 0.0)  # type: float
                    p.scale(sc, sc)
                iconSize = round(size * 0.6)  # type: float
                pen = QPen(self.__m_digitColor)  # type: QPen
                pen.setWidthF(2.2 * iconSize / 24.0)
                pen.setCapStyle(Qt.RoundCap)
                pen.setJoinStyle(Qt.RoundJoin)
                p.setPen(pen)
                p.setBrush(Qt.NoBrush)
                p.drawPath(tickPath(iconSize))
                p.restore()
        # Digits (above the wash, clipped to their slot).
        font = QFont(self.font())  # type: QFont
        font.setPixelSize(max(1, int(round(size * 0.5))))
        font.setWeight(QFont.DemiBold)
        font.setStyleStrategy(QFont.PreferAntialias)
        p.setFont(font)
        sink = round(h * 0.5)  # type: float
        rise = float(self.__m_rise)  # type: float
        for i in range(self.__m_length):
            ch = self.__m_shown[i]  # type: str
            if not ch:
                continue
            t = self.__m_mvs[i].get()  # type: float
            d = self.__m_drops[i].get()  # type: float
            opacity = clamp01(t) * (1.0 - clamp01(d / SINK_FADE))  # type: float
            if opacity <= 0.0:
                continue
            dy = 0.0 if self.__m_reduce else (1.0 - t) * rise + max(d, 0.0) * sink  # type: float
            rect = QRectF(row.left() + i * pitch, row.top() + dy, size, h)  # type: QRectF
            p.save()
            p.setClipPath(slotPaths[i])
            p.setOpacity(p.opacity() * opacity)
            p.setPen(self.__m_digitColor)
            p.drawText(rect, Qt.AlignCenter, u'\u2022' if self.__m_mask else ch)
            p.restore()
        # Caret.
        if self._showCaret():
            phase = (self._now() - self.__m_blinkStart) % BLINK_PERIOD  # type: float
            if self.__m_reduce or phase < BLINK_PERIOD * 0.5:
                x = row.left() + self._caretX() + size / 2.0 - 0.75  # type: float
                p.fillRect(QRectF(x, row.top() + h * 0.25, 1.5, h * 0.5), ink)
        p.end()

    # ---------- Properties ----------
    Q_ENUMS(Status)
    length = pyqtProperty(int, fget=getLength, fset=setLength)  # type: pyqtProperty
    value = pyqtProperty('QString', fget=getValue, fset=setValue)  # type: pyqtProperty
    defaultValue = pyqtProperty('QString', fget=getDefaultValue, fset=setDefaultValue)  # type: pyqtProperty
    status = pyqtProperty(Status, fget=getStatus, fset=setStatus, notify=statusChanged)  # type: pyqtProperty
    maskDigits = pyqtProperty(bool, fget=isMaskDigits, fset=setMaskDigits)  # type: pyqtProperty
    caret = pyqtProperty(bool, fget=isCaret, fset=setCaret)  # type: pyqtProperty
    disabled = pyqtProperty(bool, fget=isDisabled, fset=QWidget.setDisabled)  # type: pyqtProperty
    autoFocus = pyqtProperty(bool, fget=isAutoFocus, fset=setAutoFocus)  # type: pyqtProperty
    reducedMotion = pyqtProperty(bool, fget=isReducedMotion, fset=setReducedMotion)  # type: pyqtProperty
    accentColor = pyqtProperty(QColor, fget=getAccentColor, fset=setAccentColor)  # type: pyqtProperty
    inkColor = pyqtProperty(QColor, fget=getInkColor, fset=setInkColor)  # type: pyqtProperty
    slotColor = pyqtProperty(QColor, fget=getSlotColor, fset=setSlotColor)  # type: pyqtProperty
    digitColor = pyqtProperty(QColor, fget=getDigitColor, fset=setDigitColor)  # type: pyqtProperty
    dangerColor = pyqtProperty(QColor, fget=getDangerColor, fset=setDangerColor)  # type: pyqtProperty
    slotSize = pyqtProperty(int, fget=getSlotSize, fset=setSlotSize)  # type: pyqtProperty
    gap = pyqtProperty(int, fget=getGap, fset=setGap)  # type: pyqtProperty
    radius = pyqtProperty(int, fget=getRadius, fset=setRadius)  # type: pyqtProperty
    bounce = pyqtProperty(float, fget=getBounce, fset=setBounce)  # type: pyqtProperty
    settle = pyqtProperty(float, fget=getSettle, fset=setSettle)  # type: pyqtProperty
    rise = pyqtProperty(int, fget=getRise, fset=setRise)  # type: pyqtProperty
    cascade = pyqtProperty(int, fget=getCascade, fset=setCascade)  # type: pyqtProperty
    ariaLabel = pyqtProperty('QString', fget=getAriaLabel, fset=setAriaLabel)  # type: pyqtProperty
