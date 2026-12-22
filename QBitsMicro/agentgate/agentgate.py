# -*- coding: utf-8 -*-
"""
AgentGateWidget: Permission card with a scope selector and reversible allow or deny decision.
Ported from React Bits "Micro" by David Haz.
"""
from ManyQt.QtCore import Qt, QRectF, QSize, pyqtSignal, pyqtProperty, QTimer, \
    QElapsedTimer
from ManyQt.QtGui import QPainter, QColor, QPen, QFont, QIcon, QFontMetricsF
from ManyQt.QtWidgets import QWidget
from math import sqrt, exp
from os import environ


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


class AgentGateWidget(QWidget):
    """
    Permission card with a scope selector and reversible allow or deny decision.
    """

    decisionChanged = pyqtSignal(object, str)  # type: pyqtSignal
    scopeChanged = pyqtSignal(str)  # type: pyqtSignal

    def __init__(self, *args, **kwargs):
        """
        :param decisionChanged: callable | None (alias: onDecision)
        :param scopeChanged: callable | None (alias: onScopeChange)
        :param title: str
        :param description: str
        :param icon: object
        :param decision: object
        :param scope: str
        :param showScope: bool
        :param reversible: bool
        :param width: int
        :param radius: int
        :param duration: int
        :param folderColor: QColor
        :param surfaceColor: QColor
        :param color: QColor
        :param disabled: bool
        :param args: any
        :param kwargs: any
        """
        title = kwargs.pop('title', 'Read project files?')  # type: str
        description = kwargs.pop('description', 'Atlas wants to read your project notes.')  # type: str
        icon = kwargs.pop('icon', None)  # type: object
        decision = kwargs.pop('decision', None)  # type: object
        scope = kwargs.pop('scope', kwargs.pop('defaultScope', 'once'))  # type: str
        showScope = kwargs.pop('showScope', True)  # type: bool
        reversible = kwargs.pop('reversible', True)  # type: bool
        panelWidth = kwargs.pop('width', kwargs.pop('panelWidth', 348))  # type: int
        radius = kwargs.pop('radius', 22)  # type: int
        duration = kwargs.pop('duration', 320)  # type: int
        folderColor = kwargs.pop('folderColor', '#ffbf4a')  # type: QColor
        surfaceColor = kwargs.pop('surfaceColor', '#19191b')  # type: QColor
        color = kwargs.pop('color', '#fafafa')  # type: QColor
        disabled = kwargs.pop('disabled', False)  # type: bool
        decisionChanged = kwargs.pop('decisionChanged', kwargs.pop('onDecision', None))
        scopeChanged = kwargs.pop('scopeChanged', kwargs.pop('onScopeChange', None))
        super(AgentGateWidget, self).__init__(*args, **kwargs)
        self.__m_title = title  # type: str
        self.__m_description = description  # type: str
        self.__m_icon = icon  # type: object
        self.__m_decision = decision  # type: object
        self.__m_scope = scope  # type: str
        self.__m_showScope = bool(showScope)  # type: bool
        self.__m_reversible = bool(reversible)  # type: bool
        self.__m_panelWidth = max(1, int(panelWidth))  # type: int
        self.__m_radius = max(0, int(radius))  # type: int
        self.__m_duration = max(0, int(duration))  # type: int
        self.__m_folderColor = QColor(folderColor)  # type: QColor
        self.__m_surfaceColor = QColor(surfaceColor)  # type: QColor
        self.__m_color = QColor(color)  # type: QColor
        self.__m_reduced = prefersReducedMotionEnv()  # type: bool
        self.__m_clock = MotionClock(self)  # type: MotionClock
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMouseTracking(True)
        self.setAccessibleName(self.__m_title or 'AgentGate')
        self.__m_fold = self.__m_clock.add(MotionValue(float(decision is not None)))
        self.__m_lastDecision = decision
        self.__m_action = 1
        self.setCursor(Qt.PointingHandCursor)
        self.setDisabled(disabled)
        if callable(decisionChanged):
            self.decisionChanged.connect(decisionChanged)
        if callable(scopeChanged):
            self.scopeChanged.connect(scopeChanged)

    def sizeHint(self):
        return QSize(self.__m_panelWidth, 190 if self.__m_showScope else 146)

    def _changed(self, option):
        if option == 'decision':
            if self.__m_decision:
                self.__m_lastDecision = self.__m_decision
            self._animate(self.__m_fold, float(self.__m_decision is not None), self.__m_duration / 1000.0, 0.12)
        if option == 'title':
            self.setAccessibleName(self.__m_title)

    def choose(self, scope):
        if self.isEnabled() and self.__m_showScope and self.__m_decision is None and scope != self.__m_scope:
            self.setScope(scope)
            self.scopeChanged.emit(scope)

    def respond(self, decision):
        if not self.isEnabled() or decision not in ('allow', 'deny', None):
            return
        if self.__m_decision is not None and (decision is not None or not self.__m_reversible):
            return
        if decision != self.__m_decision:
            self.setDecision(decision)
            self.decisionChanged.emit(decision, self.__m_scope if self.__m_showScope else 'once')

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key_Left, Qt.Key_Right, Qt.Key_Home, Qt.Key_End):
            self.choose('once' if e.key() in (Qt.Key_Home, Qt.Key_Left) else 'session')
        elif e.key() in (Qt.Key_Up, Qt.Key_Down):
            self.__m_action = 1 - self.__m_action
            self.update()
        elif e.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
            self.respond(None if self.__m_decision else ('deny', 'allow')[self.__m_action])
        elif e.key() == Qt.Key_Escape:
            self.respond(None if self.__m_decision else 'deny')
        else:
            super(AgentGateWidget, self).keyPressEvent(e)

    def mousePressEvent(self, e):
        if e.button() != Qt.LeftButton:
            return
        right = e.x() >= self.width() / 2
        if self.__m_decision:
            if e.x() > self.width() - 80 and abs(e.y() - self.height() / 2) <= 22:
                self.respond(None)
        elif self.height() - 56 <= e.y() <= self.height() - 12:
            self.respond('allow' if right else 'deny')
        elif self.height() - 100 <= e.y() < self.height() - 62:
            self.choose('session' if right else 'once')

    def _paint(self, p, w, h):
        ink = self.__m_color
        t = clamp01(self.__m_fold.get())
        y = (h - 68) * t / 2
        box(p, QRectF(0, y, w, h - y * 2), self.__m_surfaceColor, self.__m_radius)
        p.save()
        p.setOpacity(p.opacity() * (1 - t))
        if self.__m_icon:
            QIcon(self.__m_icon).paint(p, 18, 24, 38, 38)
        else:
            box(p, QRectF(19, 28, 18, 12), self.__m_folderColor, 4)
            box(p, QRectF(19, 33, 36, 25), self.__m_folderColor, 5)
            box(p, QRectF(19, 37, 36, 21), withAlpha(QColor('white'), 0.24), 5)
        left = Qt.AlignLeft | Qt.AlignVCenter
        caption(p, self, QRectF(69, 12, w - 82, 26), self.__m_title, ink, 15, 63, left)
        caption(p, self, QRectF(69, 36, w - 82, 40), self.__m_description, withAlpha(ink, 0.7),
                13, 50, left | Qt.TextWordWrap)
        for i in range(2):
            x = 12 + i * (w - 18) * 0.5
            width = (w - 30) * 0.5
            if self.__m_showScope:
                rect = QRectF(x, h - 100, width, 34)
                if self.__m_scope == ('once', 'session')[i]:
                    box(p, rect, withAlpha(ink, 0.12), 10)
                caption(p, self, rect, ('Just once', 'This session')[i], ink, 13)
            rect = QRectF(x, h - 55, width, 43)
            edge = self.__m_folderColor if self.hasFocus() and i == self.__m_action else None
            box(p, rect, ink if i else withAlpha(ink, 0.07), 13, edge, 2)
            caption(p, self, rect, ('Deny', 'Allow')[i], self.__m_surfaceColor if i else ink)
        p.restore()
        if t:
            p.setOpacity(p.opacity() * t)
            ok = self.__m_lastDecision == 'allow'
            caption(p, self, QRectF(16, 0, w - 96, h), u'✓  Allowed' if ok else u'×  Denied',
                    QColor('#82dbb3' if ok else '#fa9d96'), 15, 63, left)
            if self.__m_reversible:
                rect = QRectF(w - 78, h * 0.5 - 18, 66, 36)
                box(p, rect, withAlpha(ink, 0.1), 12)
                caption(p, self, rect, 'Undo', ink, 13)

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

    def getDescription(self):
        """
        :return: str
        """
        return self.__m_description

    def setDescription(self, description):
        """
        :param description: str
        :return:
        """
        self.__m_description = description
        self._changed('description')
        self.updateGeometry()
        self.update()

    def getIcon(self):
        """
        :return: object
        """
        return self.__m_icon

    def setIcon(self, icon):
        """
        :param icon: object
        :return:
        """
        self.__m_icon = icon
        self._changed('icon')
        self.updateGeometry()
        self.update()

    def getDecision(self):
        """
        :return: object
        """
        return self.__m_decision

    def setDecision(self, decision):
        """
        :param decision: object
        :return:
        """
        self.__m_decision = decision
        self._changed('decision')
        self.updateGeometry()
        self.update()

    def getScope(self):
        """
        :return: str
        """
        return self.__m_scope

    def setScope(self, scope):
        """
        :param scope: str
        :return:
        """
        self.__m_scope = scope
        self._changed('scope')
        self.updateGeometry()
        self.update()

    def isShowScope(self):
        """
        :return: bool
        """
        return self.__m_showScope

    def setShowScope(self, showScope):
        """
        :param showScope: bool
        :return:
        """
        self.__m_showScope = bool(showScope)
        self._changed('showScope')
        self.updateGeometry()
        self.update()

    def isReversible(self):
        """
        :return: bool
        """
        return self.__m_reversible

    def setReversible(self, reversible):
        """
        :param reversible: bool
        :return:
        """
        self.__m_reversible = bool(reversible)
        self._changed('reversible')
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

    def getFolderColor(self):
        """
        :return: QColor
        """
        return QColor(self.__m_folderColor)

    def setFolderColor(self, folderColor):
        """
        :param folderColor: QColor
        :return:
        """
        self.__m_folderColor = QColor(folderColor)
        self._changed('folderColor')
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
    title = pyqtProperty('QString', fget=getTitle, fset=setTitle)  # type: pyqtProperty
    description = pyqtProperty('QString', fget=getDescription, fset=setDescription)  # type: pyqtProperty
    icon = pyqtProperty('QVariant', fget=getIcon, fset=setIcon)  # type: pyqtProperty
    decision = pyqtProperty('QVariant', fget=getDecision, fset=setDecision)  # type: pyqtProperty
    scope = pyqtProperty('QString', fget=getScope, fset=setScope)  # type: pyqtProperty
    showScope = pyqtProperty(bool, fget=isShowScope, fset=setShowScope)  # type: pyqtProperty
    reversible = pyqtProperty(bool, fget=isReversible, fset=setReversible)  # type: pyqtProperty
    panelWidth = pyqtProperty(int, fget=getPanelWidth, fset=setPanelWidth)  # type: pyqtProperty
    radius = pyqtProperty(int, fget=getRadius, fset=setRadius)  # type: pyqtProperty
    duration = pyqtProperty(int, fget=getDuration, fset=setDuration)  # type: pyqtProperty
    folderColor = pyqtProperty(QColor, fget=getFolderColor, fset=setFolderColor)  # type: pyqtProperty
    surfaceColor = pyqtProperty(QColor, fget=getSurfaceColor, fset=setSurfaceColor)  # type: pyqtProperty
    color = pyqtProperty(QColor, fget=getColor, fset=setColor)  # type: pyqtProperty
    disabled = pyqtProperty(bool, fget=isDisabled, fset=QWidget.setDisabled)  # type: pyqtProperty
