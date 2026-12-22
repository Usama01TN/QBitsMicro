# -*- coding: utf-8 -*-
"""
KeyRevealWidget: Masked key with hold or toggle reveal, automatic hiding and clipboard feedback.
Ported from React Bits "Micro" by David Haz.
"""
from ManyQt.QtCore import Qt, QRectF, QPointF, QSize, QEvent, pyqtSignal, pyqtSlot, pyqtProperty, QTimer, \
    QElapsedTimer
from ManyQt.QtGui import QPainter, QColor, QPen, QFont, QFontMetricsF
from ManyQt.QtWidgets import QWidget, QApplication
from os import environ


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


class KeyRevealWidget(QWidget):
    """
    Masked key with hold or toggle reveal, automatic hiding and clipboard feedback.
    """

    copied = pyqtSignal()  # type: pyqtSignal
    copyFailed = pyqtSignal(object)  # type: pyqtSignal

    def __init__(self, *args, **kwargs):
        """
        :param copied: callable | None (alias: onCopy)
        :param copyFailed: callable | None (alias: onCopyError)
        :param value: str
        :param label: str
        :param mode: str
        :param hideAfter: int
        :param prefix: int
        :param suffix: int
        :param copyable: bool
        :param showIcon: bool
        :param width: int
        :param radius: int
        :param background: QColor
        :param color: QColor
        :param accent: QColor
        :param stagger: int
        :param disabled: bool
        :param args: any
        :param kwargs: any
        """
        value = kwargs.pop('value', 'rb_demo_9Vx2Lm74')  # type: str
        label = kwargs.pop('label', 'API key')  # type: str
        mode = kwargs.pop('mode', 'hold')  # type: str
        hideAfter = kwargs.pop('hideAfter', 5000)  # type: int
        prefix = kwargs.pop('prefix', 3)  # type: int
        suffix = kwargs.pop('suffix', 4)  # type: int
        copyable = kwargs.pop('copyable', True)  # type: bool
        showIcon = kwargs.pop('showIcon', True)  # type: bool
        disabled = kwargs.pop('disabled', False)  # type: bool
        panelWidth = kwargs.pop('width', kwargs.pop('panelWidth', 352))  # type: int
        radius = kwargs.pop('radius', 18)  # type: int
        background = kwargs.pop('background', '#19191b')  # type: QColor
        color = kwargs.pop('color', '#fafafa')  # type: QColor
        accent = kwargs.pop('accent', '#91dfbf')  # type: QColor
        stagger = kwargs.pop('stagger', 16)  # type: int
        copied = kwargs.pop('copied', kwargs.pop('onCopy', None))
        copyFailed = kwargs.pop('copyFailed', kwargs.pop('onCopyError', None))
        super(KeyRevealWidget, self).__init__(*args, **kwargs)
        self.__m_value = value  # type: str
        self.__m_label = label  # type: str
        self.__m_mode = mode  # type: str
        self.__m_hideAfter = max(0, int(hideAfter))  # type: int
        self.__m_prefix = max(0, int(prefix))  # type: int
        self.__m_suffix = max(0, int(suffix))  # type: int
        self.__m_copyable = bool(copyable)  # type: bool
        self.__m_showIcon = bool(showIcon)  # type: bool
        self.__m_panelWidth = max(1, int(panelWidth))  # type: int
        self.__m_radius = max(0, int(radius))  # type: int
        self.__m_background = QColor(background)  # type: QColor
        self.__m_color = QColor(color)  # type: QColor
        self.__m_accent = QColor(accent)  # type: QColor
        self.__m_stagger = max(0, int(stagger))  # type: int
        self.__m_reduced = prefersReducedMotionEnv()  # type: bool
        self.__m_clock = MotionClock(self, self._frame)  # type: MotionClock
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMouseTracking(True)
        self.setAccessibleName(self.__m_label or 'KeyReveal')
        self.__m_exposed = False
        self.__m_message = ''
        self.__m_started = 0.0
        self.__m_clearAt = 0.0
        self.setCursor(Qt.PointingHandCursor)
        self.setDisabled(disabled)
        if callable(copied):
            self.copied.connect(copied)
        if callable(copyFailed):
            self.copyFailed.connect(copyFailed)

    def sizeHint(self):
        return QSize(self.__m_panelWidth, 52)

    def _changed(self, option):
        if option in ('mode', 'value'):
            self.conceal()
            self.__m_message = ''
        if option == 'label':
            self.setAccessibleName(self.__m_label)

    def isRevealed(self):
        return self.__m_exposed and bool(self.__m_value) and self.isEnabled()

    @pyqtSlot()
    def reveal(self):
        if self.isEnabled() and self.__m_value and not self.__m_exposed:
            self.__m_exposed = True
            self.__m_started = self.__m_clock.now()
            self.__m_clock.kick()

    @pyqtSlot()
    def conceal(self):
        self.__m_exposed = False
        self.update()

    def _frame(self, now, dt):
        if self.__m_exposed and now - self.__m_started >= max(0.3, self.__m_hideAfter / 1000.0):
            self.conceal()
        if now >= self.__m_clearAt:
            self.__m_message = ''
        return self.__m_exposed or bool(self.__m_message)

    def event(self, event):
        if event.type() in (QEvent.WindowDeactivate, QEvent.Hide, QEvent.FocusOut, QEvent.EnabledChange):
            self.conceal()
        return super(KeyRevealWidget, self).event(event)

    @pyqtSlot()
    def copy(self):
        if not self.isEnabled() or not self.__m_value or not self.__m_copyable:
            return
        try:
            QApplication.clipboard().setText(self.__m_value)
        except Exception as error:
            self.__m_message = 'Copy failed'
            self.copyFailed.emit(error)
        else:
            self.__m_message = 'Copied'
            self.copied.emit()
        self.__m_clearAt = self.__m_clock.now() + 1.4
        self.__m_clock.kick()

    def _activate(self):
        if self.__m_mode == 'toggle' and self.isRevealed():
            self.conceal()
        else:
            self.reveal()

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape:
            self.conceal()
        elif e.key() in (Qt.Key_Space, Qt.Key_Enter, Qt.Key_Return):
            if not e.isAutoRepeat():
                self._activate()
        elif e.key() == Qt.Key_C and e.modifiers() & Qt.ControlModifier:
            self.copy()
        else:
            super(KeyRevealWidget, self).keyPressEvent(e)

    def keyReleaseEvent(self, e):
        if self.__m_mode == 'hold' and not e.isAutoRepeat() and e.key() in (Qt.Key_Space, Qt.Key_Enter, Qt.Key_Return):
            self.conceal()

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            if self.__m_copyable and e.x() >= self.width() - 46:
                self.copy()
            elif e.x() >= self.width() - (88 if self.__m_copyable else 46):
                self._activate()

    def mouseReleaseEvent(self, e):
        if self.__m_mode == 'hold':
            self.conceal()

    def _paint(self, p, w, h):
        ink, accent = self.__m_color, self.__m_accent
        box(p, QRectF(0, 0, w, h), self.__m_background, self.__m_radius)
        x = w - (86 if self.__m_copyable else 44)
        y = h * 0.5
        start = min(self.__m_prefix, max(0, len(self.__m_value) - 1))
        end = max(start + 1, len(self.__m_value) - self.__m_suffix)
        elapsed = (self.__m_clock.now() - self.__m_started) * 1000
        chars = []
        for i, char in enumerate(self.__m_value):
            shown = self.isRevealed() and (self.__m_reduced or elapsed >= (i - start) * self.__m_stagger)
            chars.append(char if shown or i < start or i >= end else u'•')
        if self.__m_showIcon:
            c = accent if self.isRevealed() else withAlpha(ink, 0.6)
            box(p, QRectF(23, y - 9, 10, 10), Qt.NoBrush, 5, c, 2)
            line(p, 24, y, 15, y + 9, c, 2)
            line(p, 18, y + 6, 20, y + 8, c, 2)
        left = 45 if self.__m_showIcon else 16
        caption(p, self, QRectF(left, 0, x - left - 5, h), self.__m_message or u''.join(chars),
                accent if self.__m_message else ink, 14, 57, Qt.AlignLeft | Qt.AlignVCenter)
        for i in range(2 if self.__m_copyable else 1):
            box(p, QRectF(x + i * 42, y - 19, 38, 38), withAlpha(ink, 0.08), max(6, self.__m_radius - 7))
        p.setPen(QPen(accent if self.isRevealed() else ink, 1.6))
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(QPointF(x + 19, y), 9, 6)
        p.drawEllipse(QPointF(x + 19, y), 2.5, 2.5)
        if self.isRevealed():
            line(p, x + 11, y - 8, x + 27, y + 8, accent)
        if self.__m_copyable:
            box(p, QRectF(x + 54, y - 8, 11, 12), Qt.NoBrush, 3, ink, 1.5)
            box(p, QRectF(x + 58, y - 4, 11, 12), self.__m_background, 3, ink, 1.5)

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

    def getLabel(self):
        """
        :return: str
        """
        return self.__m_label

    def setLabel(self, label):
        """
        :param label: str
        :return:
        """
        self.__m_label = label
        self._changed('label')
        self.updateGeometry()
        self.update()

    def getMode(self):
        """
        :return: str
        """
        return self.__m_mode

    def setMode(self, mode):
        """
        :param mode: str
        :return:
        """
        self.__m_mode = mode
        self._changed('mode')
        self.updateGeometry()
        self.update()

    def getHideAfter(self):
        """
        :return: int
        """
        return self.__m_hideAfter

    def setHideAfter(self, hideAfter):
        """
        :param hideAfter: int
        :return:
        """
        self.__m_hideAfter = max(0, int(hideAfter))
        self._changed('hideAfter')
        self.updateGeometry()
        self.update()

    def getPrefix(self):
        """
        :return: int
        """
        return self.__m_prefix

    def setPrefix(self, prefix):
        """
        :param prefix: int
        :return:
        """
        self.__m_prefix = max(0, int(prefix))
        self._changed('prefix')
        self.updateGeometry()
        self.update()

    def getSuffix(self):
        """
        :return: int
        """
        return self.__m_suffix

    def setSuffix(self, suffix):
        """
        :param suffix: int
        :return:
        """
        self.__m_suffix = max(0, int(suffix))
        self._changed('suffix')
        self.updateGeometry()
        self.update()

    def isCopyable(self):
        """
        :return: bool
        """
        return self.__m_copyable

    def setCopyable(self, copyable):
        """
        :param copyable: bool
        :return:
        """
        self.__m_copyable = bool(copyable)
        self._changed('copyable')
        self.updateGeometry()
        self.update()

    def isShowIcon(self):
        """
        :return: bool
        """
        return self.__m_showIcon

    def setShowIcon(self, showIcon):
        """
        :param showIcon: bool
        :return:
        """
        self.__m_showIcon = bool(showIcon)
        self._changed('showIcon')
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

    def getStagger(self):
        """
        :return: int
        """
        return self.__m_stagger

    def setStagger(self, stagger):
        """
        :param stagger: int
        :return:
        """
        self.__m_stagger = max(0, int(stagger))
        self._changed('stagger')
        self.updateGeometry()
        self.update()

    def isDisabled(self):
        """
        :return: bool
        """
        return not self.isEnabled()

    # ---------- Properties ----------
    value = pyqtProperty('QString', fget=getValue, fset=setValue)  # type: pyqtProperty
    label = pyqtProperty('QString', fget=getLabel, fset=setLabel)  # type: pyqtProperty
    mode = pyqtProperty('QString', fget=getMode, fset=setMode)  # type: pyqtProperty
    hideAfter = pyqtProperty(int, fget=getHideAfter, fset=setHideAfter)  # type: pyqtProperty
    prefix = pyqtProperty(int, fget=getPrefix, fset=setPrefix)  # type: pyqtProperty
    suffix = pyqtProperty(int, fget=getSuffix, fset=setSuffix)  # type: pyqtProperty
    copyable = pyqtProperty(bool, fget=isCopyable, fset=setCopyable)  # type: pyqtProperty
    showIcon = pyqtProperty(bool, fget=isShowIcon, fset=setShowIcon)  # type: pyqtProperty
    disabled = pyqtProperty(bool, fget=isDisabled, fset=QWidget.setDisabled)  # type: pyqtProperty
    panelWidth = pyqtProperty(int, fget=getPanelWidth, fset=setPanelWidth)  # type: pyqtProperty
    radius = pyqtProperty(int, fget=getRadius, fset=setRadius)  # type: pyqtProperty
    background = pyqtProperty(QColor, fget=getBackground, fset=setBackground)  # type: pyqtProperty
    color = pyqtProperty(QColor, fget=getColor, fset=setColor)  # type: pyqtProperty
    accent = pyqtProperty(QColor, fget=getAccent, fset=setAccent)  # type: pyqtProperty
    stagger = pyqtProperty(int, fget=getStagger, fset=setStagger)  # type: pyqtProperty
