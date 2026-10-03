# coding=utf-8
"""
Demo window for LatticeLoaderWidget: the original usage example plus a control panel for every option.
"""
from ManyQt.QtWidgets import QMainWindow, QVBoxLayout, QHBoxLayout, QWidget, QLabel, QSlider, QCheckBox, QComboBox, \
    QPushButton, QColorDialog, QScrollArea, QFrame, QGridLayout, QLineEdit
from ManyQt.QtGui import QColor, QIcon
from ManyQt.QtCore import Qt
from os.path import dirname, join
from sys import path

if dirname(__file__) not in path:
    path.append(dirname(__file__))

try:
    from .latticeloader import LatticeLoaderWidget
except:
    from latticeloader import LatticeLoaderWidget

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
    ControlPanel class: one row per LatticeLoaderWidget option.
    """

    def __init__(self, *args, **kwargs):
        """
        :param target: LatticeLoaderWidget
        :param args: any
        :param kwargs: any
        """
        target = kwargs.pop('target', None)  # type: LatticeLoaderWidget | None
        subArgs = (x for x in args if not isinstance(x, LatticeLoaderWidget))
        super(ControlPanel, self).__init__(*subArgs, **kwargs)
        for arg in args:
            if isinstance(arg, LatticeLoaderWidget):
                target = arg  # type: LatticeLoaderWidget
                break
        self.__m_target = target  # type: LatticeLoaderWidget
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
        self.addCombo('status', ['working', 'done', 'error'], target.setStatus, int(target.getStatus()))
        self.addSlider('grid', 3, 4, 1, target.setGrid, target.getGrid())
        self.addCombo('shape', ['round', 'square'], target.setShape, int(target.getShape()))
        self.addColor('color', target.setColor, target.getColor())
        self.addColor('doneColor', target.setDoneColor, target.getDoneColor())
        self.addColor('errorColor', target.setErrorColor, target.getErrorColor())
        self.addSlider('cellSize', 4, 14, 1, target.setCellSize, target.getCellSize())
        self.addSlider('gap', 0, 8, 1, target.setGap, target.getGap())
        self.addSlider('fontSize', 12, 24, 1, target.setFontSize, target.getFontSize())
        self.addSlider('step', 40, 160, 5, target.setStep, target.getStep())
        self.addSlider('idleOpacity', 0.05, 0.4, 0.01, target.setIdleOpacity, target.getIdleOpacity())
        self.addCheck('glow', target.setGlow, target.isGlow())
        self.addColor('glowColor', target.setGlowColor, target.getGlowColor())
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
        self.setWindowTitle(self.tr('LatticeLoader demo'))
        self.setWindowIcon(QIcon(join(dirname(__file__), 'logo.png')))
        self.resize(960, 600)
        # Same props as the original usage example.
        self.widget = LatticeLoaderWidget(
            status='working', pattern='orbit', grid=3, shape='round', color='#f5f5f5', doneColor='#22c55e',
            errorColor='#ef4444', cellSize=6, gap=2, fontSize=14, step=90, idleOpacity=0.15, glow=False, showTimer=True,
            label='Thinking', doneLabel='Done in', errorLabel='Failed after')  # type: LatticeLoaderWidget
        stage = QWidget()  # type: QWidget
        stage.setObjectName('stage')
        stage.setAttribute(Qt.WA_StyledBackground, True)
        stage.setStyleSheet(STAGE_QSS)
        self.stageLayout = QVBoxLayout(stage)  # type: QVBoxLayout
        self.stageLayout.setContentsMargins(24, 24, 24, 24)
        self.stageLayout.addStretch(1)
        self.stageLayout.addWidget(self.widget, 0, Qt.AlignCenter)
        self.stageLayout.addStretch(1)
        self.log = QLabel(self.tr('Pick a pattern and grid; switch the status to see the marks.'))  # type: QLabel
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

        self.patterns = QComboBox()  # type: QComboBox
        self.patterns.setProperty('role', 'demo')
        self.patterns.addItems(['arrow', 'dots', 'ripple', 'spiral', 'orbit', 'snake', 'sweep', 'spin', 'rain', 'pulse'])
        self.patterns.setCurrentText('orbit')
        self.patterns.currentTextChanged.connect(self.widget.setPattern)
        bar = QHBoxLayout()  # type: QHBoxLayout
        bar.addStretch(1)
        bar.addWidget(self.patterns)
        bar.addStretch(1)
        self.stageLayout.insertLayout(self.stageLayout.count() - 2, bar)

    def logEvent(self, text):
        """
        :param text: str | unicode | QString
        :return:
        """
        self.log.setText(text)
        print(text)


