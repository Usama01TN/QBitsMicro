# coding=utf-8
"""
Demo window for ThoughtLineWidget: the original usage example plus a control panel for every option.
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
    from .thoughtline import ThoughtLineWidget
except:
    from thoughtline import ThoughtLineWidget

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
    ControlPanel class: one row per ThoughtLineWidget option.
    """

    def __init__(self, *args, **kwargs):
        """
        :param target: ThoughtLineWidget
        :param args: any
        :param kwargs: any
        """
        target = kwargs.pop('target', None)  # type: ThoughtLineWidget | None
        subArgs = (x for x in args if not isinstance(x, ThoughtLineWidget))
        super(ControlPanel, self).__init__(*subArgs, **kwargs)
        for arg in args:
            if isinstance(arg, ThoughtLineWidget):
                target = arg  # type: ThoughtLineWidget
                break
        self.__m_target = target  # type: ThoughtLineWidget
        self.setObjectName('panel')
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setStyleSheet(PANEL_QSS)
        self.__m_grid = QGridLayout(self)  # type: QGridLayout
        self.__m_grid.setContentsMargins(16, 16, 16, 16)
        self.__m_grid.setVerticalSpacing(6)
        self.__m_row = 0  # type: int
        self.addText('label', target.setLabel, target.getLabel())
        self.addText('doneLabel', target.setDoneLabel, target.getDoneLabel())
        self.addCombo('glyph', ['sparkle', 'dot', 'none'], target.setGlyph, int(target.getGlyph()))
        self.addCheck('collapsible', target.setCollapsible, target.isCollapsible())
        self.addCheck('collapseOnSettle', target.setCollapseOnSettle, target.isCollapseOnSettle())
        self.addColor('color', target.setColor, target.getColor())
        self.addColor('glyphColor', target.setGlyphColor, target.getGlyphColor())
        self.addSlider('fontSize', 12, 28, 1, target.setFontSize, target.getFontSize())
        self.addSlider('breathPeriod', 0.6, 3.0, 0.1, target.setBreathPeriod, target.getBreathPeriod())
        self.addSlider('breathDepth', 0.0, 0.9, 0.05, target.setBreathDepth, target.getBreathDepth())
        self.addCheck('shimmer', target.setShimmer, target.isShimmer())
        self.addSlider('shimmerDuration', 0.6, 4.0, 0.1, target.setShimmerDuration, target.getShimmerDuration())
        self.addSlider('settleDuration', 100, 800, 10, target.setSettleDuration, target.getSettleDuration())
        self.addSlider('settleBlur', 0, 6, 0.5, target.setSettleBlur, target.getSettleBlur())
        self.addCheck('working', target.setWorking, target.isWorking())
        self.addSlider('settleAfter', 0, 10, 0.5, target.setSettleAfter, target.getSettleAfter())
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
        self.setWindowTitle(self.tr('ThoughtLine demo'))
        self.setWindowIcon(QIcon(join(dirname(__file__), 'logo.png')))
        self.resize(960, 600)
        # Same props as the original usage example.
        self.widget = ThoughtLineWidget(
            label=u'Thinking\u2026', doneLabel='', glyph='sparkle', color='#f5f5f5', fontSize=18, breathPeriod=1.6,
            breathDepth=0.45, shimmer=True, shimmerDuration=1.8, settleDuration=350, settleBlur=2, showTimer=True,
            collapsible=True, working=True)  # type: ThoughtLineWidget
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
            'Loops like the original demo: steps arrive, then it settles; click the line to fold the trace.'))  # type: QLabel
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
        self.widget.settled.connect(self.onSettled)
        self.loopTimers = []  # type: list
        self.runLoop()

    def logEvent(self, text):
        """
        :param text: str | unicode | QString
        :return:
        """
        self.log.setText(text)
        print(text)

    @pyqtSlot(float)
    def onSettled(self, v0):
        """
        :param v0: float | int
        :return:
        """
        self.logEvent('settled({!r})'.format(v0))

    def at(self, ms, fn):
        """
        :param ms: int
        :param fn: callable
        :return:
        """
        t = QTimer(self)  # type: QTimer
        t.setSingleShot(True)
        t.timeout.connect(fn)
        t.start(ms)
        self.loopTimers.append(t)

    def runLoop(self):
        """
        Steps every 900 ms, settle, rest 2.6 s, repeat.
        :return:
        """
        steps = ['Reading the question', 'Searching your notes', 'Comparing two approaches', 'Drafting an answer']
        self.loopTimers = []  # type: list
        self.widget.setSteps([])
        self.widget.setWorking(True)
        for i, s in enumerate(steps):
            self.at(500 + i * 900, lambda n=i + 1: self.widget.setSteps(steps[:n]))
        self.at(500 + len(steps) * 900, lambda: self.widget.setWorking(False))
        self.at(500 + len(steps) * 900 + 2600, self.runLoop)
