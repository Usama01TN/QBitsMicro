# coding=utf-8
"""
Demo window for VoicePillWidget: the original usage example plus a control panel for every option.
"""
from ManyQt.QtWidgets import QMainWindow, QVBoxLayout, QHBoxLayout, QWidget, QLabel, QSlider, QCheckBox, QComboBox, \
    QPushButton, QColorDialog, QScrollArea, QFrame, QGridLayout, QLineEdit
from ManyQt.QtCore import Qt, pyqtSlot
from ManyQt.QtGui import QColor, QIcon
from os.path import dirname, join
from sys import path

if dirname(__file__) not in path:
    path.append(dirname(__file__))

try:
    from .voicepill import VoicePillWidget
except:
    from voicepill import VoicePillWidget

PANEL_QSS = '''
QWidget#panel { background: #111113; }
QLabel { color: #d4d4d8; font-size: 12px; }
QLabel[role="value"] { color: #71717a; }
QCheckBox { color: #d4d4d8; }
QLineEdit, QComboBox { background: #27272a; color: #f5f5f5; border: 0; border-radius: 6px; padding: 4px 8px; }
'''  # type: str

STAGE_QSS = '''
QWidget#stage { background: #09090b; }
QLabel#log { color: #71717a; font-size: 12px; }
QPushButton[role="demo"], QComboBox[role="demo"] { background: #27272a; color: #f5f5f5; border: 0;
    border-radius: 6px; padding: 5px 10px; }
QLabel[role="demo"] { color: #a1a1aa; }
'''  # type: str


