# coding=utf-8
"""
Demo window for CodeSlotsWidget: the original usage example (status driven by onChange / onComplete
with a simulated async verify) plus a control panel for every option.
"""
from ManyQt.QtWidgets import QMainWindow, QVBoxLayout, QHBoxLayout, QWidget, QLabel, QSlider, QCheckBox, QComboBox, \
    QPushButton, QColorDialog, QScrollArea, QFrame, QGridLayout
from ManyQt.QtCore import Qt, QTimer, pyqtSlot
from ManyQt.QtGui import QColor, QIcon
from os.path import dirname, join
from sys import path

if dirname(__file__) not in path:
    path.append(dirname(__file__))

try:
    from .codeslots import CodeSlotsWidget
except:
    from codeslots import CodeSlotsWidget

PANEL_QSS = '''
QWidget#panel { background: #111113; }
QLabel { color: #d4d4d8; font-size: 12px; }
QLabel[role="value"] { color: #71717a; }
QCheckBox { color: #d4d4d8; }
QComboBox, QPushButton#action { background: #27272a; color: #f5f5f5; border: 0; border-radius: 6px; padding: 4px 8px; }
'''  # type: str


class ControlPanel(QWidget):
    """
    ControlPanel class: one row per CodeSlotsWidget option.
    """

    def __init__(self, *args, **kwargs):
        """
        :param slots: CodeSlotsWidget
        :param args: any
        :param kwargs: any
        """
        slots = kwargs.pop('slots', None)  # type: CodeSlotsWidget | None
        subArgs = (x for x in args if not isinstance(x, CodeSlotsWidget))
        super(ControlPanel, self).__init__(*subArgs, **kwargs)
        for arg in args:
            if isinstance(arg, CodeSlotsWidget):
                slots = arg  # type: CodeSlotsWidget
                break
        self.__m_slots = slots  # type: CodeSlotsWidget
        self.setObjectName('panel')
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setStyleSheet(PANEL_QSS)
        self.__m_grid = QGridLayout(self)  # type: QGridLayout
        self.__m_grid.setContentsMargins(16, 16, 16, 16)
        self.__m_grid.setVerticalSpacing(6)
        self.__m_row = 0  # type: int
        self._slider('length', 1, 10, 1, slots.setLength, slots.getLength())
        self._slider('slotSize', 24, 80, 1, slots.setSlotSize, slots.getSlotSize())
        self._slider('gap', 0, 24, 1, slots.setGap, slots.getGap())
        self._slider('radius', 0, 40, 1, slots.setRadius, slots.getRadius())
        self._slider('bounce', 0, 100, 100, slots.setBounce, slots.getBounce())
        self._slider('settle', 5, 150, 100, slots.setSettle, slots.getSettle())
        self._slider('rise', 0, 24, 1, slots.setRise, slots.getRise())
        self._slider('cascade', 0, 120, 1, slots.setCascade, slots.getCascade())
        self._check('mask', slots.setMaskDigits, slots.isMaskDigits())
        self._check('caret', slots.setCaret, slots.isCaret())
        self._check('disabled', slots.setDisabled, slots.isDisabled())
        self._check('reducedMotion', slots.setReducedMotion, slots.isReducedMotion())
        self._color('accentColor', slots.setAccentColor, slots.getAccentColor())
        self._color('inkColor', slots.setInkColor, slots.getInkColor())
        self._color('slotColor', slots.setSlotColor, slots.getSlotColor())
        self._color('digitColor', slots.setDigitColor, slots.getDigitColor())
        self._color('dangerColor', slots.setDangerColor, slots.getDangerColor())
        self.__m_grid.setRowStretch(self.__m_row, 1)

    def _slider(self, name, lo, hi, scale, setter, value):
        """
        :param name: str | unicode | QString
        :param lo: int
        :param hi: int
        :param scale: (int) slider value / scale = option value.
        :param setter: callable
        :param value: float | int
        :return:
        """
        label = QLabel(name)  # type: QLabel
        val = QLabel()  # type: QLabel
        val.setProperty('role', 'value')
        val.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        slider = QSlider(Qt.Horizontal)  # type: QSlider
        slider.setRange(lo, hi)

        def apply(v):
            """
            :param v: int
            :return:
            """
            real = v / float(scale) if scale != 1 else v  # type: float | int
            val.setText('{:.2f}'.format(real) if scale != 1 else '{}'.format(real))
            setter(real)

        slider.valueChanged.connect(apply)
        slider.setValue(int(round(value * scale)))
        apply(slider.value())
        self.__m_grid.addWidget(label, self.__m_row, 0)
        self.__m_grid.addWidget(val, self.__m_row, 1)
        self.__m_grid.addWidget(slider, self.__m_row + 1, 0, 1, 2)
        self.__m_row += 2

    def _check(self, name, setter, value):
        """
        :param name: str | unicode | QString
        :param setter: callable
        :param value: bool
        :return:
        """
        box = QCheckBox(name)  # type: QCheckBox
        box.setChecked(bool(value))
        box.toggled.connect(setter)
        self.__m_grid.addWidget(box, self.__m_row, 0, 1, 2)
        self.__m_row += 1

    def _color(self, name, setter, value):
        """
        :param name: str | unicode | QString
        :param setter: callable
        :param value: QColor
        :return:
        """
        btn = QPushButton()  # type: QPushButton
        btn.setFixedSize(22, 22)
        btn.setCursor(Qt.PointingHandCursor)

        def paint(c):
            """
            :param c: QColor
            :return:
            """
            btn.setStyleSheet('QPushButton {{ background: {}; border: 1px solid #3f3f46; border-radius: 11px; }}'
                              .format(c.name()))

        def pick():
            """
            :return:
            """
            c = QColorDialog.getColor(QColor(value), self, name)  # type: QColor
            if c.isValid():
                paint(c)
                setter(c)

        paint(QColor(value))
        btn.clicked.connect(pick)
        self.__m_grid.addWidget(QLabel(name), self.__m_row, 0)
        self.__m_grid.addWidget(btn, self.__m_row, 1, Qt.AlignRight)
        self.__m_row += 1


