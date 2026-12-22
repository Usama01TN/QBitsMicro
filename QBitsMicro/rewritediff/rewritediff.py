# -*- coding: utf-8 -*-
"""
RewriteDiffWidget: Review suggested edits one at a time with inline additions, deletions and undo.
Ported from React Bits "Micro" by David Haz.
"""
from ManyQt.QtCore import Qt, QRectF, QPointF, QSize, pyqtSignal, pyqtSlot, pyqtProperty, QTimer, \
    QElapsedTimer
from ManyQt.QtGui import QPainter, QColor, QPen, QFont, QFontMetricsF
from ManyQt.QtWidgets import QWidget
from math import sqrt, exp, ceil
from os import environ
from re import findall, UNICODE
from difflib import SequenceMatcher


def compare(original, suggestion):
    """Return (before, after, edit index) runs, grouping edits separated only by whitespace."""
    def tokens(s):
        return findall(u"\\s+|[^\\W_]+(?:['’][^\\W_]+)*|[^\\s]", s, UNICODE)

    a, b = tokens(original), tokens(suggestion)
    i = 0
    while i < min(len(a), len(b)) and a[i] == b[i]:
        i += 1
    m, n = len(a), len(b)
    while min(m, n) > i and a[m - 1] == b[n - 1]:
        m -= 1
        n -= 1
    parts = []
    if i:
        prefix = u''.join(a[:i])
        parts.append((prefix, prefix, -1))
    count = 0
    if (m - i + 1) * (n - i + 1) > 1000000:
        ops = [('replace', 0, m - i, 0, n - i)]
    else:
        ops = SequenceMatcher(None, a[i:m], b[i:n], autojunk=False).get_opcodes()
    for kind, lo, hi, start, end in ops:
        old, new = u''.join(a[i + lo:i + hi]), u''.join(b[i + start:i + end])
        if kind == 'equal':
            parts.append((old, new, -1))
        elif len(parts) > 1 and not parts[-1][0].strip() and parts[-2][2] >= 0:
            space = parts.pop()[0]
            x, y, index = parts.pop()
            parts.append((x + space + old, y + space + new, index))
        else:
            parts.append((old, new, count))
            count += 1
    if m < len(a):
        suffix = u''.join(a[m:])
        parts.append((suffix, suffix, -1))
    return parts, count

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


