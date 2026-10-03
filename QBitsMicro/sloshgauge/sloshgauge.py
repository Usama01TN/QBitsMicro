# -*- coding: utf-8 -*-
"""
SloshGaugeWidget: a liquid level meter / slider, ported from React Bits "SloshGauge" (Micro).
- The surface follows the target level through an under-damped spring (viscosity sets stiffness and
  damping); its velocity tilts the surface, and it bounces off the top / bottom with `splash`.
- interactive=True turns it into a vertical slider: press anywhere to jump there, or grab the marker
  band and drag; arrows / PageUp / PageDown / Home / End; Escape restores the level from before the drag.
- The value text is drawn twice, so it flips color exactly where the liquid covers it.
"""
from ManyQt.QtCore import Qt, QRectF, QPointF, QSize, QEvent, QTimer, QElapsedTimer, pyqtSignal, pyqtSlot, pyqtProperty
from ManyQt.QtGui import QPainter, QColor, QPainterPath, QFont, QPolygonF, QFontMetricsF
from ManyQt.QtWidgets import QWidget
from math import exp, sqrt, tan, pi, ceil
from os import environ

H = 1.0 / 120.0  # type: float
DT_MAX = 0.05  # type: float
TILT_GAIN = 0.07  # type: float
TILT_MAX = 30.0  # type: float
REST_POS = 0.05  # type: float
REST_VEL = 2.0  # type: float
STEP = 2.0  # type: float
BIG = 10.0  # type: float
BAND = 10.0  # type: float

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


def onColor(c):
    """
    :param c: QColor
    :return: QColor
    """
    yiq = (c.red() * 299 + c.green() * 587 + c.blue() * 114) / 1000.0  # type: float
    return QColor('#111111') if yiq >= 150 else QColor('#ffffff')


