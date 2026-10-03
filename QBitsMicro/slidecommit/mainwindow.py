# coding=utf-8
"""
Demo window for SlideCommitWidget: the original usage example plus a control panel for every option.
"""
from ManyQt.QtWidgets import QMainWindow, QVBoxLayout, QHBoxLayout, QWidget, QLabel, QSlider, QCheckBox, QComboBox, \
    QPushButton, QColorDialog, QScrollArea, QFrame, QGridLayout, QLineEdit
from ManyQt.QtCore import Qt, pyqtSlot, QTimer
from ManyQt.QtGui import QColor, QIcon
from os.path import dirname, join
from sys import path

if dirname(__file__) not in path:
    path.append(dirname(__file__))

try:
    from .slidecommit import SlideCommitWidget
except:
    from slidecommit import SlideCommitWidget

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
    ControlPanel class: one row per SlideCommitWidget option.
    """

    def __init__(self, *args, **kwargs):
        """
        :param target: SlideCommitWidget
        :param args: any
        :param kwargs: any
        """
        target = kwargs.pop('target', None)  # type: SlideCommitWidget | None
        subArgs = (x for x in args if not isinstance(x, SlideCommitWidget))
        super(ControlPanel, self).__init__(*subArgs, **kwargs)
        for arg in args:
            if isinstance(arg, SlideCommitWidget):
                target = arg  # type: SlideCommitWidget
                break
        self.__m_target = target  # type: SlideCommitWidget
        self.setObjectName('panel')
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setStyleSheet(PANEL_QSS)
        self.__m_grid = QGridLayout(self)  # type: QGridLayout
        self.__m_grid.setContentsMargins(16, 16, 16, 16)
        self.__m_grid.setVerticalSpacing(6)
        self.__m_row = 0  # type: int
        self.addText('label', target.setLabel, target.getLabel())
        self.addText('doneLabel', target.setDoneLabel, target.getDoneLabel())
        self.addText('errorLabel', target.setErrorLabel, target.getErrorLabel())
        self.addCheck('pending', target.setAsyncConfirm, target.isAsyncConfirm())
        self.addColor('trackColor', target.setTrackColor, target.getTrackColor())
        self.addColor('handleColor', target.setHandleColor, target.getHandleColor())
        self.addColor('successColor', target.setSuccessColor, target.getSuccessColor())
        self.addColor('dangerColor', target.setDangerColor, target.getDangerColor())
        self.addSlider('width', 200, 420, 10, target.setTrackWidth, target.getTrackWidth())
        self.addSlider('height', 40, 80, 2, target.setTrackHeight, target.getTrackHeight())
        self.addSlider('radius', 0, 40, 1, target.setRadius, target.getRadius())
        self.addSlider('speed', 0, 100, 1, target.setSpeed, target.getSpeed())
        self.addSlider('returnBounce', 0.0, 0.5, 0.02, target.setReturnBounce, target.getReturnBounce())
        self.addSlider('landingDip', 0.0, 0.08, 0.002, target.setLandingDip, target.getLandingDip())
        self.addSlider('holdMs', 0, 4000, 100, target.setHoldMs, target.getHoldMs())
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
        self.setWindowTitle(self.tr('SlideCommit demo'))
        self.setWindowIcon(QIcon(join(dirname(__file__), 'logo.png')))
        self.resize(960, 600)
        # Same props as the original usage example.
        self.widget = SlideCommitWidget(
            pending=True, label='Slide to pay', doneLabel='Paid', errorLabel='Payment failed', trackColor='#262626',
            handleColor='#f5f5f5', successColor='#22c55e', dangerColor='#e5484d', width=280, height=56, radius=28,
            speed=50, returnBounce=0.38, landingDip=0.026, holdMs=1500, disabled=False)  # type: SlideCommitWidget
        stage = QWidget()  # type: QWidget
        stage.setObjectName('stage')
        stage.setAttribute(Qt.WA_StyledBackground, True)
        stage.setStyleSheet(STAGE_QSS)
        self.stageLayout = QVBoxLayout(stage)  # type: QVBoxLayout
        self.stageLayout.setContentsMargins(24, 24, 24, 24)
        self.stageLayout.addStretch(1)
        self.stageLayout.addWidget(self.widget, 0, Qt.AlignCenter)
        self.stageLayout.addStretch(1)
        self.log = QLabel(self.tr('Slide the grip to the end. The demo answers after "latency" with the chosen outcome.'))  # type: QLabel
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
        self.widget.done.connect(self.onDone)
        self.widget.failed.connect(self.onFailed)
        self.outcome = QComboBox()  # type: QComboBox
        self.outcome.setProperty('role', 'demo')
        self.outcome.addItems(['resolve', 'reject'])
        self.stageLayout.insertWidget(self.stageLayout.count() - 2, self.outcome, 0, Qt.AlignCenter)
        self.widget.confirmRequested.connect(self.onConfirm)

    def logEvent(self, text):
        """
        :param text: str | unicode | QString
        :return:
        """
        self.log.setText(text)
        print(text)

    @pyqtSlot()
    def onDone(self):
        """
        :return:
        """
        self.logEvent('done()')

    @pyqtSlot('QString')
    def onFailed(self, v0):
        """
        :param v0: QString
        :return:
        """
        self.logEvent('failed({!r})'.format(v0))
    @pyqtSlot()
    def onConfirm(self):
        """
        Like the original demo: answer after 1.2 s.
        :return:
        """
        self.logEvent('confirmRequested()')
        if self.outcome.currentText() == 'resolve':
            QTimer.singleShot(1200, self.widget.resolveCommit)
        else:
            QTimer.singleShot(1200, lambda: self.widget.rejectCommit('Card declined'))