class MainWindow(QMainWindow):
    """
    MainWindow class.
    """

    def __init__(self, *args, **kwargs):
        """
        :param args: any
        :param kwargs: any
        """
        super(MainWindow, self).__init__(*args, **kwargs)
        self.setWindowTitle(self.tr('CodeSlots demo'))
        self.setWindowIcon(QIcon(join(dirname(__file__), 'logo.png')))
        self.resize(900, 560)
        # Same props as the original usage example.
        self.slots = CodeSlotsWidget(
            length=6, status='idle',
            onChange=self.onChange, onComplete=self.onComplete,
            accentColor='#f5f5f5', inkColor='#f5f5f5', slotColor='#27272a', digitColor='#18181b',
            dangerColor='#ff3b30', slotSize=44, gap=8, radius=12, bounce=0.2, settle=0.3, rise=8,
            cascade=20, mask=False, caret=True, disabled=False, autoFocus=True)  # type: CodeSlotsWidget
        self.verifyTimer = QTimer(self)  # type: QTimer
        self.verifyTimer.setSingleShot(True)
        self.verifyTimer.timeout.connect(self.onVerified)
        # Stage.
        stage = QWidget()  # type: QWidget
        stage.setObjectName('stage')
        stage.setAttribute(Qt.WA_StyledBackground, True)
        stage.setStyleSheet('QWidget#stage { background: #09090b; } QLabel { color: #a1a1aa; }'
                            'QComboBox, QPushButton { background: #27272a; color: #f5f5f5; border: 0;'
                            ' border-radius: 6px; padding: 5px 10px; }')
        sl = QVBoxLayout(stage)  # type: QVBoxLayout
        sl.addStretch(1)
        title = QLabel(self.tr('Enter the 6-digit code'))  # type: QLabel
        title.setAlignment(Qt.AlignCenter)
        title.setStyleSheet('color: #f5f5f5; font-size: 16px; font-weight: 600;')
        sl.addWidget(title)
        sl.addSpacing(16)
        sl.addWidget(self.slots, 0, Qt.AlignCenter)
        sl.addSpacing(16)
        self.info = QLabel(self.tr('Type, paste (Ctrl+V) or use the arrow keys.'))  # type: QLabel
        self.info.setAlignment(Qt.AlignCenter)
        sl.addWidget(self.info)
        bar = QHBoxLayout()  # type: QHBoxLayout
        bar.addStretch(1)
        bar.addWidget(QLabel(self.tr('outcome')))
        self.outcome = QComboBox()  # type: QComboBox
        self.outcome.addItems(['accept', 'reject'])
        self.outcome.setFocusPolicy(Qt.NoFocus)
        bar.addWidget(self.outcome)
        reset = QPushButton(self.tr('Reset'))  # type: QPushButton
        reset.setFocusPolicy(Qt.NoFocus)
        reset.clicked.connect(self.onReset)
        bar.addWidget(reset)
        bar.addStretch(1)
        sl.addLayout(bar)
        sl.addStretch(1)
        # Control panel.
        scroll = QScrollArea()  # type: QScrollArea
        scroll.setWidgetResizable(True)
        scroll.setFixedWidth(260)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setWidget(ControlPanel(self.slots))
        wdg = QWidget()  # type: QWidget
        layout = QHBoxLayout(wdg)  # type: QHBoxLayout
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(stage, 1)
        layout.addWidget(scroll)
        self.setCentralWidget(wdg)

    @pyqtSlot(str)
    def onChange(self, code):
        """
        :param code: str | unicode | QString
        :return:
        """
        self.verifyTimer.stop()
        self.slots.setStatus('idle')
        self.info.setText('{} of {}'.format(len(code), self.slots.getLength()))

    @pyqtSlot(str)
    def onComplete(self, code):
        """
        Simulated async verify(code).
        :param code: str | unicode | QString
        :return:
        """
        self.info.setText(self.tr('Verifying {}...').format(code))
        self.verifyTimer.start(600)

    @pyqtSlot()
    def onVerified(self):
        """
        :return:
        """
        ok = self.outcome.currentText() == 'accept'  # type: bool
        self.slots.setStatus('success' if ok else 'error')
        self.info.setText(self.tr('Code accepted') if ok else self.tr('Wrong code, try again'))

    @pyqtSlot()
    def onReset(self):
        """
        :return:
        """
        self.verifyTimer.stop()
        self.slots.setValue('')
        self.slots.setStatus('idle')
        self.slots.setFocus()
        self.info.setText(self.tr('Type, paste (Ctrl+V) or use the arrow keys.'))