class SloshGaugeWidget(QWidget):
    """
    SloshGaugeWidget class.
    """

    valueChanged = pyqtSignal(int)  # type: pyqtSignal

    def __init__(self, *args, **kwargs):
        """
        :param value: (float | int) 0..100 (defaultValue alias).
        :param interactive: bool
        :param showValue: bool
        :param disabled: bool
        :param liquidColor: QColor | Qt.GlobalColor | int | str | QString
        :param glassColor: QColor | Qt.GlobalColor | int | str | QString
        :param textColor: (QColor | Qt.GlobalColor | int | str | QString) '' = palette text (currentColor).
        :param width: int
        :param height: int
        :param radius: int
        :param ticks: int
        :param viscosity: float | int
        :param tilt: float | int
        :param splash: float | int
        :param unit: str | unicode | QString
        :param ariaLabel: str | unicode | QString
        :param valueChanged: callable | None (alias: onChange)
        :param args: any
        :param kwargs: any
        """
        value = kwargs.pop('value', kwargs.pop('defaultValue', 60))  # type: float
        interactive = kwargs.pop('interactive', False)  # type: bool
        showValue = kwargs.pop('showValue', True)  # type: bool
        disabled = kwargs.pop('disabled', False)  # type: bool
        liquidColor = kwargs.pop('liquidColor', '#f5f5f5')  # type: QColor
        glassColor = kwargs.pop('glassColor', '#27272a')  # type: QColor
        textColor = kwargs.pop('textColor', '')  # type: QColor
        width = kwargs.pop('width', 88)  # type: int
        height = kwargs.pop('height', 180)  # type: int
        radius = kwargs.pop('radius', 20)  # type: int
        ticks = kwargs.pop('ticks', 4)  # type: int
        viscosity = kwargs.pop('viscosity', 0.15)  # type: float
        tilt = kwargs.pop('tilt', 0.45)  # type: float
        splash = kwargs.pop('splash', 0.42)  # type: float
        unit = kwargs.pop('unit', '%')  # type: str
        ariaLabel = kwargs.pop('ariaLabel', 'Level')  # type: str
        valueChanged = kwargs.pop('valueChanged', kwargs.pop('onChange', None))  # type: callable | None
        super(SloshGaugeWidget, self).__init__(*args, **kwargs)
        # Options.
        self.__m_value = float(value)  # type: float
        self.__m_interactive = bool(interactive)  # type: bool
        self.__m_showValue = bool(showValue)  # type: bool
        self.__m_liquidColor = liquidColor if isinstance(liquidColor, QColor) else QColor(liquidColor)  # type: QColor
        self.__m_glassColor = glassColor if isinstance(glassColor, QColor) else QColor(glassColor)  # type: QColor
        self.__m_textColor = textColor if isinstance(textColor, QColor) else QColor(textColor)  # type: QColor
        self.__m_width = max(16, int(width))  # type: int
        self.__m_height = max(24, int(height))  # type: int
        self.__m_radius = max(0, int(radius))  # type: int
        self.__m_ticks = max(0, int(ticks))  # type: int
        self.__m_viscosity = float(viscosity)  # type: float
        self.__m_tilt = float(tilt)  # type: float
        self.__m_splash = float(splash)  # type: float
        self.__m_unit = '' if unit is None else u'{}'.format(unit)  # type: str
        self.__m_ariaLabel = '' if ariaLabel is None else u'{}'.format(ariaLabel)  # type: str
        if callable(valueChanged):
            self.valueChanged.connect(valueChanged)
        self.__m_reduce = prefersReducedMotionEnv()  # type: bool
        start = clamp(self.__m_value, 0.0, 100.0)  # type: float
        self.__m_x = start  # type: float
        self.__m_v = 0.0  # type: float
        self.__m_L = start  # type: float
        self.__m_grip = None  # type: dict | None
        self.__m_clock = QElapsedTimer()  # type: QElapsedTimer
        self.__m_clock.start()
        self.__m_last = 0.0  # type: float
        self.__m_timer = QTimer(self)  # type: QTimer
        self.__m_timer.timeout.connect(self._tick)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAccessibleName(self.__m_ariaLabel)
        self._syncCursor()
        self.setDisabled(bool(disabled))

    # ---------- Helpers ----------
    def _syncCursor(self):
        """
        :return:
        """
        on = self.__m_interactive and self.isEnabled()  # type: bool
        self.setFocusPolicy(Qt.StrongFocus if on else Qt.NoFocus)
        self.setCursor(Qt.SizeVerCursor if on else Qt.ArrowCursor)

    def _ink(self):
        """
        :return: QColor
        """
        return self.__m_textColor if self.__m_textColor.isValid() else self.palette().windowText().color()

    def _rect(self):
        """
        :return: QRectF
        """
        w, h = float(self.__m_width), float(self.__m_height)
        return QRectF((self.width() - w) / 2.0, (self.height() - h) / 2.0, w, h)

    def _wake(self):
        """
        :return:
        """
        if not self.__m_timer.isActive():
            self.__m_last = self.__m_clock.elapsed() / 1000.0  # type: float
            self.__m_timer.start(16)
        self.update()

    def _setLevel(self, L, instant):
        """
        :param L: float | int
        :param instant: bool
        :return:
        """
        if not hasattr(self, '_SloshGaugeWidget__m_L'):
            return
        self.__m_L = clamp(float(L), 0.0, 100.0)  # type: float
        self.__m_value = self.__m_L  # type: float
        if instant:
            self.__m_x = self.__m_L  # type: float
            self.__m_v = 0.0  # type: float
        self.setAccessibleDescription('{}{}'.format(int(round(self.__m_L)), self.__m_unit))
        self._wake()

    def _tick(self):
        """
        Integrate the slosh spring (120 Hz sub-steps).
        :return:
        """
        now = self.__m_clock.elapsed() / 1000.0  # type: float
        dt = min(now - self.__m_last, DT_MAX) if self.__m_last else H  # type: float
        self.__m_last = now  # type: float
        vis = self.__m_viscosity  # type: float
        if vis <= 0:
            self.__m_x, self.__m_v = self.__m_L, 0.0
        else:
            k = 1224.0 - 1044.0 * vis  # type: float
            zeta = 1.0 if self.__m_reduce else 0.26 - 0.17 * vis  # type: float
            c = 2.0 * zeta * sqrt(k)  # type: float
            rest = 0.0 if self.__m_reduce else self.__m_splash  # type: float
            n = max(1, int(ceil(dt / H)))  # type: int
            h = dt / n  # type: float
            for _ in range(n):
                self.__m_v = self.__m_v * exp(-c * h) + k * (self.__m_L - self.__m_x) * h
                self.__m_x += self.__m_v * h
                if self.__m_x > 100:
                    self.__m_x, self.__m_v = 100.0, -self.__m_v * rest
                elif self.__m_x < 0:
                    self.__m_x, self.__m_v = 0.0, -self.__m_v * rest
            if self.__m_grip is None and abs(self.__m_L - self.__m_x) < REST_POS and abs(self.__m_v) < REST_VEL:
                self.__m_x, self.__m_v = self.__m_L, 0.0
        self.update()
        if self.__m_grip is None and self.__m_x == self.__m_L and self.__m_v == 0:
            self.__m_timer.stop()
            self.__m_last = 0.0  # type: float

    def _levelAt(self, y):
        """
        :param y: float | int
        :return: float | int
        """
        r = self._rect()  # type: QRectF
        return clamp((r.bottom() - y) / r.height() * 100.0, 0.0, 100.0)

    def _report(self):
        """
        :return:
        """
        g = self.__m_grip  # type: dict | None
        n = int(round(self.__m_L))  # type: int
        if g is not None and n != g['sent']:
            g['sent'] = n
            self.valueChanged.emit(n)

    def _end(self, escape=False):
        """
        :param escape: bool
        :return:
        """
        g = self.__m_grip  # type: dict | None
        if g is None:
            return
        self.__m_grip = None  # type: dict | None
        if escape:
            self._setLevel(g['at'], False)
            self.valueChanged.emit(int(round(g['at'])))
        self._wake()

    # ---------- Public API ----------
    def getLevel(self):
        """
        :return: (float | int) current surface height (animated), 0..100.
        """
        return self.__m_x

    # ---------- Qt overrides ----------
    def sizeHint(self):
        """
        :return: QSize
        """
        return QSize(self.__m_width + 4, self.__m_height + 4)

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
        super(SloshGaugeWidget, self).changeEvent(event)
        if event.type() == QEvent.EnabledChange:
            self._syncCursor()

    def mousePressEvent(self, e):
        """
        :param e: QMouseEvent
        :return:
        """
        r = self._rect()  # type: QRectF
        if (not self.__m_interactive or not self.isEnabled() or self.__m_grip is not None or e.button() != Qt.LeftButton or
                not r.contains(e.localPos())):
            super(SloshGaugeWidget, self).mousePressEvent(e)
            return
        self.setFocus(Qt.MouseFocusReason)
        markerY = r.top() + (100 - self.__m_L) / 100.0 * r.height()  # type: float
        g = dict(band=abs(e.localPos().y() - markerY) <= BAND, grab=None, at=self.__m_L, sent=None)  # type: dict
        self.__m_grip = g  # type: dict | None
        if g['band']:
            self._wake()
        else:
            self._setLevel(self._levelAt(e.localPos().y()), False)
            self._report()
        e.accept()

    def mouseMoveEvent(self, e):
        """
        :param e: QMouseEvent
        :return:
        """
        g = self.__m_grip  # type: dict | None
        if g is None:
            super(SloshGaugeWidget, self).mouseMoveEvent(e)
            return
        at = self._levelAt(e.localPos().y())  # type: float
        if g['band'] and g['grab'] is None:
            g['grab'] = self.__m_L - at
            return
        self._setLevel(at + (g['grab'] or 0.0), False)
        self._report()

    def mouseReleaseEvent(self, e):
        """
        :param e: QMouseEvent
        :return:
        """
        if e.button() == Qt.LeftButton and self.__m_grip is not None:
            self._end()
            e.accept()
            return
        super(SloshGaugeWidget, self).mouseReleaseEvent(e)

    def keyPressEvent(self, e):
        """
        :param e: QKeyEvent
        :return:
        """
        if not self.__m_interactive or not self.isEnabled():
            super(SloshGaugeWidget, self).keyPressEvent(e)
            return
        if e.key() == Qt.Key_Escape:
            self._end(True)
            e.accept()
            return
        L = self.__m_L  # type: float
        d = BIG if e.modifiers() & Qt.ShiftModifier else STEP  # type: float
        nxt = {Qt.Key_Up: L + d, Qt.Key_Right: L + d, Qt.Key_Down: L - d, Qt.Key_Left: L - d, Qt.Key_PageUp: L + BIG,
               Qt.Key_PageDown: L - BIG, Qt.Key_Home: 0.0, Qt.Key_End: 100.0}.get(e.key())
        if nxt is None:
            super(SloshGaugeWidget, self).keyPressEvent(e)
            return
        self._setLevel(nxt, True)
        self.valueChanged.emit(int(round(self.__m_L)))
        e.accept()

    # ---------- Painting ----------
    def paintEvent(self, event):
        """
        :param event: QPaintEvent
        :return:
        """
        p = QPainter(self)  # type: QPainter
        p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing, True)
        if not self.isEnabled():
            p.setOpacity(0.5)
        r = self._rect()  # type: QRectF
        rad = min(float(self.__m_radius), r.width() / 2.0, r.height() / 2.0)  # type: float
        glass = QPainterPath()  # type: QPainterPath
        glass.addRoundedRect(r, rad, rad)
        p.setClipPath(glass)
        p.fillPath(glass, self.__m_glassColor)
        ink = self._ink()  # type: QColor
        f = pxFont(self, clamp(round(self.__m_width * 0.16), 12, 20), QFont.DemiBold)  # type: QFont
        text = '{}{}'.format(int(round(self.__m_L)), self.__m_unit)  # type: str
        if self.__m_showValue:
            p.setFont(f)
            p.setPen(withAlpha(ink, 0.65))
            p.drawText(r, Qt.AlignCenter, text)
        th = 0.0 if self.__m_reduce else clamp(self.__m_tilt * self.__m_v * TILT_GAIN, -TILT_MAX, TILT_MAX)  # type: float
        lean = tan(th * pi / 180.0) * r.width() / 2.0  # type: float
        top = r.top() + (100.0 - self.__m_x) / 100.0 * r.height()  # type: float
        liquid = QPainterPath()  # type: QPainterPath
        liquid.addPolygon(QPolygonF([QPointF(r.left(), top + lean), QPointF(r.right(), top - lean),
                                     QPointF(r.right(), r.bottom()), QPointF(r.left(), r.bottom())]))
        liquid.closeSubpath()
        p.save()
        p.setClipPath(liquid, Qt.IntersectClip)
        p.fillRect(r, self.__m_liquidColor)
        if self.__m_showValue:
            p.setFont(f)
            p.setPen(onColor(self.__m_liquidColor))
            p.drawText(r, Qt.AlignCenter, text)
        p.restore()
        if self.__m_ticks > 0:
            tc = withAlpha(ink, 0.22)  # type: QColor
            tw = r.width() * 0.22  # type: float
            for i in range(self.__m_ticks):
                y = r.bottom() - i * r.height() / self.__m_ticks - 1  # type: float
                p.fillRect(QRectF(r.right() - tw, y, tw, 1), tc)
        if self.__m_interactive and self.isEnabled() and self.__m_grip is not None:
            my = r.top() + (100 - self.__m_L) / 100.0 * r.height()  # type: float
            mp = QPainterPath()  # type: QPainterPath
            mp.addRoundedRect(QRectF(r.left() + r.width() * 0.1, my - 1, r.width() * 0.8, 2), 1, 1)
            p.fillPath(mp, ink)
        p.end()

    # ---------- Options ----------
    def getValue(self):
        """
        :return: float | int
        """
        return self.__m_value

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setValue(self, value):
        """
        :param value: float | int
        :return:
        """
        value = float(value)  # type: float
        if value == self.__m_value:
            return
        self.__m_value = value  # type: float
        self._setLevel(self.__m_value, False)

    def isInteractive(self):
        """
        :return: bool
        """
        return self.__m_interactive

    @pyqtSlot(bool)
    @pyqtSlot(int)
    def setInteractive(self, interactive):
        """
        :param interactive: bool
        :return:
        """
        interactive = bool(interactive)  # type: bool
        if interactive == self.__m_interactive:
            return
        self.__m_interactive = interactive  # type: bool
        self._syncCursor()
        self.update()

    def isShowValue(self):
        """
        :return: bool
        """
        return self.__m_showValue

    @pyqtSlot(bool)
    @pyqtSlot(int)
    def setShowValue(self, showValue):
        """
        :param showValue: bool
        :return:
        """
        showValue = bool(showValue)  # type: bool
        if showValue == self.__m_showValue:
            return
        self.__m_showValue = showValue  # type: bool
        self.update()

    def isDisabled(self):
        """
        :return: bool
        """
        return not self.isEnabled()

    def getLiquidColor(self):
        """
        :return: QColor
        """
        return self.__m_liquidColor

    @pyqtSlot(QColor)
    @pyqtSlot(Qt.GlobalColor)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setLiquidColor(self, liquidColor):
        """
        :param liquidColor: QColor | Qt.GlobalColor | int | str | QString
        :return:
        """
        liquidColor = liquidColor if isinstance(liquidColor, QColor) else QColor(liquidColor)  # type: QColor
        if liquidColor == self.__m_liquidColor:
            return
        self.__m_liquidColor = liquidColor  # type: QColor
        self.update()

    def getGlassColor(self):
        """
        :return: QColor
        """
        return self.__m_glassColor

    @pyqtSlot(QColor)
    @pyqtSlot(Qt.GlobalColor)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setGlassColor(self, glassColor):
        """
        :param glassColor: QColor | Qt.GlobalColor | int | str | QString
        :return:
        """
        glassColor = glassColor if isinstance(glassColor, QColor) else QColor(glassColor)  # type: QColor
        if glassColor == self.__m_glassColor:
            return
        self.__m_glassColor = glassColor  # type: QColor
        self.update()

    def getTextColor(self):
        """
        :return: QColor
        """
        return self.__m_textColor

    @pyqtSlot(QColor)
    @pyqtSlot(Qt.GlobalColor)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setTextColor(self, textColor):
        """
        :param textColor: QColor | Qt.GlobalColor | int | str | QString
        :return:
        """
        textColor = textColor if isinstance(textColor, QColor) else QColor(textColor)  # type: QColor
        if textColor == self.__m_textColor:
            return
        self.__m_textColor = textColor  # type: QColor
        self.update()

    def getGaugeWidth(self):
        """
        :return: int
        """
        return self.__m_width

    @pyqtSlot(int)
    def setGaugeWidth(self, width):
        """
        :param width: int
        :return:
        """
        width = max(16, int(width))  # type: int
        if width == self.__m_width:
            return
        self.__m_width = width  # type: int
        self.updateGeometry()
        self.update()

    def getGaugeHeight(self):
        """
        :return: int
        """
        return self.__m_height

    @pyqtSlot(int)
    def setGaugeHeight(self, height):
        """
        :param height: int
        :return:
        """
        height = max(24, int(height))  # type: int
        if height == self.__m_height:
            return
        self.__m_height = height  # type: int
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
        :param radius: int
        :return:
        """
        radius = max(0, int(radius))  # type: int
        if radius == self.__m_radius:
            return
        self.__m_radius = radius  # type: int
        self.update()

    def getTicks(self):
        """
        :return: int
        """
        return self.__m_ticks

    @pyqtSlot(int)
    def setTicks(self, ticks):
        """
        :param ticks: int
        :return:
        """
        ticks = max(0, int(ticks))  # type: int
        if ticks == self.__m_ticks:
            return
        self.__m_ticks = ticks  # type: int
        self.update()

    def getViscosity(self):
        """
        :return: float | int
        """
        return self.__m_viscosity

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setViscosity(self, viscosity):
        """
        :param viscosity: float | int
        :return:
        """
        viscosity = float(viscosity)  # type: float
        if viscosity == self.__m_viscosity:
            return
        self.__m_viscosity = viscosity  # type: float
        self.update()

    def getTilt(self):
        """
        :return: float | int
        """
        return self.__m_tilt

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setTilt(self, tilt):
        """
        :param tilt: float | int
        :return:
        """
        tilt = float(tilt)  # type: float
        if tilt == self.__m_tilt:
            return
        self.__m_tilt = tilt  # type: float
        self.update()

    def getSplash(self):
        """
        :return: float | int
        """
        return self.__m_splash

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setSplash(self, splash):
        """
        :param splash: float | int
        :return:
        """
        splash = float(splash)  # type: float
        if splash == self.__m_splash:
            return
        self.__m_splash = splash  # type: float
        self.update()

    def getUnit(self):
        """
        :return: str | unicode | QString
        """
        return self.__m_unit

    @pyqtSlot('QString')
    @pyqtSlot(str)
    def setUnit(self, unit):
        """
        :param unit: str | unicode | QString
        :return:
        """
        unit = '' if unit is None else u'{}'.format(unit)  # type: str
        if unit == self.__m_unit:
            return
        self.__m_unit = unit  # type: str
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
        ariaLabel = '' if ariaLabel is None else u'{}'.format(ariaLabel)  # type: str
        if ariaLabel == self.__m_ariaLabel:
            return
        self.__m_ariaLabel = ariaLabel  # type: str
        self.setAccessibleName(self.__m_ariaLabel)

    # ---------- Properties ----------
    value = pyqtProperty(float, fget=getValue, fset=setValue)  # type: pyqtProperty
    interactive = pyqtProperty(bool, fget=isInteractive, fset=setInteractive)  # type: pyqtProperty
    showValue = pyqtProperty(bool, fget=isShowValue, fset=setShowValue)  # type: pyqtProperty
    disabled = pyqtProperty(bool, fget=isDisabled, fset=QWidget.setDisabled)  # type: pyqtProperty
    liquidColor = pyqtProperty(QColor, fget=getLiquidColor, fset=setLiquidColor)  # type: pyqtProperty
    glassColor = pyqtProperty(QColor, fget=getGlassColor, fset=setGlassColor)  # type: pyqtProperty
    textColor = pyqtProperty(QColor, fget=getTextColor, fset=setTextColor)  # type: pyqtProperty
    gaugeWidth = pyqtProperty(int, fget=getGaugeWidth, fset=setGaugeWidth)  # type: pyqtProperty
    gaugeHeight = pyqtProperty(int, fget=getGaugeHeight, fset=setGaugeHeight)  # type: pyqtProperty
    radius = pyqtProperty(int, fget=getRadius, fset=setRadius)  # type: pyqtProperty
    ticks = pyqtProperty(int, fget=getTicks, fset=setTicks)  # type: pyqtProperty
    viscosity = pyqtProperty(float, fget=getViscosity, fset=setViscosity)  # type: pyqtProperty
    tilt = pyqtProperty(float, fget=getTilt, fset=setTilt)  # type: pyqtProperty
    splash = pyqtProperty(float, fget=getSplash, fset=setSplash)  # type: pyqtProperty
    unit = pyqtProperty('QString', fget=getUnit, fset=setUnit)  # type: pyqtProperty
    ariaLabel = pyqtProperty('QString', fget=getAriaLabel, fset=setAriaLabel)  # type: pyqtProperty