class ControlPanel(QWidget):
    """
    ControlPanel class: one row per VoicePillWidget option.
    """

    def __init__(self, *args, **kwargs):
        """
        :param target: VoicePillWidget
        :param args: any
        :param kwargs: any
        """
        target = kwargs.pop('target', None)  # type: VoicePillWidget | None
        subArgs = (x for x in args if not isinstance(x, VoicePillWidget))
        super(ControlPanel, self).__init__(*subArgs, **kwargs)
        for arg in args:
            if isinstance(arg, VoicePillWidget):
                target = arg  # type: VoicePillWidget
                break
        self.__m_target = target  # type: VoicePillWidget
        self.setObjectName('panel')
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setStyleSheet(PANEL_QSS)
        self.__m_grid = QGridLayout(self)  # type: QGridLayout
        self.__m_grid.setContentsMargins(16, 16, 16, 16)
        self.__m_grid.setVerticalSpacing(6)
        self.__m_row = 0  # type: int
        self.addColor('accentColor', target.setAccentColor, target.getAccentColor())
        self.addColor('iconColor', target.setIconColor, target.getIconColor())
        self.addColor('background', target.setBackground, target.getBackground())
        self.addSlider('size', 24, 64, 1, target.setPillSize, target.getPillSize())
        self.addCombo('shape', ['pill', 'rounded'], target.setShape, int(target.getShape()))
        self.addSlider('reach', 0, 24, 1, target.setReach, target.getReach())
        self.addCheck('showTime', target.setShowTime, target.isShowTime())
        self.addCheck('waveform', target.setWaveform, target.isWaveform())
        self.addCheck('slideToCancel', target.setSlideToCancel, target.isSlideToCancel())
        self.addSlider('cancelDistance', 24, 160, 4, target.setCancelDistance, target.getCancelDistance())
        self.addSlider('attack', 5, 200, 5, target.setAttack, target.getAttack())
        self.addSlider('release', 40, 800, 10, target.setRelease, target.getRelease())
        self.addSlider('sensitivity', 0.2, 3.0, 0.1, target.setSensitivity, target.getSensitivity())
        self.addSlider('floor', 0.0, 0.5, 0.02, target.setFloor, target.getFloor())
        self.addSlider('openDuration', 0, 600, 10, target.setOpenDuration, target.getOpenDuration())
        self.addSlider('pressScale', 0.85, 1.0, 0.01, target.setPressScale, target.getPressScale())
        self.addCombo('mode', ['auto', 'toggle', 'hold'], target.setMode, int(target.getMode()))
        self.addSlider('holdAfter', 100, 1000, 10, target.setHoldAfter, target.getHoldAfter())
        self.addCombo('reactive', ['simulated', 'mic', 'external'], target.setReactive, int(target.getReactive()))
        self.addCheck('disabled', target.setDisabled, target.isDisabled())
        self.addText('ariaLabel', target.setAriaLabel, target.getAriaLabel())
        self.__m_grid.setRowStretch(self.__m_row, 1)

    def addSlider(self, name, lo, hi, step, setter, value):
        """
        :param name: str | unicode | QString
        :param lo: float | int
        :param hi: float | int
        :param step: (float | int) increment; float steps use a scaled integer slider.
        :param setter: callable
        :param value: float | int
        :return:
        """
        isFloat = any(isinstance(x, float) for x in (lo, hi, step))  # type: bool
        scale = 1.0 / step if isFloat else 1  # type: float
        label = QLabel(name)  # type: QLabel
        val = QLabel()  # type: QLabel
        val.setProperty('role', 'value')
        val.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        slider = QSlider(Qt.Horizontal)  # type: QSlider
        slider.setRange(int(round(lo * scale)), int(round(hi * scale)))

        def apply(v):
            """
            :param v: int
            :return:
            """
            real = v / float(scale) if isFloat else int(v)  # type: float | int
            val.setText('{:g}'.format(round(real, 4)))
            setter(real)

        slider.setValue(int(round(value * scale)))
        slider.valueChanged.connect(apply)
        val.setText('{:g}'.format(round(value, 4)))
        self.__m_grid.addWidget(label, self.__m_row, 0)
        self.__m_grid.addWidget(val, self.__m_row, 1)
        self.__m_grid.addWidget(slider, self.__m_row + 1, 0, 1, 2)
        self.__m_row += 2

    def addCheck(self, name, setter, value):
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

    def addCombo(self, name, items, setter, value):
        """
        :param name: str | unicode | QString
        :param items: list[str]
        :param setter: callable
        :param value: int
        :return:
        """
        combo = QComboBox()  # type: QComboBox
        combo.addItems(items)
        combo.setCurrentIndex(int(value))
        combo.currentIndexChanged.connect(setter)
        self.__m_grid.addWidget(QLabel(name), self.__m_row, 0)
        self.__m_grid.addWidget(combo, self.__m_row, 1)
        self.__m_row += 1

    def addText(self, name, setter, value):
        """
        :param name: str | unicode | QString
        :param setter: callable
        :param value: str | unicode | QString
        :return:
        """
        edit = QLineEdit(value)  # type: QLineEdit
        edit.textChanged.connect(setter)
        self.__m_grid.addWidget(QLabel(name), self.__m_row, 0, 1, 2)
        self.__m_grid.addWidget(edit, self.__m_row + 1, 0, 1, 2)
        self.__m_row += 2

    def addColor(self, name, setter, value):
        """
        :param name: str | unicode | QString
        :param setter: callable
        :param value: QColor
        :return:
        """
        btn = QPushButton()  # type: QPushButton
        btn.setFixedSize(22, 22)
        btn.setCursor(Qt.PointingHandCursor)
        current = [QColor(value)]  # type: list

        def paint(c):
            """
            :param c: QColor
            :return:
            """
            btn.setStyleSheet('QPushButton {{ background: {}; border: 1px solid #3f3f46; border-radius: 11px; }}'
                              .format(c.name() if c.isValid() else 'transparent'))

        def pick():
            """
            :return:
            """
            c = QColorDialog.getColor(current[0] if current[0].isValid() else QColor('#ffffff'), self, name)
            if c.isValid():
                current[0] = c
                paint(c)
                setter(c)

        paint(current[0])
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
        self.setWindowTitle(self.tr('VoicePill demo'))
        self.setWindowIcon(QIcon(join(dirname(__file__), 'logo.png')))
        self.resize(960, 600)
        # Same props as the original usage example.
        self.widget = VoicePillWidget(
            accentColor='#f5f5f5', iconColor='#a1a1aa', background='#27272a', size=40, shape='pill', reach=12, showTime=True,
            waveform=True, slideToCancel=True, cancelDistance=64, attack=40, release=240, sensitivity=1, floor=0.1,
            openDuration=200, pressScale=0.95, mode='auto', holdAfter=300, reactive='simulated', disabled=False)  # type: VoicePillWidget
        stage = QWidget()  # type: QWidget
        stage.setObjectName('stage')
        stage.setAttribute(Qt.WA_StyledBackground, True)
        stage.setStyleSheet(STAGE_QSS)
        self.stageLayout = QVBoxLayout(stage)  # type: QVBoxLayout
        self.stageLayout.setContentsMargins(24, 24, 24, 24)
        self.stageLayout.addStretch(1)
        self.stageLayout.addWidget(self.widget, 0, Qt.AlignCenter)
        self.stageLayout.addStretch(1)
        self.log = QLabel(self.tr('Tap the mic to dictate (tap again to stop), or hold to talk and slide left to cancel.'))  # type: QLabel
        self.log.setObjectName('log')
        self.log.setAlignment(Qt.AlignCenter)
        self.log.setWordWrap(True)
        self.stageLayout.addWidget(self.log)
        scroll = QScrollArea()  # type: QScrollArea
        scroll.setWidgetResizable(True)
        scroll.setFixedWidth(270)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setWidget(ControlPanel(self.widget))
        wdg = QWidget()  # type: QWidget
        layout = QHBoxLayout(wdg)  # type: QHBoxLayout
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(stage, 1)
        layout.addWidget(scroll)
        self.setCentralWidget(wdg)
        self.widget.started.connect(self.onStarted)
        self.widget.stopped.connect(self.onStopped)


    def logEvent(self, text):
        """
        :param text: str | unicode | QString
        :return:
        """
        self.log.setText(text)
        print(text)

    @pyqtSlot('QString')
    def onStarted(self, v0):
        """
        :param v0: QString
        :return:
        """
        self.logEvent('started({!r})'.format(v0))

    @pyqtSlot('QString', int)
    def onStopped(self, v0, v1):
        """
        :param v0: QString
        :param v1: int
        :return:
        """
        self.logEvent('stopped({!r}, {!r})'.format(v0, v1))

