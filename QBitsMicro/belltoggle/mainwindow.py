# coding=utf-8
"""
Demo window for BellToggleWidget: the original usage example plus a control panel for every option.
"""
from ManyQt.QtWidgets import QMainWindow, QVBoxLayout, QHBoxLayout, QWidget, QLabel, QSlider, QCheckBox, QComboBox, \
    QPushButton, QColorDialog, QScrollArea, QFrame, QGridLayout, QLineEdit
from ManyQt.QtCore import Qt, pyqtSlot, QTimer
from ManyQt.QtGui import QColor, QIcon
from os.path import dirname, join
from random import random
from sys import path

if dirname(__file__) not in path:
    path.append(dirname(__file__))

try:
    from .belltoggle import BellToggleWidget
except:
    from belltoggle import BellToggleWidget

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
    ControlPanel class: one row per BellToggleWidget option.
    """

    def __init__(self, *args, **kwargs):
        """
        :param target: BellToggleWidget
        :param args: any
        :param kwargs: any
        """
        target = kwargs.pop('target', None)  # type: BellToggleWidget | None
        subArgs = (x for x in args if not isinstance(x, BellToggleWidget))
        super(ControlPanel, self).__init__(*subArgs, **kwargs)
        for arg in args:
            if isinstance(arg, BellToggleWidget):
                target = arg  # type: BellToggleWidget
                break
        self.__m_target = target  # type: BellToggleWidget
        self.setObjectName('panel')
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setStyleSheet(PANEL_QSS)
        self.__m_grid = QGridLayout(self)  # type: QGridLayout
        self.__m_grid.setContentsMargins(16, 16, 16, 16)
        self.__m_grid.setVerticalSpacing(6)
        self.__m_row = 0  # type: int
        self.addText('offLabel', target.setOffLabel, target.getOffLabel())
        self.addText('onLabel', target.setOnLabel, target.getOnLabel())
        self.addColor('color', target.setColor, target.getColor())
        self.addColor('background', target.setBackground, target.getBackground())
        self.addColor('onColor', target.setOnColor, target.getOnColor())
        self.addColor('onBackground', target.setOnBackground, target.getOnBackground())
        self.addCombo('size', ['sm', 'md', 'lg'], target.setPillSize, int(target.getPillSize()))
        self.addSlider('radius', 0, 26, 1, target.setRadius, target.getRadius())
        self.addSlider('ringAmplitude', 6, 40, 1, target.setRingAmplitude, target.getRingAmplitude())
        self.addSlider('ringPasses', 2, 9, 1, target.setRingPasses, target.getRingPasses())
        self.addSlider('ringDecay', 0.5, 2.0, 0.1, target.setRingDecay, target.getRingDecay())
        self.addSlider('ringDuration', 400, 1400, 20, target.setRingDuration, target.getRingDuration())
        self.addSlider('ringPivot', 0, 100, 2, target.setRingPivot, target.getRingPivot())
        self.addSlider('crossfadeMs', 100, 300, 10, target.setCrossfadeMs, target.getCrossfadeMs())
        self.addSlider('revealBounce', 0.0, 0.3, 0.05, target.setRevealBounce, target.getRevealBounce())
        self.addSlider('count', 0, 12, 1, target.setCount, target.getCount())
        self.addCheck('badge', target.setBadge, target.isBadge())
        self.addColor('badgeColor', target.setBadgeColor, target.getBadgeColor())
        self.addColor('badgeTextColor', target.setBadgeTextColor, target.getBadgeTextColor())
        self.addCheck('waves', target.setWaves, target.isWaves())
        self.addCheck('clapper', target.setClapper, target.isClapper())
        self.addCheck('pressed', target.setPressed, target.isPressed())
        self.addCheck('disabled', target.setDisabled, target.isDisabled())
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
        self.setWindowTitle(self.tr('BellToggle demo'))
        self.setWindowIcon(QIcon(join(dirname(__file__), 'logo.png')))
        self.resize(960, 600)
        # Same props as the original usage example.
        self.widget = BellToggleWidget(
            offLabel='Notify me', onLabel="You'll be notified", color='#f5f5f5', background='#27272a',
            onColor='#18181b', onBackground='#f5f5f5', size='md', radius=22, ringAmplitude=17, ringPasses=5,
            ringDecay=1, ringDuration=820, ringPivot=16, crossfadeMs=200, revealBounce=0, badge=True,
            badgeColor='#ef4444', waves=True, clapper=False, disabled=False)  # type: BellToggleWidget
        stage = QWidget()  # type: QWidget
        stage.setObjectName('stage')
        stage.setAttribute(Qt.WA_StyledBackground, True)
        stage.setStyleSheet(STAGE_QSS)
        self.stageLayout = QVBoxLayout(stage)  # type: QVBoxLayout
        self.stageLayout.setContentsMargins(24, 24, 24, 24)
        self.stageLayout.addStretch(1)
        self.stageLayout.addWidget(self.widget, 0, Qt.AlignCenter)
        self.stageLayout.addStretch(1)
        self.log = QLabel(self.tr('Click the pill (or Space). While on, notifications arrive and bump the badge.'))  # type: QLabel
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
        self.widget.toggled.connect(self.onToggled)
        self.countTimer = QTimer(self)  # type: QTimer
        self.countTimer.setSingleShot(True)
        self.countTimer.timeout.connect(self.onNotification)
        self.widget.toggled.connect(self.onToggled)

    def logEvent(self, text):
        """
        :param text: str | unicode | QString
        :return:
        """
        self.log.setText(text)
        print(text)

    @pyqtSlot(bool)
    def onToggled(self, v0):
        """
        :param v0: bool
        :return:
        """
        self.logEvent('toggled({!r})'.format(v0))
    @pyqtSlot(bool)
    def onToggled(self, on):
        """
        Like the original demo: while on, a notification arrives every 1.1 - 2.5 s.
        :param on: bool
        :return:
        """
        if on:
            self.countTimer.start(int(1100 + random() * 1400))
        else:
            self.countTimer.stop()
            self.widget.setCount(0)

    @pyqtSlot()
    def onNotification(self):
        """
        :return:
        """
        self.widget.setCount(min(9, self.widget.getCount() + 1))
        self.countTimer.start(int(1100 + random() * 1400))
