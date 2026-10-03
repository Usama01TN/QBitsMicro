# coding=utf-8
"""
Demo window for HoldButtonWidget: the original usage example plus a control panel for every option.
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
    from .holdbutton import HoldButtonWidget
except:
    from holdbutton import HoldButtonWidget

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
    ControlPanel class: one row per HoldButtonWidget option.
    """

    def __init__(self, *args, **kwargs):
        """
        :param target: HoldButtonWidget
        :param args: any
        :param kwargs: any
        """
        target = kwargs.pop('target', None)  # type: HoldButtonWidget | None
        subArgs = (x for x in args if not isinstance(x, HoldButtonWidget))
        super(ControlPanel, self).__init__(*subArgs, **kwargs)
        for arg in args:
            if isinstance(arg, HoldButtonWidget):
                target = arg  # type: HoldButtonWidget
                break
        self.__m_target = target  # type: HoldButtonWidget
        self.setObjectName('panel')
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setStyleSheet(PANEL_QSS)
        self.__m_grid = QGridLayout(self)  # type: QGridLayout
        self.__m_grid.setContentsMargins(16, 16, 16, 16)
        self.__m_grid.setVerticalSpacing(6)
        self.__m_row = 0  # type: int
        self.addText('text', target.setLabel, target.getLabel())
        self.addText('doneLabel', target.setDoneLabel, target.getDoneLabel())
        self.addColor('backgroundColor', target.setBackgroundColor, target.getBackgroundColor())
        self.addColor('fillColor', target.setFillColor, target.getFillColor())
        self.addColor('textColor', target.setTextColor, target.getTextColor())
        self.addColor('fillTextColor', target.setFillTextColor, target.getFillTextColor())
        self.addCombo('size', ['sm', 'md', 'lg'], target.setButtonSize, int(target.getButtonSize()))
        self.addSlider('radius', 0, 30, 1, target.setRadius, target.getRadius())
        self.addCombo('fillDirection', ['right', 'up'], target.setFillDirection, int(target.getFillDirection()))
        self.addSlider('holdTime', 600, 4000, 100, target.setHoldTime, target.getHoldTime())
        self.addSlider('releaseTime', 100, 400, 10, target.setReleaseTime, target.getReleaseTime())
        self.addSlider('pressScale', 0.9, 1.0, 0.005, target.setPressScale, target.getPressScale())
        self.addCheck('wave', target.setWave, target.isWave())
        self.addSlider('waveAmplitude', 2, 14, 1, target.setWaveAmplitude, target.getWaveAmplitude())
        self.addCheck('glow', target.setGlow, target.isGlow())
        self.addSlider('resetAfter', 0, 3000, 100, target.setResetAfter, target.getResetAfter())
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
        self.setWindowTitle(self.tr('HoldButton demo'))
        self.setWindowIcon(QIcon(join(dirname(__file__), 'logo.png')))
        self.resize(960, 600)
        # Same props as the original usage example.
        self.widget = HoldButtonWidget(
            text='Hold to delete', doneLabel='Deleted', icon='Delete02Icon', doneIcon='Tick02Icon', fillColor='#5227FF',
            backgroundColor='#27272a', textColor='#f5f5f5', fillTextColor='#ffffff', size='md', radius=14,
            fillDirection='right', holdTime=2000, releaseTime=200, pressScale=0.97, wave=True, waveAmplitude=6,
            glow=True, resetAfter=1200, disabled=False)  # type: HoldButtonWidget
        stage = QWidget()  # type: QWidget
        stage.setObjectName('stage')
        stage.setAttribute(Qt.WA_StyledBackground, True)
        stage.setStyleSheet(STAGE_QSS)
        self.stageLayout = QVBoxLayout(stage)  # type: QVBoxLayout
        self.stageLayout.setContentsMargins(24, 24, 24, 24)
        self.stageLayout.addStretch(1)
        self.stageLayout.addWidget(self.widget, 0, Qt.AlignCenter)
        self.stageLayout.addStretch(1)
        self.log = QLabel(self.tr('Press and hold the button (or hold Space).'))  # type: QLabel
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
        self.widget.held.connect(self.onHeld)
        self.widget.tapped.connect(self.onTapped)
        self.action = QComboBox()  # type: QComboBox
        self.action.setProperty('role', 'demo')
        self.action.addItems(['delete', 'send', 'pay', 'signout'])
        self.action.currentTextChanged.connect(self.onAction)
        self.stageLayout.insertWidget(self.stageLayout.count() - 2, self.action, 0, Qt.AlignCenter)

    def logEvent(self, text):
        """
        :param text: str | unicode | QString
        :return:
        """
        self.log.setText(text)
        print(text)

    @pyqtSlot()
    def onHeld(self):
        """
        :return:
        """
        self.logEvent('held()')

    @pyqtSlot()
    def onTapped(self):
        """
        :return:
        """
        self.logEvent('tapped()')
    @pyqtSlot(str)
    def onAction(self, name):
        """
        The original demo actions.
        :param name: str | unicode | QString
        :return:
        """
        label, done, icon = {'delete': ('Hold to delete', 'Deleted', 'Delete02Icon'),
                             'send': ('Hold to send', 'Sent', 'SentIcon'),
                             'pay': ('Hold to pay', 'Paid', 'CreditCardIcon'),
                             'signout': ('Hold to sign out', 'Signed out', 'Logout01Icon')}[name]
        self.widget.setLabel(label)
        self.widget.setDoneLabel(done)
        self.widget.setIcon(icon)
