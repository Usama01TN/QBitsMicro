# coding=utf-8
"""
Demo window for RefineFrameWidget: the original usage example plus a control panel for every option.
"""
from ManyQt.QtWidgets import QMainWindow, QVBoxLayout, QHBoxLayout, QWidget, QLabel, QSlider, QCheckBox, QComboBox, \
    QPushButton, QColorDialog, QScrollArea, QFrame, QGridLayout, QLineEdit
from ManyQt.QtGui import QColor, QImage, QPainter, QLinearGradient, QRadialGradient, QIcon
from ManyQt.QtCore import Qt, pyqtSlot, QTimer, QPointF
from os.path import dirname, join
from sys import path

if dirname(__file__) not in path:
    path.append(dirname(__file__))

try:
    from .refineframe import RefineFrameWidget
except:
    from refineframe import RefineFrameWidget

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
    ControlPanel class: one row per RefineFrameWidget option.
    """

    def __init__(self, *args, **kwargs):
        """
        :param target: RefineFrameWidget
        :param args: any
        :param kwargs: any
        """
        target = kwargs.pop('target', None)  # type: RefineFrameWidget | None
        subArgs = (x for x in args if not isinstance(x, RefineFrameWidget))
        super(ControlPanel, self).__init__(*subArgs, **kwargs)
        for arg in args:
            if isinstance(arg, RefineFrameWidget):
                target = arg  # type: RefineFrameWidget
                break
        self.__m_target = target  # type: RefineFrameWidget
        self.setObjectName('panel')
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setStyleSheet(PANEL_QSS)
        self.__m_grid = QGridLayout(self)  # type: QGridLayout
        self.__m_grid.setContentsMargins(16, 16, 16, 16)
        self.__m_grid.setVerticalSpacing(6)
        self.__m_row = 0  # type: int
        self.addCombo('status', ['queued', 'generating', 'refining', 'complete', 'error'], target.setStatus, int(target.getStatus()))
        self.addText('aspectRatio', target.setAspectRatio, target.getAspectRatio())
        self.addSlider('width', 200, 480, 8, target.setFrameWidth, target.getFrameWidth())
        self.addSlider('radius', 0, 32, 1, target.setRadius, target.getRadius())
        self.addColor('background', target.setBackground, target.getBackground())
        self.addColor('color', target.setColor, target.getColor())
        self.addSlider('stageDuration', 150, 900, 10, target.setStageDuration, target.getStageDuration())
        self.addCheck('sweep', target.setSweep, target.isSweep())
        self.addCheck('showStatus', target.setShowStatus, target.isShowStatus())
        self.addSlider('hideAfter', 0, 4000, 100, target.setHideAfter, target.getHideAfter())
        self.addText('retryLabel', target.setRetryLabel, target.getRetryLabel())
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
        self.setWindowTitle(self.tr('RefineFrame demo'))
        self.setWindowIcon(QIcon(join(dirname(__file__), 'logo.png')))
        self.resize(960, 600)
        # Same props as the original usage example.
        self.widget = RefineFrameWidget(
            status='queued', aspectRatio='4 / 3', width=320, radius=16, background='#27272a', color='#f5f5f5',
            stageDuration=400, sweep=True, showStatus=True, hideAfter=1200)  # type: RefineFrameWidget
        stage = QWidget()  # type: QWidget
        stage.setObjectName('stage')
        stage.setAttribute(Qt.WA_StyledBackground, True)
        stage.setStyleSheet(STAGE_QSS)
        self.stageLayout = QVBoxLayout(stage)  # type: QVBoxLayout
        self.stageLayout.setContentsMargins(24, 24, 24, 24)
        self.stageLayout.addStretch(1)
        self.stageLayout.addWidget(self.widget, 0, Qt.AlignCenter)
        self.stageLayout.addStretch(1)
        self.log = QLabel(self.tr('Replay walks queued -> generating -> refining -> complete, like the original demo.'))  # type: QLabel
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
        self.widget.setSrc(self.makeImage(960, 720))
        self.widget.retryRequested.connect(self.walk)
        self.walkTimers = []  # type: list
        replay = QPushButton(self.tr('Replay'))  # type: QPushButton
        replay.setProperty('role', 'demo')
        replay.clicked.connect(self.walk)
        fail = QPushButton(self.tr('Fail'))  # type: QPushButton
        fail.setProperty('role', 'demo')
        fail.clicked.connect(self.fail)
        bar = QHBoxLayout()  # type: QHBoxLayout
        bar.addStretch(1)
        bar.addWidget(replay)
        bar.addWidget(fail)
        bar.addStretch(1)
        self.stageLayout.insertLayout(self.stageLayout.count() - 2, bar)
        self.walk()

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
    @staticmethod
    def makeImage(w, h):
        """
        A procedural "generated" picture.
        :param w: int
        :param h: int
        :return: QImage
        """
        img = QImage(w, h, QImage.Format_RGB32)  # type: QImage
        p = QPainter(img)  # type: QPainter
        p.setRenderHint(QPainter.Antialiasing, True)
        g = QLinearGradient(0, 0, 0, h)  # type: QLinearGradient
        g.setColorAt(0.0, QColor('#1e3a8a'))
        g.setColorAt(0.55, QColor('#f472b6'))
        g.setColorAt(1.0, QColor('#fde68a'))
        p.fillRect(0, 0, w, h, g)
        sun = QRadialGradient(QPointF(w * 0.62, h * 0.58), h * 0.22)  # type: QRadialGradient
        sun.setColorAt(0.0, QColor(255, 250, 220, 255))
        sun.setColorAt(1.0, QColor(255, 250, 220, 0))
        p.fillRect(0, 0, w, h, sun)
        p.setPen(Qt.NoPen)
        for i, col in enumerate(('#7c3aed', '#4c1d95', '#1e1b4b')):
            p.setBrush(QColor(col))
            base = h * (0.62 + i * 0.12)  # type: float
            pts = [QPointF(0, h)] + [QPointF(w * k / 6.0, base - ((k * 37 + i * 53) % 7) * h * 0.02) for k in range(7)] +             [QPointF(w, h)]
            p.drawPolygon(*pts)
        p.end()
        return img

    @pyqtSlot()
    def walk(self):
        """
        :return:
        """
        for t in self.walkTimers:
            t.stop()
        self.walkTimers = []
        for status, at in (('queued', 0), ('generating', 700), ('refining', 2300), ('complete', 3500)):
            t = QTimer(self)  # type: QTimer
            t.setSingleShot(True)
            t.timeout.connect(lambda s=status: self.widget.setStatus(s))
            t.start(at)
            self.walkTimers.append(t)

    @pyqtSlot()
    def fail(self):
        """
        :return:
        """
        for t in self.walkTimers:
            t.stop()
        self.widget.setStatus('error')
