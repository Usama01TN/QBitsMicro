# -*- coding: utf-8 -*-
"""
SignalOrbWidget: Animated voice orb that responds to state, input level and the pointer.
Ported from React Bits "Micro" by David Haz.
"""
from ManyQt.QtCore import Qt, QPointF, QSize, pyqtSignal, pyqtProperty, QTimer, \
    QElapsedTimer
from ManyQt.QtGui import QPainter, QColor, QPainterPath, QLinearGradient, \
    QRadialGradient
from ManyQt.QtWidgets import QWidget
from math import exp, cos, sin, pi
from os import environ
RATES = {'idle': 0.065, 'listening': 0.44, 'thinking': 0.82, 'speaking': 0.94}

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


class SignalOrbWidget(QWidget):
    """
    Animated voice orb that responds to state, input level and the pointer.
    """

    clicked = pyqtSignal()  # type: pyqtSignal

    def __init__(self, *args, **kwargs):
        """
        :param clicked: callable | None (alias: onClick)
        :param state: str
        :param level: object
        :param size: int
        :param color: QColor
        :param highlight: QColor
        :param speed: float
        :param intensity: float
        :param sensitivity: float
        :param followPointer: bool
        :param paused: bool
        :param ariaLabel: object
        :param disabled: bool
        :param args: any
        :param kwargs: any
        """
        state = kwargs.pop('state', 'thinking')  # type: str
        level = kwargs.pop('level', None)  # type: object
        orbSize = kwargs.pop('size', kwargs.pop('orbSize', 204))  # type: int
        color = kwargs.pop('color', '#2852f5')  # type: QColor
        highlight = kwargs.pop('highlight', '#7ec9ff')  # type: QColor
        speed = kwargs.pop('speed', 1)  # type: float
        intensity = kwargs.pop('intensity', 1)  # type: float
        sensitivity = kwargs.pop('sensitivity', 1)  # type: float
        followPointer = kwargs.pop('followPointer', True)  # type: bool
        paused = kwargs.pop('paused', False)  # type: bool
        ariaLabel = kwargs.pop('ariaLabel', None)  # type: object
        disabled = kwargs.pop('disabled', False)  # type: bool
        clicked = kwargs.pop('clicked', kwargs.pop('onClick', None))
        super(SignalOrbWidget, self).__init__(*args, **kwargs)
        self.__m_state = state  # type: str
        self.__m_level = level  # type: object
        self.__m_orbSize = max(1, int(orbSize))  # type: int
        self.__m_color = QColor(color)  # type: QColor
        self.__m_highlight = QColor(highlight)  # type: QColor
        self.__m_speed = max(0, float(speed))  # type: float
        self.__m_intensity = max(0, float(intensity))  # type: float
        self.__m_sensitivity = max(0, float(sensitivity))  # type: float
        self.__m_followPointer = bool(followPointer)  # type: bool
        self.__m_paused = bool(paused)  # type: bool
        self.__m_ariaLabel = ariaLabel  # type: object
        self.__m_reduced = prefersReducedMotionEnv()  # type: bool
        self.__m_clock = MotionClock(self, self._frame)  # type: MotionClock
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMouseTracking(True)
        self.setAccessibleName(self.__m_ariaLabel or 'SignalOrb')
        self.__m_time = self.__m_energy = 0.0
        self.__m_pointer = QPointF()
        self.__m_cursor = QPointF()
        self.__m_rate = RATES.get(state, 0.82)
        self._changed('state')
        self.setCursor(Qt.PointingHandCursor)
        self.setDisabled(disabled)
        if callable(clicked):
            self.clicked.connect(clicked)

    def sizeHint(self):
        return QSize(self.__m_orbSize, self.__m_orbSize)

    def _changed(self, option):
        self.setAccessibleName(self.__m_ariaLabel or self.__m_state)
        if self.__m_reduced or self.__m_paused:
            self.__m_energy = self._signal()
            self.__m_clock.stop()
        elif self.isVisible():
            self.__m_clock.kick()

    def showEvent(self, e):
        self._changed('visible')

    def hideEvent(self, e):
        self.__m_clock.stop()

    def _signal(self):
        t = self.__m_time
        level = self.__m_level
        if level is None:
            level = 0.0
            if self.__m_state == 'speaking':
                level = 0.16 + 0.68 * abs(sin(8 * t) * sin(5.4 * t + 0.72))
            elif self.__m_state == 'listening':
                level = 0.24 + 0.15 * sin(5 * t)
        return clamp01(level * self.__m_sensitivity)

    def _frame(self, now, dt):
        if not self.isVisible() or self.__m_paused or self.__m_reduced:
            return False
        dt = min(dt, 0.05)
        k = 1 - exp(-7.5 * dt)
        self.__m_rate = lerp(self.__m_rate, RATES.get(self.__m_state, 0.82), k)
        self.__m_time += dt * self.__m_rate * self.__m_speed
        self.__m_energy = lerp(self.__m_energy, self._signal(), 1 - exp(-dt * 16))
        goal = self.__m_pointer if self.__m_followPointer else QPointF()
        self.__m_cursor += (goal - self.__m_cursor) * k
        return (self.__m_speed > 0 or (goal - self.__m_cursor).manhattanLength() > 0.001
                or abs(self.__m_energy - self._signal()) > 0.001)

    def mouseMoveEvent(self, e):
        self.__m_pointer = QPointF(2.0 * e.x() / max(1, self.width()) - 1, 2.0 * e.y() / max(1, self.height()) - 1)
        self._changed('pointer')

    def leaveEvent(self, e):
        self.__m_pointer = QPointF()
        self._changed('pointer')

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton and self.rect().contains(e.pos()):
            self.clicked.emit()

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key_Space, Qt.Key_Return, Qt.Key_Enter):
            self.clicked.emit()
        else:
            super(SignalOrbWidget, self).keyPressEvent(e)

    def _paint(self, p, w, h):
        # Clip drifting translucent bands to the animated silhouette.
        t, energy = self.__m_time, self.__m_energy
        thinking = self.__m_state == 'thinking'
        speaking = self.__m_state == 'speaking'
        radius = 0.84 + 0.024 * (self.__m_state == 'listening') + 0.006 * sin(t * 2) + energy * 0.076 - 0.018 * speaking
        p.translate(w / 2.0, h / 2.0)
        scale = min(w, h) * radius / 200.0
        p.scale(scale, scale)
        path = QPainterPath()
        for i in range(181):
            angle = i * pi / 90.0
            r = 100 + speaking * energy * (3 * sin(7 * angle - t * 8) + 2 * sin(11 * angle + t * 5))
            x, y = r * cos(angle), r * sin(angle)
            if thinking:
                x *= 1.032
                y = y * 0.941 + 4 * sin(0.051 * x - t * 3.2)
            if i == 0:
                path.moveTo(x, y)
            else:
                path.lineTo(x, y)
        path.closeSubpath()
        p.setClipPath(path)
        dx, dy = self.__m_cursor.x() * 16, self.__m_cursor.y() * 16
        tint, light = self.__m_color, self.__m_highlight
        deep = tint.darker(400)
        base = QRadialGradient(dx - 25, dy - 54, 160)
        base.setColorAt(0, light.lighter(135))
        base.setColorAt(0.48, light)
        base.setColorAt(0.76, tint)
        base.setColorAt(1, deep)
        p.fillPath(path, base)
        p.save()
        p.translate(dx, dy - 13 * energy)
        p.rotate(12 * sin(t) - (6 if thinking else 28))
        for j in range(7):
            wave = QPainterPath()
            for i in range(-16, 17):
                x = 10 * i
                y = (j - 2) * 9 + (17 + energy * 14) * sin(0.044 * x - 3.2 * t + j * 0.35)
                y += 7 * cos(x * 0.073 + t * 1.3 + j * 0.54) - x * x * 0.002
                if i == -16:
                    wave.moveTo(x, y)
                else:
                    wave.lineTo(x, y)
            wave.lineTo(160, 165)
            wave.lineTo(-160, 165)
            wave.closeSubpath()
            cloud = QLinearGradient(-35, -50 + 8 * j, 15, 88)
            cloud.setColorAt(0, withAlpha(light.lighter(160), 0.43))
            cloud.setColorAt(0.4, withAlpha(tint, 0.42))
            cloud.setColorAt(1, withAlpha(deep, 0.66))
            p.fillPath(wave, cloud)
        p.restore()
        rim = QRadialGradient(0, 0, 101)
        for at, alpha in [(0, 0), (0.76, 0.01), (0.92, 0.22), (1, 0.82)]:
            rim.setColorAt(at, withAlpha(light, alpha))
        p.fillPath(path, rim)
        if self.__m_intensity != 1:
            c = QColor('black' if self.__m_intensity < 1 else 'white')
            p.fillPath(path, withAlpha(c, clamp01(abs(self.__m_intensity - 1)) * 0.7))

    def paintEvent(self, event):
        p = QPainter(self)  # type: QPainter
        try:
            p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
            if not self.isEnabled():
                p.setOpacity(0.48)
            self._paint(p, self.width(), self.height())
        finally:
            p.end()

    def getState(self):
        """
        :return: str
        """
        return self.__m_state

    def setState(self, state):
        """
        :param state: str
        :return:
        """
        self.__m_state = state
        self._changed('state')
        self.updateGeometry()
        self.update()

    def getLevel(self):
        """
        :return: object
        """
        return self.__m_level

    def setLevel(self, level):
        """
        :param level: object
        :return:
        """
        self.__m_level = level
        self._changed('level')
        self.updateGeometry()
        self.update()

    def getOrbSize(self):
        """
        :return: int
        """
        return self.__m_orbSize

    def setOrbSize(self, orbSize):
        """
        :param orbSize: int
        :return:
        """
        self.__m_orbSize = max(1, int(orbSize))
        self._changed('orbSize')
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

    def getHighlight(self):
        """
        :return: QColor
        """
        return QColor(self.__m_highlight)

    def setHighlight(self, highlight):
        """
        :param highlight: QColor
        :return:
        """
        self.__m_highlight = QColor(highlight)
        self._changed('highlight')
        self.updateGeometry()
        self.update()

    def getSpeed(self):
        """
        :return: float
        """
        return self.__m_speed

    def setSpeed(self, speed):
        """
        :param speed: float
        :return:
        """
        self.__m_speed = max(0, float(speed))
        self._changed('speed')
        self.updateGeometry()
        self.update()

    def getIntensity(self):
        """
        :return: float
        """
        return self.__m_intensity

    def setIntensity(self, intensity):
        """
        :param intensity: float
        :return:
        """
        self.__m_intensity = max(0, float(intensity))
        self._changed('intensity')
        self.updateGeometry()
        self.update()

    def getSensitivity(self):
        """
        :return: float
        """
        return self.__m_sensitivity

    def setSensitivity(self, sensitivity):
        """
        :param sensitivity: float
        :return:
        """
        self.__m_sensitivity = max(0, float(sensitivity))
        self._changed('sensitivity')
        self.updateGeometry()
        self.update()

    def isFollowPointer(self):
        """
        :return: bool
        """
        return self.__m_followPointer

    def setFollowPointer(self, followPointer):
        """
        :param followPointer: bool
        :return:
        """
        self.__m_followPointer = bool(followPointer)
        self._changed('followPointer')
        self.updateGeometry()
        self.update()

    def isPaused(self):
        """
        :return: bool
        """
        return self.__m_paused

    def setPaused(self, paused):
        """
        :param paused: bool
        :return:
        """
        self.__m_paused = bool(paused)
        self._changed('paused')
        self.updateGeometry()
        self.update()

    def getAriaLabel(self):
        """
        :return: object
        """
        return self.__m_ariaLabel

    def setAriaLabel(self, ariaLabel):
        """
        :param ariaLabel: object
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
    state = pyqtProperty('QString', fget=getState, fset=setState)  # type: pyqtProperty
    level = pyqtProperty('QVariant', fget=getLevel, fset=setLevel)  # type: pyqtProperty
    orbSize = pyqtProperty(int, fget=getOrbSize, fset=setOrbSize)  # type: pyqtProperty
    color = pyqtProperty(QColor, fget=getColor, fset=setColor)  # type: pyqtProperty
    highlight = pyqtProperty(QColor, fget=getHighlight, fset=setHighlight)  # type: pyqtProperty
    speed = pyqtProperty(float, fget=getSpeed, fset=setSpeed)  # type: pyqtProperty
    intensity = pyqtProperty(float, fget=getIntensity, fset=setIntensity)  # type: pyqtProperty
    sensitivity = pyqtProperty(float, fget=getSensitivity, fset=setSensitivity)  # type: pyqtProperty
    followPointer = pyqtProperty(bool, fget=isFollowPointer, fset=setFollowPointer)  # type: pyqtProperty
    paused = pyqtProperty(bool, fget=isPaused, fset=setPaused)  # type: pyqtProperty
    ariaLabel = pyqtProperty('QVariant', fget=getAriaLabel, fset=setAriaLabel)  # type: pyqtProperty
    disabled = pyqtProperty(bool, fget=isDisabled, fset=QWidget.setDisabled)  # type: pyqtProperty