class RewriteDiffWidget(QWidget):
    """
    Review suggested edits one at a time with inline additions, deletions and undo.
    """

    changed = pyqtSignal(str, int)  # type: pyqtSignal
    completed = pyqtSignal(str)  # type: pyqtSignal

    def __init__(self, *args, **kwargs):
        """
        :param changed: callable | None (alias: onChange)
        :param completed: callable | None (alias: onComplete)
        :param original: str
        :param suggestion: str
        :param title: str
        :param addedColor: QColor
        :param removedColor: QColor
        :param surfaceColor: QColor
        :param color: QColor
        :param width: int
        :param radius: int
        :param duration: int
        :param fontSize: int
        :param strikeThrough: bool
        :param disabled: bool
        :param args: any
        :param kwargs: any
        """
        original = kwargs.pop('original', 'We can meet on Friday to review the design.')  # type: str
        suggestion = kwargs.pop('suggestion', 'We can meet on Thursday to finalize the design.')  # type: str
        title = kwargs.pop('title', 'Suggested edits')  # type: str
        addedColor = kwargs.pop('addedColor', '#70e1ac')  # type: QColor
        removedColor = kwargs.pop('removedColor', '#fc8d92')  # type: QColor
        surfaceColor = kwargs.pop('surfaceColor', '#19191b')  # type: QColor
        color = kwargs.pop('color', '#fafafa')  # type: QColor
        panelWidth = kwargs.pop('width', kwargs.pop('panelWidth', 408))  # type: int
        radius = kwargs.pop('radius', 22)  # type: int
        duration = kwargs.pop('duration', 260)  # type: int
        fontSize = kwargs.pop('fontSize', 16)  # type: int
        strikeThrough = kwargs.pop('strikeThrough', True)  # type: bool
        disabled = kwargs.pop('disabled', False)  # type: bool
        changed = kwargs.pop('changed', kwargs.pop('onChange', None))
        completed = kwargs.pop('completed', kwargs.pop('onComplete', None))
        super(RewriteDiffWidget, self).__init__(*args, **kwargs)
        self.__m_original = original  # type: str
        self.__m_suggestion = suggestion  # type: str
        self.__m_title = title  # type: str
        self.__m_addedColor = QColor(addedColor)  # type: QColor
        self.__m_removedColor = QColor(removedColor)  # type: QColor
        self.__m_surfaceColor = QColor(surfaceColor)  # type: QColor
        self.__m_color = QColor(color)  # type: QColor
        self.__m_panelWidth = max(1, int(panelWidth))  # type: int
        self.__m_radius = max(0, int(radius))  # type: int
        self.__m_duration = max(0, int(duration))  # type: int
        self.__m_fontSize = max(1, int(fontSize))  # type: int
        self.__m_strikeThrough = bool(strikeThrough)  # type: bool
        self.__m_reduced = prefersReducedMotionEnv()  # type: bool
        self.__m_clock = MotionClock(self)  # type: MotionClock
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMouseTracking(True)
        self.setAccessibleName(self.__m_title or 'RewriteDiff')
        self.__m_fade = self.__m_clock.add(MotionValue(1))
        self.__m_hits = []
        self._changed('original')
        self.setDisabled(disabled)
        if callable(changed):
            self.changed.connect(changed)
        if callable(completed):
            self.completed.connect(completed)

    def _changed(self, option):
        self.setAccessibleName(self.__m_title)
        if option in ('original', 'suggestion'):
            self.__m_parts, self.__m_count = compare(self.__m_original, self.__m_suggestion)
            self.__m_active = 0
            self.__m_history = []
            self.__m_hits = []

    def getText(self):
        decisions = dict(self.__m_history)
        return u''.join(new if decisions.get(i) else old for old, new, i in self.__m_parts)

    def getRemaining(self):
        return self.__m_count - len(self.__m_history)

    def _pending(self):
        decisions = dict(self.__m_history)
        return [i for i in range(self.__m_count) if i not in decisions]

    def _move(self, delta):
        pending = self._pending()
        if pending:
            self.__m_active = pending[(pending.index(self.__m_active) + delta) % len(pending)]
            self.update()

    def _commit(self):
        self.__m_fade.jump(0)
        self._animate(self.__m_fade, 1, self.__m_duration / 1000.0, 0.09)
        self.updateGeometry()
        self.update()
        text, remaining = self.getText(), self.getRemaining()
        self.changed.emit(text, remaining)
        if remaining == 0:
            self.completed.emit(text)

    @pyqtSlot(bool)
    def decide(self, accept):
        if self.isEnabled() and self.getRemaining():
            current = self.__m_active
            self._move(1)
            self.__m_history.append((current, bool(accept)))
            self._commit()

    @pyqtSlot()
    def undo(self):
        if self.isEnabled() and self.__m_history:
            self.__m_active = self.__m_history.pop()[0]
            self._commit()

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key_Left, Qt.Key_Right):
            self._move(1 if e.key() == Qt.Key_Right else -1)
        elif e.key() in (Qt.Key_Enter, Qt.Key_Return, Qt.Key_Space):
            self.decide(True)
        elif e.key() in (Qt.Key_Backspace, Qt.Key_Delete):
            self.decide(False)
        elif e.key() == Qt.Key_Z and e.modifiers() & Qt.ControlModifier:
            self.undo()
        else:
            super(RewriteDiffWidget, self).keyPressEvent(e)

    def mousePressEvent(self, e):
        if e.button() != Qt.LeftButton:
            return
        for rect, i in self.__m_hits:
            if rect.contains(QPointF(e.pos())) and i in self._pending():
                self.__m_active = i
                self.update()
                return
        w = self.width()
        if e.y() < 47 and e.x() > w - 108:
            if not self.getRemaining():
                self.undo()
            else:
                self._move(-1 if e.x() < w - 54 else 1)
        elif e.y() > self.height() - 57 and self.getRemaining():
            if e.x() < w / 3:
                self.undo()
            else:
                self.decide(e.x() >= w * 2 / 3)

    def _layout(self, w, p=None):
        decisions = dict(self.__m_history)
        size = self.__m_fontSize
        font = pxFont(self, size)
        row = int(ceil(size * 1.65))
        x, y = 18, 57
        hits = []
        for old, new, i in self.__m_parts:
            pending = i >= 0 and i not in decisions
            if pending:
                chunks = [(old, self.__m_removedColor, True), (new, self.__m_addedColor, False)]
            else:
                chunks = [(new if decisions.get(i) else old, self.__m_color, False)]
            for text, color, removed in chunks:
                for word in findall(r'\n|[^\S\n]+|\S+', text, UNICODE):
                    width = textWidth(font, word)
                    if word == '\n' or (x > 18 and x + width > w - 18):
                        x, y = 18, y + row
                        if not word.strip():
                            continue
                    r = QRectF(x, y, width, row)
                    if p:
                        if pending:
                            hits.append((r, i))
                            alpha = 0.25 if i == self.__m_active else 0.10
                            box(p, r.adjusted(-1, 1, 1, -1), withAlpha(color, alpha), 4)
                        p.setFont(font)
                        p.setPen(color)
                        p.drawText(r, Qt.AlignVCenter | Qt.AlignLeft, word)
                        if removed and self.__m_strikeThrough:
                            line(p, x, y + row / 2, x + width, y + row / 2, color, 1)
                    x += width
                if pending and text:
                    x += 4
        if p:
            self.__m_hits = hits
        return y + row + (75 if self.getRemaining() else 20)

    def sizeHint(self):
        return QSize(self.__m_panelWidth, self._layout(self.__m_panelWidth))

    def _paint(self, p, w, h):
        ink = self.__m_color
        box(p, QRectF(0, 0, w, h), self.__m_surfaceColor, self.__m_radius)
        caption(p, self, QRectF(17, 7, w - 132, 36), self.__m_title, ink, 14, 63, Qt.AlignLeft | Qt.AlignVCenter)
        remaining = self.getRemaining()
        if remaining:
            pos = self._pending().index(self.__m_active) + 1
            caption(p, self, QRectF(w - 112, 7, 103, 36), u'‹   %d / %d   ›' % (pos, remaining), ink)
        else:
            caption(p, self, QRectF(w - 108, 7, 96, 36), u'↶  Undo' if self.__m_history else 'No edits', ink)
        box(p, QRectF(6, 46, w - 12, h - (105 if remaining else 52)), withAlpha(ink, 0.055), max(4, self.__m_radius - 6))
        p.save()
        p.setOpacity(p.opacity() * (0.65 + 0.35 * self.__m_fade.get()))
        self._layout(w, p)
        p.restore()
        if remaining:
            for i, label in enumerate(['Undo', 'Reject', 'Accept']):
                r = QRectF(8 + i * (w - 10) / 3, h - 51, (w - 28) / 3, 42)
                box(p, r, ink if i == 2 else withAlpha(ink, 0.08), 12)
                c = withAlpha(ink, 0.45) if i == 0 and not self.__m_history else ink
                caption(p, self, r, label, self.__m_surfaceColor if i == 2 else c)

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

    def getOriginal(self):
        """
        :return: str
        """
        return self.__m_original

    def setOriginal(self, original):
        """
        :param original: str
        :return:
        """
        self.__m_original = original
        self._changed('original')
        self.updateGeometry()
        self.update()

    def getSuggestion(self):
        """
        :return: str
        """
        return self.__m_suggestion

    def setSuggestion(self, suggestion):
        """
        :param suggestion: str
        :return:
        """
        self.__m_suggestion = suggestion
        self._changed('suggestion')
        self.updateGeometry()
        self.update()

    def getTitle(self):
        """
        :return: str
        """
        return self.__m_title

    def setTitle(self, title):
        """
        :param title: str
        :return:
        """
        self.__m_title = title
        self._changed('title')
        self.updateGeometry()
        self.update()

    def getAddedColor(self):
        """
        :return: QColor
        """
        return QColor(self.__m_addedColor)

    def setAddedColor(self, addedColor):
        """
        :param addedColor: QColor
        :return:
        """
        self.__m_addedColor = QColor(addedColor)
        self._changed('addedColor')
        self.updateGeometry()
        self.update()

    def getRemovedColor(self):
        """
        :return: QColor
        """
        return QColor(self.__m_removedColor)

    def setRemovedColor(self, removedColor):
        """
        :param removedColor: QColor
        :return:
        """
        self.__m_removedColor = QColor(removedColor)
        self._changed('removedColor')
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

    def isStrikeThrough(self):
        """
        :return: bool
        """
        return self.__m_strikeThrough

    def setStrikeThrough(self, strikeThrough):
        """
        :param strikeThrough: bool
        :return:
        """
        self.__m_strikeThrough = bool(strikeThrough)
        self._changed('strikeThrough')
        self.updateGeometry()
        self.update()

    def isDisabled(self):
        """
        :return: bool
        """
        return not self.isEnabled()

    # ---------- Properties ----------
    original = pyqtProperty('QString', fget=getOriginal, fset=setOriginal)  # type: pyqtProperty
    suggestion = pyqtProperty('QString', fget=getSuggestion, fset=setSuggestion)  # type: pyqtProperty
    title = pyqtProperty('QString', fget=getTitle, fset=setTitle)  # type: pyqtProperty
    addedColor = pyqtProperty(QColor, fget=getAddedColor, fset=setAddedColor)  # type: pyqtProperty
    removedColor = pyqtProperty(QColor, fget=getRemovedColor, fset=setRemovedColor)  # type: pyqtProperty
    surfaceColor = pyqtProperty(QColor, fget=getSurfaceColor, fset=setSurfaceColor)  # type: pyqtProperty
    color = pyqtProperty(QColor, fget=getColor, fset=setColor)  # type: pyqtProperty
    panelWidth = pyqtProperty(int, fget=getPanelWidth, fset=setPanelWidth)  # type: pyqtProperty
    radius = pyqtProperty(int, fget=getRadius, fset=setRadius)  # type: pyqtProperty
    duration = pyqtProperty(int, fget=getDuration, fset=setDuration)  # type: pyqtProperty
    fontSize = pyqtProperty(int, fget=getFontSize, fset=setFontSize)  # type: pyqtProperty
    strikeThrough = pyqtProperty(bool, fget=isStrikeThrough, fset=setStrikeThrough)  # type: pyqtProperty
    disabled = pyqtProperty(bool, fget=isDisabled, fset=QWidget.setDisabled)  # type: pyqtProperty
