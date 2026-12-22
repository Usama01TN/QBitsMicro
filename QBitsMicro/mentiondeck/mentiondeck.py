# -*- coding: utf-8 -*-
"""
MentionDeckWidget: Filter people, agents and documents, then add or remove mention chips.
Ported from React Bits "Micro" by David Haz.
"""
from ManyQt.QtCore import Qt, QRectF, QPointF, QSize, QEvent, pyqtSignal, pyqtProperty, QTimer, \
    QElapsedTimer
from ManyQt.QtGui import QPainter, QColor, QPen, QFont, QFontMetricsF
from ManyQt.QtWidgets import QWidget
from math import sqrt, exp
from os import environ
from ManyQt.QtWidgets import QLineEdit
from ManyQt.QtCore import QPoint


class DeckPopup(QWidget):
    """Non-activating picker. The line edit keeps focus while the user browses."""
    def __init__(self, owner):
        super(DeckPopup, self).__init__(owner, Qt.ToolTip | Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setMouseTracking(True)
        self.setCursor(Qt.PointingHandCursor)
        self.owner = owner

    def paintEvent(self, e):
        p = QPainter(self)
        try:
            p.setRenderHint(QPainter.Antialiasing)
            self.owner._paintPopup(p)
        finally:
            p.end()

    def mouseMoveEvent(self, e):
        self.owner._highlight((e.y() - 6) // 44)

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.owner._select((e.y() - 6) // 44)

    def wheelEvent(self, e):
        self.owner._move(-1 if e.angleDelta().y() > 0 else 1)
SAMPLE = [
    {'id': 'mira', 'name': 'Mira Chen', 'type': 'person', 'color': '#f9ba8e'},
    {'id': 'agent', 'name': 'Research agent', 'type': 'agent'},
    {'id': 'brief', 'name': 'Design brief', 'type': 'document', 'color': '#91bfff'},
    {'id': 'theo', 'name': 'Theo Park', 'type': 'person', 'color': '#92e0c8'},
    {'id': 'notes', 'name': 'Release notes', 'type': 'document', 'color': '#91bfff'},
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


class MentionDeckWidget(QWidget):
    """
    Filter people, agents and documents, then add or remove mention chips.
    """

    valueChanged = pyqtSignal(object, object)  # type: pyqtSignal
    queryChanged = pyqtSignal(str)  # type: pyqtSignal

    def __init__(self, *args, **kwargs):
        """
        :param valueChanged: callable | None (alias: onChange)
        :param queryChanged: callable | None (alias: onQueryChange)
        :param items: object
        :param value: object
        :param placeholder: str
        :param ariaLabel: str
        :param maxItems: int
        :param side: str
        :param showType: bool
        :param background: QColor
        :param color: QColor
        :param accent: QColor
        :param width: int
        :param radius: int
        :param duration: int
        :param disabled: bool
        :param args: any
        :param kwargs: any
        """
        items = kwargs.pop('items', SAMPLE)  # type: object
        value = kwargs.pop('value', kwargs.pop('defaultValue', []))  # type: object
        placeholder = kwargs.pop('placeholder', 'Add context')  # type: str
        ariaLabel = kwargs.pop('ariaLabel', 'Mention people, agents or documents')  # type: str
        maxItems = kwargs.pop('maxItems', 5)  # type: int
        side = kwargs.pop('side', 'top')  # type: str
        showType = kwargs.pop('showType', True)  # type: bool
        background = kwargs.pop('background', '#19191b')  # type: QColor
        color = kwargs.pop('color', '#fafafa')  # type: QColor
        accent = kwargs.pop('accent', '#bea4ff')  # type: QColor
        panelWidth = kwargs.pop('width', kwargs.pop('panelWidth', 354))  # type: int
        radius = kwargs.pop('radius', 18)  # type: int
        duration = kwargs.pop('duration', 210)  # type: int
        disabled = kwargs.pop('disabled', False)  # type: bool
        valueChanged = kwargs.pop('valueChanged', kwargs.pop('onChange', None))
        queryChanged = kwargs.pop('queryChanged', kwargs.pop('onQueryChange', None))
        super(MentionDeckWidget, self).__init__(*args, **kwargs)
        self.__m_items = list(items)  # type: list
        self.__m_value = value  # type: object
        self.__m_placeholder = placeholder  # type: str
        self.__m_ariaLabel = ariaLabel  # type: str
        self.__m_maxItems = max(0, int(maxItems))  # type: int
        self.__m_side = side  # type: str
        self.__m_showType = bool(showType)  # type: bool
        self.__m_background = QColor(background)  # type: QColor
        self.__m_color = QColor(color)  # type: QColor
        self.__m_accent = QColor(accent)  # type: QColor
        self.__m_panelWidth = max(1, int(panelWidth))  # type: int
        self.__m_radius = max(0, int(radius))  # type: int
        self.__m_duration = max(0, int(duration))  # type: int
        self.__m_reduced = prefersReducedMotionEnv()  # type: bool
        self.__m_clock = MotionClock(self, self._frame)  # type: MotionClock
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMouseTracking(True)
        self.setAccessibleName(self.__m_ariaLabel or 'MentionDeck')
        self.__m_active = self.__m_first = 0
        self.__m_popup = DeckPopup(self)
        self.__m_fade = self.__m_clock.add(MotionValue(1))
        self.__m_edit = QLineEdit(self)
        self.__m_edit.setFrame(False)
        self.__m_edit.setFont(pxFont(self, 14))
        self.__m_edit.installEventFilter(self)
        self.__m_edit.textEdited.connect(self._query)
        self.setFocusProxy(self.__m_edit)
        self._changed('items')
        self.setDisabled(disabled)
        if callable(valueChanged):
            self.valueChanged.connect(valueChanged)
        if callable(queryChanged):
            self.queryChanged.connect(queryChanged)

    def _changed(self, option):
        self.setAccessibleName(self.__m_ariaLabel)
        self.__m_edit.setAccessibleName(self.__m_ariaLabel)
        self.__m_edit.setStyleSheet('background: transparent; color: %s; border: none;' % self.__m_color.name())
        valid = [item['id'] for item in self.__m_items]
        ids = []
        for key in self.__m_value:
            if key in valid and key not in ids:
                ids.append(key)
        self.__m_value = ids[:self.__m_maxItems]
        full = len(self.__m_value) >= self.__m_maxItems
        self.__m_edit.setReadOnly(full)
        self.__m_edit.setPlaceholderText('Limit reached' if full else self.__m_placeholder)
        self._position()
        if full:
            self.__m_popup.hide()
        elif self.__m_popup.isVisible():
            self._open()

    def _selected(self):
        lookup = dict((row['id'], row) for row in self.__m_items)
        return [lookup[key] for key in self.__m_value]

    def _matches(self):
        term = self.__m_edit.text().strip().lstrip('@').lower()
        return [a for a in self.__m_items if a['id'] not in self.__m_value and
                term in (a['name'] + ' ' + a.get('type', '')).lower()]

    def _chips(self, width):
        x, y = 10, 10
        for row in self._selected():
            size = min(width - 20, textWidth(pxFont(self, 13), row['name']) + 56)
            if x > 10 and x + size > width - 10:
                x, y = 10, y + 37
            yield row, QRectF(x, y, size, 31)
            x += size + 5

    def sizeHint(self):
        chips = list(self._chips(self.__m_panelWidth))
        return QSize(self.__m_panelWidth, int(chips[-1][1].bottom() + 51) if chips else 54)

    def _position(self):
        self.__m_edit.setGeometry(40, self.height() - 43, max(1, self.width() - 80), 33)
        if self.__m_popup.isVisible():
            y = -self.__m_popup.height() - 7 if self.__m_side == 'top' else self.height() + 7
            self.__m_popup.move(self.mapToGlobal(QPoint(0, y)))

    def resizeEvent(self, e):
        self._position()

    def moveEvent(self, e):
        self._position()

    def hideEvent(self, e):
        self.__m_popup.hide()

    def _open(self):
        if self.__m_edit.isReadOnly() or not self.isEnabled():
            return
        count = len(self._matches())
        self.__m_active = clamp(self.__m_active, 0, max(0, count - 1))
        self.__m_first = clamp(self.__m_first, 0, max(0, count - 5))
        self.__m_popup.resize(self.width(), 12 + 44 * max(1, min(5, count)))
        if not self.__m_popup.isVisible():
            self.__m_fade.jump(0)
            self._animate(self.__m_fade, 1, self.__m_duration / 1000.0)
            self.__m_popup.show()
        self._position()
        self.__m_popup.update()

    def _frame(self, now, dt):
        self.__m_popup.update()
        return False

    def _query(self, text):
        self.__m_active = self.__m_first = 0
        self.queryChanged.emit(text[1:] if text.startswith('@') else text)
        self._open()

    def _move(self, step):
        rows = self._matches()
        if rows:
            if not self.__m_popup.isVisible():
                self.__m_active = 0 if step > 0 else len(rows) - 1
            else:
                self.__m_active = (self.__m_active + step) % len(rows)
            self.__m_first = clamp(self.__m_first, max(0, self.__m_active - 4), self.__m_active)
        self._open()

    def _highlight(self, row):
        index = self.__m_first + row
        if 0 <= index < len(self._matches()):
            self.__m_active = index
            self.__m_popup.update()

    def _select(self, row):
        index = self.__m_first + row
        rows = self._matches()
        if 0 <= index < len(rows):
            self._toggle(rows[index]['id'])

    def _toggle(self, key):
        ids = self.getValue()
        if key in ids:
            ids.remove(key)
        elif len(ids) < self.__m_maxItems:
            ids.append(key)
        else:
            return
        self.__m_popup.hide()
        self.__m_edit.clear()
        self.__m_active = self.__m_first = 0
        self.setValue(ids)
        self.valueChanged.emit(self.getValue(), self._selected())
        self.queryChanged.emit('')
        self.__m_edit.setFocus()

    def eventFilter(self, obj, e):
        if obj is self.__m_edit:
            if e.type() == QEvent.MouseButtonPress:
                self._open()
            elif e.type() in (QEvent.FocusOut, QEvent.EnabledChange):
                self.__m_popup.hide()
            elif e.type() == QEvent.KeyPress:
                if e.key() in (Qt.Key_Up, Qt.Key_Down):
                    self._move(1 if e.key() == Qt.Key_Down else -1)
                    return True
                if e.key() == Qt.Key_Backspace and not obj.text() and self.__m_value:
                    self._toggle(self.__m_value[-1])
                    return True
                if e.key() == Qt.Key_Escape and self.__m_popup.isVisible():
                    self.__m_popup.hide()
                    return True
                if e.key() in (Qt.Key_Enter, Qt.Key_Return) and self.__m_popup.isVisible():
                    self._select(self.__m_active - self.__m_first)
                    return True
        return super(MentionDeckWidget, self).eventFilter(obj, e)

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            for row, r in self._chips(self.width()):
                if r.contains(QPointF(e.pos())):
                    self._toggle(row['id'])
                    return
            self.__m_edit.setFocus()
            if self.__m_popup.isVisible():
                self.__m_popup.hide()
            else:
                self._open()

    def _badge(self, p, row, rect):
        c = QColor(row.get('color') or self.__m_accent)
        kind = row.get('type', 'person')
        text = u''.join(word[0] for word in row['name'].split()[:2]).upper()
        text = {'document': u'▤', 'agent': u'✦'}.get(kind, text)
        box(p, rect, withAlpha(c, 0.15), 16 if kind == 'person' else 7)
        caption(p, self, rect, text, c, 11, 63)

    def _paintPopup(self, p):
        popup = self.__m_popup
        w = popup.width()
        ink = self.__m_color
        p.setOpacity(clamp01(self.__m_fade.get()))
        box(p, QRectF(0, 0, w, popup.height()), self.__m_background, self.__m_radius, withAlpha(ink, 0.15))
        rows = self._matches()
        if not rows:
            caption(p, self, QRectF(0, 0, w, 56), 'No matches', withAlpha(ink, 0.6))
        for i, row in enumerate(rows[self.__m_first:self.__m_first + 5]):
            y = 6 + i * 44
            if self.__m_active == self.__m_first + i:
                box(p, QRectF(6, y, w - 12, 44), withAlpha(self.__m_accent, 0.15), 12)
            self._badge(p, row, QRectF(14, y + 7, 30, 30))
            caption(p, self, QRectF(55, y, w - (145 if self.__m_showType else 70), 44), row['name'], ink,
                    13, 57, Qt.AlignLeft | Qt.AlignVCenter)
            if self.__m_showType:
                caption(p, self, QRectF(w - 90, y, 76, 44), row.get('type', '').title(), withAlpha(ink, 0.6), 12)

    def _paint(self, p, w, h):
        ink = self.__m_color
        box(p, QRectF(0, 0, w, h), self.__m_background, self.__m_radius)
        for row, r in self._chips(w):
            box(p, r, withAlpha(ink, 0.07), 12)
            self._badge(p, row, QRectF(r.x() + 4, r.y() + 4, 23, 23))
            caption(p, self, r.adjusted(29, 0, -3, 0), row['name'] + u'  ×', ink, 13)
        caption(p, self, QRectF(9, h - 44, 28, 34), '@', self.__m_accent, 18)
        caption(p, self, QRectF(w - 36, h - 46, 28, 34), u'⌄', ink, 19)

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

    def getItems(self):
        """
        :return: object
        """
        return list(self.__m_items)

    def setItems(self, items):
        """
        :param items: object
        :return:
        """
        self.__m_items = list(items)
        self._changed('items')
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

    def getMaxItems(self):
        """
        :return: int
        """
        return self.__m_maxItems

    def setMaxItems(self, maxItems):
        """
        :param maxItems: int
        :return:
        """
        self.__m_maxItems = max(0, int(maxItems))
        self._changed('maxItems')
        self.updateGeometry()
        self.update()

    def getSide(self):
        """
        :return: str
        """
        return self.__m_side

    def setSide(self, side):
        """
        :param side: str
        :return:
        """
        self.__m_side = side
        self._changed('side')
        self.updateGeometry()
        self.update()

    def isShowType(self):
        """
        :return: bool
        """
        return self.__m_showType

    def setShowType(self, showType):
        """
        :param showType: bool
        :return:
        """
        self.__m_showType = bool(showType)
        self._changed('showType')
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
    items = pyqtProperty('QVariant', fget=getItems, fset=setItems)  # type: pyqtProperty
    value = pyqtProperty('QVariant', fget=getValue, fset=setValue)  # type: pyqtProperty
    placeholder = pyqtProperty('QString', fget=getPlaceholder, fset=setPlaceholder)  # type: pyqtProperty
    ariaLabel = pyqtProperty('QString', fget=getAriaLabel, fset=setAriaLabel)  # type: pyqtProperty
    maxItems = pyqtProperty(int, fget=getMaxItems, fset=setMaxItems)  # type: pyqtProperty
    side = pyqtProperty('QString', fget=getSide, fset=setSide)  # type: pyqtProperty
    showType = pyqtProperty(bool, fget=isShowType, fset=setShowType)  # type: pyqtProperty
    background = pyqtProperty(QColor, fget=getBackground, fset=setBackground)  # type: pyqtProperty
    color = pyqtProperty(QColor, fget=getColor, fset=setColor)  # type: pyqtProperty
    accent = pyqtProperty(QColor, fget=getAccent, fset=setAccent)  # type: pyqtProperty
    panelWidth = pyqtProperty(int, fget=getPanelWidth, fset=setPanelWidth)  # type: pyqtProperty
    radius = pyqtProperty(int, fget=getRadius, fset=setRadius)  # type: pyqtProperty
    duration = pyqtProperty(int, fget=getDuration, fset=setDuration)  # type: pyqtProperty
    disabled = pyqtProperty(bool, fget=isDisabled, fset=QWidget.setDisabled)  # type: pyqtProperty
