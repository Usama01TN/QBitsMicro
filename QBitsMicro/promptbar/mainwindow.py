# coding=utf-8
"""
Demo window for PromptBarWidget: the original usage example plus a control panel for every option.
"""
from ManyQt.QtWidgets import QMainWindow, QVBoxLayout, QHBoxLayout, QWidget, QLabel, QSlider, QCheckBox, QComboBox, \
    QPushButton, QColorDialog, QScrollArea, QFrame, QGridLayout, QLineEdit
from ManyQt.QtCore import Qt, pyqtSlot, QTimer
from ManyQt.QtGui import QColor, QIcon
from os.path import dirname, join
from random import choice
from sys import path

if dirname(__file__) not in path:
    path.append(dirname(__file__))

try:
    from .promptbar import PromptBarWidget
except:
    from promptbar import PromptBarWidget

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
    ControlPanel class: one row per PromptBarWidget option.
    """

    def __init__(self, *args, **kwargs):
        """
        :param target: PromptBarWidget
        :param args: any
        :param kwargs: any
        """
        target = kwargs.pop('target', None)  # type: PromptBarWidget | None
        subArgs = (x for x in args if not isinstance(x, PromptBarWidget))
        super(ControlPanel, self).__init__(*subArgs, **kwargs)
        for arg in args:
            if isinstance(arg, PromptBarWidget):
                target = arg  # type: PromptBarWidget
                break
        self.__m_target = target  # type: PromptBarWidget
        self.setObjectName('panel')
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setStyleSheet(PANEL_QSS)
        self.__m_grid = QGridLayout(self)  # type: QGridLayout
        self.__m_grid.setContentsMargins(16, 16, 16, 16)
        self.__m_grid.setVerticalSpacing(6)
        self.__m_row = 0  # type: int
        self.addText('placeholder', target.setPlaceholder, target.getPlaceholder())
        self.addCheck('busy', target.setBusy, target.isBusy())
        self.addCheck('dictation', target.setDictation, target.isDictation())
        self.addColor('background', target.setBackground, target.getBackground())
        self.addColor('color', target.setColor, target.getColor())
        self.addColor('menuBackground', target.setMenuBackground, target.getMenuBackground())
        self.addColor('sparkColor', target.setSparkColor, target.getSparkColor())
        self.addSlider('sparkBoost', 0.0, 3.0, 0.1, target.setSparkBoost, target.getSparkBoost())
        self.addSlider('width', 260, 640, 10, target.setBarWidth, target.getBarWidth())
        self.addSlider('radius', 0, 28, 1, target.setRadius, target.getRadius())
        self.addSlider('maxRows', 1, 10, 1, target.setMaxRows, target.getMaxRows())
        self.addSlider('morphDuration', 0, 600, 10, target.setMorphDuration, target.getMorphDuration())
        self.addSlider('squash', 0.0, 0.4, 0.01, target.setSquash, target.getSquash())
        self.addSlider('tilt', 0, 30, 1, target.setTilt, target.getTilt())
        self.addSlider('pressScale', 0.85, 1.0, 0.01, target.setPressScale, target.getPressScale())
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
        self.setWindowTitle(self.tr('PromptBar demo'))
        self.setWindowIcon(QIcon(join(dirname(__file__), 'logo.png')))
        self.resize(960, 640)
        # Same props as the original usage example.
        self.widget = PromptBarWidget(
            placeholder='Ask anything', dictation=True, background='#27272a', color='#f5f5f5', menuBackground='#323236',
            sparkColor='#b39dff', sparkBoost=1, width=400, radius=16, maxRows=5, morphDuration=240, squash=0.12,
            tilt=8, pressScale=0.96)  # type: PromptBarWidget
        stage = QWidget()  # type: QWidget
        stage.setObjectName('stage')
        stage.setAttribute(Qt.WA_StyledBackground, True)
        stage.setStyleSheet(STAGE_QSS)
        self.stageLayout = QVBoxLayout(stage)  # type: QVBoxLayout
        self.stageLayout.setContentsMargins(24, 24, 24, 24)
        self.stageLayout.addStretch(1)
        self.stageLayout.addWidget(self.widget, 0, Qt.AlignCenter)
        self.stageLayout.addStretch(1)
        self.log = QLabel(self.tr('Type @ or / for menus, pick a model or effort (Max = sparks). Enter sends; the demo answers for 2 s.'))  # type: QLabel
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
        self.widget.effortChanged.connect(self.onEffortChanged)
        self.widget.sent.connect(self.onSent)
        self.widget.stopped.connect(self.onStopped)
        self.widget.attachRequested.connect(self.onAttach)
        self.widget.dictateRequested.connect(self.onDictate)
        self.answer = QTimer(self)  # type: QTimer
        self.answer.setSingleShot(True)
        self.answer.timeout.connect(lambda: self.widget.setBusy(False))

    def logEvent(self, text):
        """
        :param text: str | unicode | QString
        :return:
        """
        self.log.setText(text)
        print(text)

    @pyqtSlot('QString')
    def onEffortChanged(self, v0):
        """
        :param v0: QString
        :return:
        """
        self.logEvent('effortChanged({!r})'.format(v0))
    @pyqtSlot(str, object)
    def onSent(self, text, detail):
        """
        Pretend to answer: busy (stop square) for 2 s.
        :param text: str | unicode | QString
        :param detail: dict
        :return:
        """
        self.logEvent('sent({!r}, model={}, effort={}, attachments={})'.format(
            text, (detail['model'] or {}).get('name'), detail['effort'], detail['attachments']))
        self.widget.setBusy(True)
        self.answer.start(2000)

    @pyqtSlot()
    def onStopped(self):
        """
        :return:
        """
        self.answer.stop()
        self.widget.setBusy(False)
        self.logEvent('stopped()')

    @pyqtSlot()
    def onAttach(self):
        """
        :return:
        """
        self.widget.addAttachment(choice(['brief.pdf', 'mockup.png', 'notes.md', 'q3-report.xlsx']))

    @pyqtSlot()
    def onDictate(self):
        """
        Fake 1.2 s dictation.
        :return:
        """
        QTimer.singleShot(1200, lambda: self.widget.finishDictation('summarize the latest numbers'))
