# coding=utf-8
"""
Demo window for CallChipWidget: the original usage example plus a control panel for every option.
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
    from .callchip import CallChipWidget
except:
    from callchip import CallChipWidget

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
    ControlPanel class: one row per CallChipWidget option.
    """

    def __init__(self, *args, **kwargs):
        """
        :param target: CallChipWidget
        :param args: any
        :param kwargs: any
        """
        target = kwargs.pop('target', None)  # type: CallChipWidget | None
        subArgs = (x for x in args if not isinstance(x, CallChipWidget))
        super(ControlPanel, self).__init__(*subArgs, **kwargs)
        for arg in args:
            if isinstance(arg, CallChipWidget):
                target = arg  # type: CallChipWidget
                break
        self.__m_target = target  # type: CallChipWidget
        self.setObjectName('panel')
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setStyleSheet(PANEL_QSS)
        self.__m_grid = QGridLayout(self)  # type: QGridLayout
        self.__m_grid.setContentsMargins(16, 16, 16, 16)
        self.__m_grid.setVerticalSpacing(6)
        self.__m_row = 0  # type: int
        self.addCombo('icon', ['terminal', 'file', 'search', 'edit'], target.setToolIcon, int(target.getToolIcon()))
        self.addText('name', target.setToolName, target.getToolName())
        self.addText('argument', target.setArgument, target.getArgument())
        self.addCombo('status', ['idle', 'running', 'done', 'error'], target.setStatus, int(target.getStatus()))
        self.addSlider('expectedMs', 500, 8000, 100, target.setExpectedMs, target.getExpectedMs())
        self.addSlider('size', 24, 48, 1, target.setChipSize, target.getChipSize())
        self.addSlider('radius', 0, 24, 1, target.setRadius, target.getRadius())
        self.addColor('color', target.setColor, target.getColor())
        self.addColor('surfaceColor', target.setSurfaceColor, target.getSurfaceColor())
        self.addColor('progressColor', target.setProgressColor, target.getProgressColor())
        self.addSlider('progressOpacity', 0.04, 0.3, 0.01, target.setProgressOpacity, target.getProgressOpacity())
        self.addColor('doneColor', target.setDoneColor, target.getDoneColor())
        self.addColor('errorColor', target.setErrorColor, target.getErrorColor())
        self.addSlider('washOpacity', 0.0, 0.4, 0.02, target.setWashOpacity, target.getWashOpacity())
        self.addSlider('shake', 0, 12, 1, target.setShake, target.getShake())
        self.addCheck('showTimer', target.setShowTimer, target.isShowTimer())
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
        self.setWindowTitle(self.tr('CallChip demo'))
        self.setWindowIcon(QIcon(join(dirname(__file__), 'logo.png')))
        self.resize(960, 600)
        # Same props as the original usage example.
        self.widget = CallChipWidget(
            status='running', icon='terminal', color='#f5f5f5', surfaceColor='#27272a', progressColor='#f5f5f5',
            progressOpacity=0.08, doneColor='#22c55e', errorColor='#ef4444', size=34, radius=10, expectedMs=2500,
            washOpacity=0.14, shake=6, showTimer=True)  # type: CallChipWidget
        stage = QWidget()  # type: QWidget
        stage.setObjectName('stage')
        stage.setAttribute(Qt.WA_StyledBackground, True)
        stage.setStyleSheet(STAGE_QSS)
        self.stageLayout = QVBoxLayout(stage)  # type: QVBoxLayout
        self.stageLayout.setContentsMargins(24, 24, 24, 24)
        self.stageLayout.addStretch(1)
        self.stageLayout.addWidget(self.widget, 0, Qt.AlignCenter)
        self.stageLayout.addStretch(1)
        self.log = QLabel(self.tr(
            'Replay runs the call; it then succeeds or fails per "outcome". Click a failed chip to retry.')
        )  # type: QLabel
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
        self.widget.retryRequested.connect(self.onRetryRequested)
        self.outcome = QComboBox()  # type: QComboBox
        self.outcome.setProperty('role', 'demo')
        self.outcome.addItems(['done', 'error'])
        replay = QPushButton(self.tr('Replay'))  # type: QPushButton
        replay.setProperty('role', 'demo')
        replay.clicked.connect(self.replay)
        bar = QHBoxLayout()  # type: QHBoxLayout
        bar.addStretch(1)
        bar.addWidget(self.outcome)
        bar.addWidget(replay)
        bar.addStretch(1)
        self.stageLayout.insertLayout(self.stageLayout.count() - 2, bar)
        self.timer = QTimer(self)  # type: QTimer
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.finish)
        self.widget.retryRequested.connect(self.replay)
        self.replay()

    def logEvent(self, text):
        """
        :param text: str | unicode | QString
        :return:
        """
        self.log.setText(text)
        print(text)

    @pyqtSlot()
    def onRetryRequested(self):
        """
        :return:
        """
        self.logEvent('retryRequested()')
    @pyqtSlot()
    def replay(self):
        """
        Same as the original demo: fail after 62 % of expectedMs, succeed 300 ms after it.
        :return:
        """
        fail = self.outcome.currentText() == 'error'  # type: bool
        self.widget.setStatus('running')
        ms = self.widget.getExpectedMs()  # type: int
        self.timer.start(int(round(ms * 0.62)) if fail else ms + 300)

    @pyqtSlot()
    def finish(self):
        """
        :return:
        """
        self.widget.setStatus(self.outcome.currentText())
