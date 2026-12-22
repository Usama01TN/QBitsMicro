# -*- coding: utf-8 -*-
"""
GhostCompleteWidget: Reply editor with inline suggestions, word-by-word acceptance and undo.
Ported from React Bits "Micro" by David Haz.
"""
from ManyQt.QtCore import Qt, QRectF, QPointF, QSize, QEvent, pyqtSignal, pyqtSlot, pyqtProperty, QTimer, \
    QElapsedTimer
from ManyQt.QtGui import QPainter, QColor, QPen, QFont, QFontMetricsF
from ManyQt.QtWidgets import QWidget, QApplication
from math import sqrt, exp
from os import environ
from ManyQt.QtWidgets import QPlainTextEdit, QFrame
from ManyQt.QtGui import QTextCursor
from re import match, findall
SAMPLE = [
  'Hi Mira,\n\nThursday at 2 works for me. I’ll send a calendar invite with the meeting link.',
  'Thanks for sending this over. I’ll review the changes and get back to you tomorrow.',
  'Let me know if you have any questions.',
  'Could you send me the latest version of the proposal?',
  'I’ve attached the updated designs for your review.'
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


def caption(p, widget, rect, text, color, size=14, weight=57, align=Qt.AlignCenter):
    font = pxFont(widget, size, weight)
    p.setFont(font)
    p.setPen(color)
    if not align & Qt.TextWordWrap:
        text = QFontMetricsF(font).elidedText(text, Qt.ElideRight, max(0, int(rect.width())))
    p.drawText(rect, int(align), text)


class GhostCompleteWidget(QWidget):
    """
    Reply editor with inline suggestions, word-by-word acceptance and undo.
    """

    valueChanged = pyqtSignal(str)  # type: pyqtSignal
    accepted = pyqtSignal(str, bool)  # type: pyqtSignal
    failed = pyqtSignal(object)  # type: pyqtSignal
    sendRequested = pyqtSignal(str)  # type: pyqtSignal

    def __init__(self, *args, **kwargs):
        """
        :param valueChanged: callable | None (alias: onChange)
        :param accepted: callable | None (alias: onAccept)
        :param failed: callable | None (alias: onError)
        :param sendRequested: callable | None (alias: onSend)
        :param value: str
        :param suggestions: object
        :param suggest: object
        :param recipient: str
        :param delay: int
        :param wordByWord: bool
        :param placeholder: str
        :param ariaLabel: str
        :param background: QColor
        :param editorColor: QColor
        :param color: QColor
        :param accent: QColor
        :param width: int
        :param radius: int
        :param maxRows: int
        :param duration: int
        :param disabled: bool
        :param args: any
        :param kwargs: any
        """
        value = kwargs.pop('value', kwargs.pop('defaultValue', ''))  # type: str
        suggestions = kwargs.pop('suggestions', SAMPLE)  # type: object
        suggest = kwargs.pop('suggest', None)  # type: object
        recipient = kwargs.pop('recipient', '')  # type: str
        delay = kwargs.pop('delay', 240)  # type: int
        wordByWord = kwargs.pop('wordByWord', True)  # type: bool
        placeholder = kwargs.pop('placeholder', 'Write a reply…')  # type: str
        ariaLabel = kwargs.pop('ariaLabel', 'Reply draft')  # type: str
        disabled = kwargs.pop('disabled', False)  # type: bool
        background = kwargs.pop('background', '#19191b')  # type: QColor
        editorColor = kwargs.pop('editorColor', '#101012')  # type: QColor
        color = kwargs.pop('color', '#fafafa')  # type: QColor
        accent = kwargs.pop('accent', '#c3aeff')  # type: QColor
        panelWidth = kwargs.pop('width', kwargs.pop('panelWidth', 414))  # type: int
        radius = kwargs.pop('radius', 21)  # type: int
        maxRows = kwargs.pop('maxRows', 7)  # type: int
        duration = kwargs.pop('duration', 190)  # type: int
        valueChanged = kwargs.pop('valueChanged', kwargs.pop('onChange', None))
        accepted = kwargs.pop('accepted', kwargs.pop('onAccept', None))
        failed = kwargs.pop('failed', kwargs.pop('onError', None))
        sendRequested = kwargs.pop('sendRequested', kwargs.pop('onSend', None))
        super(GhostCompleteWidget, self).__init__(*args, **kwargs)
        self.__m_value = value  # type: str
        self.__m_suggestions = list(suggestions)  # type: list
        self.__m_suggest = suggest  # type: object
        self.__m_recipient = recipient  # type: str
        self.__m_delay = max(0, int(delay))  # type: int
        self.__m_wordByWord = bool(wordByWord)  # type: bool
        self.__m_placeholder = placeholder  # type: str
        self.__m_ariaLabel = ariaLabel  # type: str
        self.__m_background = QColor(background)  # type: QColor
        self.__m_editorColor = QColor(editorColor)  # type: QColor
        self.__m_color = QColor(color)  # type: QColor
        self.__m_accent = QColor(accent)  # type: QColor
        self.__m_panelWidth = max(1, int(panelWidth))  # type: int
        self.__m_radius = max(0, int(radius))  # type: int
        self.__m_maxRows = max(4, int(maxRows))  # type: int
        self.__m_duration = max(0, int(duration))  # type: int
        self.__m_reduced = prefersReducedMotionEnv()  # type: bool
        self.__m_clock = MotionClock(self, self._frame)  # type: MotionClock
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMouseTracking(True)
        self.setAccessibleName(self.__m_ariaLabel or 'GhostComplete')
        self.__m_send = sendRequested
        self.__m_due = self.__m_clearAt = None
        self.__m_candidate = self.__m_status = ''
        self.__m_undo = None
        self.__m_assist = True
        self.__m_job = 0
        self.__m_fade = self.__m_clock.add(MotionValue(1))
        self.__m_edit = QPlainTextEdit(self)
        self.__m_edit.setFrameShape(QFrame.NoFrame)
        self.__m_edit.setFont(pxFont(self, 15))
        self.__m_edit.document().setDocumentMargin(0)
        self.__m_edit.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.__m_edit.installEventFilter(self)
        self.__m_edit.textChanged.connect(self._edited)
        self.__m_edit.cursorPositionChanged.connect(self._refresh)
        self.__m_edit.verticalScrollBar().valueChanged.connect(self._refresh)
        self.setFocusProxy(self.__m_edit)
        self._changed('value')
        self.setDisabled(disabled)
        if callable(valueChanged):
            self.valueChanged.connect(valueChanged)
        if callable(accepted):
            self.accepted.connect(accepted)
        if callable(failed):
            self.failed.connect(failed)

    def _changed(self, option):
        edit = self.__m_edit
        self.setAccessibleName(self.__m_ariaLabel)
        edit.setAccessibleName(self.__m_ariaLabel)
        edit.setPlaceholderText(self.__m_placeholder)
        edit.setStyleSheet('QPlainTextEdit { background: transparent; color: %s; border: none; }' % self.__m_color.name())
        if option == 'value' and self.__m_value != edit.toPlainText():
            edit.blockSignals(True)
            edit.setPlainText(self.__m_value)
            edit.moveCursor(QTextCursor.End)
            edit.blockSignals(False)
            self.__m_undo = None
        if option in ('value', 'suggest', 'suggestions', 'delay'):
            self._request()

    def changeEvent(self, e):
        if e.type() == QEvent.EnabledChange and hasattr(self, '_GhostCompleteWidget__m_edit'):
            self._request()
        super(GhostCompleteWidget, self).changeEvent(e)

    def _edited(self):
        self.__m_value = self.__m_edit.toPlainText()
        self.__m_undo = None
        self.__m_status = ''
        self._request()
        self.valueChanged.emit(self.__m_value)

    def _refresh(self):
        self.updateGeometry()
        self.update()

    def _request(self):
        self.__m_job += 1
        self.__m_due = None
        self.__m_candidate = ''
        text = self.__m_value
        if self.__m_assist and text.strip() and self.isEnabled():
            if callable(self.__m_suggest):
                self.__m_due = self.__m_clock.now() + self.__m_delay / 1000.0
                self.__m_clock.kick()
            else:
                candidate = next((s for s in self.__m_suggestions if len(s) > len(text)
                                  and s.lower().startswith(text.lower())), '')
                self.resolveSuggestion(self.__m_job, candidate)
        self._refresh()

    def getSuggestionJob(self):
        """Capture this ID in a deferred suggest callback and pass it to resolveSuggestion."""
        return self.__m_job

    @pyqtSlot(int, str)
    def resolveSuggestion(self, job, text):
        """Ignore responses for a superseded draft."""
        if job == self.__m_job:
            self.__m_candidate = text or ''
            self.__m_fade.jump(0)
            self._animate(self.__m_fade, 1, self.__m_duration / 1000.0)
            self._refresh()

    def _frame(self, now, dt):
        if self.__m_due is not None and now >= self.__m_due:
            self.__m_due = None
            job = self.__m_job
            try:
                result = self.__m_suggest(self.__m_value)
                if result is not None:
                    self.resolveSuggestion(job, result)
            except Exception as error:
                self.failed.emit(error)
        if self.__m_clearAt is not None and now >= self.__m_clearAt:
            self.__m_status = ''
            self.__m_clearAt = None
        return self.__m_due is not None or self.__m_clearAt is not None

    def getSuffix(self):
        cursor = self.__m_edit.textCursor()
        if (self.isEnabled() and self.__m_assist and cursor.atEnd() and not cursor.hasSelection()
                and self.__m_candidate.lower().startswith(self.__m_value.lower())):
            return self.__m_candidate[len(self.__m_value):]
        return ''

    @pyqtSlot()
    @pyqtSlot(bool)
    def accept(self, one=False):
        tail = self.getSuffix()
        if not tail:
            return
        word = match(r'^\s*\S+', tail) if one else None
        part = word.group(0) if word else tail
        saved = self.__m_undo or (self.__m_value, self.__m_candidate)
        self.setValue(self.__m_value + part)
        self.__m_candidate = saved[1]
        self.__m_undo = saved
        self.__m_due = None
        self.valueChanged.emit(self.__m_value)
        self.accepted.emit(self.__m_value, part == tail)
        self.__m_edit.setFocus()

    @pyqtSlot()
    def revert(self):
        if self.__m_undo:
            text, candidate = self.__m_undo
            self.setValue(text)
            self.__m_candidate = candidate
            self.__m_due = None
            self.valueChanged.emit(text)
            self.__m_edit.setFocus()

    @pyqtSlot()
    def submit(self):
        text = self.__m_value
        if not self.isEnabled() or not text.strip() or self.__m_status == 'Sending':
            return
        self.__m_status = 'Sending'
        self.__m_clearAt = None
        try:
            if callable(self.__m_send):
                self.__m_send(text)
            elif self.receivers(self.sendRequested):
                self.sendRequested.emit(text)
            else:
                QApplication.clipboard().setText(text)
                self.__m_status = 'Copied'
            if self.__m_status == 'Sending':
                if text == self.__m_value:
                    self.setValue('')
                    self.valueChanged.emit('')
                self.__m_status = 'Sent'
        except Exception as error:
            self.__m_status = 'Failed'
            self.failed.emit(error)
        self.__m_clearAt = self.__m_clock.now() + 1.8
        self.__m_clock.kick()

    def eventFilter(self, obj, e):
        if obj is self.__m_edit and e.type() == QEvent.KeyPress:
            ctrl = e.modifiers() & (Qt.ControlModifier | Qt.MetaModifier)
            if ctrl and e.key() in (Qt.Key_Enter, Qt.Key_Return):
                self.submit()
                return True
            if ctrl and e.key() == Qt.Key_Z and self.__m_undo:
                self.revert()
                return True
            if e.key() == Qt.Key_Escape:
                self.__m_job += 1
                self.__m_candidate = ''
                self.__m_due = None
                self._refresh()
                return True
            if self.getSuffix() and (e.key() == Qt.Key_Tab or (self.__m_wordByWord and e.key() == Qt.Key_Right)):
                self.accept(e.key() == Qt.Key_Right)
                return True
        return super(GhostCompleteWidget, self).eventFilter(obj, e)

    def mousePressEvent(self, e):
        if e.button() != Qt.LeftButton:
            return
        if e.y() < 45 and e.x() > self.width() - 76:
            self.__m_assist = not self.__m_assist
            self._request()
        elif e.y() > self.height() - 51:
            if e.x() > self.width() - 92:
                self.submit()
            elif e.x() < 80 and self.__m_undo:
                self.revert()
            else:
                self.accept()
        else:
            self.__m_edit.setFocus()

    def sizeHint(self):
        font = QFontMetricsF(self.__m_edit.font())
        rect = font.boundingRect(QRectF(0, 0, max(1, self.__m_panelWidth - 54), 10000),
                                 Qt.TextWordWrap, self.__m_value + self.getSuffix())
        return QSize(self.__m_panelWidth, 128 + int(clamp(rect.height(), 92, 23 * self.__m_maxRows)))

    def resizeEvent(self, e):
        self.__m_edit.setGeometry(24, 60, max(1, self.width() - 48), max(1, self.height() - 128))

    def _paint(self, p, w, h):
        ink, accent = self.__m_color, self.__m_accent
        left = Qt.AlignLeft | Qt.AlignVCenter
        box(p, QRectF(0, 0, w, h), self.__m_background, self.__m_radius)
        box(p, QRectF(8, 45, w - 16, h - 98), self.__m_editorColor, max(4, self.__m_radius - 6))
        caption(p, self, QRectF(18, 0, w - 106, 45), u'↩  ' + (self.__m_recipient or 'Reply'), ink, 14, 63, left)
        caption(p, self, QRectF(w - 86, 0, 72, 45), u'✦  On' if self.__m_assist else u'✦  Off', accent)
        tail = self.getSuffix()
        if tail:
            edit = self.__m_edit
            pt = edit.viewport().mapTo(self, edit.cursorRect().topLeft())
            p.save()
            p.setClipRect(edit.geometry())
            p.setFont(edit.font())
            p.setPen(withAlpha(ink, 0.42 * self.__m_fade.get()))
            metrics = QFontMetricsF(edit.font())
            x, y = pt.x(), pt.y() + metrics.ascent()
            for word in findall(r'\n|[^\S\n]+|\S+', tail):
                width = textWidth(edit.font(), word)
                if word == '\n' or x + width > w - 24:
                    x, y = 24, y + metrics.lineSpacing()
                    if not word.strip():
                        continue
                p.drawText(QPointF(x, y), word)
                x += width
            p.restore()
        if self.__m_undo:
            caption(p, self, QRectF(14, h - 49, 58, 44), u'↶ Undo', ink, 12)
        if tail or self.__m_due is not None:
            hint = 'Tab to accept' if tail else u'Thinking…'
            caption(p, self, QRectF(80, h - 49, w - 180, 44), hint, accent, 12)
        button = QRectF(w - 91, h - 44, 80, 34)
        box(p, button, accent, 11)
        action = 'Send' if self.__m_send or self.receivers(self.sendRequested) else 'Copy'
        caption(p, self, button, self.__m_status or action, self.__m_background, 13, 63)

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

    def getSuggestions(self):
        """
        :return: object
        """
        return list(self.__m_suggestions)

    def setSuggestions(self, suggestions):
        """
        :param suggestions: object
        :return:
        """
        self.__m_suggestions = list(suggestions)
        self._changed('suggestions')
        self.updateGeometry()
        self.update()

    def getSuggest(self):
        """
        :return: object
        """
        return self.__m_suggest

    def setSuggest(self, suggest):
        """
        :param suggest: object
        :return:
        """
        self.__m_suggest = suggest
        self._changed('suggest')
        self.updateGeometry()
        self.update()

    def getRecipient(self):
        """
        :return: str
        """
        return self.__m_recipient

    def setRecipient(self, recipient):
        """
        :param recipient: str
        :return:
        """
        self.__m_recipient = recipient
        self._changed('recipient')
        self.updateGeometry()
        self.update()

    def getDelay(self):
        """
        :return: int
        """
        return self.__m_delay

    def setDelay(self, delay):
        """
        :param delay: int
        :return:
        """
        self.__m_delay = max(0, int(delay))
        self._changed('delay')
        self.updateGeometry()
        self.update()

    def isWordByWord(self):
        """
        :return: bool
        """
        return self.__m_wordByWord

    def setWordByWord(self, wordByWord):
        """
        :param wordByWord: bool
        :return:
        """
        self.__m_wordByWord = bool(wordByWord)
        self._changed('wordByWord')
        self.updateGeometry()
        self.update()

    def getPlaceholder(self):
        """
        :return: str
        """
        return self.__m_placeholder

    def setPlaceholder(self, placeholder):
        """
        :param placeholder: str
        :return:
        """
        self.__m_placeholder = placeholder
        self._changed('placeholder')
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

    def getBackground(self):
        """
        :return: QColor
        """
        return QColor(self.__m_background)

    def setBackground(self, background):
        """
        :param background: QColor
        :return:
        """
        self.__m_background = QColor(background)
        self._changed('background')
        self.updateGeometry()
        self.update()

    def getEditorColor(self):
        """
        :return: QColor
        """
        return QColor(self.__m_editorColor)

    def setEditorColor(self, editorColor):
        """
        :param editorColor: QColor
        :return:
        """
        self.__m_editorColor = QColor(editorColor)
        self._changed('editorColor')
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

    def getAccent(self):
        """
        :return: QColor
        """
        return QColor(self.__m_accent)

    def setAccent(self, accent):
        """
        :param accent: QColor
        :return:
        """
        self.__m_accent = QColor(accent)
        self._changed('accent')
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

    def getMaxRows(self):
        """
        :return: int
        """
        return self.__m_maxRows

    def setMaxRows(self, maxRows):
        """
        :param maxRows: int
        :return:
        """
        self.__m_maxRows = max(4, int(maxRows))
        self._changed('maxRows')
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

    def isDisabled(self):
        """
        :return: bool
        """
        return not self.isEnabled()

    # ---------- Properties ----------
    value = pyqtProperty('QString', fget=getValue, fset=setValue)  # type: pyqtProperty
    suggestions = pyqtProperty('QVariant', fget=getSuggestions, fset=setSuggestions)  # type: pyqtProperty
    suggest = pyqtProperty('QVariant', fget=getSuggest, fset=setSuggest)  # type: pyqtProperty
    recipient = pyqtProperty('QString', fget=getRecipient, fset=setRecipient)  # type: pyqtProperty
    delay = pyqtProperty(int, fget=getDelay, fset=setDelay)  # type: pyqtProperty
    wordByWord = pyqtProperty(bool, fget=isWordByWord, fset=setWordByWord)  # type: pyqtProperty
    placeholder = pyqtProperty('QString', fget=getPlaceholder, fset=setPlaceholder)  # type: pyqtProperty
    ariaLabel = pyqtProperty('QString', fget=getAriaLabel, fset=setAriaLabel)  # type: pyqtProperty
    disabled = pyqtProperty(bool, fget=isDisabled, fset=QWidget.setDisabled)  # type: pyqtProperty
    background = pyqtProperty(QColor, fget=getBackground, fset=setBackground)  # type: pyqtProperty
    editorColor = pyqtProperty(QColor, fget=getEditorColor, fset=setEditorColor)  # type: pyqtProperty
    color = pyqtProperty(QColor, fget=getColor, fset=setColor)  # type: pyqtProperty
    accent = pyqtProperty(QColor, fget=getAccent, fset=setAccent)  # type: pyqtProperty
    panelWidth = pyqtProperty(int, fget=getPanelWidth, fset=setPanelWidth)  # type: pyqtProperty
    radius = pyqtProperty(int, fget=getRadius, fset=setRadius)  # type: pyqtProperty
    maxRows = pyqtProperty(int, fget=getMaxRows, fset=setMaxRows)  # type: pyqtProperty
    duration = pyqtProperty(int, fget=getDuration, fset=setDuration)  # type: pyqtProperty
